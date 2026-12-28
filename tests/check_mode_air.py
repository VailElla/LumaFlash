"""Cross-model image replay, CH18 / ID05, no physical radio.

Each TX capture comes from that image's native mode operation. Forward its
actual bytes at the narrowest available receive boundary. Work in isolated
processes because board fixtures bind their symbols at import time.
"""

from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]

import antireplay
import feature_catalog as catalog
import mode_link as link
from devices import load
from verify_panel_ui import _image

KEY = 0x5261
REGISTERS = (4, 5, 6, 8, 13, 14, 15, 19)
CARRIERS = (link.AR,) * 13 + (link.KEY,) * 12 + (link.OFF,) * 12
RECEIVERS = catalog.RX | catalog.MANUAL


def bind(profile):
    """Use a single public test profile instead of the suites' independent sample keys."""
    if profile in catalog.AVR | catalog.NUMERIC_X1T | catalog.G1_RELAY | {"ad600", "ad600m"}:
        import verify_avr_controls
        import verify_x1t_avr
        import verify_avr_mode

        verify_avr_controls.KEY = verify_x1t_avr.KEY = KEY
        verify_avr_mode.KEY = verify_avr_mode.X1_KEY = KEY
    elif profile in catalog.X1T:
        import verify_x1t_panel

        verify_x1t_panel.KEY = KEY
    elif profile in catalog.XPRO:
        import verify_xpro_panel

        verify_xpro_panel.KEY = KEY
    elif profile in catalog.IT30 | catalog.V100:
        directory = "it30pros/gr_scroll" if profile in catalog.IT30 else "v100s/gr_controls"
        sys.path.insert(0, str(ROOT / "devices" / directory))
        from targets import select_device

        select_device(profile)
        if profile in catalog.IT30:
            import mode_replay

            mode_replay.KEY = KEY


@lru_cache(maxsize=8)
def image(name):
    return _image(name)


def by_register(wire):
    return [
        (carrier, dict(zip(REGISTERS, regs, strict=True)), data)
        for carrier, (regs, data) in zip(CARRIERS, wire, strict=True)
    ]


def x3(name, goal):
    import verify_x3_modes as x

    pro = name in catalog.X3_PRO
    p = (x.Pro if pro else x.Small)(name, image(name))
    p.enable()
    p.select(goal)
    p.clear()
    registers = {}
    if pro:
        # A local selection can configure the carrier before the timed burst.
        # Keep that radio state while discarding its ordinary panel traffic.
        for addr, data in p.tx.radio_writes:
            if addr != 0x7F:
                registers.update(enumerate(data, addr & 63))
        p.tx.radio_writes.clear()
    p.run(p.base + 8)
    for i in range(15):
        x.put(p.u, x._clock(name), 120 + 5 * i, 4)
        p.run(p.base + 8)
    packets = p.packets()
    frames = []

    def save(data):
        assert packets[len(frames)] == data
        frames.append((CARRIERS[len(frames)], registers.copy(), data))

    if pro:
        for addr, data in p.tx.radio_writes:
            if addr == 0x7F:
                save(data)
            else:
                registers.update(enumerate(data, addr & 63))
    else:
        for kind, a, b in p.state["rf"]:
            if kind == "wreg":
                registers[a & 63] = b
            elif kind in ("send_short", "send_prop"):
                save(a)
    return frames


def capture(name, goal):
    if name in catalog.AVR | catalog.NUMERIC_X1T:
        from verify_avr_mode import Tx

        b = Tx(name)
        b.toggle()
        if goal:
            b.dial(goal)
        b.advance(36)
        return b.frames
    if name in catalog.X3 | catalog.X3_PRO:
        return x3(name, goal)
    if name in catalog.X2T | catalog.XPRO_II:
        from verify_button_link import Remote

        b = Remote(name)
        b.edit(b.last)
        if goal:
            b.key_edit(goal)
        b.advance(38)
        return b.frames_air
    if name in catalog.XPRO | catalog.X1T:
        from verify_pro_link import Sender
        from verify_rotary_link import Transmitter

        b = Sender(name) if name in catalog.XPRO else Transmitter(name)
        b.toggle()
        if goal:
            (b.rotate if name in catalog.XPRO else b.dial_mode)(goal)
        b.advance(36)
        return b.air
    if name in catalog.DOT | {"v860iin_g3"}:
        from verify_dot_link import Board

        b = Board(name)
        b.edit(b.last)
        if goal:
            b.edit(b.key, goal)
        b.advance(36)
        return b.radio_writes
    if name in catalog.COMPACT:
        from verify_segment_link import Board

        b = Board(name)
        b.edit_mode(b.last)
        if goal:
            b.edit_mode(b.key, goal)
        b.advance(36)
        return b.air
    if name in catalog.X5:
        from verify_dock_link import Host, Touch

        t = Touch(name, False, 0)
        t.tap(32, 12)
        b = Host(name, goal, t, channel=18)
        t.tap(251, 48)
        for n in range(110, 250, 10):
            b.poll(n)
        return by_register(b.wire)
    if name in catalog.IT30:
        from mode_replay import Radio, LINK, KEY_TILE

        b = Radio(image(name))
        b.switch(3)
        b.goto(LINK)
        b.menu_press()
        b.goto(KEY_TILE)
        for _ in range(goal):
            b.click()
        return by_register(b.send())
    from mode_touch_replay import Radio
    from families import cm4_v100 as v, mode_radio

    s = load(name).SPEC
    if name in catalog.V100:
        from settings import SettingsBoard

        t = SettingsBoard(image(name), role=3, mode=1)
        t.enter(True)
        t.wr(s.rf_cfg_base + 1, 17)
        b = Radio(name, image(name), KEY, channel=18, u=t.u)
        for offset in (4, 0, 1)[: goal + 1]:
            t.tap(210, t.show_row(t.key_row + offset), poll=False)
    else:
        from verify_panel_ui import _Compact

        t = _Compact(name, 3, image=image(name), manual=True)
        t.set(s.id_addr, 5)
        t.set(s.rf_cfg_base + 1, 17)
        t.open_menu()
        b = Radio(name, image(name), KEY, channel=18, u=t.uc)
        for offset in (mode_radio.ROW, 0x14, v.AR_OFF_ROW)[: goal + 1]:
            t.reveal(offset)
            t.tap(offset)
    return by_register(b.send(goal))


