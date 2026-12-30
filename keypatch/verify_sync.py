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


def strobe_driver(u, start, emit, did, *, it):
    """Run the strobe, FIFO cleanup and preload flag clear. Only replace
    peripheral waits and the bus calls inside this specific driver.
    """
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_PC

    tail = 0x86 if it else 0x7C
    calls = (0x1E, 0x26, 0x34, 0x48, 0x4E, 0x54, 0x5E, 0x64, 0x6A, 0x74, 0x7C) if it else (
        0x14, 0x1C, 0x2C, 0x3E, 0x44, 0x4A, 0x54, 0x5A, 0x60, 0x6A, 0x72)
    assert u.mem_read(start + tail - 4, 6) == bytes.fromhex("0020887570bd" if it else "0020487570bd")

    def hardware(cpu, pc, size, _ctx):
        off = pc - start
        if off == 8:
            emit()
        elif off in calls:
            assert size == 4 and cpu.mem_read(pc + 1, 1)[0] & 0xF8 == 0xF0
            cpu.reg_write(UC_ARM_REG_PC, (pc + size) | 1)

    u.hook_add(UC_HOOK_CODE, hardware, begin=start, end=start + tail)
    from families.shutter import EXPIRE
    expire = EXPIRE[did]
    assert bytes(u.mem_read(expire + 4, 6)) == bytes.fromhex("887d10b10a78" if it else "487d10b10a78")

    def radio(cpu, pc, size, _ctx):
        # Keep the entire native cleanup path, including the terminal
        # decrement and GPIO. Elide only calls across the SPI boundary.
        if size == 4 and cpu.mem_read(pc + 1, 1)[0] & 0xF8 == 0xF0 and cpu.mem_read(pc + 3, 1)[0] & 0xD0 == 0xD0:
            cpu.reg_write(UC_ARM_REG_PC, (pc + size) | 1)

    u.hook_add(UC_HOOK_CODE, radio, begin=expire, end=expire + (0x9C if it else 0x98))


def it30(did, image, *, compact=False, run_head=False):
    sys.path.insert(0, str(ROOT / "devices/it30pros/gr_scroll"))
    import targets
    targets.select_device(did)
    import shoot as s
    import lvgl

    hw = s.hw
    digital = hw.digital or 0x0800DB1C

    class Controller(s.Camera):
        def hardware(self, cpu, pc, *args):
            if run_head and pc == hw.local_m:
                return
            if pc == digital:
                self.local.append(pc)
                return  # keep the digital dispatcher, including short command selection
            return super().hardware(cpu, pc, *args)

    c = Controller(image)
    u = c.u
    # Some HSS paths fire a preloaded strobe instead of writing a second FIFO.
    strobe = {"n": 0x08022740, "f": 0x08022FE4, "o": 0x08022DDC, "l": 0x08022B68}.get(did[-1])
    if strobe:
        strobe_driver(u, strobe, lambda: c.frames.append(b"\xd5"), did, it=True)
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
            c.byte(0x2001FF9C, s.LINEAR if linear else 0)
            for i, mode in enumerate((a, b, "OFF", "OFF")[:hw.slots]):
                c.byte(hw.mode + hw.first + i, ("TTL", "M", "OFF").index(mode))
                c.byte(hw.enabled + hw.first + i, int(mode != "OFF"))
                c.byte(hw.metered + 6 * (hw.first + i - 1), 0x80 if mode == "TTL" else 0)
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

    def replay(phase, high, ttl, *, duplicate=False, ready=1, gain=None, reset=True, release=False, before_edge=None, decoded=None):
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
            if before_edge:
                before_edge()
            seen["before"] = len(c.frames)
            c.byte(s.READY, ready)
            interrupt(u, hw.interrupt, lvgl.STOP)
            seen["edge"] = len(c.frames)
            if duplicate:
                interrupt(u, hw.interrupt, lvgl.STOP)
            if release:
                c.byte(0x40020011, 4)
        armed, pc = interleave(u, s.SPI, (sum(body) + 1) & 255, stack=hw.stack, end=lvgl.STOP,
                                arm=s.SHOT, send=hw.send, phase=phase, edge=edge, decoded=decoded)
        if duplicate:
            interrupt(u, hw.interrupt, lvgl.STOP)
        c.byte(0x40020011, 0)
        c.byte(s.READY, 1)
        frames = c.result()
        seen.update(shot=armed, at=hex(pc), dispatch=c.local.count(digital),
                    local=[hex(k) for k in c.local if k != digital],
                    tcm=list(u.mem_read(0x2001FE0E if compact else s.STATE + 53, 5)), frames=[f.hex() for f in frames])
        return seen

    return configure, replay, c


