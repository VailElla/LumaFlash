"""Camera interrupt ordering on complete local images, including the RF dispatch."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest

from shutter_replay import interleave, interrupt
import verify_hss as h

ROOT = Path(__file__).resolve().parents[1]
IT30 = tuple("it30pro" + m for m in "scnfol")
MAIN = b"\xd5\x19"
END = bytes.fromhex("a950b402")


def it30(did, image, *, compact=False):
    sys.path.insert(0, str(ROOT / "devices/it30pros/gr_scroll"))
    import targets
    targets.select_device(did)
    import shoot as s
    import lvgl

    hw = s.hw
    digital = hw.digital or 0x0800DB1C

    class Controller(s.Camera):
        def hardware(self, cpu, pc, *args):
            if pc == digital:
                self.local.append(pc)
                return  # keep the digital dispatcher, including short command selection
            return super().hardware(cpu, pc, *args)

    c = Controller(image)
    u = c.u
    # Some HSS paths fire a preloaded strobe instead of writing a second FIFO.
    strobe = {"n": 0x08022740, "f": 0x08022FE4, "o": 0x08022DDC, "l": 0x08022B68}.get(did[-1])
    if strobe:
        def fast(cpu, _pc, *_args):
            c.frames.append(b"\xd5")
            cpu.reg_write(s.UC_ARM_REG_PC, cpu.reg_read(s.UC_ARM_REG_LR))
        u.hook_add(s.UC_HOOK_CODE, fast, begin=strobe, end=strobe)
    if hw.digital is None:
        u.hook_add(s.UC_HOOK_CODE, c.hardware, begin=digital, end=digital)
    u.mem_map(0xE000E000, 0x1000)
    u.hook_add(s.UC_HOOK_MEM_READ, lambda cpu, _access, addr, *_:
               cpu.mem_write(addr, struct.pack("<I", 0x10001)), begin=0xE000E010, end=0xE000E010)
    if not compact:
        c.select("AB")
    c.drain()
    c.byte(hw.other_setting, 1)
    c.byte(hw.thirds, 0)

    initial = bytes(u.mem_read(0x20000000, 0x20000)), bytes(u.mem_read(0x10000000, 0x10000))
    saved = None

    def configure(a, b, linear):
        nonlocal saved
        u.mem_write(0x20000000, initial[0])
        u.mem_write(0x10000000, initial[1])
        c.byte(s.SHOT, 0)
        if compact:
            for i, mode in enumerate((a, b, "OFF", "OFF")[:hw.slots]):
                c.byte(hw.mode + hw.first + i, ("TTL", "M", "OFF").index(mode))
                c.byte(hw.enabled + hw.first + i, int(mode != "OFF"))
        else:
            for name, mode in zip("AB", (a, b)):
                c.detail(name)
                for _ in range(3):
                    if c.mode() == mode:
                        break
                    c.key(s.VALUE)
                assert c.mode() == mode, (did, name, mode, c.mode())
                c.back()
                c.drain()
            c.byte(s.FLAGS, s.LOW | (s.LINEAR if linear else 0))
        c.byte(hw.other_setting, 1)

        saved = bytes(u.mem_read(0x20000000, 0x20000))

    def replay(phase, high, ttl, *, duplicate=False, ready=1, gain=None, reset=True):
        if reset:
            u.mem_write(0x20000000, saved)
        c.byte(s.SHOT, 0)
        if ttl:
            c.preflash(32)
            c.edge()
        c.local.clear()
        gains = gain or ((160, 144, 128, 120) if not hw.first else (48, 64, 80, 96))
        body = [0xB6, high, 0, *gains, 0]
        for value in body:
            c.call(s.SPI, value)
        assert not c.frames
        seen = {}

        def edge():
            seen["before"] = len(c.frames)
            c.byte(s.READY, ready)
            interrupt(u, hw.interrupt, lvgl.STOP)
            seen["edge"] = len(c.frames)
            if duplicate:
                interrupt(u, hw.interrupt, lvgl.STOP)
        armed, pc = interleave(u, s.SPI, (sum(body) + 1) & 255, stack=hw.stack, end=lvgl.STOP,
                                arm=s.SHOT, send=hw.send, phase=phase, edge=edge)
        if duplicate:
            interrupt(u, hw.interrupt, lvgl.STOP)
        c.byte(s.READY, 1)
        frames = c.result()
        seen.update(shot=armed, at=hex(pc), dispatch=c.local.count(digital),
                    local=[hex(k) for k in c.local if k != digital],
                    tcm=list(u.mem_read(s.STATE + 53, 5)), frames=[f.hex() for f in frames])
        return seen

    return configure, replay, c


def matrix(did, image, *, compact=False):
    configure, replay, _ = it30(did, image, compact=compact)
    layers = (0,) if compact else (0, 1)
    for a, b, linear in itertools.product(("M", "TTL"), ("M", "TTL", "OFF"), layers):
        configure(a, b, linear)
        for high in (0, 1):
            for phase in ("late", "first", "armed", "last"):
                try:
                    data = replay(phase, high, "TTL" in (a, b), duplicate=True)
                except Exception as exc:
                    raise AssertionError((did, a, b, linear, high, phase)) from exc
                yield dict(device=did, A=a, B=b, linear=linear, high=high, phase=phase, **data)


def check_order(rows):
    baseline = {}
    for row in rows:
        key = row["A"], row["B"], row["linear"], row["high"]
        if row["phase"] == "late":
            baseline[key] = row
        frames = row["frames"]
        triggers = [i for i, f in enumerate(frames) if f in ("d5", MAIN.hex())]
        assert frames.count(END.hex()) == len(triggers) == 1, row
        assert triggers[0] > frames.index(END.hex()), row
        assert row["dispatch"] == 1, row
        assert frames == baseline[key]["frames"], (row, baseline[key])
        assert row["shot"] == (26 if row["high"] else 10), row


def run(did, *, path=None, compact=False):
    import common
    m = h.load(did)
    if path:
        image = Path(path).read_bytes()
    else:
        opts = common.normalize_options(m.DEVICE, {"tx_gr_scroll": not compact})
        image = m.apply(h._original(did), 0x6B21, options=opts)[0]
    rows = list(matrix(did, image, compact=compact))
    if path:
        print(json.dumps(rows, indent=2))
    else:
        check_order(rows)
        print(did, "compact" if compact else "Gr", len(rows), "interrupt schedules")


class Sync(unittest.TestCase):
    def test_shutter_order(self):
        for did in IT30:
            h._original(did)
            with self.subTest(device=did):
                subprocess.run([sys.executable, "-B", __file__, "--model", did], check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--model"]:
        if not __debug__:
            raise RuntimeError("Run without -O")
        run(sys.argv[2], path=sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        unittest.main()
