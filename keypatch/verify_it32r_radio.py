"""Execute the Test5 radio, standby and resume paths against the pinned image."""

import unittest

import antireplay
import common
from devices import it32r
from families import cm4_proii as cm
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_SP,
)
from verify_it32_panel import Board, F, R, cold, get, pair, put, sector

PREF = cm.EXT_RAM_BASE + 0x19
TIMER = 0x1000F90C
STANDBY = TIMER + 4
KEY = 0x5261


def board():
    return cold(Board("it32r", pair("it32r")[1]))


def idle(q, interval=1):
    u = q.u
    for offset, value in (
        (0x828, 3), (0xD5, 5), (0x1575, interval), (0xD4, 4), (0x1574, 0),
        (0xD6, 6), (0x1576, 1), (0xB75, 0), (0x112, 0), (0x9EC, 0),
        (0xA6, 0), (0xA1, 0),
    ):
        put(u, R + offset, value)
    put(u, 0x40020810, 0xFFFF, 4)
    put(u, 0x40021C10, 1, 4)
    put(u, TIMER - 1, interval)


class Radio(unittest.TestCase):
    def test_preference_save_reboot_and_reset(self):
        for od in (0, 1):
            q = board()
            u = q.u
            self.assertEqual(get(u, PREF), 0)
            for x in ([270, 220] if od else [220]):
                for pressed in (1, 0):
                    q.call(F + 0xA6DB4, x, 14, pressed)
            self.assertEqual(get(u, PREF), 1)
            put(u, R + 0x820, 1)
            q.call(F + 0x1FEDC)
            restored = cold(Board("it32r", pair("it32r")[1]), sector(q))
            self.assertEqual(get(restored.u, PREF), 1)
            self.assertEqual(get(restored.u, R + 0x1FD81), 0x4A if od else 0xB4)
            restored.call(F + 0xD32C, count=4000000)
            self.assertEqual(get(restored.u, PREF), 0)
            self.assertEqual(get(cold(Board("it32r", pair("it32r")[1]), sector(restored)).u, PREF), 0)

    def test_independent_distance_key_and_photocell(self):
        from itertools import product
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
        from verify_it32_lights import Touch

        for key, near, block in product(range(2), repeat=3):
            with self.subTest(key=key, near=near, block=block):
                p = Touch("it32r", bool(key), 0)
                p.tap(240, 16)
                put(p.u, R + 0x1570 + get(p.u, R + 0xD0), key)
                put(p.u, R + 0x1570 + get(p.u, R + 0xD2), 2)
                put(p.u, R + 0xB85, 2)
                if near:
                    p.tap(100, 65)
                if block:
                    p.tap(100, 120)
                self.assertEqual(get(p.u, R + 0xB85), 0 if block else 2)
                self.assertEqual(p.screen()[-2:], (
                    b"Dist 0-30m" if near else b"Dist 1-80m",
                    b"S1/S2 Block" if block else b"S1/S2 Allow"))
                put(p.u, R + 0x820, 1)
                p.q.call(F + 0x1FEDC)
                data = sector(p.q)
                record = data[0x3850:0x38A0]
                self.assertEqual(record[72], near)
                self.assertEqual(record[46], 0 if block else 2)
                self.assertEqual(record[78] & 0xF8, 0x60 | block << 4 | key << 3)
                q = cold(Board("it32r", pair("it32r")[1]), data)
                u = q.u
                optical = R + 0x1570 + get(u, R + 0xD2)
                self.assertEqual(get(u, optical), 0 if block else 2)
                self.assertEqual(get(u, R + 0x1570 + get(u, R + 0xD0)), key)
                self.assertEqual(bytes(u.mem_read(R + 0x1FD94, 2)), bytes((near, block)))

                def run(start, end, regs=()):
                    for reg, val in regs:
                        u.reg_write(reg, val)
                    u.emu_start(F + start + 1, F + end, count=500)
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + end)

                for mode in (1, 2):
                    for start, end, reg in ((0x26EFA, 0x26F02, UC_ARM_REG_R2),
                                            (0x2B62E, 0x2B638, UC_ARM_REG_R4)):
                        run(start, end, [(reg, mode)])
                        self.assertEqual(get(u, optical), 0 if block else mode)
                    # Even a stale setting must be filtered before reaching the IRQ mirror.
                    put(u, optical, mode)
                    run(0x14512, 0x14518, [(UC_ARM_REG_R0, R + 0xD2),
                                          (UC_ARM_REG_R1, R + 0xB85), (UC_ARM_REG_R5, R + 0x1570)])
                    self.assertEqual(get(u, R + 0xB85), 0 if block else mode)

                writes = []
                for pc in (0x3E4EC, 0x3E468, 0x3D926, 0x36BE0):
                    q.stub(F + pc, lambda *_: None)
                q.stub(F + 0x3E3B0, lambda reg, val, *_: writes.append((reg, val)))
                put(u, R + 0x82C, 1)
                put(u, R + 0x82D, 2)
                run(0x15078, 0x1507C)
                run(0x27542, 0x27548)
                q.call(F + 0x26894, 0)  # original receive path
                self.assertEqual(writes, [(62, 80 if near else 68)] * 2 + [(62, 68)])
                q.call(F + 0xD32C, count=4000000)
                self.assertEqual(get(u, R + 0x1FD94, 2), 0)
                # Replay the untagged Test5 KEY layout.
                legacy = bytearray(data)
                legacy[0x3850 + 46] = 2
                legacy[0x3850 + 72] = key
                legacy[0x3850 + 78] = (0xB4, 0x4A, 0x36, 0xC8)[2 * near + block]
                old = cold(Board("it32r", pair("it32r")[1]), bytes(legacy)).u
                self.assertEqual(get(old, R + 0x1FD94, 2), 0)
                self.assertEqual(get(old, PREF), near)
                self.assertEqual(get(old, R + 0x1FD81), 0x4A if block else 0xB4)
                self.assertEqual(get(old, R + 0x1570 + get(old, R + 0xD0)), key)
                self.assertEqual(get(old, R + 0x1570 + get(old, R + 0xD2)), 2)

    def test_fifo_and_slot(self):
        for slot in range(4):
            source = cm._resolve_original(it32r.DEVICE)
            if not source:
                self.skipTest("Local iT32R image required")
            image = it32r.apply(source, KEY, {"tx_id": str(slot)})[0]
            q = cold(Board("it32r", image))
            u = q.u
            put(u, R + 0x829, 10)
            put(u, R + 0x82B, 37)
            for pc in (0x224E0, 0x3E4EC, 0x3D926, 0xAA050, 0xAA24C, 0xAA356):
                q.stub(F + pc, lambda *_: 0)
            fifo, waits = [], []
            q.stub(F + 0x3E468, lambda x, *_: fifo.append(x & 255))
            q.stub(F + 0x36BE0, lambda x, *_: waits.append(x))
            counter = 0
            for mode in (1, 2, 0):
                put(u, cm.EXT_RAM_KEY_MODE, mode)
                for entry, data, delay in (
                    (0x30B40, b"\xa9\x0a\xbc\x32", 600),
                    (0x30BB0, b"\xa9\x0a\xbc\x32", 520),
                    (0x30D1C, b"\xd5\x19", 500),
                ):
                    fifo.clear()
                    waits.clear()
                    u.mem_write(R + 0x863, data)
                    q.call(F + entry)
                    if mode == 2:
                        counter += 1
                        data = antireplay.pack_secure_frame(
                            KEY, data.ljust(4, b"\0"), counter, tx_id=slot, channel=11, rf_id=37)
                    self.assertEqual(bytes(fifo), b"\x7f" + data + b"\x35\x3b")
                    self.assertEqual(waits[-1], 1200 if mode == 2 else delay)

    def test_four_byte_echo_guard(self):
        q = board()
        u = q.u
        q.stub(q.s.strobe, lambda *_: None)
        u.mem_write(R + 0x863, b"\xa9\x0a\xbc\x32")
        put(u, q.sp + 12, F + 0xA5165, 4)
        u.mem_write(q.sp + 16, b"\xcc" * 12)
        for i in range(12):
            u.reg_write(UC_ARM_REG_R4, i)
            u.reg_write(UC_ARM_REG_R6, 12)
            u.reg_write(UC_ARM_REG_SP, q.sp)
            u.emu_start(F + 0x30B5B, F + 0x30B5E, count=100)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + 0x30B5E)
        self.assertEqual(bytes(u.mem_read(q.sp + 16, 12)), b"\xa9\x0a\xbc\x32" + b"\xcc" * 8)

    def test_no_ar_build(self):
        source = cm._resolve_original(it32r.DEVICE)
        if not source:
            self.skipTest("Local iT32R image required")
        opts = {"anti_replay": False}
        image = it32r.apply(source, KEY, opts)[0]
        q = cold(Board("it32r", image))
        put(q.u, 0x1000FB04, 7)
        q.call(F + 0xA80FC, 1, 0)
        self.assertEqual(get(q.u, 0x1000FB04), 0)
        self.assertTrue(all(ok for ok, _ in it32r.verify(image, KEY, opts)))


