"""X3 and Pro native input selection, persistent records, EXTI and manual groups."""

from __future__ import annotations

import unittest
from itertools import product

import verify_hss as h
import verify_trigger_sync as sync
from families import shoot_x3, shutter, x3pro_panel
from families.x3pro_family import SHADOW_RAM
from shutter_replay import manual_timing, checksum_edge, interrupt
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_R1 as R1
from unicorn.arm_const import UC_ARM_REG_R2 as R2
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_panel_ui import _image

GET = {
    "x3s": 0x08031D30,
    "x3n": 0x08031D30,
    "x3f": 0x08031D30,
    "x3l": 0x08031D90,
    "x3o": 0x08031CEC,
    "x3c": 0x08031E48,
}


def set_contact(r, value):
    u = r.u
    setter = shutter.CHOICES[r.d][0]
    model = 0x20021000
    if r.tx:
        u.reg_write(R1, 4)
        u.reg_write(R2, value)
        r.tx.call(setter, model)
        assert h._byte(u, model + 0xDA) == value
    else:
        h._put(u, model + 8, 28)

        def selected(cpu, *_):
            cpu.reg_write(R0, value)
            cpu.reg_write(PC, cpu.reg_read(LR))

        site = GET[r.d]
        handle = u.hook_add(UC_HOOK_CODE, selected, begin=site, end=site)
        r.call(setter, model)
        u.hook_del(handle)
    shoot = shoot_x3._config(r.s)[1]
    assert h._byte(u, shoot + 1) == value and not r.raw
    if value:
        assert not h._byte(u, shoot)
        assert not h._byte(u, shoot - 1)


def power_cycle(r, linear, value):
    if r.tx:
        r.tx.call(r.s.extras.unpack_settings - 0x2E4)
        base, length, index = SHADOW_RAM, 224, 174
    else:
        r.call(0x08006C90 if r.d in ("x3c", "x3o") else 0x08006C94, 0)
        base, length, index = r.s.save_shadow_ram, 144, 131
    page = bytes(r.u.mem_read(base, length))
    assert page[index] == value
    fresh = sync.setup(r.d, r.image, linear, ("TTL", "TTL"))
    fresh.u.mem_write(base, page)
    if fresh.tx:
        fresh.tx.call(x3pro_panel.ENTRIES["panel_boot"])
    else:
        fresh.call(fresh.s.boot_clamp_fn, 0)
    shoot = shoot_x3._config(fresh.s)[1]
    assert fresh.u.mem_read(shoot, 2) == bytes([0, value]) and not fresh.raw
    return fresh


def edge(r, *, nested=False):
    """Real EXTI7 interrupt (NVIC shared on X3, dedicated on Pro)."""
    u = r.u
    line = 18 if r.tx else 23
    handler = int.from_bytes(u.mem_read(r.s.base + (line + 16) * 4, 4), "little") & ~1
    if r.tx:
        if not hasattr(r, "gpio"):
            u.mem_map(0x46022000, 0x1000)
            r.gpio = True
        h._put(u, 0x46022010, 128)
    else:
        h._put(u, 0x40013C14, 128)
    r.raw.clear()
    if not nested:
        u.reg_write(SP, 0x2003FE00)
    interrupt(u, handler, 0x2003FF00)
    return r.raw[:]


def manual_groups(r):
    r.raw.clear()
    fn = 0x08000000 + shoot_x3.SITES[r.d][0]
    if r.tx:
        r.tx.call(fn)
    else:
        r.call(fn, 0)
    return r.raw[:]


