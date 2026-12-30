"""Observe addressed A9 handling and both D5 call sites on the studio Pro II CPUs."""

from __future__ import annotations

import unittest
from itertools import product

import verify_direct_ev as ev
import verify_hss as h
from families import cm4_proii as cm
from families import proii_direct as direct
from families import proii_round as rounds
from families import proii_rx
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_PRIMASK as MASK
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_R1 as R1
from unicorn.arm_const import UC_ARM_REG_R5 as R5
from unicorn.arm_const import UC_ARM_REG_R6 as R6
from unicorn.arm_const import UC_ARM_REG_R7 as R7
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_panel_ui import _image

from devices import load

# Native ready byte and base pointer of the HSS timer handle.
OUTPUT = {
    "ad300proii": (0x200000E4, 0x200010C0),
    "ad400proii": (0x20000076, 0x200012C4),
    "ad600proii": (0x200000EC, 0x20001138),
}


class Lamp:
    """Keep each board's native mode, profile, command and metering storage."""

    def __init__(self, device, image, radio, revision=0, standard=False, group=10):
        self.device = device
        self.board = board = rounds.BOARDS[device]
        self.radio = board.radios[radio]
        self.index = radio
        spec = load(device).SPEC
        self.settings = spec.settings_addr + 16
        handlers, self.energy, self.profile, memory = ev._arm(device, h._original(device))
        self.fn = handlers[radio]
        self.u = u = ev._selector_cpu(image, load(device).DEVICE["base"], memory)
        u.mem_map(0x40000000, 0x40000)
        u.mem_map(0xE000E000, 0x1000)

        def systick(cpu, access, address, size, value, unused):
            # The second radio's B6 path polls the SysTick COUNTFLAG.
            control = int.from_bytes(cpu.mem_read(address, size), "little")
            if control & 1:
                cpu.mem_write(address, (control | 0x10000).to_bytes(size, "little"))

        u.hook_add(UC_HOOK_MEM_READ, systick, begin=0xE000E010, end=0xE000E010)
        self.byte = None
        self.bits = []

        def pin(cpu, pc, size, unused):
            # Supply one GPIO sample. Keep both native shift loops,
            # bus turnaround, CS and the complete byte comparison.
            if self.byte is not None:
                shift = cpu.reg_read(R5) - 1
                assert 0 <= shift <= 7
                self.bits.append(shift)
                value = (self.byte >> shift) & 1
                addr, bit = (0x40020C10, 4) if radio else (0x40020810, 6)
                cpu.mem_write(addr, (value << bit).to_bytes(4, "little"))

        sample = spec.ext.rf2_read_rx_va + 0xDA if radio else board.read1 + 0x122
        u.hook_add(UC_HOOK_CODE, pin, begin=sample, end=sample)
        if device == "ad400proii":
            h._put(u, 0x20000104, revision)
            ev._prop(u, 0x0802A238, 0, 0, 0)  # initialize the actual revision's tables
        mode, adc, width, _, _ = direct.PREPARE[device]
        self.mode = 0x20000000 + mode
        self.width = 0x20000000 + width
        u.mem_write(0x20000000 + adc, (495).to_bytes(2, "little"))
        u.mem_write(self.settings, bytes(((group - 10) % 16, 7, 5)))
        if standard:
            h._put(u, cm.EXT_RAM_NTTL + proii_rx.OFFSET, proii_rx.STANDARD)
        self.calls = []
        self.terminal = False

        def dispatch(cpu, pc, size, unused):
            self.calls.append((self.command, h._byte(cpu, self.energy), h._byte(cpu, self.profile)))
            if not self.terminal:
                cpu.reg_write(PC, cpu.reg_read(LR) | 1)

        u.hook_add(UC_HOOK_CODE, dispatch, begin=board.fire, end=board.fire)

    @property
    def command(self):
        return h._byte(self.u, self.board.command)

    @property
    def preloaded(self):
        return self.command == 26 and bool(h._byte(self.u, self.board.countdown))

    def feed(self, *packets):
        for packet in packets:
            if isinstance(packet, str):
                packet = bytes.fromhex(packet)
            assert len(packet) == 4 and packet[0] == 0xA9
            ev._prop(self.u, self.fn, *packet[1:], budget=3000)

    def advance(self, elapsed):
        ev._prop(self.u, self.board.increment, elapsed, 0, 0)

    def ticks(self, count):
        # Start with the native countdown loaded in r0 and stop before
        # either the next polling operation or the radio reset sequence.
        site = self.board.timers[min(self.index, len(self.board.timers) - 1)]
        raw = h._original(self.device)
        branch = raw[site + 8 - load(self.device).DEVICE["base"]]
        for _ in range(count):
            left = h._byte(self.u, self.board.countdown)
            assert left > 0
            stop = site + 10 if left == 1 else site + 12 + 2 * branch
            self.u.reg_write(SP, 0x20004000)
            self.u.reg_write(R0, left)
            self.u.reg_write(R1, self.board.countdown)
            self.u.emu_start(site | 1, stop, count=60)
            assert self.u.reg_read(PC) == stop and self.u.reg_read(SP) == 0x20004000

    def release(self, fast=False, byte=0xD5, busy=False):
        # Enter at the fast read or normal D5 19. Observe the call into the
        # native output routine. Both returns must use the stock cleanup.
        radio, u = self.radio, self.u
        start = radio.fast if fast else radio.main
        stop = radio.fast + 4 if fast else radio.cleanup
        command_reg = R5 if not self.index else R7 if self.device == "ad400proii" else R6
        before = len(self.calls)
        self.bits.clear()
        self.byte = byte if fast else None
        u.mem_write(0x40020C10, (16 * busy).to_bytes(4, "little"))
        u.reg_write(SP, 0x20004000)
        u.reg_write(LR, 0x20004101)
        u.reg_write(command_reg, self.board.command)
        u.reg_write(MASK, 1)
        u.emu_start(start | 1, stop, count=20000 if self.terminal else 3000)
        self.byte = None
        # End the last sampled data bit before the next CS assertion.
        u.mem_write(0x40020C10, bytes(4))
        assert self.bits == (list(range(7, -1, -1)) if fast and not busy else [])
        if self.terminal:
            assert u.reg_read(PC) == stop or self.compare is not None
            return self.calls[before:]
        assert u.reg_read(PC) == stop and u.reg_read(SP) == 0x20004000
        assert u.reg_read(MASK) == 1
        u.reg_write(MASK, 0)
        h._put(u, self.board.command, 0)  # native cleanup after the dispatch
        if fast:
            h._put(u, self.board.countdown, 0)
        return self.calls[before:]

    def output(self, fast=False, byte=0xD5):
        """Run the native pulse routine once. Stop HSS at the actual compare write."""
        assert not self.terminal
        self.terminal = True
        ready, timer = OUTPUT[self.device]
        h._put(self.u, ready, 1)
        self.u.mem_write(timer, (0x40002000).to_bytes(4, "little"))
        gates = []
        self.period = self.compare = None

        def record(cpu, access, addr, size, value, unused):
            if addr == 0x40020018 and value in (8, 8 << 16):
                gates.append(value == 8)
            if addr == 0x4000202C:
                self.period = value + 1
            if addr == 0x40002040:
                self.compare = value + 1
                cpu.emu_stop()

        self.u.hook_add(UC_HOOK_MEM_WRITE, record, begin=0x40002000, end=0x40020018)
        self.release(fast, byte)
        if self.compare is not None:
            assert gates and gates[0] and self.period and self.compare > 0
            return "HSS", self.period, self.compare
        if gates:
            assert gates == [True, False]
            return "REG", int.from_bytes(self.u.mem_read(self.width, 2), "little")
        return None


