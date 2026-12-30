"""XMEGA Fn detents, serializer, ordinary and secure FIFOs, cold EEPROM."""

from functools import lru_cache
from itertools import product
import struct
import unittest

from devices import load
import fri
from families import avr_dial, avr_mode as mode, g1_fri as avr, x1t_numeric
from verify_avr_controls import KEY
from verify_dial_paths import Rotary
from verify_hss import _original
from verify_rotary_link import check_air
from verify_x1t_avr import KEY as X1_KEY, RADIO
from verify_x1t_numeric import Rotary as Numeric

DUAL = tuple(avr_dial.BOARDS)
RECEIVERS = (*DUAL, *mode.RX_ONLY)


@lru_cache(maxsize=64)
def image(d, secure):
    m = load(d)
    raw = _original(d)
    out = m.apply(raw, KEY, {"anti_replay": secure})[0]
    return fri.unpack_fri(raw)["payload"], fri.unpack_fri(out)["payload"]


class Physical:
    """Stop at the transceiver's burst access. Keep both native codecs."""

    def connect(self, s, u):
        self.s, self.u, self.r = s, u, u.sram
        self.a = a = s["ar_ext"]
        self.frames, self.regs = [], {6: 4, 8: 0}
        self.high = 0
        self.flag = s["flag_addr"]
        self.r[a["ch_ram"]] = 17
        self.r[s["id_addr"]] = 5
        u.stubs.update(
            {
                s["write_reg_fn"]: self.register,
                s["delay_fn"]: lambda _: None,
                s["write_cmd_fn"]: lambda _: None,
            }
        )
        if "write_burst_fn" in a:
            u.stubs[a["write_burst_fn"]] = self.send
        if "read_burst_fn" in a:
            u.stubs[a["read_burst_fn"]] = self.receive

    def register(self, u):
        self.regs[u.regs[24]] = u.regs[22]

    def send(self, u):
        ptr = u._get16(22)
        packet = bytes(self.r[ptr : ptr + u.regs[20]])
        self.frames.append((self.r[self.flag], self.regs.copy(), packet))

    def receive(self, u):
        ptr = u._get16(22)
        assert len(self.packet) == u.regs[20], (self.d, len(self.packet), u.regs[20])
        self.r[ptr : ptr + len(self.packet)] = self.packet

    def run(self, pc, end=0xFFFFFE):
        if not self.u.run(pc, max_insns=50000, sentinel=end):
            raise AssertionError((self.d, hex(pc), hex(self.u.pc), self.u.stop_reason))
        if self.u.sp != 0x3FFF or self.u.regs[1]:
            raise AssertionError((self.d, "unbalanced stack or nonzero r1"))
        self.high = max(self.high, self.u.insns)

    def sync(self):
        self.u.regs[24] = self.r[self.a["ch_ram"]]
        self.run(self.a["set_ch_addr"])
        self.u.regs[24] = self.r[self.s["id_addr"]]
        self.run(self.s["sync_fn"])

    def advance(self, count):
        for _ in range(count):
            self.run(self.poll, self.poll + 4)


class Tx(Physical):
    def __init__(self, d, led=False, saved=None, *, secure=True, usb=False):
        self.d = d
        self.numeric = d in mode.X1T
        if self.numeric:
            self.b = b = Numeric(d, led, saved, ar=secure, usb=usb)
            self.poll = x1t_numeric.TICKS[d][0]
            self.index = b.begin
            self.last = self.index + b.preset + 6
            b.u.stubs.pop(RADIO[d])
            self.key = X1_KEY
        else:
            self.b = b = Rotary(d, led, saved or {}, secure=secure)
            self.poll = b.site
            self.index = b.top
            self.last = self.index + b.heights - 2
            b.u.stubs.pop(b.radio)
            self.key = KEY
        self.connect(b.s, b.u)
        self.sync()

    def toggle(self):
        self.b.turn(self.last - self.index)

    def dial(self, n):
        self.b.turn(self.s["flag_idx"] - self.index, n)

    def save(self):
        if self.numeric:
            self.b.transfer("save")
            return self.b.mem.copy()
        self.b.storage("save")
        return self.b.journal.copy()


