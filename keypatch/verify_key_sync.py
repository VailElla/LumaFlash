"""Camera BL -> normal/HSS preparation -> real A9/D5 buffers on keyed transmitters."""

import struct
import unittest
from itertools import product

import verify_hss as h
from dfuse import unpack_dfu
from exposure import choose_measurement
from families import proii_rx, x2t_panel, xpro2_panel, xpro_panel
from families.trigger_sync import ICER, ISER, PREPARE
from shutter_replay import interrupt
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_panel_ui import _image
from verify_shoot_trigger import (
    _END,
    _SP,
    _WIDE_STACK,
    F,
    R,
    _configure,
    _cpu,
    _layout,
    _reg,
    _run,
)

from devices import load

# Staging buffer, A9 serializer, D5 serializer. Keep native PRIMASK and
# the caller's cleanup instructions around each simulated radio transfer.
RADIO = {
    "xpro2n": (0x282, 0x121D0, 0x122F4),
    "xpro2s": (0x278, 0x12028, 0x12054),
    "xpro2f": (0x278, 0x1208C, 0x1210C),
    "xpro2o": (0x26E, 0x10FD0, 0x10FFC),
    "xpro2l": (0x2AC, 0x11DC0, 0x11F0C),
    "xpro2c": (0x286, 0x13EF8, 0x13FB0),
    "xproc": (0xA3, 0xE16C, 0xE220),
    "xpron": (0xA2, 0xC54C, 0xC5F0),
    "xpros": (0xA7, 0xC16C, 0xC1A0),
    "xprof": (0xA3, 0xC138, 0xC1C0),
    "xproo": (0x9D, 0xBF34, 0xBF68),
    "xprop": (0x195, 0xC49C, 0xC4D0),
    "x2tc": (0x15C, 0x14438, 0x144F0),
    "x2tc_z01": (0x20136, 0x102AC, 0x1035C),
    "x2tc_v1": (0x25A, 0x111F4, 0x112AC),
    "x2ts": (0x20130, 0xD384, 0xD3B4),
    "x2ts_v1": (0x244, 0xE520, 0xE54C),
    "x2tf": (0x246, 0xE840, 0xE930),
    "x2to": (0x23E, 0xD560, 0xD58C),
    "x2tp": (0x238, 0xDD20, 0xDD4C),
    "x2tn": (0x27E, 0xF7A8, 0xF8A4),
    "x2tn_z01": (0x2015E, 0xE974, 0xEA94),
}


def image(d):
    data = _image(d)
    return unpack_dfu(data)["payload"] if data.startswith(b"DfuSe") else data