def cases(did, image, *, protocols=(0, 1)):
    for linear, p in product(protocols, (30, 50, 70)):
        r = sync.setup(did, image, linear, ("M", "OFF"))
        _, shoot, flags, groups, *_ = shoot_x3._config(r.s)
        h._put(r.u, groups + 1, p)
        h._put(r.u, shoot - 1, 1)
        set_contact(r, 1)
        r = power_cycle(r, linear, 1)
        for option in (1, 2):
            assert r.choose(option) == 0 and not r.raw
        u = r.u
        u.mem_write(shoot_x3._clock(did), (0xFFFFFFFC).to_bytes(4, "little"))
        snapshot = manual_groups(r)
        assert (
            bytes([169, 10, 188, p]) in snapshot
            and bytes([169, 11, 188, 255]) in snapshot
        )
        pre = "b15002" if did in ("x3pron", "x3n", "x3c", "x3pro") else "b2500003"
        assert not r.feed(bytes.fromhex(pre)) and not r.raw
        assert not edge(r), (did, "meter", r.raw)
        main = sync.camera_frame(r, 0)
        assert not r.feed(main[:-1] + bytes([main[-1] ^ 1]))
        assert not edge(r), (did, "bad checksum", r.raw)
        assert not r.feed(main) and not r.raw
        assert not r.feed(sync.camera_frame(r, 1)) and not r.raw
        for addr, val in ((groups, 1), (flags, 128), (shoot - 1, 1), (shoot, 1)):
            before = h._byte(u, addr)
            h._put(u, addr, val)
            assert not edge(r), (did, hex(addr))
            h._put(u, addr, before)
        release = edge(r)
        assert release == [b"\xd5\x09"] * 2, (did, release)
        assert not edge(r)
        u.mem_write(shoot_x3._clock(did), (16).to_bytes(4, "little"))
        assert edge(r) == release and not edge(r)
        set_contact(r, 0)
        normal = power_cycle(r, linear, 0)
        assert normal.choose(1) == 1
        result = sync.replay(normal, sync.camera_frame(normal, 0, "M", "OFF"), "start")
        assert len(result["dispatch"]) == 1 and result["frames"][-1] == "d519"
        yield linear, p, snapshot, release


def advance(lamp, ms):
    """Advance the receiver clock through its native tick accumulator."""
    tick = 0x080357A8
    lamp.u.reg_write(R0, ms)
    # _call owns r0 for the ordinary no-argument drivers.
    lamp.u.reg_write(SP, 0x1000E000)
    lamp.u.reg_write(LR, lamp.end | 1)
    lamp.u.emu_start(tick | 1, lamp.end, count=50)
    assert lamp.u.reg_read(PC) == lamp.end


def receive(image, snapshot, release, level, address=10, *, off_address=None):
    rx = h._Receiver(image, group=address, trace_regular=True)
    off = h._Receiver(image, group=address + 1 if off_address is None else off_address, trace_regular=True)
    for unit in (rx, off):
        # Timer handle used by the D5 21 shutdown tail on segment TX.
        unit.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
        for packet in snapshot:
            assert unit.feed(packet) is None
        h.ad._call(unit.u, unit.end, 0x0800FD80)
        assert unit.u.reg_read(PC) == unit.end
    assert h._byte(rx.u, h.ad.RAM_M_POWER) == level
    assert h._byte(off.u, h.ad.RAM_M_POWER) == 255
    assert len(release) in (1, 2, 3) or (
        len(release) == 4 and release[-1] == b"\xd5\x21"
    )
    assert [rx.feed(copy) for copy in release] == ["REG"] + [None] * (len(release) - 1)
    assert [off.feed(copy) for copy in release] == [None] * len(release)
    assert not off.gates and rx.gates == [True, False]
    return rx.widths[0]


