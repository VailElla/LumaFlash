"""Keyed Multi hand-off and independent camera callers on C and F."""

import unittest

from families.trigger_sync import EXTRA, ICER, ISER, PAIRED, PREPARE
from verify_key_sync import _SP, PC, SP, F, R, Shot, _run, image
from verify_multi import Pair, check_pair
from verify_panel_ui import _image
from verify_shoot_trigger import _reg

# Native mode and count bytes. Frequency follows count on these targets.
PTR = {
    "xpro2s": (0x17D, 0x15E),
    "xpro2f": (0x17D, 0x15E),
    "xpro2o": (0x17D, 0x15E),
    "xpro2l": (0x187, 0x166),
    "xpro2n": (0x17E, 0x15E),
    "xpro2c": (0x17E, 0x15E),
    "xproc": (0x2A, 0x2B),
    "xpros": (0x28, 0x1D),
    "xpron": (0x26, 0x1B),
    "xprof": (0x2D, 0x21),
    "xproo": (0x24, 0x19),
    "xprop": (0x129, 0x11D),
    "x2ts": (0x20046, 0x2002A),
    "x2ts_v1": (0x161, 0x146),
    "x2tf": (0x162, 0x146),
    "x2to": (0x161, 0x146),
    "x2tp": (0x161, 0x146),
    "x2tc": (0x62, 0x46),
    "x2tc_z01": (0x2003F, 0x20022),
    "x2tc_v1": (0x166, 0x14A),
    "x2tn": (0x169, 0x14A),
    "x2tn_z01": (0x2004B, 0x2002A),
}


def setup(d, im, g, opt=1):
    t = Shot(d, im, 0, (2, 2), shoot=opt)
    m, f = PTR[d]
    n, hz, p = (3, 9, 60) if g else (5, 7, 45)
    t.u.mem_write(R + m, b"\2")
    t.u.mem_write(R + f, bytes([n, hz]))
    if d.startswith("xpro") and not d.startswith("xpro2"):
        enable = t.cfg + 12
        power = t.cfg - 32 + 10
    else:
        enable = t.cfg - 16
        power = R + m + 1 + d.startswith("x2t")
    t.u.mem_write(power, bytes([p]))
    t.u.mem_write(enable + 10, bytes([1 - g, g, 0, 0, 0, 0]))
    return t


def rotation(d, im, rx):
    cams = [setup(d, im, g) for g in (0, 1)]
    pair = Pair(rx)
    for owner, phase in ((0, "late"), (1, "first"), (0, "last"), (1, "late")):
        c = cams[owner]
        f = c.prepare(
            0, phase=phase, site=EXTRA[d][2][1 + owner] if d == "xproc" else None
        )
        yield dict(
            device=d,
            phase=phase,
            owner=owner,
            frames=f,
            lamps=pair.play(f, extra=False),
        )


def pair(t, phase, site, end):
    u = t.u
    t.rx.clear()
    t.pending = False
    t.stop = phase
    t.masks.clear()
    u.mem_write(t.shot, b"\x0a")
    for reg, v in enumerate([80, 179, 0]):
        _reg(u, reg, v)
    pc = _run(u, F + site, F + end)
    if pc == t.send:
        t.interrupt()
        u.emu_start(pc | 1, F + end, count=300000)
        pc = u.reg_read(PC)
    else:
        assert t.pending or phase == "late"
        t.interrupt()
    assert pc == F + end and u.reg_read(SP) == _SP
    return [f[0].hex() for f in t.rx]


def check(row):
    f = row["frames"]
    owner = row["owner"]
    v = 60 if owner else 45
    assert "a950b300" in f and "a950b102" in f, row
    end = f.index("a950b402")
    assert not any(p.startswith("d5") for p in f[:end]), row
    assert f[end + 1 :][-1] == "d519", row
    for group in range(2):
        assert f"a9{10 + group:02x}bd{v if group == owner else 255:02x}" in f[:end], row
    check_pair(row)


class CameraBranches(unittest.TestCase):
    def test_rotation(self):
        self.assertEqual(set(PTR), set(PREPARE))
        rx = _image("ad200proii_mask")
        for d in PREPARE:
            with self.subTest(model=d):
                for row in rotation(d, image(d), rx):
                    check(row)

    def test_paired(self):
        for d in ("x2tf", "xpro2f"):
            site = EXTRA[d][0][1]
            end = PAIRED[site][0]
            for ph in ("late", "first", "last"):
                t = Shot(d, image(d), 0)
                f = pair(t, ph, site, end)
                self.assertEqual(
                    f,
                    ["a950b300", "a950b402"]
                    + ["d519"] * (2 if d == "x2tf" else 1)
                    + ["d521"],
                )
                self.assertEqual(t.masks, [(ICER, t.mask), (ISER, t.mask)])

    def test_single_f_send(self):
        d = "xpro2f"
        site = EXTRA[d][1][1]
        for key, value in [(0xB3, 0), (0xB4, 2)]:
            t = Shot(d, image(d), 0)
            for reg, v in enumerate([80, key, value]):
                _reg(t.u, reg, v)
            self.assertEqual(_run(t.u, F + site, F + site + 4), F + site + 4)
            self.assertEqual([x[0] for x in t.rx], [bytes([169, 80, key, value])])
            self.assertEqual(t.masks, [(ICER, t.mask), (ISER, t.mask)])

    def test_other_c_callers(self):
        im = image("xproc")
        for i, (_, *sites) in enumerate(EXTRA["xproc"]):
            for site in sites:
                for tx in (0, 1):
                    for ph in ("late", "first", "last"):
                        t = (
                            setup("xproc", im, 0)
                            if i == 2
                            else Shot("xproc", im, tx, (1, 0))
                        )
                        f = t.prepare(0, site=site, phase=ph)
                        self.assertEqual(f[0], "a950b300")
                        self.assertEqual(f[-3:], ["a950b402", "d519", "d519"])
                        self.assertEqual(t.masks, [(ICER, t.mask), (ISER, t.mask)])
                        if ph == "late":
                            reference = f
                        self.assertEqual(f, reference)
                        if i == 1:
                            self.assertIn(f"a90b{'e5' if tx else 'b9'}94", f)
                        if i == 2:
                            self.assertIn("a90abd2d", f)


if __name__ == "__main__":
    unittest.main()