class RadioLamp(Lamp):
    """Replay the full IRQ, including channel comparison and native cleanup."""

    def __init__(self, device, image, radio, revision=0, standard=False, group=10):
        super().__init__(device, image, radio, revision, standard, group)
        self.terminal = True  # run the native ready check and command clear
        self.entry = direct.RADIO[device][radio][0] - (0x18 if radio else 0x1A)
        h._put(self.u, self.settings - 1, 1)
        # D5 21 stops a separate timer after the main flash.
        stop = {"ad300proii": 0x20000FE8, "ad400proii": 0x2000130C, "ad600proii": 0x20001018}
        self.u.mem_write(stop[device], (0x40002400).to_bytes(4, "little"))
        read = load(device).SPEC.ext.rf2_read_rx_va if radio else self.board.read1

        def fifo(cpu, pc, size, unused):
            n = cpu.reg_read(R1)
            if n == 1:
                return  # feed the pin in the actual bit loop
            assert n == (4 if radio else 5)
            raw = self.packet if radio else bytes([self.channel]) + self.packet
            cpu.mem_write(cpu.reg_read(R0), raw.ljust(n, b"\0")[:n])
            cpu.reg_write(PC, cpu.reg_read(LR) | 1)

        def idle(cpu, pc, size, unused):
            cpu.mem_write(0x40020C10, bytes(4))

        self.u.hook_add(UC_HOOK_CODE, fifo, begin=read, end=read)
        if radio:
            self.u.hook_add(UC_HOOK_CODE, idle, begin=read + 0x22C, end=read + 0x22C)

    def receive(self, packet, *, channel=7):
        self.channel, self.packet = channel, packet
        self.byte = channel if not self.index and packet[0] == 0xA9 else packet[0]
        self.bits.clear()
        u = self.u
        before = len(self.calls)
        u.reg_write(SP, 0x20004000)
        u.reg_write(LR, 0x20004101)
        u.reg_write(MASK, 0)
        u.emu_start(self.entry | 1, 0x20004100, count=12000)
        assert u.reg_read(SP) == 0x20004000 and u.reg_read(PC) == 0x20004100
        assert not u.reg_read(MASK)
        assert not self.bits or self.bits == list(range(7, -1, -1))
        return self.calls[before:]