class Rx(Physical):
    def __init__(self, d, initial=0, saved=None, *, secure=True):
        self.d = d
        s = load(d).SPEC
        self.relay = "x1r_ext" in s
        self.e = e = s["x1r_ext" if self.relay else "flash_ext"]
        self.slot = (0, 6) if self.relay else (1, 0)
        self.mem = dict(saved) if saved is not None else {self.slot: initial}
        self.writes, self.fault = [], False
        self.original, data = image(d, secure)
        u = avr.AvrEmu(data)
        u.load_data_section(e["df"] if self.relay else s["power_spec"]["df"])
        u.stubs[s["eep_read_fn"] if self.relay else e["ee_rd_fn"]] = self.read
        u.stubs[s["eep_write_fn"] if self.relay else e["ee_wr_fn"]] = self.write
        self.connect(s, u)
        self.r[mode.QUEUE : mode.BINDING] = b"\xff" * (mode.BINDING - mode.QUEUE)
        site = mode.startup(s, self.original)
        self.run(site, struct.unpack_from("<H", self.original, site + 2)[0] * 2)
        assert self.r[mode.MAGIC] == 0xBA and not any(self.r[mode.QUEUE : mode.QUEUE + 82])
        if self.relay:
            self.run(s["eep_load_ret1"])
        else:
            u._push8(0x11)
            u._push8(0x22)
            self.run(e["ee_load_end"], e["ee_load_end"] + 4)
            self.r[e["wireless_ram"]] = 4
        if d in mode.RX_ONLY:
            self.poll, old, self.busy, _, skip = mode.RX_ONLY[d]
            u.stubs[old] = lambda _: None
        else:
            self.poll = avr_dial.BOARDS[d][0]
            self.busy = mode.avr_shoe.BOARDS[d].busy
            skip = 4
        self.entry = e["rf_entry"] - skip
        self.sync()
        # Allow the unmodified foreground to initialize default group
        # preferences on an empty unit before counting any mode writes.
        self.advance(2)
        self.writes.clear()

    def read(self, u):
        u.regs[24] = self.mem.get((u.regs[24], u.regs[22]), 255)

    def write(self, u):
        slot = (u.regs[24], u.regs[22])
        self.writes.append(slot)
        if not self.fault:
            self.mem[slot] = u.regs[20]

    def deliver(self, events):
        for carrier, regs, packet in events:
            if carrier != self.r[self.flag] or any(
                self.regs[k] != regs[k] for k in (4, 5, 6, 8, 13, 14, 15)
            ):
                continue
            self.packet = packet
            dst = self.a.get("rx_buffer", 0x3D50)
            self.u._set16(24, dst)
            self.u.regs[22] = 4
            self.run(self.a["rx_fifo_addr"])
            frame = bytes(self.r[dst : dst + 4])
            if frame[0] == 0xA9:
                self.u.regs[24], self.u.regs[22], self.u.regs[20] = frame[1:]
                self.run(self.entry)

    def manual(self, packets):
        from verify_manual_receive import G1

        if self.relay:
            self.r[self.e["gr_addr"]] = 0
            addr = G1[self.d][0]
        else:
            studio = self.d.startswith("ad600")
            power = self.s["power_spec"]
            slot = int(studio or self.e["gr_1based"])
            self.r[self.e["ext_gr_ram"]] = int(studio)
            self.r[power["dial_up"]["gr_ram"] if studio else self.e["gr_ram"]] = slot
            addr = power["pwr_arr"] + slot
        self.r[addr] = 127
        self.deliver(packets)
        return self.r[addr]


def request(target):
    b = Tx("tt685c")
    b.toggle()
    if target:
        b.dial(target)
    b.advance(36)
    control, b.frames = b.frames, []
    for key, value in ((177, 1), (188, 30)):
        b.u.regs[24], b.u.regs[22], b.u.regs[20] = 0, key, value
        b.run(b.b.tx.entry)
    return control, b.frames