V100 = tuple("v100" + m for m in "scnfo")


def v100(did, image, *, compact=False):
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
    sys.path.insert(0, str(ROOT / "devices/v100s/gr_controls"))
    import targets
    targets.select_device(did)
    import metering as m
    import lighting as lamps
    import lvgl

    hw = m.hw
    index = V100.index(did)
    q = m.Board(image)
    u = q.u
    m.setup(q)
    if not compact:
        lamps.toggle(q, 0)
        lamps.toggle(q, 2)
    irq = q.rd(lvgl.BASE + 0xE0) & ~1
    q.wr(0x40013C14, 0x1000, 4)
    q.wr(0x40013C00, 0x1000, 4)
    q.wr(0x40020410, 0, 4)
    q.wr(hw.flash_state - 6, 1)
    u.hook_add(UC_HOOK_MEM_READ, lambda _cpu, _acc, addr, *_: q.wr(addr, 0x10001, 4),
               begin=0xE000E010, end=0xE000E010)
    wait = (0x8024FB4, 0x8024DDC, 0x80245FC, 0x8024F34, 0x802440C)[index]
    fast = hw.strobe
    digital = (0x800B588, 0x800AB84, 0x800AC6C, 0x800B1EC, 0x800AD24)[index]
    calls = []

    def capture(cpu, pc, *_args):
        if pc == digital:
            calls.append(pc)
            return
        if pc == hw.short_send:
            q.rf.append(f"d5{cpu.reg_read(UC_ARM_REG_R0):02x}")
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    if fast:
        strobe_driver(u, fast, lambda: q.rf.append("d5"), did, it=False)
    for addr in (wait, hw.short_send, digital):
        if addr:
            u.hook_add(UC_HOOK_CODE, capture, begin=addr, end=addr)
    initial = (bytes(u.mem_read(0x20000000, 0x4000)), bytes(u.mem_read(0x1000FB00, 0x500)))
    saved = slots = None

    def restore(state):
        u.mem_write(0x20000000, state[0])
        u.mem_write(0x1000FB00, state[1])

    def configure(a, b, linear):
        nonlocal saved, slots
        restore(initial)
        modes = [("TTL", "M", "OFF").index(v) for v in (a, b)] + [2, 2, 2]
        slots = {i: i for i, v in enumerate(modes) if v == m.TTL}
        m.configure(q, modes, [0] * 5, overlay=not compact)
        q.wr(m.DIRECT, 2 * linear)
        if hw.first_row:
            q.wr(hw.flag_first, 0)  # sender's own head muted
        saved = (bytes(u.mem_read(0x20000000, 0x4000)), bytes(u.mem_read(0x1000FB00, 0x500)))

    def replay(phase, high, ttl, *, duplicate=False, ready=1, gain=None, reset=True, release=False, before_edge=None, decoded=None):
        if reset:
            restore(saved)
        q.wr(hw.flash_state, 0)
        if ttl:
            if did == "v100s":
                m.receive(q, [0xB2, 0x50, 37 | (high << 7)])
            else:
                m.preflash(q, slots)
        calls.clear()
        q.rf.clear()
        body = [0xB6, high, 12, 16, *(gain or m.READINGS), 69]
        for value in body:
            q.call(hw.parser, value)
        assert not q.rf
        seen = {}

        def edge():
            if before_edge:
                before_edge()
            seen["before"] = len(q.rf)
            q.wr(hw.flash_state - 6, ready)
            q.wr(0x40013C14, 0x1000, 4)
            interrupt(u, irq, lvgl.STOP)
            seen["edge"] = len(q.rf)
            if duplicate:
                interrupt(u, irq, lvgl.STOP)
            if release:
                q.wr(0x40020410, 0x1000, 4)

        armed, pc = interleave(u, hw.parser, (sum(body) + 1) & 255, stack=q.sp, end=lvgl.STOP,
                                arm=hw.flash_state, send=hw.send, phase=phase, edge=edge, decoded=decoded)
        if duplicate:
            interrupt(u, irq, lvgl.STOP)
        q.wr(0x40020410, 0, 4)
        q.wr(hw.flash_state - 6, 1)
        seen.update(shot=armed, at=hex(pc), dispatch=len(calls), local=[],
                    tcm=list(u.mem_read(0x1000FD8E if compact else lamps.SAMPLE, 5)), frames=list(q.rf))
        return seen

    return configure, replay, q


