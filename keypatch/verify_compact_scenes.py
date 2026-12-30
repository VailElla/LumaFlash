"""Six compact touch models, four presets on the native group screen."""
from __future__ import annotations

import unittest

import feature_catalog as c
from verify_compact_panel import Bench, STATE
from verify_compact_sync import Camera
from verify_saved_panels import Page
from verify_panel_ui import R0, R1, _image
from verify_trigger_contact import receive


class ScenePage(Page):
    """Allow only the first 48 bytes of the matching lower-half stride."""
    def __init__(self, bench, did, data=None, high=False):
        self.extended = []
        self.fail = None
        super().__init__(bench.uc, did, data)
        if high:
            self.base += 0x100000
            self.start += 0x100000
            # Both capacities select a 4 KiB sector at its own flash end.
            self.u.mem_map(self.base, 0x1000)
            self.u.mem_write(self.base, data or b"\xff"*4096)
            self.u.mem_write(0x1FFF7A20, (0xF << 16).to_bytes(4, "little"))
            self.u.mem_write(self.pending+5, self.start.to_bytes(4, "little"))
            self.u.mem_write(self.pending+9, self.base.to_bytes(4, "little"))

    def program(self, u, *_):
        addr, word = u.reg_read(R0), u.reg_read(R1)
        if addr >= self.start:
            return super().program(u)
        pos = addr - self.base
        slot = u.mem_read(self.pending-2, 1)[0]
        if not (0 <= slot < 25 and slot*80 <= pos < slot*80+48 and pos % 4 == 0
                and u.mem_read(addr, 4) == b"\xff"*4):
            raise AssertionError((hex(addr), pos, slot))
        self.done(u)
        if pos == self.fail:
            u.reg_write(R0, 1)
            return
        u.mem_write(addr, word.to_bytes(4, "little"))
        self.extended.append(pos)


class Touch(Bench):
    def __init__(self, did, data=None, steps=False, high=False):
        super().__init__(did, led_mgr=steps)
        self.page = ScenePage(self, did, data, high)
        if data is not None:
            self.call(self.page.boot)
            self.idle(24)

    def hold(self, x, y):
        self.touch(x,y,1)
        self.advance(12,100)
        self.touch(x,y,0)
        self.advance(2)

    def scenes(self):
        self.open_group()
        self.hold(80,18)
        if self.caption(1) != "SCENE" or self.caption(5) != "P1":
            raise AssertionError((self.caption(1), self.caption(5)))

    def save(self):
        self.hold(140,115)
        self.call(self.page.tick)
        self.advance(2)
        return self.caption(8)

    def recall(self):
        self.tap_at(140,165)
        return self.caption(11)

    def rows(self):
        return [(self.byte(self.mode+i), self.byte(self.power+i), self.byte(self.fec+i))
                for i in range(5-self.slot)]

    def fire(self, d):
        # Carry all actual remote rows into the camera replay, including
        # the separate enabled mask that an N shoe checks at release.
        camera = Camera(d, _image(d, led_mgr=True))
        camera.configure("OFF", "OFF", 0)
        for addr in (self.mode, self.power, self.fec, camera.radio.enabled + self.slot):
            camera.u.mem_write(addr, bytes(self.uc.mem_read(addr,5-self.slot)))
        camera.slots = [i for i, row in enumerate(self.rows()) if row[0] == 0]
        result = camera.replay("armed", 0, reset=False)
        if result["dispatch"] != 1 or result["preloaded"]:
            raise AssertionError(result)
        return [bytes.fromhex(x) for x in result["frames"]]

