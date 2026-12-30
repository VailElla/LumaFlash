"""Standalone and radio-master head replay. One board per process (LVGL).

Each observation is from the installed firmware. Tap the compensated input,
optical halfword address, working/history stores and gate independently.
No synthesized RF command supplies the requested energy.
"""
from __future__ import annotations

import csv
import subprocess
import sys
import unittest
from fractions import Fraction
from pathlib import Path

import common
import feature_catalog as catalog
import verify_hss as h
from families import head_avr, head_direct, head_segment, head_thumb, shutter
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0

F, R = 0x08000000, 0x20000000


def index(delta, units, resolution, enabled):
    # An independent rational oracle. Nearest eighth, then nearest native
    # detent with ties toward lower output. The ROM truncates in stock.
    ev = Fraction(delta, units)
    if not enabled:
        return int(ev * resolution)
    eighths = int(8 * ev + Fraction(1, 2))
    value = Fraction(eighths * resolution, 8)
    return int(value) + (value % 1 > Fraction(1, 2))


def table(did, high):
    # Pin the addresses from disassembly and stock replays. A misplaced
    # halfword read must not calibrate its own reference on the first shot.
    path = Path(__file__).resolve().parents[1] / "docs/head-ttl.csv"
    with path.open() as f:
        row = next(r for r in csv.DictReader(f) if r["target"] == did)
    return int(row["hss_lut" if high else "normal_lut"], 16)


def cases(*, shared):
    # Real camera sample, then a boundary value where the two roundings
    # diverge. Change the tag/role at the adapter only, so the rest of the
    # camera replay still reaches the real table and drives the same gate.
    for inject in (False, True):
        for mode in ("stock", "head"):
            yield inject, mode
    yield True, "pre"
    if shared:
        yield True, "rx"
    yield "floor", "head"
    yield "full", "head"


def probe(which, did, mount, high, *, tenths=False, offset=0):
    # Some ROMs have already formed the numerator of their old divider.
    # The 8/12-unit 350 and AD360 boards retain native resolutions.
    scale = catalog.head_scale(did, mount.upper(), high)
    mid = {8: 35, 10: 53, 12: 41 if scale.steps == 12 else 40}[scale.units]
    delta = {"floor": 0, "full": scale.units * scale.stops}.get(which, mid)
    return offset + delta * (10 if tenths else 1)


def radio_trace(frames, release, linear):
    """Only the local input varies between probes. Keep the RF transaction identical."""
    packets = tuple(p if isinstance(p, str) else p.hex() for p in [*frames, *release])
    assert packets[-1] in ("d5", "d519") and sum(p.startswith("d5") for p in packets) == 1, packets
    assert any(p[4:6] == "b9" for p in packets), packets
    assert any(p[4:6] == "e5" for p in packets) == bool(linear), packets
    return packets


