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


def matrix(did, image, *, protocols=(0, 1)):
    for a, b, linear, high in product(("M", "TTL"), ("M", "TTL", "OFF"), protocols, range(2)):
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


def receivers(rows, image):
    """Exercise the complete RX path with the first native copy, including
    closed groups. This family has no B9 fallback in linear mode. A light
    forced to standard cannot participate in such a TTL exposure.
    """
    from exposure import choose_measurement
    from families import proii_rx

    for row in rows:
        if row["phase"] != "first":
            continue
        d, linear, hs = row["device"], row["linear"], row["high"]
        profile = h.PRO[d][0] if d in h.PRO else {
            "x3s": 3, "x3c": 1, "x3n": 2, "x3f": 4, "x3o": 5, "x3l": 7
        }[d]
        packets = [bytes.fromhex(f) for f in row["frames"]]
        edge = packets.index(bytes.fromhex("a950b402")) + 1
        for address, name in enumerate("AB", 10):
            for standard in (False, True):
                mode = row[name]
                rx = h._Receiver(image, ttl=True, group=address, brand_id=profile, trace_hss=bool(hs),
                                 trace_regular=not hs)
                if standard:
                    h._put(rx.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
                for packet in packets[:edge]:
                    assert rx.feed(packet) is None
                selected = choose_measurement(packets, address=address, standard_only=standard)
                no_energy = mode == "TTL" and linear and standard
                if no_energy:
                    assert selected is None and rx.state()[4] == 0
                elif mode == "TTL":
                    assert selected and selected[1] == rx.state()[4], (row, name, selected, rx.state())
                elif mode == "M":
                    assert h._byte(rx.u, h.ad.RAM_M_POWER) == 33
                length = rx.length
                first_byte = hs and not linear and d in ("x3o", "x3proo")
                command = packets[edge]
                assert length == (1 if first_byte or command == b"\xd5" else 4), (row, length)
                before = len(rx.reads)
                actual = rx.feed(command)
                reads = rx.reads[before:]
                # O sends the full D5 19. The fast handler sees only
                # its first byte. Do not shorten it in the fixture.
                assert reads == [length], (row, reads)
                if first_byte:
                    assert command == b"\xd5\x19"
                expected = None if mode == "OFF" or no_energy else ("HSS" if hs else "REG")
                assert actual == expected and len(rx.branches) == int(expected is not None)
                # Deliver every repeated copy to the CPU. This includes the
                # pessimistic case where both survive the RF FIFO cleanup.
                for copy in packets[edge+1:]:
                    assert rx.feed(copy) is None, (row, name, copy)
                if not hs:
                    assert rx.gates == ([True, False] if expected else []), (row, name, rx.gates)
                if hs and expected:
                    assert rx.enabled == [1, 0] and rx.compares and all(rx.compares)
                yield dict(device=d, A=row["A"], B=row["B"], group=name, high=hs, linear=linear,
                           standard_only=standard, measurement=selected, command=command.hex(),
                           length=length, reads=reads, trigger=actual, timer=rx.compares[:2] if hs else None,
                           copies=len(packets)-edge, regular=rx.gates, widths=rx.widths)


def busy_flag(r):
    if r.tx:
        return 0x20000F22 if r.d == "x3proo" else 0x20000F1E
    return 0x20000022


def preflash_frame(did):
    return bytes.fromhex("b15002" if did in ("x3pron", "x3n", "x3c", "x3pro") else "b2500003")


def guards(did, image, *, protocols=(0, 1)):
    for linear in protocols:
        r = setup(did, image, linear, ("TTL", "TTL"))
        busy = busy_flag(r)
        channel = r.s.settings if r.tx else r.s.channel_ram
        preload = r.tx.native.prearm_flag_ram if r.tx else r.s.prearm_flag_ram
        normal, fast = (camera_frame(r, high) for high in (0, 1))
        initial = replay(r, normal, "late")
        assert initial["mask"] == 3
        def completed():
            return bytes(r.u.mem_read(r.cache, 15 if r.tx else 14))

        last = completed()
        # Exercise the real preflash and its separate input edge. It may
        # use B4=1, never a main D5 or a new conversion reading.
        r.feed(preflash_frame(did))
        if r.tx:
            r.tx.fire()
        else:
            r.call(r.fire, 0)
        assert r.raw[-1] == bytes.fromhex("a950b401") and last == completed(), (did, r.raw)
        for phase in ("first", "start", "last", "late"):
            for address in (busy, channel):
                saved = h._byte(r.u, address)
                failed = replay(r, fast, phase, change=lambda r: h._put(r.u, address, saved ^ 1))
                h._put(r.u, address, saved)
                assert not failed["dispatch"] and last == completed(), (did, phase, failed)
                assert replay(r, normal, "first")["frames"] == initial["frames"]
        for cancel in (bytes((0xB7, 0, 0xB8)), fast[:-1] + bytes((fast[-1] ^ 1,))):
            pending = replay(r, fast, "cancel")
            assert not pending["dispatch"] and last == completed()
            r.feed(cancel)
            r.raw.clear()
            if r.tx:
                r.tx.fire()
            else:
                r.call(r.fire, 0)
            assert not r.raw and not h._byte(r.u, preload) and last == completed(), (did, cancel, r.raw)
            assert replay(r, normal, "late")["frames"] == initial["frames"]

        # A alone fires an HSS main. The last B reading is still a
        # normal-sync shot. A new context must not relabel it as HSS.
        second = r.tx.native.g_groups + 10 if r.tx else r.s.grp_ram + 6
        h._put(r.u, second, 0)
        changed = replay(r, camera_frame(r, 1, b="M"), "start")
        assert changed["mask"] == 3 and changed["values"][1] == initial["values"][1], changed
        assert h._byte(r.u, r.cache + (13 if r.tx else 11)) == 1
        h._put(r.u, second, 1)
        h._put(r.u, channel + 1, h._byte(r.u, channel + 1) ^ 1)
        h._put(r.u, second - (10 if r.tx else 6), 0)
        # Only B receives a measurement from the new radio pair.
        moved = replay(r, camera_frame(r, 0, a="M"), "last")
        assert moved["mask"] == 2, moved


class TriggerSync(unittest.TestCase):
    def test_preset_replaces_several_active_rows(self):
        from families import shoot_x3

        # These two valid power banks gave the same 32-bit summary.
        # Check the actual edge as well as the immediately following
        # shot so a rejected preset change cannot block the new bank.
        for did in h.MODELS:
            image = _image(did)
            for linear, high, phase in product((0, 1), (0, 1), ("first", "late")):
                with self.subTest(device=did, linear=linear, high=high, phase=phase):
                    r = setup(did, image, linear, ("M", "M", "M"))
                    base = shoot_x3._config(r.s)[3]
                    stride = 10 if r.tx else 6
                    if r.tx:
                        h._put(r.u, r.tx.native.g_sys_cfg + 11, 0)
                    if did == "x3n":
                        h._put(r.u, 0x200000AB, 0)

                    def levels(cam, values=(1, 5, 0), start=base, step=stride):
                        for i, power in enumerate(values):
                            h._put(cam.u, start + step * i + 1, power)

                    levels(r, (0, 77, 97))
                    frame = camera_frame(r, high, "M", "M")
                    self.assertFalse(replay(r, frame, phase, change=levels)["dispatch"])
                    self.assertEqual(len(replay(r, frame, "late")["dispatch"]), 1)

    def test_table_edits_while_an_edge_is_pending(self):
        from families import shoot_x3

        for did in h.MODELS:
            image = _image(did)
            for linear, high, phase in product((0, 1), (0, 1), ("first", "late")):
                r = setup(did, image, linear, ("TTL", "M"))
                frame = camera_frame(r, high, "TTL", "M")
                base = shoot_x3._config(r.s)[3]
                stride = 10 if r.tx else 6
                fields = {
                    "mode": (base, 0), "disable": (base + 3, 0x80),
                    "manual": (base + stride + 1, 56), "fec": (base + 2, 41),
                    "lamp": (base + 4, 177),
                }
                if did == "x3n":
                    fields["three groups"] = (0x200000AB, 1)
                for name, (address, value) in fields.items():
                    with self.subTest(device=did, linear=linear, high=high, phase=phase, field=name):
                        saved = h._byte(r.u, address)
                        self.assertNotEqual(saved, value)

                        def edit(cam, field=address, next_value=value):
                            h._put(cam.u, field, next_value)

                        row = replay(r, frame, phase, change=edit)
                        h._put(r.u, address, saved)
                        # The compact radio can preload a D5 without
                        # strobing it. Judge dispatch, not just FIFO data.
                        self.assertEqual(len(row["dispatch"]), int(name == "lamp"))
                        if name != "lamp":
                            self.assertNotIn("d519", row["frames"])
                            self.assertFalse(r.prepared if not r.tx else r.tx.pending)
                        if not r.tx:
                            r.prepared = 0
                self.assertEqual(len(replay(r, frame, "late")["dispatch"]), 1)

    def test_interrupts(self):
        for did in h.MODELS:
            with self.subTest(device=did):
                image = _image(did)
                rows = list(matrix(did, image))
                check(rows)
                self.assertEqual(len(list(receivers(rows, _image("ad200proii_mask")))), 96)
                guards(did, image)


if __name__ == "__main__":
    unittest.main()