class Scenes(unittest.TestCase):
    def test_four_presets(self):
        lamp = _image("ad200proii_mask")
        for d in sorted(c.V480):
            with self.subTest(device=d):
                b = Touch(d)
                b.scenes()
                self.assertEqual(b.recall(), "EMPTY")
                b.tap_at(140,115)
                self.assertFalse(b.page.extended)
                # A moved with the real wheel and the power strip. B is
                # OFF, C has a signed TTL compensation, later rows stay M.
                b.tap_at(140,212)
                for x, down in ((120,1), (136,1), (160,1), (160,0)):
                    b.touch(x,64,down)
                self.assertEqual(b.byte(b.power), 30)
                b.set(b.mode + 1, 2)
                b.set(b.mode + 2, 0)
                neg = 248 if not b.slot else 250
                b.set(b.fec + 2, neg)
                b.hold(80,18)
                for slot, level in enumerate((30,20,60,50),1):
                    if slot > 1:
                        b.set(b.power, level)
                        if slot == 2:
                            self.assertEqual(b.turn(1), bytes(3))
                        else:
                            b.tap_at(290,64)
                    self.assertEqual(b.caption(5), f"P{slot}")
                    b.page.extended.clear()
                    b.page.events.clear()
                    self.assertEqual(b.save(), "SAVED")
                    self.assertEqual(b.page.events, list(range(80*slot,80*slot+80,4)))
                    self.assertEqual(b.page.extended[-1], 80*slot)
                    b.page.events.clear()
                    b.page.extended.clear()
                    self.assertEqual(b.save(), "SAVED")
                    self.assertFalse(b.page.events or b.page.extended)
                # Retain slot 4, replace slot 2 and carry the entire set
                # through a native settings update unrelated to the editor.
                b.tap_at(290,64)
                b.tap_at(290,64)
                b.set(b.power,40)
                self.assertEqual(b.save(), "SAVED")
                b.set(b.mode+1,1)
                b.set(b.mode+2,1)
                b.set(b.fec+2,0)
                b.page.save()
                data = b.page.snapshot()
                n = Touch(d, data, steps=True)
                n.scenes()
                local = n.uc.mem_read(n.power-1,1)
                for slot, level in enumerate((30,40,60,50),1):
                    if slot > 1:
                        n.tap_at(290,64)
                    self.assertEqual(n.recall(), "LOADED")
                    self.assertEqual(n.rows()[0][:2], (1,level))
                    self.assertEqual(n.rows()[1][0], 2)
                    self.assertEqual(n.rows()[2][::2], (0,neg))
                    if n.slot:
                        self.assertEqual(n.uc.mem_read(n.power-1,1), local)
                    packets = list(map(bytes,n.idle(36)))
                    self.assertIn(bytes((0xa9,10,0xbc,level)), packets)
                    if slot == 1:
                        self.assertIn(b"\xa9\x0b\xbc\xff", packets)
                        shot = n.fire(d)
                        self.assertIn(b"\xa9\x0a\xbc\x1e", shot)
                        self.assertEqual(shot[-1], b"\xd5\x19")
                        self.assertEqual(receive(lamp,packets+shot[:-1],shot[-1:],30),295)
                n.tap_at(140,212)
                self.assertEqual(n.caption(1), "A  M")
                self.assertEqual(n.caption(5), "1/32")
                n.page.extended.clear()
                n.page.events.clear()
                factory = {"v1mids": 0x88E8, "v1midf": 0x89E8, "v1midn": 0x8818, "v480n": 0x8818, "v1midc": 0x8768, "v480c": 0x8768,
                           "v480f": 0x89E8, "v1mido": 0x8A28, "v480o": 0x8A28, "v480s": 0x88E8}
                n.call(factory[d])
                self.assertEqual(n.page.events, ["erase", *range(0,80,4)])
                self.assertEqual(n.word(STATE + 0xB0), 0)
                self.assertFalse(n.page.extended)

    def test_guard_and_fault(self):
        b = Touch("v480s", steps=True)
        b.scenes()
        b.set(b.mode+1,2)
        b.page.fail = 80
        self.assertEqual(b.save(), "HOLD SAVE")
        self.assertEqual(b.caption(14), "CHECK")
        broken = b.page.snapshot()
        b.page.fail = None
        self.assertEqual(b.save(), "SAVED")
        valid = b.page.snapshot()
        b.set(b.power,30)
        before = b.rows()
        for addr, value in ((STATE+0xF4,2),(0x20000039,128),(b.board.lock,1)):
            b.set(addr,value)
            b.recall()
            self.assertEqual(b.rows(), before)
            b.set(addr,0)
        b.uc.mem_write(STATE+0xB0+5,b"\x01")
        self.assertEqual(b.recall(), "EMPTY")
        self.assertEqual(b.rows(),before)
        # A torn footer, a changed stored level, and an older settings
        # row copied over a new one all fail with the native data intact.
        for pos in (None, 165, 204, 2048+160+70):
            data = bytearray(broken if pos is None else valid)
            if pos is not None:
                data[pos] ^= 1
            n = Touch("v480s",bytes(data))
            n.scenes()
            before = n.rows()
            self.assertEqual(n.recall(), "EMPTY")
            self.assertEqual(n.rows(),before)

    def test_rollover(self):
        for high in (False,True):
            b = Touch("v480o",high=high)
            b.scenes()
            self.assertEqual(b.save(), "SAVED")
            b.tap_at(290,64)
            # Slot-only changes must advance the native writer too.
            self.assertEqual(b.save(), "SAVED")
            self.assertEqual(b.page.extended[-1],160)
            for i in range(3,27):
                b.set(b.power,i)
                b.page.events.clear()
                b.page.extended.clear()
                self.assertEqual(b.save(),"SAVED")
                self.assertEqual(b.page.extended[-1], 80*(i%25))
                self.assertEqual(b.page.events[0], 80*(i%25) or "erase")
            n = Touch("v480o",b.page.snapshot(),high=high)
            n.scenes()
            self.assertEqual(n.recall(), "LOADED")
            self.assertEqual(n.byte(n.power),50)
            n.tap_at(290,64)
            self.assertEqual(n.recall(), "LOADED")
            self.assertEqual(n.byte(n.power),26)


if __name__ == "__main__":
    unittest.main()