def touch(d, image, slot, gr, master):
    from verify_local_shutter import Local

    cam = Local(d, image, gr, slot, master=master)
    u = cam.u
    mount = cam.b.mount_label if cam.docked else d[-1]
    sites = head_direct.SITES[d + ":" + mount if cam.docked else d]
    pref, mask, value = head_direct.preference(d, gr)
    original = 10 if d == "it32_wz" else 0
    tag = head_direct._layout(d)[1]
    gpio = 0x40021018 if d.startswith("v100") else 0x40020018
    pin = 128 if d == "it32r" else 1 if cam.docked else 2
    units = {"c": 8, "n": 12}.get(mount, 10)
    if d == "v100s":
        # Only skip the board's nested NOP delay, never a timer or gate.
        u.hook_add(UC_HOOK_CODE, lambda c, *_: c.reg_write(PC, c.reg_read(LR)),
                   begin=F + 0x24FE8, end=F + 0x24FE8)
    for high in (0, 1):
        site = F + sites[high]
        reg = 0 if units != 10 else 4 if cam.docked else int(not high and mount in "sl")
        inputs, reads, gates = [], [], []

        def observe(cpu, *_):
            if inject:
                cpu.reg_write(R0 + reg, probe(inject, d, mount, high))
            inputs.append(cpu.reg_read(R0 + reg))
            if mode == "pre":
                cam.write(tag, 8 + high * 16)
            if mode == "rx":
                cam.write(cam.role, 4)

        def resume(cpu, *_):
            if mode == "pre":
                cam.write(tag, 10 + high * 16)
            if mode == "rx":
                cam.write(cam.role, 3 if master else 0)

        def lookup(cpu, access, at, size, *_):
            if size == 2 and site < cpu.reg_read(PC) < site + 128:
                reads.append(at)

        def gate(cpu, access, at, size, val, _):
            if at == gpio and val == pin:
                gates.append(True)
            if (at, val) in ((gpio + 16, pin), (gpio, pin << 16)):
                gates.append(False)

        hooks = [
            u.hook_add(UC_HOOK_CODE, observe, begin=site, end=site),
            u.hook_add(UC_HOOK_CODE, resume, begin=site+4, end=site+4),
            u.hook_add(UC_HOOK_MEM_READ, lookup, begin=F+0x50000, end=F+0x6FFFF),
            u.hook_add(UC_HOOK_MEM_WRITE, gate, begin=gpio, end=gpio+16),
        ]
        base = table(d, high)
        traces = {}
        for inject, mode in cases(shared=True):
            cam.reset(high)
            cam.write(pref, (cam.read(pref) & ~mask) | (value if mode != "stock" else original))
            inputs.clear()
            gates.clear()
            reads.clear()
            row = cam.shoot("late", high, repeat=False)
            assert row["dispatch"] == 1 and any(gates) and not gates[-1], (row, gates)
            if master:
                linear = mode != "stock"
                trace = radio_trace(row["frames"], [], linear), cam.group_tcm
                assert traces.setdefault(linear, trace) == trace, (d, traces, trace)
                if not linear and not high and mount in "cn":
                    # Stock TX still takes the original foreground cache.
                    assert not inputs and not reads and not row["writes"], row
                    continue
            else:
                assert not row["frames"]
            assert inputs and reads, (row, inputs, reads)
            expected = min(100, index(inputs[-1], units, 10, mode == "head"))
            assert row["level"] == expected and row["writes"][-1][1] == expected, (row, inputs, expected)
            assert any(gates) and not gates[-1] and gates.count(True) > high, (row, gates)
            assert reads[-1] == base + 2 * expected, (row, base, reads)
            if not master:
                assert cam.take() == 100 - expected, row
        if not high and mount == "c" and not cam.docked:
            cam.reset(high)
            cam.write(pref, value)
            inject, mode = True, "head"
            inputs.clear()
            reads.clear()
            row = cam.shoot("late", high, repeat=False, decoded=42)
            expected = index(probe(True, d, mount, high), units, 10, True)
            assert row["dispatch"] == 1 and inputs and reads[-1] == base + 2 * expected, (d, row, reads)
            assert row["level"] == expected
        if master and mount in "cn" and not high:
            for off in (cam.head, cam.s.mode + 1):
                cam.reset(high)
                cam.write(pref, value)
                cam.write(off, int(off != cam.head))
                inputs.clear()
                cam.shoot("late", high, repeat=False)
                assert not inputs, (d, slot, off, inputs)
        for hook in hooks:
            u.hook_del(hook)
        print(d, slot, gr, high, hex(base), "TX" if master else "local", flush=True)
        if master:
            continue
        cam.reset(high, 1)
        cam.write(pref, value)
        assert not cam.shoot("late", high)["writes"]
        cam.reset(high)
        cam.write(pref, value)
        cam.shoot("late", high, ready=0)
        assert cam.take() == 33