class Center(unittest.TestCase):
    def test_checksum_edge(self):
        for did in shutter.TRIGGERS:
            with self.subTest(device=did):
                r = sync.setup(did, _image(did), 0, ("M", "OFF"))
                set_contact(r, 1)
                pre = bytes.fromhex("b15002" if did in ("x3pron", "x3n", "x3c", "x3pro") else "b2500003")
                main = sync.camera_frame(r, 0)
                cancel = bytes.fromhex("b700b8")

                def pending():
                    self.assertFalse(edge(r, nested=True))

                tick = 0
                for packet, good, early, fire in (
                    (pre, False, True, False),
                    (pre, True, True, False),
                    (main, False, True, False),
                    (main, True, False, False),
                    (pre, True, True, False),
                    (cancel, True, True, False),
                    (main, True, "expired", False),
                    (pre, True, True, False),
                    (main, True, True, True),
                ):
                    tick += 30
                    r.u.mem_write(shoot_x3._clock(did), tick.to_bytes(4, "little"))
                    r.raw.clear()
                    r.feed(packet[:-1])
                    last = packet[-1] ^ (not good)
                    if early == "expired":
                        self.assertFalse(edge(r))
                        tick += 251
                        r.u.mem_write(shoot_x3._clock(did), tick.to_bytes(4, "little"))
                        r.feed(bytes([last]))
                    elif early:
                        checksum_edge(r.u, r.rx, last, 0x2003FE00, 0x2003FF00, pending)
                    else:
                        r.feed(bytes([last]))
                    self.assertEqual(r.raw, [bytes.fromhex("d509")] * (2 * fire), (did, packet, good))
                    if fire:
                        self.assertFalse(edge(r))

                def advance(ms):
                    nonlocal tick
                    tick += ms
                    r.u.mem_write(shoot_x3._clock(did), tick.to_bytes(4, "little"))
                    r.raw.clear()

                def send(kind, good):
                    nonlocal packet
                    if kind:
                        packet = {"meter": pre, "main": main, "cancel": cancel}[kind]
                        r.feed(packet[:-1])
                    if good is not None:
                        r.feed(bytes([packet[-1] ^ (not good)]))

                def outputs():
                    assert len(r.raw) % 2 == 0
                    return len(r.raw) // 2

                manual_timing(advance, send, lambda: edge(r), outputs)

    def test_native(self):
        image = _image("ad200proii_mask")
        for did in shutter.TRIGGERS:
            with self.subTest(device=did):
                result = [
                    receive(image, params, burst, p)
                    for _, p, params, burst in cases(did, _image(did))
                ]
                self.assertEqual(len(result), 6)
                self.assertEqual(result[:3], result[3:])
                self.assertTrue(result[0] > result[1] > result[2] > 0, result)

    def test_id99_keeps_the_standard_shoe(self):
        d = "x3pros"
        image = h.load(d).apply(h._original(d), 0x6B21, {"mode": "id99"})[0]
        rx = _image("ad200proii_mask")
        levels = [receive(rx, params, burst, p)
                  for _, p, params, burst in cases(d, image, protocols=(0,))]
        self.assertTrue(levels[0] > levels[1] > levels[2] > 0)
        rows = list(sync.matrix(d, image, protocols=(0,)))
        sync.check(rows)
        self.assertEqual(len(list(sync.receivers(rows, rx))), 48)
        sync.guards(d, image, protocols=(0,))

    def test_duplicate_and_rearm(self):
        image = _image("ad200proii_mask")
        for cmd in (b"\xd5\x09", b"\xd5\x19"):
            lamp = h._Receiver(image, trace_regular=True)

            advance(lamp, 0xFFFFFFFE)
            self.assertEqual(lamp.feed(cmd), "REG")
            for _ in range(3):
                advance(lamp, 1)
                self.assertIsNone(lamp.feed(cmd))
            advance(lamp, 1)
            self.assertEqual(lamp.feed(cmd), "REG")
            # A different group does not open another window for this one.
            self.assertIsNone(lamp.feed(bytes.fromhex("a90bb300")))
            self.assertIsNone(lamp.feed(cmd))
            for packet in ("a950b300", "a950b402"):
                self.assertIsNone(lamp.feed(bytes.fromhex(packet)))
            self.assertEqual(lamp.feed(cmd), "REG")
            self.assertIsNone(lamp.feed(cmd))
            self.assertEqual(lamp.gates, [True, False] * 3)


if __name__ == "__main__":
    unittest.main()