class Shot:
    def __init__(self, d, data, linear, groups=(1, 0), shoot=1):
        self.d = d
        self.u = u = _cpu()
        m = load(d)
        self.base = m.DEVICE["base"]
        u.mem_write(self.base, data)
        for p in (0x40000000, 0x48000000, 0x50000000, 0xE0000000):
            u.mem_map(p, 0x100000)
        self.cfg, idx, self.send, _ = _layout(d)
        self.rx = []
        self.masks = []
        self.irq, self.routines = PREPARE[d]
        self.line = 1 << self.irq
        self.mask = self.line | (
            (1 << (23 if d in _WIDE_STACK else 7)) if d.startswith("x2tc") else 0
        )
        self.enable(0x8001 | self.mask)
        self.hooks = []
        for addr in (ISER, ICER):
            u.hook_add(UC_HOOK_MEM_WRITE, self.nvic, begin=addr, end=addr)
        buf, a9, d5 = RADIO[d]
        self.buf = R + buf
        self.stub(a9, self.transmit)
        self.stub(d5, self.transmit)
        self.hss = 0
        self.visible = 6 if d.startswith("x2t") else 5
        u.mem_write(self.cfg - 64, bytes([2] * 10 + list(groups) + [2] * 4 + [50] * 16))
        u.mem_write(self.cfg + idx, bytes([shoot]))
        if d.startswith("xpro2"):
            u.mem_write(xpro2_panel.STATE, bytes([0x73, linear]))
            u.mem_write(self.cfg + 6, b"\1")
        elif d.startswith("x2t"):
            u.mem_write(x2t_panel.state(m.SPEC), bytes([0x3D, linear]))
        else:
            u.mem_write(xpro_panel.RAM, bytes([linear]))
        self.preload = []
        self.starts = []
        for delay in WAITS.get(d, ()):
            self.stub(delay, self.ret)
        if d in FAST:
            fifo, fire = FAST[d]
            self.stub(fifo, self.fifo)
            self.stub(fire, self.start)
        self.stop = None
        self.pending = False
        self.stub(self.send - F, self.boundary)
        first = d.startswith("xpro") and not d.startswith("xpro2")
        raw = self.cfg + {"xproc": 76, "xpros": 94, "x2tn": 289, "x2tn_z01": 330}.get(
            d, 190 if d.startswith("x2t") else 54 if first else 174
        )
        gain = {"xproc": 148, "xpros": 16, "xpro2s": 16, "x2ts": 16, "x2ts_v1": 16}.get(
            d, 48
        )
        u.mem_write(raw, bytes([gain] * 5))
        self.digital, self.shot = [R + n for n in DIGITAL[d]]
        u.mem_write(self.digital, b"\1")
        self.pending_line = self.line
        self.acked = False
        for ptr in (0x40010414, 0x4002180C, 0x40021810):
            u.hook_add(UC_HOOK_MEM_WRITE, self.acknowledge, begin=ptr, end=ptr)

    def acknowledge(self, u, access, addr, size, val, ctx):
        if self.pending and val & (1 << self.pin()):
            self.acked = True

    def stub(self, offset, call):
        self.hooks.append(
            self.u.hook_add(UC_HOOK_CODE, call, begin=F + offset, end=F + offset)
        )

    def enable(self, mask):
        self.enabled = mask
        for address in (ICER, ISER):
            self.u.mem_write(address, struct.pack("<I", mask))

    def nvic(self, u, access, addr, size, val, ctx):
        assert size == 4
        if val & ~self.mask:
            return
        self.masks.append((addr, val))
        self.enable(self.enabled & ~val if addr == ICER else self.enabled | val)

    def transmit(self, u, pc, *_):
        length = 4 if pc == F + RADIO[self.d][1] else 2
        data = bytes(u.mem_read(self.buf, length))
        assert data[0] == (169 if length == 4 else 213), (self.d, data)
        self.rx.append((data, u.reg_read(PRIMASK), self.enabled & self.line))
        self.ret(u)

    @staticmethod
    def ret(u, *_):
        u.reg_write(PC, u.reg_read(LR))

    def fifo(self, u, *_):
        if _reg(u, 1) == 1:
            data = bytes(u.mem_read(_reg(u, 0), 1))
            self.preload.append((data, len(self.rx)))

    def start(self, u, *_):
        self.starts.append(len(self.rx))
        if self.preload:
            self.rx.append(
                (self.preload[-1][0], u.reg_read(PRIMASK), self.enabled & self.line)
            )

    def boundary(self, u, *_):
        if not self.stop or self.pending:
            return
        key, val = _reg(u, 1) & 255, _reg(u, 2) & 255
        if (self.stop == "last" and (key, val) == (0xB4, 2)) or (
            self.stop == "first"
            and any(p[2] == 179 for p, *_ in self.rx if len(p) == 4)
        ):
            self.pending = True
            self.assert_input()
            if self.enabled & self.pending_line and not u.reg_read(PRIMASK):
                u.emu_stop()

    def interrupt(self):
        u = self.u
        channel = self.pending_line.bit_length() - 1
        irq = (
            int.from_bytes(u.mem_read(self.base + 4 * (16 + channel), 4), "little") & ~1
        )
        self.assert_input()
        interrupt(u, irq, _END)

    def pin(self):
        d = self.d
        return (
            5
            if d.startswith("x2tc") and self.hss
            else 4
            if d == "xpro2c" and self.hss
            else 7
            if d.startswith("xpro2")
            else 2
            if d.startswith("x2t")
            else 14
        )

    def assert_input(self):
        pin = self.pin()
        u = self.u
        u.mem_write(0x40010400, b"\xff" * 4)
        u.mem_write(0x4002180C, struct.pack("<I", 1 << pin))
        u.mem_write(0x40010414, struct.pack("<I", 1 << pin))

    def prepare(self, hs, site=None, phase=None, *, shot=None):
        self.hss = hs
        self.rx.clear()
        self.stop = None
        self.starts.clear()
        self.pending_line = self.line
        body, *sites = self.routines[-1 if hs else 0]
        assert F + body == _configure(self.u, self.d, self.cfg, hs, self.visible)
        self.u.mem_write(self.shot, bytes([10 + hs * 16 if shot is None else shot]))
        if self.d == "xpro2l":
            self.u.mem_write(R + 0x20A, b"\1")
        if self.d.startswith("x2tc") and hs:
            self.pending_line = self.mask ^ self.line
        self.stop = phase
        self.acked = False
        self.pending = False
        self.preload.clear()
        self.masks.clear()
        start = F + (site or sites[-1])
        self.u.ctl_remove_cache(start + 4, start + 8)
        pc = _run(self.u, start, start + 4)
        if phase:
            assert self.pending or phase == "late", (self.d, self.rx)
            if pc != start + 4:
                assert pc == self.send
                self.interrupt()
                self.u.emu_start(pc | 1, start + 4, count=300000)
                pc = self.u.reg_read(PC)
            else:
                assert self.enabled & self.pending_line
                if self.d == "x2ts" and phase != "late":
                    # DDC6 tail after the native POP, with IRQ pending
                    # below the current exception priority.
                    assert _run(self.u, F + 0xDDC6) == _END
                assert not self.acked, (self.d, "cleared pending edge")
                self.interrupt()
        assert pc == start + 4 and self.u.reg_read(SP) == _SP, (
            self.d,
            hex(pc),
            self.rx[-2:],
        )
        return [pkt.hex() for pkt, m, en in self.rx]


