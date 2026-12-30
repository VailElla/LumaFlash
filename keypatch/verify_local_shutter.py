"""Camera-only exposure checks from B6 through the real head calculation.

Observe the native local metering register independently of the transmitter
and the native mode button. The test uses no software-generated D5 command.
"""

import subprocess
import sys
import unittest
from itertools import product
from typing import NamedTuple

import common
import verify_compact_sync as small
import verify_hss as h
import verify_sync as sync
from families import shutter
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_it32_sync import Camera as Host

R = 0x20000000
F = 0x08000000


class Layout(NamedTuple):
    key: int
    mode: int
    enabled: int
    raw: int
    power: int
    fec: int
    adc: int
    timer: int


SITES = {
    "v100s": Layout(
        0x1EF6C, 0x20000513, 0x20001342, 0x200005A3, 0x20000520, 0x2000053C, 0x0, 0x0
    ),
    "v100c": Layout(
        0x1ED14, 0x20000511, 0x2000133F, 0x200005A1, 0x2000051E, 0x2000053A, 0x0, 0x0
    ),
    "v100n": Layout(
        0x1E424, 0x200004D3, 0x20001302, 0x20000563, 0x200004E0, 0x200004FB, 0x0, 0x0
    ),
    "v100f": Layout(
        0x1EDCC, 0x200004C3, 0x200012F2, 0x20000553, 0x200004D0, 0x200004EB, 0x0, 0x0
    ),
    "v100o": Layout(
        0x1E340, 0x2000050D, 0x2000133D, 0x2000059E, 0x2000051A, 0x20000535, 0x0, 0x0
    ),
    "it30pros": Layout(
        0x22298,
        0x20000580,
        0x20000F1A,
        0x20000610,
        0x2000058C,
        0x200005A8,
        0x11678,
        0x1154,
    ),
    "it30proc": Layout(
        0x22294,
        0x2000057E,
        0x20000F17,
        0x2000060E,
        0x2000058A,
        0x200005A6,
        0x118B8,
        0x1150,
    ),
    "it30pron": Layout(
        0x21774,
        0x2000053A,
        0x20000ED6,
        0x200005CA,
        0x20000546,
        0x20000561,
        0x112F4,
        0x1110,
    ),
    "it30prof": Layout(
        0x22004,
        0x20000532,
        0x20000ECA,
        0x200005C2,
        0x2000053E,
        0x20000559,
        0x11C4C,
        0x1104,
    ),
    "it30proo": Layout(
        0x21E10,
        0x20000578,
        0x20000F12,
        0x20000609,
        0x20000584,
        0x2000059F,
        0x11680,
        0x114C,
    ),
    "it30prol": Layout(
        0x21B94,
        0x20000584,
        0x20000F1A,
        0x20000612,
        0x20000590,
        0x200005AB,
        0x115B0,
        0x1154,
    ),
    "v480c": Layout(
        0x1F490, 0x2000056D, 0x200013B7, 0x200005FD, 0x2000057A, 0x20000596, 0x0, 0x0
    ),
    "v1midc": Layout(
        0x1F128, 0x20000569, 0x200013B2, 0x200005F9, 0x20000576, 0x20000592, 0x0, 0x0
    ),
    "v480s": Layout(
        0x1F4B8, 0x2000056B, 0x200013BA, 0x200005FB, 0x20000578, 0x20000594, 0x0, 0x0
    ),
    "v1mids": Layout(
        0x1F190, 0x2000056B, 0x200013B9, 0x200005FB, 0x20000578, 0x20000594, 0x0, 0x0
    ),
    "v480n": Layout(
        0x1E8FC, 0x2000052B, 0x2000137A, 0x200005BB, 0x20000538, 0x20000553, 0x0, 0x0
    ),
    "v480f": Layout(
        0x1F1E0, 0x2000051B, 0x2000136A, 0x200005AB, 0x20000528, 0x20000543, 0x0, 0x0
    ),
    "v1midf": Layout(
        0x1EF18, 0x2000051B, 0x20001369, 0x200005AB, 0x20000528, 0x20000543, 0x0, 0x0
    ),
    "v480o": Layout(
        0x1E670, 0x20000565, 0x200013B2, 0x200005F5, 0x20000572, 0x2000058D, 0x0, 0x0
    ),
    "v1mido": Layout(
        0x1E58C, 0x20000565, 0x200013B5, 0x200005F6, 0x20000572, 0x2000058D, 0x0, 0x0
    ),
    "v1midn": Layout(
        0x1E5F0, 0x2000052B, 0x20001379, 0x200005BB, 0x20000538, 0x20000553, 0x0, 0x0
    ),
    "it32": Layout(
        0x2FA80,
        0x20000AF9,
        0x2000152C,
        0x20000B90,
        0x1000FF20,
        0x20000B22,
        0x1963C,
        0x16D8,
    ),
    "it32r": Layout(
        0x2F9F0,
        0x20000AFB,
        0x20001570,
        0x20000B92,
        0x1000FF20,
        0x20000B24,
        0x195DC,
        0x17F4,
    ),
    "it32_wz": Layout(
        0x2FC44,
        0x20000AF9,
        0x20001538,
        0x20000B90,
        0x20000B05,
        0x20000B22,
        0x19628,
        0x16E4,
    ),
}


