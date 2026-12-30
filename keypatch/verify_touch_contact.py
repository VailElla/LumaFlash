"""Single-contact input through EXTI, native head and RF on the touch panels.

External memory, timers and radio pins are emulated. On iT30 the local
manual path runs through the head GPIO. No optical output is measured.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest

import common
import verify_compact_sync as small
import verify_hss as h
import verify_sync as sync
from families import cm4_v100, shutter
from families import compact_preferences as prefs
from families.it30pro_gr_hooks import RETAINED_CHOICES
from shutter_replay import manual_timing, checksum_edge, interrupt
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_R1 as R1
from unicorn.arm_const import UC_ARM_REG_R2 as R2
from unicorn.arm_const import UC_ARM_REG_SP as SP

# Normal M entry, foreground duration calculation if the board precomputes it.
HEAD = {
    "v480s": (0x08011AD4, 0),
    "v1mids": (0x08011A64, 0),
    "v480c": (0x0801121C, 0x08008EBC),
    "v1midc": (0x08011158, 0x08008EBC),
    "v480n": (0x08010DA8, 0x08012C24),
    "v480f": (0x08011B48, 0),
    "v1midf": (0x08011ACC, 0),
    "v480o": (0x08010EA0, 0),
    "v1mido": (0x08010E44, 0),
    "v1midn": (0x08010D2C, 0x08012A40),
    "v100s": (0x08011E6C, 0),
    "v100c": (0x08011308, 0x08008F1C),
    "v100n": (0x08011078, 0x08012C0C),
    "v100f": (0x08011E74, 0),
    "v100o": (0x08011220, 0),
}


def storage(did, image):
    if did in sync.IT30:
        import settings as it

        u = it._cpu(image)
        for flag in (2, 0):
            u.mem_write(RETAINED_CHOICES, bytes([flag | 8, 0x5A, 3, 0]))
            record = it._pack(u)
            it._boot(u, record)
            assert u.mem_read(RETAINED_CHOICES, 4) == bytes([flag | 8, 0x5A, 3, 0]), did
            assert not h._byte(u, 0x2001FF94)
        return
    spec = h.load(did).SPEC
    e = spec.ext_sl
    u = cm4_v100._uc_create(spec, image)
    ram = e.ext_sram
    page, src = 0x20038000, 0x20038100
    h._put(u, ram + 0x13, 0x5A)
    if did in prefs.RC9:
        store, load, check = prefs.RC9[did]
        assert u.mem_read(check, 4) == bytes.fromhex("01f01f01")
        mask, offset = 0xA0, 1
    else:
        store, load, mask, offset = (
            e.pack_hook_va,
            e.unpack_hook_va,
            6,
            e.flash_last_off,
        )
    for setting in (1, 0):
        for value in (0, 1):
            h._put(u, ram + prefs.CENTER, setting)
            h._put(u, src, value)
            u.mem_write(page, bytes(80))
            u.reg_write(R0, page)
            u.reg_write(R1, src if offset == 1 else value)
            end = store + 4 if offset == 1 else cm4_v100.UC_SENTINEL
            u.emu_start(store | 1, end, count=1000)
            assert u.reg_read(PC) == end and u.reg_read(SP) == cm4_v100.UC_STACK
            code = value | (mask if setting else 0)
            assert h._byte(u, page + offset) == code, (
                did,
                code,
                h._byte(u, page + offset),
            )
            flips = (0, 32, 64, 128) if offset == 1 else (0, 2, 4, 8)
            for flip in flips:
                h._put(u, page + offset, code ^ flip)
                h._put(u, ram + prefs.CENTER, 255)
                u.reg_write(R0, page)
                u.reg_write(R2, src)
                end = load + 4 + (2 if offset == 1 and did != "v100s" else 0)
                u.emu_start(load | 1, end, count=500)
                assert u.reg_read(PC) == end and u.reg_read(SP) == cm4_v100.UC_STACK
                assert h._byte(u, ram + prefs.CENTER) == (setting if not flip else 0), (
                    did,
                    code,
                    flip,
                )
                assert (h._byte(u, src) if offset == 1 else u.reg_read(R0)) == value
                h._put(u, ram + 0xC3, 0)


def traces(did, image, *, gr=False):
    spec = h.load(did).SPEC
    it = did in sync.IT30
    panel = did in shutter.COMPACT
    if panel:
        b = small.Camera(did, image)
        b.configure("M", "M", 0)
        end, stack, irq, radio = small.END, small.STACK, b.irq, b.frames
        clock = shutter.PANEL_CLOCKS[did]
        signal = b.board.shoe + 6

        def meter():
            b.feed({1: [0xB1, 80], 2: [0xB2, 1, 1], 3: [0xB2, 80, 37],
                    4: [0xB1, 37, 1], 5: [0xB1, 37]}[b.mount])

        def prepare():
            b.feed([0xB6, 1, 12, 16, 32, 45, 56, 69])
    else:
        if it:
            configure, replay, b = sync.it30(did, image, compact=not gr, run_head=True)
        else:
            configure, replay, b = sync.v100(did, image, compact=not gr)
        configure("M", "M", 0)
        if did in sync.V100:
            from v100_replay import identify
            identify(b, did, did)
        import lvgl
        from targets import hw

        end = lvgl.STOP
        clock = shutter.SITES[did].clock
        if it:
            stack, irq, radio = hw.stack, hw.interrupt, b.frames
            signal = hw.signal

            def meter():
                assert not b.preflash(32)

            def prepare():
                assert not b.prepare(1)
        else:
            stack, irq, radio = b.sp, b.rd(lvgl.BASE + 0xE0) & ~1, b.rf
            signal = hw.shoe + 5 + hw.first_row

            def meter():
                import metering

                if did == "v100s":
                    assert not metering.receive(b, [0xB2, 0x50, 37])
                else:
                    metering.preflash(b, {0: 0})

            def prepare():
                import metering

                assert not metering.receive(b, [0xB6, 1, 12, 16, 32, 45, 56, 69])

    u = b.u
    if not (it and gr):
        storage(did, image)
    if it:
        mode, role, power, ready, center = (
            hw.shoe_mode,
            hw.role,
            hw.power,
            hw.ready,
            0x2001FF94 if gr else RETAINED_CHOICES,
        )
        head = hw.local_m
        calculate = {"it30proc": 0x0800CE58, "it30pron": 0x080173F0}.get(did, 0)
    else:
        e = spec.ext_sl
        mode, role, power, center = (
            e.mode_byte_ram,
            spec.rf_cfg_base,
            e.m_arr_ram,
            e.ext_sram + prefs.CENTER,
        )
        ready = cm4_v100.NATIVE_TTL_RX_SPECS[did]["ttl_arr"] - 7
        head, calculate = HEAD[did]
        # A restored preference is published by the native page unpacker.
        # The fixture starts at the live panel, after that boot step.
        h._put(u, e.ext_sram + 0x13, cm4_v100.PERSIST_MAGIC)
    shots = []
    durations = []
    u.hook_add(UC_HOOK_CODE, lambda *_: shots.append(head), begin=head, end=head)
    gates = []
    if it:
        def gate(cpu, _, addr, size, value, ctx):
            if value in (2, 2 << 16):
                gates.append(value)

        u.hook_add(UC_HOOK_MEM_WRITE, gate, begin=0x40020018, end=0x40020018)
    else:
        pulse = ready + (22 if did[-1] in "fo" else 20)

        def write(cpu, _, addr, size, value, ctx):
            if addr == pulse and size == 2 and value:
                durations.append(value)

        u.hook_add(UC_HOOK_MEM_WRITE, write, begin=pulse, end=pulse + 1)

    def setb(a, value):
        h._put(u, a, value)

    pin, level = (
        (0x40020010, 1 << 10)
        if it
        else (small.PIN, 1 << 8)
        if panel
        else (0x40020410, 1 << 12)
    )

    def contact_irq():
        u.mem_write(0x40013C14, level.to_bytes(4, "little"))
        interrupt(u, irq, end)

    def released(samples=4):
        if did in sync.V100:
            from v100_replay import release
            release(b, did, samples=samples)

    def edge():
        radio.clear()
        shots.clear()
        u.reg_write(SP, stack)
        contact_irq()
        return [x.hex() if isinstance(x, bytes) else x for x in radio], len(shots)

    tick = 0xFFFFFF80
    for r in (0, 3):
        setb(role, r)
        if did in sync.V100:
            setb(hw.flag_first, 1)
        u.mem_write(mode, bytes([1, 1, 1, 1, 2] + ([] if it else [2])))
        setb(ready, 1)
        setb(center, 2 if it else 1)
        setb(signal, 0)
        if did in ("v480c", "v1midc", "it30proc", "v100c"):
            setb(
                {"v480c": 0x200005A3, "v1midc": 0x2000059F, "it30proc": 0x200005B3, "v100c": 0x20000547}[did],
                1,
            )
        radio.clear()
        # The camera drives a separate falling edge after metering.
        # This edge and its repeats must not become manual main shots.
        u.mem_write(clock, tick.to_bytes(4, "little"))
        u.mem_write(ready - 2, (495).to_bytes(2, "little"))
        meter()
        assert not radio and not shots and not gates, (did, gr, r, radio, shots, gates)
        if it:
            assert not b.prepare(good=False)
        for delay in (0, 25):
            u.mem_write(clock, ((tick + delay) & 0xFFFFFFFF).to_bytes(4, "little"))
            released()
            assert edge() == ([], 0) and not gates, (did, gr, r, "meter", radio, shots, gates)
        prepare()
        assert not radio and not h._byte(u, ready + 6), (did, r, radio)
        for addr, value in (
            (ready, 0),
            (ready, 2),
            (mode, 17),
            (mode, 2),
            (mode + int(r == 3), 0),
            (ready + 6, 0x1A),
        ):
            before = h._byte(u, addr)
            setb(addr, value)
            released()
            assert edge() == ([], 0), (did, r, hex(addr), value)
            setb(addr, before)
        if did in sync.V100:
            old = bytes(u.mem_read(0x1000FF80, 104))
            u.mem_write(0x1000FF80, bytes.fromhex("32304656"))
            u.mem_write(0x1000FFE4, bytes.fromhex("4e4f5341"))
            released()
            assert edge() == ([], 0), (did, "conflicting settings")
            u.mem_write(0x1000FF80, old)
        elif not (it and gr):
            selection = 0x2001FF94 if it else e.ext_sram + 0xC3
            setb(selection, 1)
            assert edge() == ([], 0)
            setb(selection, 0)
        old_pin = bytes(u.mem_read(pin, 4))
        u.mem_write(pin, level.to_bytes(4, "little"))
        assert edge() == ([], 0)
        u.mem_write(pin, old_pin)
        previous = 10000
        for p in (30, 50, 70):
            setb(signal, int(p == 50))
            setb(ready, 1)
            u.mem_write(power, bytes([p] * (4 if it else 5)))
            tick = (tick + 100) & 0xFFFFFFFF
            released()
            u.mem_write(clock, tick.to_bytes(4, "little"))
            durations.clear()
            u.mem_write(ready - 2, (495).to_bytes(2, "little"))
            if calculate:
                u.reg_write(SP, stack)
                u.reg_write(LR, end | 1)
                u.emu_start(calculate | 1, end, count=5000)
                assert u.reg_read(PC) == end and u.reg_read(SP) == stack
            rf, head_count = edge()
            assert head_count == 1 and rf == (["d509"] if r else []), (
                did,
                gr,
                r,
                p,
                rf,
                head_count,
            )
            assert h._byte(u, signal) == int(p == 50)
            assert h._byte(u, center) == (2 if it else 1)
            if it:
                assert gates == [2, 2 << 16], (did, gr, r, p, gates)
                gates.clear()
            duration = None if it else durations[-1]
            if not it:
                assert 0 < duration < previous, (did, gr, r, p, durations, previous)
                previous = duration
            setb(ready, 1)
            assert edge() == ([], 0), (did, r, p, "bounce")
            if p == 50:
                meter()
                prepare()
                assert edge() == ([], 0), (did, r, p, "meter reset debounce")
                # An abandoned meter cannot disable a later plain shoe.
                meter()
                tick = (tick + 151) & 0xFFFFFFFF
            if p == 70:
                parser = b.board.parser if panel else hw.spi if it else hw.parser
                index = (b.board.shoe if panel else hw.shoe) + 25 - (did == "v100c")

                def feed(value):
                    if panel:
                        # A deferred V480 C release runs the native head delay
                        # on the parser stack, just as in checksum_edge.
                        b.call(value, budget=2_000_000)
                    else:
                        b.call(parser, value)

                def pending():
                    contact_irq()
                    assert not shots and not radio and not gates

                for op, good, early, fire in (
                    (0xB2, False, True, False),
                    (0xB2, True, True, False),
                    (0xB6, False, True, False),
                    (0xB6, True, False, False),  # no stale edge from the bad packet
                    (0xB6, True, "expired", False),
                    (0xB1, True, True, False),
                    (0xB7, True, True, False),
                    (0xB2, True, True, False),
                    (0xB6, True, True, True),
                ):
                    tick = (tick + 30) & 0xFFFFFFFF
                    released()
                    u.mem_write(clock, tick.to_bytes(4, "little"))
                    setb(ready, 1)
                    radio.clear()
                    shots.clear()
                    feed(op)
                    size = h._byte(u, index + 1)
                    assert 1 < size <= 25
                    for _ in range(size - 2):
                        feed(0)
                    if early == "expired":
                        u.reg_write(SP, stack)
                        pending()
                        tick = (tick + 251) & 0xFFFFFFFF
                        u.mem_write(clock, tick.to_bytes(4, "little"))
                        feed(op + good)
                    elif early:
                        checksum_edge(u, parser, op + good, stack, end, pending)
                    else:
                        feed(op + good)
                    assert len(shots) == int(fire) and len(radio) == int(fire and r == 3), (
                        did, gr, r, hex(op), good, shots, radio, gates)
                assert [x.hex() if isinstance(x, bytes) else x for x in radio] == (["d509"] if r else [])
                assert not it or gates == [2, 2 << 16]
                gates.clear()
                setb(ready, 1)
                assert edge() == ([], 0)

                def advance(ms):
                    nonlocal tick
                    tick = (tick + ms) & 0xFFFFFFFF
                    if ms >= 4:
                        # TIM5 also expires manual ownership. A timestamp
                        # jump cannot stand in for those first ten samples.
                        released(min(ms, 10))
                    u.mem_write(clock, tick.to_bytes(4, "little"))
                    setb(ready, 1)
                    radio.clear()
                    shots.clear()
                    gates.clear()

                def packet(kind, good):
                    nonlocal op
                    if kind:
                        op = {"meter": 0xB2, "main": 0xB6, "cancel": 0xB7}[kind]
                        feed(op)
                        for _ in range(h._byte(u, index + 1) - 2):
                            feed(0)
                    if good is not None:
                        feed(op + good)

                def outputs():
                    assert len(radio) == (len(shots) if r else 0)
                    assert not it or gates == [2, 2 << 16] * len(shots)
                    return len(shots)

                manual_timing(advance, packet, contact_irq, outputs, release_ms=4 if did in sync.V100 else 0)
                advance(30)
            yield dict(
                device=did,
                gr=gr,
                role=r,
                power=p,
                head=hex(head),
                duration=duration,
                radio=rf,
            )
    setb(center, 0)
    setb(signal, 0)
    if panel:
        b.configure("M", "M", 0)
        result = b.replay("late", 0)
    else:
        configure("M", "M", 0)
        result = replay("late", 0, False)
    assert result["dispatch"] == 1 and "d519" in result["frames"], (did, result)


def switches(did, image, gr):
    """Interrupts while the input changes cannot release a stored digital main.

    Force the published flag even on Gr, which also blocks edits during a
    busy shot. Check the real menu callbacks separately in the panel tests.
    """
    it = did in sync.IT30
    panel = did in shutter.COMPACT
    if panel:
        b = small.Camera(did, image)
        irq, end, radio = b.irq, small.END, b.frames
    else:
        configure, replay, b = (sync.it30 if it else sync.v100)(
            did, image, compact=not gr
        )
        import lvgl
        from targets import hw

        end = lvgl.STOP
        irq = hw.interrupt if it else b.rd(lvgl.BASE + 0xE0) & ~1
        radio = b.frames if it else b.rf
    u = b.u
    if it:
        center = 0x2001FF94 if gr else RETAINED_CHOICES
    else:
        ram = h.load(did).SPEC.ext_sl.ext_sram
        center = ram + prefs.CENTER
    for high in range(2):
        if panel:
            b.configure("M", "M", 0)
            b.replay("cancel", high)
        else:
            configure("M", "M", 0)
            replay("cancel", high, False)
        radio.clear()
        old = h._byte(u, center)
        if not it:
            h._put(u, ram + 0x13, cm4_v100.PERSIST_MAGIC)
        h._put(u, center, (old | 2) if it else 1)
        interrupt(u, irq, end)
        h._put(u, center, old)
        interrupt(u, irq, end)
        assert not radio, (did, gr, high, radio)
        if panel:
            assert not h._byte(u, b.preload)
            resumed = b.replay("late", 0, reset=False)
        else:
            if did in shutter.EXPIRE:
                assert not h._byte(u, hw.role + (0x16 if it else 0x15))
            resumed = replay("late", 0, False, reset=False)
        assert resumed["dispatch"] == 1 and resumed["frames"][-1] == "d519", (did, gr, high, resumed)
        radio.clear()


def run(did):
    m = h.load(did)
    for gr in (False, True) if did not in shutter.COMPACT else (False,):
        opts = common.normalize_options(
            m.DEVICE, {} if did in shutter.COMPACT else {"tx_gr_scroll": gr}
        )
        image = m.apply(h._original(did), 0xD789, options=opts)[0]
        switches(did, image, gr)
        if did in sync.IT30 and gr:
            import shoot

            print(json.dumps(shoot.verify_contact(image)), flush=True)
        rows = list(traces(did, image, gr=gr))
        assert len(rows) == 6
        print(json.dumps(rows), flush=True)


class Center(unittest.TestCase):
    def test_native(self):
        for did in (*HEAD, *sync.IT30):
            with self.subTest(device=did):
                h._original(did)
                subprocess.run(
                    [sys.executable, "-B", __file__, "--model", did],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--model"]:
        if not __debug__:
            raise RuntimeError("Run without -O")
        run(sys.argv[2])
    else:
        unittest.main()