class RadioLink(unittest.TestCase):
    def test_fifo_and_persistence(self):
        from verify_manual_receive import expected

        for target in range(3):
            packets, normal = request(target)
            check_air(self, packets, KEY, target)
            for d, initial in product(RECEIVERS, range(3)):
                with self.subTest(device=d, target=target, initial=initial):
                    a = Rx(d, initial)
                    self.assertEqual(a.r[a.flag], initial)
                    a.deliver(packets)
                    self.assertEqual(a.r[a.flag], initial)
                    self.assertFalse(a.writes)
                    a.advance(3)
                    self.assertEqual(a.r[a.flag], target)
                    self.assertEqual(a.regs[6], 12 if target == 2 else 4)
                    self.assertEqual(
                        (a.regs[4] << 8) | a.regs[5], KEY ^ 5 if target else 50024 // 6
                    )
                    self.assertEqual(a.writes, [a.slot] if target != initial else [])
                    cold = Rx(d, saved=a.mem)
                    self.assertEqual(cold.r[cold.flag], target)
                    self.assertEqual(cold.regs, a.regs)
                    a.writes.clear()
                    a.deliver(packets)
                    a.advance(3)
                    self.assertFalse(a.writes or a.frames or cold.frames)
                    self.assertEqual(a.manual(normal), expected(d, 30))

    def test_dials(self):
        for d, led, secure in product((*DUAL, *mode.X1T), (False, True), (False, True)):
            with self.subTest(device=d, led=led, secure=secure):
                t = Tx(d, led, secure=secure, usb=led and d in mode.X1T)
                self.assertFalse(t.r[t.b.state] & 64)
                t.toggle()
                self.assertEqual(t.r[t.b.state] & 64, 64)
                t.advance(19)
                self.assertFalse(t.frames)
                t.advance(17)
                check_air(self, t.frames, t.key, 0, secure=secure)
                t.frames.clear()
                turns = 1 + int(secure)
                t.dial(turns)
                t.advance(36)
                check_air(self, t.frames, t.key, turns, secure=secure)
                self.assertEqual(t.r[t.flag], turns)
                saved = Tx(d, led, t.save(), secure=secure)
                self.assertEqual(saved.r[saved.flag], turns)
                self.assertEqual(saved.r[saved.b.state] & 64, 64)
                saved.advance(36)
                self.assertFalse(saved.frames)
                saved.dial(-turns)
                saved.advance(36)
                check_air(self, saved.frames, saved.key, 0, secure=secure)
                saved.frames.clear()
                saved.toggle()
                saved.dial(1)
                saved.advance(36)
                self.assertFalse(saved.frames)
                self.assertEqual(saved.r[saved.b.state] & 64, 0)

    def test_loss_cancel_and_retry(self):
        packets, _ = request(2)
        for d in RECEIVERS:
            with self.subTest(device=d):
                a = Rx(d, 1)
                a.deliver(packets[:15] + packets[16:])
                a.advance(155)
                self.assertEqual(a.r[a.flag], 1)
                a.r[a.busy] = 1
                a.deliver(packets)
                a.advance(2)
                self.assertFalse(a.writes)
                a.fault = True
                a.r[a.busy] = 0
                a.advance(2)
                self.assertEqual(a.writes, [a.slot])
                self.assertEqual(a.r[a.flag], 1)
                self.assertEqual(a.mem[a.slot], 1)
                a = Rx(d, 1)
                a.r[a.busy] = 1
                a.deliver(packets)
                a.advance(155)
                a.r[a.busy] = 0
                a.advance(3)
                self.assertEqual(a.r[a.flag], 1)
                self.assertFalse(a.writes or a.frames)
                a = Rx(d, 1, secure=False)
                a.deliver(packets)
                a.advance(2)
                self.assertEqual(a.r[a.flag], 1)
                self.assertFalse(a.writes or a.frames)

    def test_role_and_lcd(self):
        for d in DUAL:
            with self.subTest(device=d):
                t = Tx(d)
                b = t.b
                before = b.page(t.last)
                t.toggle()
                self.assertNotEqual(before, b.page(t.last))
                if t.r[b.editing]:
                    b.run(b.set_key, b.set_key + 18)
                for role in (0, 1, 2, 4):
                    t.r[b.role] = role
                    t.r[b.cursor] = 0
                    b.run(b.ccw)
                    self.assertEqual(t.r[b.cursor], t.last - 1)
                    b.run(b.cw)
                    self.assertEqual(t.r[b.cursor], 0)
                    t.advance(3)
                t.r[b.role] = 3
                t.advance(40)
                self.assertFalse(t.frames)


if __name__ == "__main__":
    unittest.main()