def models():
    for device in rounds.BOARDS:
        image = _image(device)
        for radio in (0, 1):
            for revision in range(2 if device == "ad400proii" else 1):
                yield device, image, radio, revision


class StudioRound(unittest.TestCase):
    def test_multi_requires_current_fields_on_both_radios(self):
        first = ["a950b300", "a950b102", "a90abd2d", "a950be05", "a950bf07", "a950b402"]
        second = ["a950b300", "a950b102", "a950bf09", "a950be03", "a90abd3c", "a950b402"]
        for device, image, radio, rev in models():
            for missing in second[2:]:
                with self.subTest(device=device, radio=radio, revision=rev, missing=missing):
                    lamp = Lamp(device, image, radio, rev)
                    lamp.feed(*first)
                    self.assertTrue(lamp.release())
                    lamp.feed(*(p for p in second if p != missing))
                    self.assertFalse(lamp.release())
                    self.assertFalse(lamp.release())
                    lamp.feed(*second)
                    self.assertTrue(lamp.release())
                    self.assertFalse(lamp.release())
                    lamp.feed("a950b300", "a950be02", "a950bf07", "a90ab402")
                    self.assertTrue(lamp.release())  # directed ONE

    def test_irq_after_lost_hss_and_truncated_next_header(self):
        for device, image, radio, rev in models():
            lamp = RadioLamp(device, image, radio, rev)
            for raw in ("a950c002", "a950b301", "a90ab100", "a90ab955", "a950b402"):
                self.assertFalse(lamp.receive(bytes.fromhex(raw)))
            self.assertTrue(lamp.preloaded)
            # A new camera's profile arrives instead of D5. RF1 sees
            # only CH and RF2 sees only A9. Neither may use the old scale.
            self.assertFalse(lamp.receive(bytes.fromhex("a950c003")))
            self.assertEqual(lamp.bits, list(range(7, -1, -1)))
            self.assertFalse(lamp.preloaded)
            for raw in ("a950b300", "a90ab100", "a90ab966", "a950b402", "d519"):
                self.assertFalse(lamp.receive(bytes.fromhex(raw)))
            for raw in ("a950c003", "a950b300", "a90ab100", "a90ab966", "a950b402"):
                self.assertFalse(lamp.receive(bytes.fromhex(raw)))
            if not radio:
                self.assertFalse(lamp.receive(b"\xd5\x19", channel=8))
            self.assertEqual(lamp.receive(b"\xd5\x19"), [(10, 102, 3)])
            self.assertFalse(lamp.receive(b"\xd5\x19"))

    def test_stale_energy_and_recovery(self):
        cases = {
            "missing": (),
            "other": ("a90bb966", "a90be598"),
            "mask": ("a950e501",),
            "off": ("a90ab966", "a90abcff"),
            "cancel": ("a90ab966", "a950b400"),
            "early": ("a90ab966", "a950b408"),
            "direct": ("a90ae598",),
            "both": ("a90ab966", "a90ae598"),
            "fallback": ("a90abcff", "a90ab966"),
        }
        for device, image, radio, rev in models():
            for high, standard, event in product((0, 1), (False, True), cases):
                with self.subTest(device=device, radio=radio, rev=rev, high=high, standard=standard, event=event):
                    lamp = Lamp(device, image, radio, rev, standard)
                    lamp.feed("a950c003", "a950b300", "a90ab100", "a90ab975", "a950b402")
                    self.assertEqual(lamp.release(), [(10, 117, 3)])
                    lamp.feed("a950c003", f"a950b30{high}", "a90ab100", *cases[event], "a950b402")
                    expect = []
                    if event in ("fallback", "both") or (event == "direct" and not standard):
                        linear = event != "fallback" and not standard
                        expect = [(26 if high else 10, 152 if linear else 102, 1 if linear else 3)]
                    self.assertEqual(lamp.command, expect[0][0] if expect else 0)
                    self.assertEqual(lamp.release(), expect)
                    self.assertFalse(lamp.release())
                    lamp.feed("a950b300", "a90ab100", "a90ab944", "a950b402")
                    self.assertEqual(lamp.release(), [(10, 68, 3)])

    def test_identity_deadline_and_fast_release(self):
        for device, image, radio, rev in models():
            for high, elapsed, change in product((0, 1), (250, 251), (None, 0, 1, 2)):
                with self.subTest(device=device, radio=radio, rev=rev, high=high, elapsed=elapsed, field=change):
                    lamp = Lamp(device, image, radio, rev)
                    lamp.advance(0xFFFFFFF0)
                    lamp.feed("a950c002", f"a950b30{high}", "a90ab100", "a90ab944")
                    lamp.advance(elapsed)
                    lamp.feed("a950b402")
                    if change is not None:
                        addr = lamp.settings + change
                        h._put(lamp.u, addr, h._byte(lamp.u, addr) ^ 1)
                    expected = [(26 if high else 10, 68, 2)] if elapsed <= 250 and change is None else []
                    self.assertEqual(lamp.release(fast=high), expected)
                    self.assertFalse(lamp.release(fast=high))

    def test_n_prefix(self):
        for device, image, radio, rev in models():
            for high, elapsed, standard in product((0, 1), (250, 251), (False, True)):
                with self.subTest(device=device, radio=radio, rev=rev, high=high, elapsed=elapsed, standard=standard):
                    lamp = Lamp(device, image, radio, rev, standard)
                    lamp.feed("a950c002", "a90ab100", "a950e030", "a90ab958", "a90ae584")
                    lamp.advance(elapsed)
                    lamp.feed(f"a950b30{high}", "a950b402")
                    expected = [(26 if high else 10, 88 if standard else 132, 2 if standard else 1)]
                    self.assertEqual(lamp.release(fast=high), expected if elapsed == 250 else [])

    def test_pending_mode_power_and_temporary_address_changes(self):
        late = ("a90ab100", "a90ab101", "a90abc25", "a90abcff", "a90ab974", "a90ae598",
                "a950b977", "a950c002", "a90bb101", "a950e501", "a950b402")
        for device, image, radio, rev in models():
            for high, manual in product((0, 1), (False, True)):
                lamp = Lamp(device, image, radio, rev)
                bank = ("a90ab101", "a90abc28") if manual else ("a90ab100", "a90ab944")
                for event in (*late, 0, 1, 2):
                    with self.subTest(device=device, radio=radio, rev=rev, high=high, manual=manual, event=event):
                        lamp.feed("a950c003", f"a950b30{high}", *bank, "a950b402")
                        self.assertEqual(lamp.command, 26 if high else 10)
                        if isinstance(event, int):
                            address = lamp.settings + event
                            old = h._byte(lamp.u, address)
                            h._put(lamp.u, address, old ^ 1)
                            lamp.feed("a90cb977")  # even a foreign packet observes the temporary change
                            h._put(lamp.u, address, old)
                        else:
                            lamp.feed(event)
                        lamp.advance(1000)  # the shutter itself can be delayed
                        expected = 1 if event in ("a90bb101", "a950e501", "a950b402") else 0
                        self.assertEqual(len(lamp.release()), expected)
                        self.assertFalse(lamp.release())
                        lamp.feed("a950c003", "a950b300", "a90ab100", "a90ab940", "a950b402")
                        self.assertEqual(lamp.release(), [(10, 64, 3)])

    def test_n_off_supersedes_cached_manual_power(self):
        for device, image, radio, rev in models():
            for cached, high in product((0, 50, 90, 255), (0, 1)):
                with self.subTest(device=device, radio=radio, rev=rev, cached=cached, high=high):
                    lamp = Lamp(device, image, radio, rev)
                    slot = 0x20000000 + direct.MANUAL_LEVEL[device]
                    h._put(lamp.u, lamp.board.deferred, cached)
                    lamp.feed("a950c002", "a90ab101", "a90abcff", f"a950b30{high}", "a950b402")
                    self.assertEqual(h._byte(lamp.u, slot), 255)
                    self.assertFalse(lamp.command)
                    self.assertFalse(lamp.release())
                    lamp.feed("a950c002", "a90ab101", "a90abc28", "a950b300", "a950b402")
                    self.assertEqual(h._byte(lamp.u, slot), 40)
                    self.assertEqual(len(lamp.release()), 1)
                    self.assertFalse(lamp.release())

    def test_one_byte_fifo_requires_d5_and_recovers_from_a_lost_profile(self):
        for device, image, radio, rev in models():
            lamp = Lamp(device, image, radio, rev)
            for byte in range(256):
                with self.subTest(device=device, radio=radio, rev=rev, byte=byte):
                    lamp.feed("a950c002", "a950b301", "a90ab100", "a90ab966", "a950b402")
                    self.assertEqual(lamp.command, 26)
                    self.assertEqual(lamp.release(True, byte), [(26, 102, 2)] if byte == 0xD5 else [])
                    self.assertFalse(lamp.release())
                    if byte == 0xA9:
                        lamp.feed("a950b300", "a90ab100", "a90ab977", "a950b402")
                        self.assertFalse(lamp.release())
                        lamp.feed("a950b300", "a90ab100", "a90ab977", "a90ae590", "a950b402")
                        self.assertEqual(lamp.release(), [(10, 144, 1)])
            if radio:
                lamp.feed("a950c002", "a950b301", "a90ab100", "a90ab966", "a950b402")
                self.assertFalse(lamp.release(True, busy=True))
                self.assertFalse(lamp.release())

    def test_fast_countdown_never_consumes_a_new_normal_shutter(self):
        for device, image, radio, rev in models():
            for event in ("last", "expired", "replaced"):
                with self.subTest(device=device, radio=radio, rev=rev, event=event):
                    lamp = Lamp(device, image, radio, rev)
                    lamp.feed("a950c002", "a950b301", "a90ab100", "a90ab966", "a950b402")
                    self.assertEqual(h._byte(lamp.u, lamp.board.countdown), 100)
                    lamp.ticks(99)
                    self.assertEqual(lamp.command, 26)
                    if event == "last":
                        self.assertEqual(lamp.release(True), [(26, 102, 2)])
                    else:
                        if event == "replaced":
                            lamp.feed("a950c003", "a950b300", "a90ab100", "a90ab944", "a950b402")
                        lamp.ticks(1)
                        expected = [(10, 68, 3)] if event == "replaced" else []
                        self.assertEqual(lamp.command, 10 if expected else 0)
                        self.assertEqual(lamp.release(), expected)
                    self.assertFalse(lamp.release())

    def test_broadcast_preflash_drops_only_the_old_measurement(self):
        for device, image, radio, rev in models():
            lamp = Lamp(device, image, radio, rev)
            for sample, fresh in product(("a90ab944", "a90ae590"), (False, True)):
                lamp.feed("a950c003", "a950b300", "a90ab100", sample, "a950b977")
                if fresh:
                    lamp.feed("a90ab985")
                lamp.feed("a950b402")
                self.assertEqual(lamp.release(), [(10, 133, 3)] if fresh else [])

    def test_native_pulse_after_controller_change(self):
        banks = {
            "TTL": ("a90ab100", "a90ab944"),
            "linear": ("a90ab100", "a90ab944", "a90ae590"),
            "M": ("a90ab101", "a90abc19"),
            "OFF": ("a90ab101", "a90abcff"),
            "empty": ("a90ab100", "a90be590"),
        }
        for device, image, radio, rev in models():
            for profile, high, name in product((2, 3), (0, 1), banks):
                with self.subTest(device=device, radio=radio, rev=rev, profile=profile, high=high, bank=name):
                    fast = high and profile == 2
                    pulses = []
                    for previous in ("cold", "interrupted", "completed"):
                        lamp = Lamp(device, image, radio, rev)
                        if previous != "cold":
                            lamp.feed("a950c005", f"a950b30{1-high}", "a90ab100",
                                      "a90ab9aa", "a90ae5b5", "a950b402")
                            if previous == "completed":
                                self.assertTrue(lamp.release(fast=not high))
                            lamp.advance(71)
                        lamp.feed(f"a950c00{profile}", f"a950b30{high}", *banks[name], "a950b402")
                        pulses.append(lamp.output(fast))
                    if name in ("OFF", "empty"):
                        self.assertEqual(pulses, [None] * 3)
                    else:
                        self.assertEqual(pulses[0][0], "HSS" if high else "REG")
                        self.assertGreater(pulses[0][-1], 0)
                        self.assertEqual(pulses, [pulses[0]] * 3)

    def test_missing_ttl_mode_before_or_after_sync(self):
        for device, image, radio, rev in models():
            for high, standard, prefix, reading in product(
                    (0, 1), (False, True), (False, True), ("a90ab958", "a90ae584")):
                with self.subTest(device=device, radio=radio, rev=rev, high=high,
                                  standard=standard, prefix=prefix, reading=reading):
                    lamp = Lamp(device, image, radio, rev, standard)
                    lamp.feed("a950c003", "a950b300", "a90ab101", "a90abc1f", "a950b402")
                    self.assertTrue(lamp.release())
                    lamp.feed("a950c002")
                    sync = f"a950b30{high}"
                    lamp.feed(*((reading, sync) if prefix else (sync, reading)), "a950b402")
                    self.assertFalse(lamp.command)
                    self.assertFalse(lamp.release())
                    self.assertEqual(h._byte(lamp.u, 0x20000000 + direct.MANUAL_LEVEL[device]), 31)
                    lamp.feed("a950b300", "a950b402")
                    self.assertEqual(lamp.output()[0], "REG")


if __name__ == "__main__":
    unittest.main()