DIGITAL = {
    "xpro2s": (
        0x225,
        0x21E,
    ),
    "xpro2n": (
        0x221,
        0x21B,
    ),
    "xpro2c": (
        0x23F,
        0x230,
    ),
    "xpro2f": (
        0x22E,
        0x228,
    ),
    "xpro2o": (
        0x21F,
        0x21A,
    ),
    "xpro2l": (
        0x266,
        0x24C,
    ),
    "xproc": (
        0xB8,
        0x79,
    ),
    "xpron": (
        0x7E,
        0x5E,
    ),
    "xpros": (
        0x6F,
        0x69,
    ),
    "xprof": (
        0x6C,
        0x67,
    ),
    "xproo": (
        0x50,
        0x5F,
    ),
    "xprop": (
        0x163,
        0x15E,
    ),
    "x2tc": (
        0x6C,
        0x10F,
    ),
    "x2tc_v1": (
        0x170,
        0x20F,
    ),
    "x2tc_z01": (
        0x20049,
        0x200F1,
    ),
    "x2tn": (
        0x172,
        0x220,
    ),
    "x2tn_z01": (
        0x20054,
        0x20108,
    ),
    "x2ts": (
        0x200E9,
        0x200E2,
    ),
    "x2ts_v1": (
        0x1F5,
        0x1EE,
    ),
    "x2to": (
        0x1F3,
        0x1EE,
    ),
    "x2tf": (
        0x207,
        0x201,
    ),
    "x2tp": (
        0x1F3,
        0x1EF,
    ),
}
WAITS = {
    "xpro2c": (
        0xC3A8,
        0x14DE0,
        0x14E00,
    ),
    "xpro2n": (
        0xBF98,
        0x137B4,
    ),
    "xpro2s": (
        0xC264,
        0x131C4,
        0x131E4,
    ),
    "x2tc": (
        0xBDA8,
        0x15752,
        0x15790,
    ),
    "x2tc_v1": (
        0x95D0,
        0x11F08,
    ),
    "x2ts_v1": (
        0x95D4,
        0xF300,
        0xF35C,
    ),
    "x2tn": (
        0x91D0,
        0x10D20,
    ),
    "xpro2l": (0x132F0,),
    "xpro2f": (0x1386E,),
    "x2tc_z01": (0x10E2C,),
    "x2ts": (
        0xDE50,
        0xDEEE,
    ),
    "x2tn_z01": (0xFD28,),
}
FAST = {
    "xpro2l": (0x13930, 0x11DEC),
    "xpro2n": (
        0x13DF0,
        0x121FC,
    ),
    "xpron": (
        0xD13C,
        0xC580,
    ),
    "xprof": (
        0xD75C,
        0xC16C,
    ),
    "x2tf": (
        0x1041A,
        0xE86C,
    ),
    "x2tn": (
        0x1116E,
        0xF7D4,
    ),
    "x2tn_z01": (
        0x101AA,
        0xE9A4,
    ),
}