def matrix(did, image, *, compact=False, guards=False):
    factory = it30 if did in IT30 else v100
    configure, replay, board = factory(did, image, compact=compact)
    layers = (0, 1)
    for a, b, linear in itertools.product(("M", "TTL"), ("M", "TTL", "OFF"), layers):
        configure(a, b, linear)
        for high in (0, 1):
            for phase in ("late", "first", "armed", "last"):
                try:
                    data = replay(phase, high, "TTL" in (a, b), duplicate=True)
                except Exception as exc:
                    raise AssertionError((did, a, b, linear, high, phase)) from exc
                yield dict(device=did, A=a, B=b, linear=linear, high=high, phase=phase, **data)


    if guards and did.endswith(("o", "c")):
        for linear in layers:
            configure("TTL", "OFF", linear)
            for code in (42, 8, 24):
                result = replay("late", 0, True, duplicate=True, decoded=code)
                assert result["shot"] == 10, result
                assert result["dispatch"] == int(code == 42), result
                assert ("d519" in result["frames"]) == (code == 42), result
                if code == 42:
                    check_meter(dict(device=did, A="TTL", B="OFF", high=0, linear=linear, **result))
            if did.endswith("o"):
                assert not replay("late", 1, True, decoded=42)["dispatch"]

    if guards:
        from targets import hw

        def change_channel():
            h._put(board.u, hw.channel, h._byte(board.u, hw.channel) ^ 1)

        configure("M", "TTL", 0)
        for high in (0, 1):
            typical = replay("late", high, True)
            short = replay("armed", high, True, release=True)
            assert typical["frames"] == short["frames"] and short["dispatch"] == 1, (did, typical, short)
            for phase in ("first", "armed", "last", "late"):
                for ready in (0, 2):
                    missed = replay(phase, high, True, ready=ready, duplicate=True)
                    assert not missed["dispatch"] and not any(f.startswith("d5") for f in missed["frames"]), missed
                    from families.shutter import EXPIRE
                    if did in EXPIRE:
                        assert not h._byte(board.u, hw.role + (0x16 if did in IT30 else 0x15)), (did, phase)
                changed = replay(phase, high, True, before_edge=change_channel)
                assert not changed["dispatch"] and not any(f.startswith("d5") for f in changed["frames"]), changed
            cancelled = replay("cancel", high, True)
            assert not cancelled["dispatch"] and not any(f.startswith("d5") for f in cancelled["frames"])
            again = replay("first", high, True, reset=False)
            assert again["frames"] == typical["frames"], (did, again, typical)
            # A half-press release, damaged next packet or preflash must
            # never turn an older, unconsumed main into a new exposure.
            import lvgl
            for op, valid in ((0xB7, True), (0xB6, False), (0xB2, True)):
                replay("cancel", high, True)
                parser = hw.spi if did in IT30 else hw.parser
                irq = hw.interrupt if did in IT30 else board.rd(lvgl.BASE + 0xE0) & ~1
                index = 0x19 - (did == "v100c")
                board.call(parser, op)
                size = h._byte(board.u, hw.shoe + index + 1)
                assert 1 < size <= 25
                for byte in [0] * (size - 2) + [op + valid]:
                    board.call(parser, byte)
                frames = board.frames if did in IT30 else board.rf
                frames.clear()
                interrupt(board.u, irq, lvgl.STOP)
                assert all((f.hex() if isinstance(f, bytes) else f) not in ("d519", "d5") for f in frames), (
                    did, op, frames)
                frames.clear()

        # Reuse the same board, including its radio FIFO, pending flags and
        # per-group readings. Never reset RAM between these boundaries.
        for linear in layers:
            configure("TTL", "TTL", linear)
            initial = replay("first", 0, True)
            cancelled = replay("cancel", 1, True, reset=False)
            rejected = replay("first", 1, True, reset=False, ready=0)
            for step in (cancelled, rejected):
                assert step["dispatch"] == 0 and step["tcm"] == initial["tcm"], (did, initial, step)
            recovered = replay("late", 0, True, reset=False)
            assert recovered["frames"][-1] == MAIN.hex(), (did, recovered)
            high = replay("late", 1, True, reset=False)
            normal = replay("late", 0, True, reset=False)
            assert normal["frames"][-1] == MAIN.hex(), (did, high, normal)
            for high_sync, step in ((0, initial), (0, recovered), (1, high), (0, normal)):
                check_meter(dict(device=did, A="TTL", B="TTL", high=high_sync, linear=linear, **step))


def check_meter(row):
    from exposure import Target, b9_ev_it30, choose_measurement

    packets = [bytes.fromhex(f) for f in row["frames"]]
    expected = [0] * 5
    for i, g in enumerate("AB"):
        if row[g] != "TTL":
            continue
        key, value = choose_measurement(packets, address=10 + i, standard_only=False)
        if key == 0xE5:
            command = Target.linear(value)
        else:
            reading = b9_ev_it30(value, row["device"][-1].upper(), bool(row["high"]))
            command = Target.metered(reading, 0, included=True, source="B9")
        expected[i] = command.manual() + 1
    assert row["tcm"] == expected, (row, expected)