def sync(mode):
    return KEY ^ 5 if mode else 50024 // 6


def plain(mode, packet):
    if mode != link.AR:
        return packet
    result = antireplay.unpack_secure_frame(KEY, packet, channel=18, rf_id=5)
    assert result["ok"], "invalid 12-byte carrier"
    return result["payload4"]


def transmit(name):
    bind(name)
    output = []
    material = antireplay.derive_master_key_128(KEY, salt=link.DOMAIN)
    for goal in range(3):
        burst = capture(name, goal)
        assert tuple(m for m, _, _ in burst) == CARRIERS, (name, goal, len(burst))
        streams = [[], [], []]
        for m, reg, packet in burst:
            frequency = (93, 233, 216)
            if m == link.AR:
                frequency = antireplay.apply_cc2500_freq_offset(*frequency, KEY)
            wanted = (
                sync(m) >> 8,
                sync(m) & 255,
                12 if m == link.AR else 4,
                64 if m == link.AR else 0,
                *frequency,
            )
            assert tuple(reg.get(i) for i in REGISTERS[:7]) == wanted, (name, goal, m, reg)
            if 19 in reg:
                assert reg[19] == (66 if m == link.AR else 34), (name, m, reg[19])
            prop = plain(m, packet)
            assert link.fragment(prop), (name, m)
            streams[m].append(prop)
        assert streams[0] == streams[1] == streams[2][1:]
        assert streams[2][0] == streams[2][1]
        decoder = link.Decoder()
        for prop in streams[0]:
            decoder.feed(prop, material, 18, 5, 0)
        assert decoder.pending and decoder.pending.target == goal
        output.append(burst)
    return name, output


@lru_cache(maxsize=3)
def it30_boot(d, initial):
    # Booting LVGL takes far longer than processing all the packets. Snapshot
    # after the real initialization, before any request. The routine executes
    # out of read-only flash. Restore every other mapping and the CPU context.
    from mode_replay import Radio
    from unicorn import UC_PROT_EXEC, UC_PROT_READ

    board = Radio(image(d), receiver=True, start=initial)
    memory = []
    for lo, hi, _ in board.u.mem_regions():
        if lo == 0x08000000:
            board.u.mem_protect(lo, hi - lo + 1, UC_PROT_READ | UC_PROT_EXEC)
        else:
            memory.append((lo, bytes(board.u.mem_read(lo, hi - lo + 1))))
    return board, board.u.context_save(), memory, board.reg.copy()


def it30_receiver(d, initial):
    board, context, memory, registers = it30_boot(d, initial)
    board.u.context_restore(context)
    for lo, data in memory:
        board.u.mem_write(lo, data)
    board.reg = registers.copy()
    assert not board.rx_bytes and board.fifo is None and not board.wire
    return board