def matrix(d, data):
    """Use the same edge twice. RF retransmits in one ISR count as one main."""
    from itertools import product

    for a, b, linear, high, phase in product(
        (1, 0), (1, 0, 2), (0, 1), (0, 1), ("first", "last", "late")
    ):
        x = Shot(d, data, linear, (a, b))
        frames = x.prepare(high, phase=phase)
        done = [i for i, v in enumerate(frames) if v == "a950b402"]
        main = [i for i, v in enumerate(frames) if v in ("d5", "d519")]
        mask = (
            x.u.mem_read(xpro2_panel.STATE + 41, 1)[0]
            if d.startswith("xpro2")
            else x.u.mem_read(xpro_panel.RAM + 3, 1)[0]
            if d.startswith("xpro")
            else None
        )
        n = len(frames)
        fast = x.starts[:]
        x.interrupt()
        repeat = [p.hex() for p, *_ in x.rx[n:]]
        yield dict(
            device=d,
            A=("TTL", "M")[a],
            B=("TTL", "M", "OFF")[b],
            linear=linear,
            high=high,
            phase=phase,
            frames=frames,
            no_end=not done,
            early=bool(main and (not done or min(main) < max(done))),
            absent=not main,
            preload=[i for p, i in x.preload if p == b"\xd5"],
            fast=fast,
            repeat=repeat,
            duplicate=any(p in ("d5", "d519") for p in repeat),
            tcm=mask,
        )


