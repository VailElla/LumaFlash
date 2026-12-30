"""Native RF main, TIM6 and GPIO. Timer counts are not photometry."""

import unittest
from itertools import product

import verify_hss as h
from unicorn.arm_const import UC_ARM_REG_PC as PC
from verify_panel_ui import _image

R = 0x20000000
TIM6 = 0x40001000


class Train:
    def __init__(self, image, group=10, ready=1, rx=None):
        self.r = rx or h._Receiver(image, group=group, ready=ready, trace_regular=True)
        self.u = u = self.r.u
        u.mem_map(0xE000E000, 0x1000)
        # Native handle used by the stop command before the first start.
        u.mem_write(R + 0x924, (R + 0xE300).to_bytes(4, "little"))
        self.irq = self.read(h.ad.DEVICE["base"] + 4 * (16 + 54)) & ~1

    def read(self, a, n=4):
        return int.from_bytes(self.u.mem_read(a, n), "little")

    def feed(self, *frames):
        for f in frames:
            self.r.feed(bytes.fromhex(f) if isinstance(f, str) else f)

    def calculate(self):
        h.ad._call(self.u, self.r.end, 0x0800FD80)
        assert self.u.reg_read(PC) == self.r.end

    def prepare(self, times, hz, level=45):
        self.feed(
            "a950b300",
            "a950c003",
            "a950b102",
            f"a90abd{level:02x}",
            "a90bbdff",
            f"a950be{times:02x}",
            f"a950bf{hz:02x}",
            "a950b402",
        )
        self.calculate()

    def step(self):
        if not self.read(TIM6) & 1:
            return False
        self.u.mem_write(TIM6 + 16, (1).to_bytes(4, "little"))
        h.ad._call(self.u, self.r.end, self.irq)
        assert self.u.reg_read(PC) == self.r.end
        return True

    def finish(self):
        for _ in range(91):
            if not self.step():
                break
        else:
            raise AssertionError("missing timer stop")
        assert self.r.gates == [True, False] * len(self.r.widths)
        assert all(self.r.widths)
        return self.r.widths[:]

    def result(self):
        widths = self.finish()
        return dict(
            times=self.read(R + 6, 1),
            hz=self.read(R + 7, 1),
            level=self.read(R + 17, 1),
            prescaler=self.read(TIM6 + 40) + 1,
            period=self.read(TIM6 + 44) + 1,
            widths=widths,
        )


# Two real receiver instances survive the hand-off between controllers.
# Measure only new GPIO pulses. The second copy of the trigger is intentional.
class Pair:
    def __init__(self, image):
        self.units = [Train(image, address) for address in (10, 11)]

    def play(self, frames, *, extra=True, interval_ms=0, release_ticks=0):
        traces = []
        main = next((i for i, f in enumerate(frames) if f in ("d519", "d509")), None)
        for lamp in self.units:
            if interval_ms:
                from verify_trigger_contact import advance

                advance(lamp.r, interval_ms)
            start = len(lamp.r.widths)
            if main is not None:
                lamp.feed(*frames[:main])
                lamp.calculate()
                lamp.feed(frames[main])
                if extra:
                    lamp.feed(frames[main])
                for frame in frames[main + 1 :]:
                    if frame == "d521":
                        # The fixture controls the input's hold time in
                        # complete timer intervals after the initial edge.
                        for _ in range(release_ticks):
                            if not lamp.step():
                                break
                    lamp.feed(frame)
            trace = lamp.result()
            trace["widths"] = trace["widths"][start:]
            traces.append(trace)
        return traces


def replay(lamp, frames, owner):
    """Feed a complete hold to the logical receiver, including RF copies."""
    from verify_settings import protocol

    before = lamp.flash_count
    detail = {}
    for seq, raw in enumerate(frames):
        result = lamp.on_rf_receive(
            dict(
                payload_hex=raw,
                tx_node_id=owner,
                tx_label=owner,
                sync_hex="",
                seq=seq,
                decoded=protocol.decode_frame(raw),
            )
        )
        if result["effect"] == "flash":
            detail = result["detail"]
    return lamp.flash_count - before, detail


def check_pair(row, count=None, *, first_power=45):
    owner = row["owner"]
    n, hz, power = (3, 9, 60) if owner else (5, 7, first_power)
    if count is not None:
        n = count
    lamp, off = row["lamps"][owner], row["lamps"][1 - owner]
    assert not off["widths"] and lamp["level"] == power, row
    assert lamp["times"] == len(lamp["widths"]) == n and lamp["hz"] == hz, row
    assert len(set(lamp["widths"])) == 1, row
    if n > 1:
        assert lamp["period"] == 50000 // hz and lamp["prescaler"] == 1680, row
    if count is None:
        # ALL refreshes the full bank. The separate duration fixture
        # can start from a previously set ONE bank without a refresh.
        from verify_settings import node

        for i, group in enumerate("AB"):
            receiver = node("ad200proii_mask", group=group, mode="M", key_enabled=False)
            pulses, report = replay(receiver, row["frames"], f"master-{owner}")
            assert pulses == len(row["lamps"][i]["widths"]), (group, report, row)
            if pulses:
                assert (report["level"], report["hz"]) == (power, hz), row


