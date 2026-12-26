"""Interrupt the live X3/X3 Pro byte decoder at RF preparation boundaries."""
from __future__ import annotations

from itertools import product
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_PRIMASK as MASK,
    UC_ARM_REG_R0 as R0, UC_ARM_REG_SP as SP,
)

import verify_hss as h
from shutter_replay import interrupt
from verify_panel_ui import _image
from verify_shoot import _Radio, _shoe
from verify_x3pro_panel import group


def setup(did, image, linear, modes, shoot=1):
    r = _Radio(did, image, linear)
    assert r.choose(shoot) == shoot
    if r.tx:
        r.tx.image = image
        n = r.tx.native
        h._put(r.u, n.tcm_en_base_ram + 3, 1)
        r.fire, r.send, r.rx = h.PRO[did][1], n.send_prop_fn, n.spi_rx_fn
        r.raw, r.cache = r.tx.fifo, 0x20183100 + 37
    else:
        h._put(r.u, 0x2000006B, 1)
        r.fire, r.send = r.s.hotshoe_fire, r.s.send_prop
        r.cache = 0x2005FDA0 + 18
        h._put(r.u, r.s.channel_ram, 7)
        h._put(r.u, r.s.id_ram, 5)
    for i, mode in enumerate(modes):
        flag = 0x80 if mode == "OFF" else 0xC0
        ttl = int(mode == "TTL")
        if r.tx:
            group(r.tx, i, 33, enabled=flag, mode=ttl)
        else:
            r.u.mem_write(r.s.grp_ram + 6 * i, bytes([ttl, 33, 30, flag, 178, 0]))
    return r


def replay(r, frame, phase, *, duplicate=True, change=None):
    u, stops, calls = r.u, [], []
    r.feed(frame[:-1])

    def intercept(cpu, pc, size, _):
        key = h._args(cpu)[1]
        if (not stops and not cpu.reg_read(MASK)
                and (phase == "first" or (phase == "start" and key == 0xB3)
                     or (phase == "last" and key == 0xB4))):
            stops.append(pc)
            cpu.emu_stop()

    def dispatch(cpu, pc, size, _):
        calls.append(len(r.raw))

    capture = u.hook_add(UC_HOOK_CODE, intercept, begin=r.send, end=r.send)
    track = u.hook_add(UC_HOOK_CODE, dispatch, begin=r.fire + 4, end=r.fire + 4)
    stack, end = 0x2003FE00, 0x2003FF00
    u.reg_write(SP, stack)
    u.reg_write(LR, end | 1)
    u.reg_write(R0, frame[-1])
    u.emu_start(r.rx | 1, end, count=1500000)
    before = len(r.raw)
    if change:
        change(r)
    if stops:
        interrupt(u, r.fire, end)
        if duplicate:
            interrupt(u, r.fire, end)
        u.emu_start(stops[0] | 1, end, count=1500000)
    assert u.reg_read(PC) == end and u.reg_read(SP) == stack
    assert bool(stops) == (phase not in ("late", "cancel")), (r.d, frame.hex(), phase)
    if not stops and phase != "cancel":
        interrupt(u, r.fire, end)
    if duplicate and phase != "cancel":
        interrupt(u, r.fire, end)
    u.hook_del(track)
    u.hook_del(capture)
    assert not u.reg_read(MASK)
    return dict(before=before, dispatch=calls, prepared=None if r.tx else r.prepared, frames=[(p or b"").hex() for p in r.raw],
                mask=h._byte(u, r.cache + (10 if r.tx else 12)), values=list(u.mem_read(r.cache, 5)))


def camera_frame(r, high, a="TTL", b="TTL"):
    mode = {"TTL": 0, "M": 1, "OFF": 6}[b]
    args = (r.direct, high, int(a == "TTL"))
    if r.tx:
        return h._shoe(r.d, r.image, *args, group_b=mode)
    return _shoe(r.d, r.image, r.s, *args, group_b=mode)


def matrix(did, image):
    for a, b, linear, high in product(("M", "TTL"), ("M", "TTL", "OFF"), range(2), range(2)):
        for phase in ("late", "first", "start", "last"):
            r = setup(did, image, linear, (a, b))
            frame = camera_frame(r, high, a, b)
            data = replay(r, frame, phase)
            yield dict(device=did, A=a, B=b, linear=linear, high=high, phase=phase, input=frame.hex(), **data)


def check(rows):
    for row in rows:
        frames = row["frames"]
        start = frames.index(f'a950b3{row["high"]:02x}')
        end = frames.index("a950b402", start + 1)
        preloaded = frames[end + 1:] == ["d5"] and row["device"] not in h.PRO
        assert row["dispatch"] == [end + 1 + preloaded], row
        if preloaded:
            assert row["prepared"] == 1, row
        assert not any(f.startswith("d5") for f in frames[:end + 1]), row
        if row["phase"] == "late":
            ordinary = row
        assert frames == ordinary["frames"], row
        tail = frames[end + 1:]
        expected = (["d519"], ["d5"]) if row["high"] else (["d519", "d519"],)
        assert tail in expected, row
        mask = 0
        for i, name in enumerate("AB"):
            if row[name] != "TTL":
                continue
            code = "e5" if row["linear"] else "b9"
            group_values = [int(f[-2:], 16) for f in frames[start:end] if f.startswith(f"a90{10+i:x}{code}")]
            assert group_values == [row["values"][i]], row
            mask |= 1 << i
        assert row["mask"] == mask, row


def guards(did, image):
    for linear in range(2):
        r = setup(did, image, linear, ("TTL", "TTL"))
        busy = (0x20000F22 if did == "x3proo" else 0x20000F1E) if r.tx else 0x20000022
        channel = r.s.settings if r.tx else r.s.channel_ram
        preload = r.tx.native.prearm_flag_ram if r.tx else r.s.prearm_flag_ram
        normal, fast = (camera_frame(r, high) for high in (0, 1))
        initial = replay(r, normal, "late")
        assert initial["mask"] == 3
        for phase in ("first", "start", "last", "late"):
            for address in (busy, channel):
                saved = h._byte(r.u, address)
                failed = replay(r, fast, phase, change=lambda r: h._put(r.u, address, saved ^ 1))
                h._put(r.u, address, saved)
                assert not failed["dispatch"], (did, phase, failed)
                assert replay(r, normal, "first")["frames"] == initial["frames"]
        for cancel in (bytes((0xB7, 0, 0xB8)), fast[:-1] + bytes((fast[-1] ^ 1,))):
            pending = replay(r, fast, "cancel")
            assert not pending["dispatch"]
            r.feed(cancel)
            r.raw.clear()
            if r.tx:
                r.tx.fire()
            else:
                r.call(r.fire, 0)
            assert not r.raw and not h._byte(r.u, preload), (did, cancel, r.raw)
            assert replay(r, normal, "late")["frames"] == initial["frames"]


class TriggerSync(unittest.TestCase):
    def test_interrupts(self):
        for did in h.MODELS:
            with self.subTest(device=did):
                image = _image(did)
                check(matrix(did, image))
                guards(did, image)


if __name__ == "__main__":
    unittest.main()