class Sleep(unittest.TestCase):
    def test_timers_and_role_gates(self):
        q = board()
        u = q.u
        for selector in range(5):
            idle(q, selector)
            put(u, TIMER, max(0, selector * 90000 - 1), 4)
            self.assertEqual(q.call(F + 0xA9A3C), 0)
            q.call(F + 0xA43B0)
            self.assertEqual(q.call(F + 0xA9A3C), int(selector != 0))
            self.assertEqual(get(u, TIMER, 4), 0)
        for setting, threshold in ((1, 4749), (2, 6249), (3, 9249)):
            for role in (0, 3, 4):
                idle(q)
                put(u, R + 0x828, role)
                put(u, R + 0x1576, setting)
                put(u, R + 0xB72, 0)
                put(u, STANDBY, threshold - 1, 2)
                self.assertEqual(q.call(F + 0xA5DBC), 0)
                q.call(F + 0xA43B0)
                self.assertEqual(q.call(F + 0xA5DBC), int(role != 4))
        for offset in (0x1574, 0x112):
            idle(q)
            put(u, R + 0xB72, 0)
            put(u, R + offset, 1)
            put(u, STANDBY, 10000, 2)
            self.assertEqual(q.call(F + 0xA5DBC), 0)

    def test_maintenance_does_not_extend_auto_off(self):
        q = board()
        idle(q)
        power = []
        q.stub(F + 0x229E8, lambda *_: power.append(True))
        put(q.u, TIMER, 89900, 4)
        for alarm, remaining in ((0, 89900), (1, 89950), (1, 0)):
            put(q.u, R + 0xAC2, alarm, 2)
            q.call(F + 0xA90DC)
            self.assertEqual(get(q.u, TIMER, 4), remaining)
        self.assertEqual(power, [True])

    def test_stop_and_resume(self):
        for source in ("button", "usb", "touch", "rtc", "invalid_touch"):
            with self.subTest(source=source):
                self.replay(source)

    def test_plain_and_key_resume(self):
        for mode in (0, 1):
            with self.subTest(mode=mode):
                self.replay("button", mode)

    def replay(self, source, mode=2):
        q = board()
        idle(q)
        u = q.u
        u.mem_map(0xE000E000, 0x1000)
        put(u, R + 0x1650, 0x40003000, 4)
        put(u, TIMER, 80000, 4)
        put(u, STANDBY, 4748, 2)
        put(u, PREF, int(mode == 2))
        put(u, cm.EXT_RAM_KEY_MODE, mode)
        put(u, cm.EXT_RAM_AR_SYNCED, mode)
        put(u, cm.EXT_RAM_AR_TX_CTR, 199, 4)
        put(u, cm.EXT_RAM_AR_LAST_CTR, 117, 4)
        q.call(F + 0xA43B0)
        # Keep an already matched ID in RAM across STOP.
        spec = q.s
        put(u, spec.settings_addr + get(u, spec.dist_idx_addr), int(mode != 0))
        put(u, spec.rf_state_addr + 1, 10)
        put(u, spec.rf_state_addr + 3, 37)
        put(u, spec.rf_state_addr + spec.poll_cache_off, 165 if mode else 37)
        put(u, spec.rf_state_addr + spec.poll_mode_off, 3)
        # Stub peripheral drivers, retaining the foreground call and sleep gate.
        for site in (
            0x18864, 0x3B98C, 0x3B980, 0x30988, 0x403B0, 0x1F180,
            0x16B80, 0x1F8F4, 0xAA1E0, 0x579E4, 0x2F7BE, 0x2ED70, 0x142EC,
            0x27764, 0x3FE70, 0xAA434, 0x36BE0, 0x1A704, 0x2F7C4, 0x3FFF0,
            0x27766, 0x2ED6E, 0x30EF0, 0x1E598, 0x42EDC, 0x42F6C, 0x4E43C,
            0x1F198, 0x579A4, 0x2F7BC, 0x1A334, 0x1AE54, 0x15604, 0x2D34C,
        ):
            q.stub(F + site, lambda *_: 0)

        # Queue a changed manual group before sleeping. The scheduler
        # processes group updates even on ticks without a periodic poll.
        put(u, R + 0xAFC, 1)
        put(u, 0x1000FF20, 50)
        put(u, spec.rf_state_addr + 10, 10)
        put(u, spec.rf_state_addr + 13, 0)
        transactions, polls = [], []
        tick = 0
        q.stub(spec.cs_wait, lambda *_: transactions.append(bytearray()))
        q.stub(spec.strobe, lambda x, *_: transactions[-1].append(x & 255))
        q.stub(spec.post_fn, lambda *_: 0)
        for pc in (0x224E0, 0xAA050, 0xAA24C, 0xAA356):
            q.stub(F + pc, lambda *_: 0)
        u.hook_add(UC_HOOK_CODE, lambda *_: polls.append(tick),
                   begin=spec.poll_tx_va, end=spec.poll_tx_va)

        def touch(_, __, addr, size):
            put(u, addr, 0, size)
            put(u, addr + 2, 1 if source == "touch" else 3)
            return 0

        q.stub(F + 0x3EDE4, touch)
        u.reg_write(UC_ARM_REG_SP, q.sp)
        u.reg_write(UC_ARM_REG_LR, q.end | 1)
        # Foreground loop registers at the call to standby.
        for reg, value in ((UC_ARM_REG_R4, R + 0x9C), (UC_ARM_REG_R5, R + 0xBB),
                           (UC_ARM_REG_R6, R), (UC_ARM_REG_R7, 0),
                           (UC_ARM_REG_R8, 0xAAAA), (UC_ARM_REG_R9, R + 0x1650)):
            u.reg_write(reg, value)
        q.stub(F + 0x53414, lambda *_: 0)
        pc, after = F + 0x55D40, F + 0x55D44
        events = [source, "button"] if source in ("rtc", "invalid_touch") else [source]
        for event in events:
            u.emu_start(pc | 1, after, count=50000)
            pc = u.reg_read(UC_ARM_REG_PC)
            self.assertEqual(pc, F + 0x1A41C)  # instruction following WFI
            self.assertTrue(get(u, 0xE000ED10, 4) & 4)
            if event == "button":
                if source == "rtc":
                    self.assertEqual(get(u, TIMER, 4), 80051)
                put(u, 0x40020810, 0xFFFD, 4)
            elif event == "usb":
                put(u, 0x40021C10, 0, 4)
            elif event == "rtc":
                put(u, R + 0xAC2, 1, 2)
                put(u, R + 0xAF5, 1)
            else:
                put(u, 0x1000F907, 1)
        u.emu_start(pc | 1, after, count=50000)
        self.assertEqual(u.reg_read(UC_ARM_REG_PC), after)
        self.assertEqual(u.reg_read(UC_ARM_REG_SP), q.sp)
        self.assertEqual(u.reg_read(UC_ARM_REG_PRIMASK), 0)
        self.assertFalse(get(u, 0xE000ED10, 4) & 4)
        self.assertEqual(get(u, TIMER, 4), 0)
        self.assertEqual(get(u, STANDBY, 2), 0)
        self.assertEqual(get(u, cm.EXT_RAM_AR_TX_CTR, 4), 199)
        self.assertEqual(get(u, cm.EXT_RAM_AR_LAST_CTR, 4), 117)
        self.assertEqual(get(u, PREF), int(mode == 2))
        if source != "usb":
            self.assertEqual(get(u, R + 0xAB9), 0xA7)

        # Observe actual SPI transactions before the main loop can send.
        radio = it32r.it32r_radio.RADIO
        base = bytes(get(u, table + 10) for table in (radio.ftbl_f2, radio.ftbl_f1, radio.ftbl_f0))
        freq = int.from_bytes(base, "big")
        if mode == 2:
            freq += antireplay.derive_cc2500_freq_delta(KEY)
        sync = common.private_sync(KEY, 37) if mode else common.ID_NUMERATOR // 38
        phy = (12, 64, 66) if mode == 2 else (4, 0, 34)
        expected = bytes(phy) + (freq & 0xFFFFFF).to_bytes(3, "big") + sync.to_bytes(2, "big")
        self.assertEqual([bytes(t) for t in transactions if len(t) == 2],
                         [bytes(pair) for pair in zip((6, 8, 19, 13, 14, 15, 4, 5), expected)])
        self.assertFalse(any(t[0] == 0x7F for t in transactions))
        self.assertEqual(get(u, cm.EXT_RAM_AR_SYNCED), mode)
        transactions.clear()
        expected_groups = ["a90ab101", "a90abc32"] * 2 + ["a90abc32"] * 2
        for group in "bcd":
            expected_groups.extend([f"a90{group}b101", f"a90{group}bcff"] * 2)
        for tick in range(1, 11):
            # Raise the tick flag and execute the foreground back edge,
            # including its dispatcher and every pending group transmission.
            put(u, R + 0x9C, 1)
            u.emu_start(after | 1, F + 0x55D00, count=100000)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), F + 0x55D00)
            self.assertEqual(polls, [10] if tick == 10 else [])
            frames = [bytes(t[1:]) for t in transactions if t[0] == 0x7F]
            self.assertFalse(any(t[0] in (4, 5, 6, 8, 13, 14, 15, 19) for t in transactions))
            transactions.clear()
            self.assertEqual(len(frames), 18 if tick == 1 else 0)
            for i, packet in enumerate(frames):
                if mode == 2:
                    decoded = antireplay.unpack_secure_frame(KEY, packet, channel=11, rf_id=37)
                    self.assertTrue(decoded["ok"])
                    self.assertEqual(decoded["ctr"], 200 + i)
                    packet = decoded["payload4"]
                self.assertEqual(len(packet), 4)
                self.assertEqual(packet.hex(), expected_groups[i])
        self.assertEqual(get(u, cm.EXT_RAM_AR_TX_CTR, 4), 217 if mode == 2 else 199)
        self.assertEqual(get(u, cm.EXT_RAM_AR_LAST_CTR, 4), 117)


if __name__ == "__main__":
    unittest.main()