def traces(image):
    for n, hz, p, copies in product((1, 2, 5, 9), (1, 7, 20, 99), (40, 60, 80), (1, 3)):
        unit = Train(image)
        unit.prepare(n, hz, p)
        assert not unit.r.gates
        unit.feed(*(["d519"] * copies))
        yield dict(requested=n, frequency=hz, power=p, copies=copies, **unit.result())


def check(rows):
    assert len(rows) == 96
    for r in rows:
        assert r["times"] == r["requested"] == len(r["widths"]), r
        assert r["hz"] == r["frequency"] and r["level"] == r["power"], r
        assert len(set(r["widths"])) == 1, r
        if r["times"] > 1:
            assert r["prescaler"] == 1680 and r["period"] == 50000 // r["hz"], r


class Multi(unittest.TestCase):
    def test_failed_output_does_not_save_a_one_level(self):
        from verify_settings import node

        full = ["a950b300", "a950b102", "a90abd28", "a950be05", "a950bf07", "a90ab402", "d519"]
        timing = ["a950b300", "a950be02", "a950bf07", "a90ab402", "d519"]
        for ready, protected in ((False, False), (True, True), (True, False)):
            model = node("ad200proii_mask", group="A", mode="M")
            model.head_ready, model.protected = ready, protected
            self.assertEqual(replay(model, full, "one")[0], 5 if ready and not protected else 0)
            model.head_ready, model.protected = True, False
            self.assertEqual(replay(model, timing, "one")[0], 2 if ready and not protected else 0)

    def test_directed_one_reuses_only_the_same_successful_level(self):
        from exposure import MultiWindow

        a, b, anonymous = ("a", 0), ("b", 0), (None, None)
        for first, second, extra, expected in (
            (a, a, (), (40, 2, 7)),
            (a, a, (0xB102, 0xBD32), (50, 2, 7)),
            (a, a, (0xB102,), None),
            (a, a, (0xB102, 0xBDFF), None),
            (a, b, (), None),
            (anonymous, anonymous, (), None),
        ):
            w = MultiWindow()

            def send(owner, *words):
                for word in words:
                    w.feed(word >> 8, word & 255, owner=owner,
                           broadcast=word >> 8 not in (0xB4, 0xBD), now_ms=0)

            send(first, 0xB300, 0xB102, 0xBD28, 0xBE05, 0xBF07, 0xB402)
            self.assertEqual(w.take(first, now_ms=0), (40, 5, 7))
            send(second, 0xB300, 0xBE02, 0xBF07, 0xB402, *extra)
            self.assertEqual(w.take(second, now_ms=0), expected)
            self.assertIsNone(w.take(second, now_ms=0))
            w.clear()
            send(second, 0xB300, 0xBE02, 0xBF07, 0xB402)
            self.assertIsNone(w.take(second, now_ms=0))

    def test_native_directed_timing_needs_a_complete_previous_bank(self):
        image = _image("ad200proii_mask")
        timing = ["a950b300", "a950be02", "a950bf07", "a90ab402", "d519", "d519"]
        full = ["a950b300", "a950b102", "a90abd28", "a950be05", "a950bf07", "a90ab402", "d519"]
        pair = Pair(image)

        def pulses(frames):
            return len(pair.play(frames, extra=False, interval_ms=1000)[0]["widths"])

        self.assertEqual(pulses(full), 5)
        self.assertEqual(pulses(timing), 2)
        self.assertEqual(pulses([p for p in full if p != "a950be05"]), 0)
        self.assertEqual(pulses(timing), 0)
        self.assertEqual(pulses(full), 5)

    def test_preparation_lifetime(self):
        from exposure import MultiWindow

        a, b = ("a", 0), ("b", 1)
        bank = (0xB102, 0xB408, 0xBD28, 0xBE05, 0xBF07)

        def feed(w, *words, owner=a, now=0xFFFFFFF0):
            for word in words:
                w.feed(word >> 8, word & 255, owner=owner, broadcast=True, now_ms=now)

        w = MultiWindow()
        # X1T C repeats the profile after B3. It refreshes only BE,
        # so discarding the bank on C0 alone would lose BD and BF.
        feed(w, 0xC001, 0xB102, 0xBE05, 0xBF07, 0xBD28, 0xB300,
             0xB600, 0xC001, 0xBE02, 0xB402, 0xB402)
        self.assertEqual(w.take(a, now_ms=0), (40, 2, 7))
        for terminal in (0xB400, 0xB401, 0xB403, 0xB101, 0xB301, 0xB300):
            feed(w, *bank, 0xB300, terminal, 0xB402)
            self.assertIsNone(w.take(a, now_ms=0))
        for at in (234, 235):
            feed(w, *bank)
            feed(w, 0xB300, 0xB402, now=at)
            self.assertIsNone(w.take(b, now_ms=at))
            self.assertEqual(w.take(a, now_ms=at), (40, 5, 7) if at == 234 else None)
            self.assertIsNone(w.take(a, now_ms=at))
        for split in range(1, len(bank) + 1):
            feed(w, *bank[:split])
            feed(w, *bank[split:], 0xB300, 0xB402, owner=b)
            self.assertIsNone(w.take(b, now_ms=0))
        feed(w, *bank)
        self.assertIsNone(w.take(a, now_ms=0))
        feed(w, 0xB402, now=1)
        self.assertIsNone(w.take(a, now_ms=2))
        feed(w, *bank)
        w.feed(0xBD, 255, owner=a, broadcast=False, now_ms=0)
        feed(w, 0xBD2D, 0xB300, 0xB402, now=1)
        self.assertIsNone(w.take(a, now_ms=2))

    def test_train(self):
        check(list(traces(_image("ad200proii_mask"))))

    def test_preflash_and_auxiliary_short_commands(self):
        image = _image("ad200proii_mask")
        for mode in (0, 1, 2):
            unit = Train(image)
            unit.feed("a950b300", f"a90ab10{mode}", "a950c003", "a950b92a", "a950b403")
            self.assertFalse(unit.r.gates)
            unit.feed("a950b401")
            self.assertEqual(unit.r.gates, [True, False] if not mode else [])
            before = unit.r.gates[:]
            unit.feed("d521", "d51a")
            self.assertEqual(unit.r.gates, before)

    def test_cancel_rearm_and_protection(self):
        image = _image("ad200proii_mask")
        for cmd in ("d519", "d509"):
            unit = Train(image)
            unit.prepare(5, 7)
            unit.feed(cmd, cmd)
            self.assertEqual(len(unit.r.widths), 1)
            self.assertTrue(unit.step())
            unit.feed("d521")
            self.assertEqual(len(unit.finish()), 2)
            unit.prepare(3, 10, 70)
            unit.feed(cmd, cmd)
            widths = unit.finish()
            self.assertEqual(len(widths), 5)
            self.assertLess(widths[2], widths[0])
            for group, ready, level in (
                (11, 1, 60),
                (10, 0, 60),
                (10, 1, 255),
                (10, 1, 60),
            ):
                u = Train(image, group, ready)
                u.prepare(5, 20, level)
                if (group, ready, level) == (10, 1, 60):
                    u.u.mem_write(R + 0x4E, b"\0\0")
                u.feed(cmd)
                self.assertFalse(u.r.gates)
                self.assertFalse(u.step())
            unit = Train(image)
            unit.prepare(6, 10)
            unit.feed(cmd)
            unit.u.mem_write(R + 0x48, b"\0")
            self.assertEqual(len(unit.finish()), 1)

    def test_replay_studio_packets_on_firmware(self):
        from verify_shooting import frames, transmit

        image = _image("ad200proii_mask")
        for d in ("it30pros", "v480n", "v100s", "x3pros", "x1tf", "x2tn", "it32"):
            node = transmit(
                d,
                selected_groups=["A", "B"],
                groups_state={
                    "A": {"mode": "TTL", "power": "1/32"},
                    "B": {"mode": "OFF"},
                },
            )
            pre = frames(node, "preflash")
            series = frames(node, "multi_fire", times=5, hz=7)
            for group in (10, 11):
                lamp = Train(image, group)
                lamp.feed(*pre)
                self.assertEqual(len(lamp.r.widths), int(group == 10))
                lamp.feed(*series[:-1])
                lamp.calculate()
                lamp.feed(series[-1], series[-1])
                row = lamp.result()
                self.assertEqual(len(row["widths"]), 6 if group == 10 else 0)
                if group == 10:
                    self.assertEqual(
                        (row["times"], row["hz"], row["period"]), (5, 7, 7142)
                    )

    def test_receiver_boundaries(self):
        image = _image("ad200proii_mask")
        for n, hz, want in [(0, 0, (1, 1)), (255, 255, (90, 99))]:
            t = Train(image)
            t.prepare(n, hz)
            self.assertEqual((t.read(R + 6, 1), t.read(R + 7, 1)), want)


if __name__ == "__main__":
    unittest.main()