def receivers(rows, image):
    for r in rows:
        if r["phase"] != "last":
            continue
        d = r["device"]
        hs = r["high"]
        packets = [bytes.fromhex(f) for f in r["frames"]]
        arm = max(i for i, b in enumerate(packets) if b == b"\xa9P\xb4\x02") + 1
        profile = next((p[3] for p in packets if p[:3] == b"\xa9P\xc0"), 1)
        for g, addr in zip("AB", (10, 11)):
            for standard in [0, 1]:
                mode = r[g]
                rx = h._Receiver(
                    image,
                    ttl=True,
                    group=addr,
                    brand_id=profile,
                    trace_hss=True,
                    trace_regular=not hs,
                )
                # The native D5 21 epilogue stops a separate timer. Use the
                # same mock handle as the AD200 Pro II LED regression.
                rx.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
                if standard:
                    h._put(rx.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
                for packet in packets[:arm]:
                    assert rx.feed(packet) is None
                value = choose_measurement(
                    packets[:arm], address=addr, standard_only=standard
                )
                length = rx.length
                m = h._byte(rx.u, h.ad.RAM_M_POWER)
                tp = rx.state()[4]
                calls = []
                for packet in packets[arm:]:
                    fire = rx.feed(packet)
                    if fire:
                        calls.append((packet.hex(), fire))
                yield dict(
                    device=d,
                    group=g,
                    mode=mode,
                    high=hs,
                    linear=r["linear"],
                    standard=standard,
                    A=r["A"],
                    B=r["B"],
                    power=m,
                    ttl=tp,
                    expected=value,
                    calls=calls,
                    length=length,
                    widths=rx.widths,
                    compares=rx.compares[:2],
                    gates=rx.gates,
                    enabled=rx.enabled,
                )


def check(rows):
    if len(rows) != 72:
        raise AssertionError(len(rows))
    for r in rows:
        assert not any(r[a] for a in ("early", "no_end", "absent", "duplicate")), r
        d = r["device"]
        main = "d5" if r["high"] and d in FAST else "d519"
        frames = r["frames"]
        done = frames.index("a950b402")
        assert main in frames and "a950b30" + str(r["high"]) in frames[:done], r
        if main == "d5":
            assert (
                len(r["preload"]) == len(r["fast"]) == 1
                and done < r["preload"][0] <= r["fast"][0]
            ), r
        mask = 0
        for i, name in enumerate("AB"):
            group = f"a90{10 + i:x}"
            got = [
                b[4:6]
                for b in frames[:done]
                if b.startswith(group) and b[4:6] in ("b9", "e5")
            ]
            if r[name] == "TTL":
                assert got == (["b9", "e5"] if r["linear"] else ["b9"]), r
                mask |= 1 << i
            else:
                assert not got, r
                assert (
                    group + ("bcff" if r[name] == "OFF" else "bc32") in frames[:done]
                ), r
        if r["tcm"] is not None:
            assert r["tcm"] == mask, r


def check_receivers(rows):
    assert len(rows) == 96
    for r in rows:
        m = r["mode"]
        if m == "TTL":
            value = r["expected"]
            assert value == (
                229 if r["linear"] and not r["standard"] else 185,
                r["ttl"],
            ), r
        else:
            assert not r["expected"] and r["power"] == (255 if m == "OFF" else 50), r
        if m == "OFF":
            assert not r["calls"] and not r["gates"] and not r["enabled"], r
            continue
        hs = r["high"]
        short = hs and r["device"] in FAST
        # F on II and all O versions use the original two-byte strobe
        # while the light is in its one-byte fast IRQ path.
        first = hs and r["device"] in ("xpro2o", "xpro2f", "xproo", "x2to")
        assert r["length"] == (1 if short or first else 4), r
        assert r["calls"] == [("d5" if short else "d519", "HSS" if hs else "REG")], r
        if hs:
            assert r["enabled"] == [1, 0] and r["compares"] and all(r["compares"]), r
        else:
            assert (
                r["gates"] == [True, False]
                and len(r["widths"]) == 1
                and r["widths"][0] > 0
            ), r


class PhysicalTrigger(unittest.TestCase):
    def test_xpro2_first_late_edge(self):
        for d, (tick, *_) in xpro2_panel.METER.items():
            stock = h._original(d)
            if stock.startswith(b"DfuSe"):
                stock = unpack_dfu(stock)["payload"]
            patched = image(d)
            for code, shoot, groups, origin, delay in product(
                (10, 42), range(2), ((0, 2), (1, 2), (1, 0)),
                (0, 0xFFFFFFF0), (250, 251, 800, 30000),
            ):
                with self.subTest(device=d, code=code, shoot=shoot, groups=groups,
                                  origin=origin, age=delay):
                    for data, linear in ((stock, 0), (patched, 0), (patched, 1)):
                        b = Shot(d, data, linear, groups, shoot)
                        b.u.mem_write(R + tick, struct.pack("<I", origin))
                        prep = b.prepare(0, shot=code)
                        self.assertIn("a950b402", prep)
                        self.assertNotIn("d519", prep)
                        b.u.mem_write(R + tick, struct.pack("<I", (origin + delay) & 0xFFFFFFFF))
                        b.rx.clear()
                        b.interrupt()
                        sent = [p.hex() for p, *_ in b.rx]
                        if data is stock:
                            reference = sent
                            self.assertEqual("d519" in sent, code == 10 or d[-1] in "fol")
                            continue
                        self.assertEqual(sent, reference)
                        b.rx.clear()
                        b.interrupt()
                        self.assertFalse(b.rx)
                        if delay > 250:
                            self.assertEqual(b.u.mem_read(xpro2_panel.STATE + 41, 1)[0], 0)

    def test_xpro2_cancel_then_new_round(self):
        for d in xpro2_panel.METER:
            b = Shot(d, image(d), 1, (0, 2))
            b.prepare(0)
            for i, value in enumerate((80, 0xB4, 0)):
                _reg(b.u, i, value)
            self.assertEqual(_run(b.u, b.send), _END)
            b.u.mem_write(b.shot, b"\0")
            b.rx.clear()
            b.interrupt()
            self.assertFalse(b.rx, d)
            b.prepare(0)
            b.interrupt()
            self.assertIn(b"\xd5\x19", [p for p, *_ in b.rx], d)

    def test_all_callers_preserve_nvic(self):
        for d, (irq, routines) in PREPARE.items():
            data = image(d)
            for i, (_, *sites) in enumerate(routines):
                for site in sites:
                    for enabled in (False, True):
                        with self.subTest(device=d, site=hex(site), enabled=enabled):
                            x = Shot(d, data, 1)
                            original = x.enabled if enabled else 0x8001
                            x.enable(original)
                            x.prepare(i, site=site)
                            self.assertEqual(x.enabled, original)
                            self.assertEqual(
                                x.masks, [(ICER, x.mask), (ISER, original & x.mask)]
                            )
                            self.assertFalse(x.u.reg_read(PRIMASK))

    def test_interrupted_and_repeated(self):
        receiver = _image("ad200proii_mask")
        for d in PREPARE:
            with self.subTest(device=d):
                rows = list(matrix(d, image(d)))
                check(rows)
                check_receivers(list(receivers(rows, receiver)))


if __name__ == "__main__":
    unittest.main()