def replay(d, initial, goal, burst):
    """Every case starts with a clean CPU. Never set a goal on an RX."""
    if d in catalog.AVR | catalog.G1_RELAY | {"ad600", "ad600m"}:
        from verify_avr_mode import Rx

        b = Rx(d, initial)
        b.deliver(burst)
        assert b.r[b.flag] == initial and not b.writes
        b.advance(3)
        assert not b.frames and b.writes == ([b.slot] if initial != goal else [])
        return b.r[b.flag]
    if d in catalog.COMPACT:
        from verify_segment_link import Board

        b = Board(d)
        b.listen(initial)
        b.receive(burst)
        assert b.byte(b.mode) == initial
        b.advance(5)
        assert bool(b.store.events) == (initial != goal)
        return b.byte(b.mode)
    if d in catalog.DOT | {"v860iin_g3"}:
        from verify_dot_link import Board

        b = Board(d)
        b.listen(initial, 3 if b.g3 else 15)
        b.receive([(m, (r[4] << 8) | r[5], data) for m, r, data in burst])
        assert b.get(b.mode) == initial
        b.advance(2)
        assert bool(b.page.events) == (initial != goal)
        return b.get(b.mode)
    if d in catalog.TOUCH:
        preamble = all(19 in regs for _, regs, _ in burst)
        fields = REGISTERS if preamble else REGISTERS[:7]
        wire = [(tuple(regs[k] for k in fields), data) for _, regs, data in burst]
        if d in catalog.IT30:
            from mode_replay import MODE

            b = it30_receiver(d, initial)
            b.listen(wire, 10, preamble=preamble)
            assert b.byte(MODE) == initial
            b.poll(20)
            assert not b.wire
            return b.byte(MODE)
        if d in catalog.X5:
            from verify_dock_link import Host, get, cm

            b = Host(d, initial, channel=18)
            b.listen(wire, preamble=preamble)
            assert get(b.q.u, cm.EXT_RAM_KEY_MODE) == initial
            b.poll(100)
            assert not b.wire
            return get(b.q.u, cm.EXT_RAM_KEY_MODE)
        from mode_touch_replay import Radio

        b = Radio(d, image(d), KEY, channel=18, mode=initial)
        b.listen(wire, preamble=preamble)
        assert b.active() == initial
        b.poll(50)
        assert not b.wire
        return b.active()
    packets = [raw for m, _, raw in burst if m == initial]
    if d in catalog.RELAY:
        from verify_relay_link import Receiver

        b = Receiver(d, initial)
        assert b.regs[4] << 8 | b.regs[5] == sync(initial)
        for raw in packets:
            b.receive(raw)
        assert b.get(b.s.flag_addr) == initial
        b.idle()
        assert bool(b.writes) == (initial != goal)
        return b.get(b.s.flag_addr)
    if d == "ad100proii":
        from verify_ad100ii_radio import Radio

        b = Radio()
        b.set(0x9BD, 17)
        b.set(0x5A0, initial)
        for raw in packets:
            b.send(*raw, radio=1)
        assert b.get(0x5A0) == initial
        b.poll()
        assert not b.led and b.writes == int(initial != goal)
        return b.get(0x5A0)
    from verify_studio_link import ms

    if d in ms.FACES:
        from verify_studio_link import Board

        b = Board(d, initial)
        b.deliver(packets)
        assert b.byte(b.mode) == initial
        b.service()
        assert b.byte(b.synced) == goal
        return b.byte(b.mode)
    from verify_strobe_link import Head, R

    b = Head(d)
    b.set(R + b.b.mode, initial)
    b.apply()
    assert b.regs[4] << 8 | b.regs[5] == sync(initial)
    for raw in packets:
        b.packet = raw
        b.call(b.irq)
        assert b.packet is None
    assert b.get(b.b.mode) == initial
    b.idle()
    assert bool(b.writes) == (initial != goal)
    return b.get(b.b.mode)


def receive(job):
    d, programs = job
    bind(d)
    count = 0
    for tx, requests in programs.items():
        for target, frames in enumerate(requests):
            for start in range(3):
                try:
                    assert replay(d, start, target, frames) == target
                except Exception as exc:
                    raise AssertionError((tx, d, start, target)) from exc
                count += 1
    return d, count


def main():
    import multiprocessing

    if not __debug__:
        raise SystemExit("Enable assertions for native mode checks")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=4, choices=range(1, 17))
    cli.add_argument("--transmitter", nargs="+", choices=sorted(catalog.TX))
    cli.add_argument("--receiver", nargs="+", choices=sorted(RECEIVERS))
    args = cli.parse_args()
    senders = sorted(set(args.transmitter or catalog.TX))
    lamps = sorted(set(args.receiver or RECEIVERS))
    programs = {}
    totals = {}
    # One run per model, so all menu, symbol, calibration and cache state is private.
    with multiprocessing.get_context("spawn").Pool(args.jobs, maxtasksperchild=1) as pool:
        for tx, packets in pool.imap_unordered(transmit, senders):
            programs[tx] = packets
            print("TX", tx, 3 * len(CARRIERS), flush=True)
        limited = sorted(
            tx
            for tx, ops in programs.items()
            if not all(19 in r for group in ops for _, r, _ in group)
        )
        print("No preamble observation:", limited, flush=True)
        assert programs.keys() == set(senders)
        for rx, n in pool.imap_unordered(receive, ((d, programs) for d in lamps)):
            totals[rx] = n
            print("RX", rx, n, flush=True)
    assert totals.keys() == set(lamps) and set(totals.values()) == {9 * len(senders)}
    print(
        f"{len(senders)} transmitters × {len(lamps)} receivers, {sum(totals.values())} FIFO cases"
    )


if __name__ == "__main__":
    main()