def check_order(rows, *, compare=("frames", "tcm", "local")):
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
        for field in compare:
            assert row[field] == baseline[key][field], (row, baseline[key])
        for group in "AB":
            measurements = [frame[4:6] for frame in frames if frame.startswith("a90" + group.lower())
                            and frame[4:6] in ("b9", "e5")]
            expected = (["b9", "e5"] if row["linear"] else ["b9"]) if row[group] == "TTL" else []
            assert measurements == expected, (row, expected)

        assert row["shot"] == (26 if row["high"] else 10), row


def receiver_rows(rows, image):
    """Replay each distinct RF schedule at the light. Do not pad a D5 strobe
    into a packet to compensate for a mismatched receiver packet length.
    """
    from exposure import choose_measurement
    from families import proii_rx

    for r in rows:
        if r["phase"] != "armed":
            continue
        packets = [bytes.fromhex(f) for f in r["frames"]]
        profile = {"s": 3, "c": 1, "n": 2, "f": 5, "o": 4, "l": 7}[r["device"][-1]]
        for g, address in zip("AB", (10, 11)):
            # ONE assumes the prior setting has already reached the lamp.
            # Preserve the actual OFF sentinel when B1 only refreshes M.
            off = r[g] == "OFF"
            ttl = r[g] == "TTL"
            for standard in (False, True):
                rx = h._Receiver(image, ttl=ttl, group=address, brand_id=profile,
                                 power=255 if off else 30, trace_hss=bool(r["high"]),
                                 trace_regular=not r["high"])
                if standard:
                    h._put(rx.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
                for p in packets[:-1]:
                    assert rx.feed(p) is None, (r, g, standard, p)
                value = choose_measurement(packets, address=address, standard_only=standard)
                assert (value is not None) == ttl and (not ttl or value[1] == rx.state()[4]), (r, g, value, rx.state())
                length = rx.length
                assert length == (1 if packets[-1] == b"\xd5" else 4), (r, g, standard, length)
                width = int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little")
                assert (rx.state()[1] & 3) == int(not ttl), (r, g, rx.state())
                expected = None if off else "HSS" if r["high"] else "REG"
                assert rx.feed(packets[-1]) == expected, (r, g, rx.state())
                assert rx.branches == ([] if off else [expected]), (r, g, rx.state())
                if not off:
                    assert len(rx.calls) == 1, (r, g, rx.calls)
                if r["high"]:
                    assert rx.enabled == ([] if off else [1, 0]), (r, g, rx.enabled)
                    assert off or (rx.compares and all(rx.compares))
                else:
                    assert rx.gates == ([] if off else [True,False]), (r, g, rx.gates)
                    if ttl:
                        assert width > 0
                if off:
                    assert h._byte(rx.u, h.ad.RAM_M_POWER)==255
                yield dict(device=r["device"], A=r["A"], B=r["B"], linear=r["linear"], high=r["high"],
                           group=g, standard_only=standard, source=value, length=length, trigger=expected,
                           output=rx.compares[:2] if r["high"] else width if ttl else None)


def check_receivers(rows):
    image = h.ad.apply(h._original("ad200proii_mask"), 0xD789)[0]
    for result in receiver_rows(rows, image):
        if result["source"]:
            linear = result["linear"] and not result["standard_only"]
            assert result["source"][0] == (0xE5 if linear else 0xB9), result
        yield result


def run(did, *, path=None, compact=False):
    import common
    m = h.load(did)
    if path:
        image = Path(path).read_bytes()
    else:
        opts = common.normalize_options(m.DEVICE, {"tx_gr_scroll": not compact})
        image = m.apply(h._original(did), 0xD789, options=opts)[0]
    rows = list(matrix(did, image, compact=compact, guards=not path))
    if path:
        print(json.dumps(rows, indent=2))
    else:
        check_order(rows)
        for row in rows:
            check_meter(row)
        receivers = list(check_receivers(rows))
        print(did, "compact" if compact else "Gr", len(rows), "interrupt schedules,", len(receivers), "receiver traces")


class Sync(unittest.TestCase):
    def test_shutter_order(self):
        for did in (*IT30, *V100):
            h._original(did)
            with self.subTest(device=did):
                subprocess.run([sys.executable, "-B", __file__, "--model", did], check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--model"]:
        if not __debug__:
            raise RuntimeError("Run without -O")
        run(sys.argv[2], path=sys.argv[3] if len(sys.argv) > 3 else None)
        if len(sys.argv) == 3:
            run(sys.argv[2], compact=True)
    else:
        unittest.main()