class Local:
    def __init__(self, d, image, gr=False, slot=None, *, master=False):
        self.d = d
        self.s = s = SITES[d]
        self.slot = slot
        self.docked = d.startswith("it32")
        self.it = d in sync.IT30
        self.compact = d in shutter.COMPACT
        self.master = master
        group = "TTL" if master else "M"
        if self.docked:
            self.b = b = Host(d, image, slot)
            b.configure(0, 0, 0, 0)
            self.role = R + 0x828
            self.head = R + 0xB3C + 2 * b.r
            self.ready = b.ready
            self.clock = R + {"it32": 0x1104, "it32r": 0x1100, "it32_wz": 0x1110}[d]
        elif self.compact:
            self.b = b = small.Camera(d, image)
            b.configure(group, "M", 0)
            self.head = b.radio.enabled
            self.role = b.spec.rf_cfg_base
            self.ready = b.arm - 6
            self.clock = shutter.PANEL_CLOCKS[d]
        else:
            settings, self.replay, self.b = (sync.it30 if self.it else sync.v100)(
                d, image, compact=not gr
            )
            settings(group, "M", 0)
            from targets import hw

            self.role = hw.role
            self.head = hw.enabled if self.it else hw.flag_first
            self.ready = hw.ready if self.it else hw.flash_state - 6
            self.clock = shutter.SITES[d].clock
        self.u = u = self.b.u
        self.changes = []
        if s.adc:
            # Emulate peripherals referenced by the HSS output path,
            # including the DMA descriptor held in the ADC handle.
            if self.it:
                u.mem_map(0x40000000, 0x1000)
                u.mem_map(0x40012000, 0x1000)

            def attach(cpu, pc, *_):
                at = cpu.reg_read(R0)
                self.write(at, 0x40000400, 4)
                self.write(at + 0x38, 0x2001A000, 4)

            u.hook_add(UC_HOOK_CODE, attach, begin=F + s.adc, end=F + s.adc)
            self.write(R + s.timer, 0x40000C00, 4)
        self.write(self.role, 3 if master else 0)
        if master:
            self.write(s.mode + 1, 0)
            self.write(self.head, 1)
            if self.docked and b.mount_label == "c":
                self.head = R + 0xB30 + 2 * b.r
            elif d.endswith("c"):
                self.head = {"v100c": R+0x547, "it30proc": R+0x5B3,
                             "v480c": R+0x5A3, "v1midc": R+0x59F}[d]
            self.write(self.head, 1)
        self.write(self.ready - 2, 495, 2)
        self.write(self.ready, 1)
        self.write(s.power, 33)
        self.write(s.raw, 17)
        self.enable(1)

        def measured(cpu, _, at, size, value, ctx):
            self.changes.append([cpu.reg_read(PC) - F, value])

        u.hook_add(UC_HOOK_MEM_WRITE, measured, begin=s.raw, end=s.raw)
        # The ADC, timer and pending IRQ registers change during a main.
        # Restore the peripherals as well as RAM between independent cases.
        self.clean = [
            (a, bytes(u.mem_read(a, e - a + 1)))
            for a, e, p in u.mem_regions()
            if 0x10000000 <= a < 0x60000000 and e - a < 0x400000
        ]

    def read(self, a):
        return self.u.mem_read(a, 1)[0]

    def write(self, a, v, n=1):
        self.u.mem_write(a, v.to_bytes(n, "little"))

    def enable(self, value):
        if self.docked:
            self.write(R + 0xD3, 2)
        self.write(self.s.enabled + 2 * self.docked, value)

    def reset(self, high, mode=0):
        for a, b in self.clean:
            self.u.mem_write(a, b)
        self.write(self.s.mode, 16 * high + mode)
        # F clears the sync bit during the edge if the shoe signed off.
        self.present = {"v1midf": 0x47D, "v480f": 0x47D, "it30prof": 0x4BA, "v100f": 0x421}.get(
            self.d, 0xA73 if self.slot == 1 else None
        )
        if self.present:
            self.write(R + self.present, 1)
        self.write(self.s.fec, 0)

    def shoot(self, phase, high, ready=1, repeat=True, *, decoded=None):
        self.changes.clear()
        repeat = repeat and phase != "cancel"
        self.write(self.ready, ready)
        if self.docked:
            row = self.b.shutter(high, phase, repeated=repeat)
        elif self.compact:
            row = self.b.replay(phase, high, reset=False, duplicate=repeat, ready=ready, decoded=decoded)
        else:
            row = self.replay(
                phase, high, self.master, duplicate=repeat, reset=False, ready=ready, decoded=decoded
            )
        self.group_tcm = row.get("tcm")
        return dict(
            device=self.d,
            slot=self.slot,
            phase=phase,
            high=high,
            dispatch=row["dispatch"],
            shot=row["shot"],
            frames=row["frames"],
            level=self.read(self.s.raw),
            writes=self.changes.copy(),
        )

    def take(self):
        self.u.reg_write(LR, R + 0xF001)
        self.u.reg_write(SP, R + 0xE000)
        self.u.emu_start((F + self.s.key) | 1, R + 0xF000, count=5000)
        assert self.u.reg_read(PC) == R + 0xF000 and self.u.reg_read(SP) == R + 0xE000
        assert (self.read(self.s.mode) & 3) == 1
        return self.read(self.s.power)