def thumb_board(d, high, linear, master=False):
    import verify_g3_shoe as g3
    import verify_segment_sync as segment
    import verify_speedlite_sync as dial

    # No foreground metering job is allowed between the enhanced camera
    # preparation and the IRQ. The stock replay supplies its usual cache.
    def result(frames, release):
        if master:
            return radio_trace(frames, release, linear)
        assert not release, release

    frames = []
    if d in catalog.COMPACT:
        q = segment.Digital(d)
        q.setup("TTL", "M" if master else "OFF", high, linear)
        b = q.q
        b.set(q.mode, 16 * high)
        b.set(q.role, 3 if master else 0)
        b.set(q.groups, 0)
        if d.endswith("p"):
            b.set(R+0x104, 1)
        sample = segment.panel.RAM + head_segment.INDEX
        if master:
            frames = q.arm(segment.panel.PREP[d][1 if b.c else high][1])

        def fire():
            if q.calc and not linear:
                b.call(q.calc)
            local, radio = q.edge()
            assert local and local[-1] == 0 and (local[0] == 60 if high else len(local) == 2)
            return result(frames, radio)

        return q.u, fire, [sample], q.raw - 1, q.role
    if d in catalog.DOT:
        q = dial.Digital(d)
        if master:
            if d.endswith("c"):
                q.c_packet = (True, bytes([137, 138, 136, 136, 136]))
            _, frames, _, _ = q.start(high, "TTL", "M", linear, head_ttl=True)
        else:
            q.configure(0, 30)
            q.set(q.flags, linear)
            q.set(q.mode, 16 * high)
            q.set(q.mode+1, 0)
            q.set(q.val, 10 + 16 * high)
            q.set(q.val+1, dial.sg.SAMPLES[d[-1]])
        if d.endswith("o"):
            q.set(q.val+12, 17)
        if d.endswith("p"):
            q.set(R+0x45F, 1)
            q.set(R+0x3B6, high)
        offsets = {"c": (72, 79), "n": (76, 87), "s": (74, 81),
                   "o": (74, 80), "f": (72, 78), "p": (72, 78)}

        def fire():
            if q.compute and not linear:
                dial.call(q.u, q.compute)
            gates, radio = q.edge_at(1, True)
            assert gates == [True, False] * (len(gates) // 2) and len(gates) > 2 * high
            return result(frames, radio)

        return q.u, fire, [q.val + i for i in offsets[d[-1]]], q.val, q.role
    q = g3.Shoe()
    q.groups("both" if master else "local")
    for addr, val in ((g3.PREF, linear), (R+0x402, 16 * high), (R+0x403, 0),
                      (R+0x455, 10 + 16 * high), (R+0x456, 88), (R+0x4D4, high)):
        q.set(addr, val)
    if master:
        q.set(R+0xFC, 1)
        q.set(R+0x447, 1)
        q.set(R+0x404, 0)
        q.call(0x13C64, end=0x13C68)
        q.invoke(0x8798)
        frames = q.arm(high, "late")

    def fire():
        if not linear:
            q.invoke(0xDC78)
        pulses, radio = q.edge()
        assert pulses and len(q.gates) > 2 * high
        return result(frames, radio)

    return q.uc, fire, [R + 0x4AA], R + 0x455, R + 0x431


def thumb(d, master):
    seg = d in catalog.COMPACT
    mount = "n" if d == "v860iin_g3" else d[-1]
    units = {"c": 8, "n": 12}.get(mount, 10)
    for high in (0, 1):
        site = F + (head_segment.SITES if seg else head_thumb.DIAL)[d][high]
        if seg:
            reg = int(units == 10 and (not high or mount == "p"))
        else:
            site -= 2 * (units == 10)
            reg = int(high and d == "v1c") + 2 * int(high and mount in "op")
        base = table(d, high)
        traces = {}
        for inject, mode in cases(shared=True):
            linear = mode == "head"
            u, fire, samples, tag, role = thumb_board(d, high, int(mode != "stock"), master)
            role_reg = {"f": 5, "c": 1 if high else 2}.get(mount) if seg else None
            resume_pc = site + (6 if seg and units == 10 else 4)
            inputs, reads, writes = [], [], {}

            def observe(cpu, *_):
                nonlocal before
                before = cpu.reg_read(R0)
                raw = cpu.reg_read(R0 + reg)
                if inject:
                    raw = probe(inject, d, mount, high, tenths=not seg and units != 10,
                                offset=96 if seg and units == 8 else 0)
                    cpu.reg_write(R0 + reg, raw)
                inputs.append(raw)
                if mode == "pre":
                    cpu.mem_write(tag, bytes([8 + high * 16]))
                if mode == "rx":
                    cpu.mem_write(role, bytes([4]))
                    if role_reg is not None:
                        cpu.reg_write(R0 + role_reg, 4)

            def resume(cpu, *_):
                if seg and reg:
                    assert cpu.reg_read(R0) == before, (d, high, "r0 clobbered")
                if mode == "pre":
                    cpu.mem_write(tag, bytes([10 + high * 16]))
                if mode == "rx":
                    cpu.mem_write(role, bytes([3 if master else 0]))
                    if role_reg is not None:
                        cpu.reg_write(R0 + role_reg, 3 if master else 0)

            def lookup(cpu, access, at, size, *_):
                if size == 2 and site < cpu.reg_read(PC) < site + 128:
                    reads.append(at)

            def meter(cpu, access, at, size, value, _):
                if at in samples and size == 1:
                    writes[at] = value

            u.hook_add(UC_HOOK_CODE, observe, begin=site, end=site)
            u.hook_add(UC_HOOK_CODE, resume, begin=resume_pc, end=resume_pc)
            u.hook_add(UC_HOOK_MEM_READ, lookup, begin=F+0xC000, end=F+0x1EFFF)
            u.hook_add(UC_HOOK_MEM_WRITE, meter, begin=min(samples), end=max(samples))
            before = None
            trace = fire()
            assert traces.setdefault(mode != "stock", trace) == trace, (d, high, traces, trace)
            assert inputs and reads, (d, high, inputs, reads)
            raw = inputs[-1]
            if seg:
                delta = ((raw-96) & 255 if units == 8 else raw if units == 12
                         else min(100 if high else 110, raw))
            else:
                delta = raw // 10 if units != 10 else raw
            level = index(delta, units, units if seg else 10, linear)
            if not seg and mount == "c":
                level = min(100, level)
            if seg and not linear:
                assert not writes
            else:
                assert all(writes.get(a) == level for a in samples), (d, high, linear, raw, level, writes, samples)
            assert reads[-1] == base + 2 * level, (d, high, linear, raw, level, base, reads)
        print(d, high, hex(base), *(hex(s) for s in samples), "TX" if master else "local", flush=True)
        if seg and not master and mount == "f":
            # Drive the genuine underflow branch. Injecting at the clamp
            # would miss the native MOVS #0 that used to skip the sample.
            u, fire, samples, tag, _ = thumb_board(d, high, 1)
            u.mem_write(samples[0], b"\x4d")
            u.mem_write(tag + 1, bytes(4))
            fire()
            assert u.mem_read(samples[0], 1) == b"\0", (d, high, "stale zero")
            for optical in (1, 2):
                u, fire, samples, _, role = thumb_board(d, high, 1)
                u.mem_write(samples[0], b"\x4d")
                u.mem_write(role, bytes([optical]))
                fire()
                assert u.mem_read(samples[0], 1) == b"\x4d", (d, high, optical)


def legacy(d, master):
    from verify_avr_sync import Digital

    units = {"c": 8, "n": 12}.get(d[-1], 10)
    native = d.startswith("ad360")
    for high in (0, 1):
        pc = head_avr.LOAD[d][high]
        site, reg, _ = head_avr.target(d, high)
        base = table(d, high)
        traces = {}
        for inject, mode in cases(shared=True):
            linear = mode == "head"
            q = Digital(d)
            q.setup("TTL", "M" if master else "OFF", high, int(mode != "stock"))
            q.r[q.role] = 3 if master else 0
            q.r[q.mode] = 16 * high
            if q.off and q.zone-1 != q.sync:
                q.r[q.zone-1] = 0
            q.r[q.raw - int(bool(q.off))] = 56 if q.off else 136
            if master:
                frames = q.arm(q.entries[high if q.off else 1], None)
            samples = {"ad360iin": 0x386D, "tt685n": 0x38D7, "v860iin": 0x38D6,
                       "tt685c": 0x3B3A, "v860iic": 0x3B39}
            sample = samples.get(d, head_avr.SAMPLE)
            gates, reads, inputs, writes = [], [], [], []
            u = q.u

            class Ram(bytearray):
                def __getitem__(self, key):
                    adapter = u.call_stack and u.call_stack[-1] == site + 4
                    if adapter and mode == "rx" and key == q.role:
                        return 4
                    if adapter and mode == "pre" and key == q.sync:
                        return 8 + high * 16
                    if adapter and key == q.state:
                        if inject:
                            raw = probe(inject, d, d[-1], high, tenths=not native and units == 8,
                                        offset=96 if d == "ad360iic" else 0)
                            u.regs[reg] = raw & 255
                            if not native and units == 8:
                                u.regs[reg+1] = raw >> 8
                        val = u.regs[reg]
                        if units == 8 and not native:
                            val |= u.regs[reg+1] << 8
                        inputs.append(val)
                    if u.pc == pc:
                        reads.append(key)
                    return super().__getitem__(key)

                def __setitem__(self, key, value):
                    if key == sample:
                        writes.append(value)
                    if key == 0x644:
                        gates.append(bool(value & 8))
                    super().__setitem__(key, value)

            q.r = u.sram = Ram(q.r)
            if mode == "stock":
                q.meter()
            else:
                q.meter_ready()
            pulses, radio = q.edge()
            if master:
                trace = radio_trace(frames, radio, mode != "stock")
                assert traces.setdefault(mode != "stock", trace) == trace, (d, traces, trace)
            else:
                assert not radio
            assert pulses and any(gates) and not gates[-1], (d, high, pulses, gates)
            assert inputs and reads, (d, high, inputs, reads)
            raw = inputs[-1]
            delta = raw - 96 if d == "ad360iic" else raw // 10 if units == 8 else raw
            level = index(delta, units, units if native else 10, linear)
            if linear or d in samples:
                assert writes and writes[-1] == level, (d, high, raw, level, writes)
            else:
                assert not writes
            assert reads[-1] == base + 2 * level, (d, high, raw, level, base, reads)
        print(d, high, hex(base), hex(sample), "TX" if master else "local", flush=True)


def check(d):
    if d in catalog.TCM_HEAD:
        m = h.load(d)
        for gr in ([False, True] if d in shutter.SITES else [False]):
            options = common.normalize_options(m.DEVICE, {"tx_gr_scroll": gr} if d in shutter.SITES else {})
            image = m.apply(h._original(d), 0xD789, options=options)[0]
            for slot in range(7) if d in catalog.X5 else [None]:
                for master in (False, True):
                    touch(d, image, slot, gr, master)
    else:
        replay = legacy if d in catalog.AVR else thumb
        for master in (False, True):
            replay(d, master)


def builds(d):
    """Offline build, output bounds, native verification and opt-out sites."""
    m = h.load(d)
    source = h._original(d)
    optional = d in catalog.HEAD_DIRECT and catalog.ttl_controls(d)["tx"]
    for enabled in ([True, False] if optional else [True]):
        opts = common.normalize_options(m.DEVICE, {} if enabled else {"native_ttl": False})
        image, _ = m.apply(source, 0xD789, options=opts)
        common.validate_patch_output(m.DEVICE, source, image, options=opts)
        results = m.verify(image, 0xD789, options=opts)
        errors = [reason for ok, reason in results if not ok]
        assert results and not errors, (d, errors)
        if optional:
            original, patched = source, image
            if d in catalog.COMPACT:
                original, patched = m._PANEL.payload(source), m._PANEL.payload(image)
                sites = head_segment.SITES[d]
            elif d in catalog.DOT:
                shift = 2 if d[-1] not in "cn" else 0
                sites = [s-shift for s in head_thumb.DIAL[d]]
            else:
                sites = [s for k, item in head_direct.SITES.items()
                         if k.partition(":")[0] == d for s in item[:2]]
            assert len(sites) in (2, 12)
            if d in head_thumb.REFRESH:
                sites = [*sites, head_thumb.REFRESH[d][0]]
            for site in sites:
                i = F + site - m.DEVICE["base"]
                assert i >= 0 and (original[i:i+4] != patched[i:i+4]) == enabled, (d, enabled, hex(site))
        print(d, "default" if enabled else "off", len(image), len(results), flush=True)


class Head(unittest.TestCase):
    def test_all(self):
        for did in sorted(catalog.HEAD_DIRECT):
            with self.subTest(did=did):
                subprocess.run([sys.executable, __file__, did], check=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    if sys.argv[1:2] == ["--build"]:
        for did in sys.argv[2:] or sorted(catalog.ALL):
            builds(did)
    elif len(sys.argv) == 2 and sys.argv[1] in catalog.HEAD_DIRECT:
        check(sys.argv[1])
    else:
        unittest.main()
