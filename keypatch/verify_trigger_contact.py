"""X3 and Pro native input selection, persistent records, EXTI and manual groups."""

from __future__ import annotations

import unittest
from itertools import product

import verify_hss as h
import verify_trigger_sync as sync
from families import shoot_x3, shutter, x3pro_panel
from families.x3pro_family import SHADOW_RAM
from shutter_replay import interrupt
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


def edge(r):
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


def cases(did, image):
    for linear, p in product((0, 1), (30, 50, 70)):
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
        for high in (0, 1):
            assert not r.feed(sync.camera_frame(r, high)) and not r.raw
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


class Center(unittest.TestCase):
    def test_native(self):
        for did in shutter.TRIGGERS:
            with self.subTest(device=did):
                self.assertEqual(len(list(cases(did, _image(did)))), 6)


if __name__ == "__main__":
    unittest.main()