def cases(cam):
    for high, phase in product((0, 1), ("late", "armed")):
        cam.reset(high)
        result = cam.shoot(phase, high)
        result["power"] = cam.take()
        yield result


def check(rows):
    assert len(rows) == 4
    for r in rows:
        assert (
            not r["frames"] and r["dispatch"] == 1 and r["shot"] == 10 + 16 * r["high"]
        ), r
        assert r["writes"] and r["level"] <= 100 and r["power"] == 100 - r["level"], r
        assert r["level"] == rows[2 * r["high"]]["level"], r


def history(cam):
    for high in (0, 1):
        for reason in (
            "cancel",
            "inactive",
            "sync",
            "fec",
            "unready",
            "expired",
            "wrap",
            "ok",
        ):
            cam.reset(high)
            if reason == "inactive":
                cam.enable(0)
            if reason in ("expired", "wrap"):
                cam.write(cam.clock, 0xFFFFFFF0, 4)
                hook = cam.u.hook_add(
                    UC_HOOK_MEM_WRITE,
                    lambda *_: cam.write(
                        cam.clock, (250 if reason == "wrap" else 251) - 16, 4
                    ),
                    begin=cam.ready + 6,
                    end=cam.ready + 6,
                )
            row = cam.shoot(
                "cancel" if reason == "cancel" else "late",
                high,
                ready=int(reason != "unready"),
            )
            if reason in ("expired", "wrap"):
                cam.u.hook_del(hook)
            if reason == "sync":
                cam.write(cam.s.mode, cam.read(cam.s.mode) ^ 16)
            if reason == "fec":
                cam.write(cam.s.fec, cam.read(cam.s.fec) ^ 1)
            if reason == "inactive":
                cam.enable(1)
            # Disturb only the volatile working register. Never write the history.
            cam.write(cam.s.raw, 99)
            level = cam.take()
            expected = 100 - row["level"] if reason in ("ok", "wrap") else 33
            assert level == expected, (reason, level, expected, row)

        cam.reset(high)
        row = cam.shoot("armed", high)
        cam.write(cam.s.raw, 2)
        assert not cam.shoot("cancel", high)["dispatch"]
        cam.write(cam.s.raw, 3)
        assert cam.take() == 100 - row["level"], row
        cam.write(cam.s.mode, 16 * high)
        cam.write(cam.s.power, 44)
        assert cam.take() == 44  # a mode change consumes the record
        if cam.docked:
            cam.reset(high)
            cam.shoot("late", high)
            cam.write(R + 0xBC, (cam.read(R + 0xBC) + 1) % 7)
            assert cam.take() == 33

    if cam.present:
        cam.reset(1)
        cam.write(R + cam.present, 0)
        cam.shoot("late", 1)
        assert not cam.read(cam.s.mode) & 16 and cam.take() == 33


def check_model(d):
    m = h.load(d)
    for gr in (False, True) if d in shutter.SITES else [False]:
        opts = common.normalize_options(
            m.DEVICE, {"tx_gr_scroll": gr} if d in shutter.SITES else {}
        )
        im = m.apply(h._original(d), 0xD789, options=opts)[0]
        for slot in range(7) if d.startswith("it32") else [None]:
            cam = Local(d, im, gr, slot)
            check(list(cases(cam)))
            history(cam)
            for high in (0, 1):
                for phase in ("late", "armed"):
                    cam.reset(high, 1)
                    manual = cam.shoot(phase, high)
                    assert (
                        manual["dispatch"] == 1
                        and not manual["frames"]
                        and not manual["writes"]
                    ), manual
                    cam.reset(high)
                    row = cam.shoot(phase, high, ready=0)
                    assert not row["dispatch"] and not row["frames"], row
                cam.reset(high)
                assert not cam.shoot("cancel", high)["dispatch"]


class LocalHead(unittest.TestCase):
    def test_from_camera_to_head(self):
        for d in SITES:
            h._original(d)
            with self.subTest(device=d):
                subprocess.run(
                    [sys.executable, "-B", __file__, "--device", d], check=True
                )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--device"]:
        if not __debug__:
            raise ValueError("Run with asserts enabled")
        check_model(sys.argv[2])
    else:
        unittest.main()
