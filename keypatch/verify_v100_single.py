"""Exercise one delivered binary under every V100 boot identity.

Usage: python keypatch/verify_v100_single.py [--image path/to/V100.bin] -v
No camera or USB device is opened. TIM5, EXTI, SPI3, protection, the real
application/record loader, and the original power computation run on ARM.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import unittest

import common
import devices
import v100_image
from families import cm4_v100, shutter, shutter_code, v100_contact as contact, v100_single as single
from shutter_replay import interrupt
from v100_hardware import ANALOG, hardware, sensors, shoe_trace, branch
from v100_replay import identify, release, tick
from v100_shoe_replay import RAM, Shoe
from verify_touch_contact import HEAD
import verify_sync
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0, UC_ARM_REG_SP as SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices/v100s/gr_controls"))
import targets
import lvgl

IMAGE = None
WAIT = {"v100s": 0x08024FB4, "v100c": 0x08024DDC, "v100n": 0x080245FC,
        "v100f": 0x08024F34, "v100o": 0x0802440C}
NAMES = tuple(contact.STARTUP)
M = single.LAYOUT
LAST = 0x081FF800 + 24 * 80


def boot(image, layout, source, record=None):
    targets.select_device(layout)
    hw = targets.profile(layout)
    q = lvgl.Board(image, start_ui=False)
    # Run the actual application scatter-loader over dirty extension RAM.
    state = shutter.SITES[layout].state
    q.wr(state, b"\x08" * 16)
    q.wr(hw.status + contact.LATCH, b"\xff" * 13)
    q.call(0x080081AC, end=0x0800827E)
    assert q.u.mem_read(state, 16) == bytes(16)
    assert q.u.mem_read(hw.status + contact.LATCH, 13) == bytes(13)
    if record is not None:
        q.wr(LAST, record)
    # Execute the two consecutive BLs on the native startup path. Loading
    # before identification would interpret the wrong settings layout.
    entry = contact.STARTUP[layout].call
    assert branch(image, entry + 4) == hw.load_record
    q.wr(contact.IDENTITY, contact.STARTUP[source].word, 4)
    q.call(entry, end=entry + 8)
    assert q.rd(contact.BOARDS[layout].busy - 4, 1) == 0x7B
    return q, hw


def save(q, hw):
    q.call(hw.save_record, hw.record)
    first = bytes(q.u.mem_read(hw.record, 80))
    q.call(hw.save_record, hw.record)
    second = bytes(q.u.mem_read(hw.record, 80))
    assert first == second, ("non-idempotent record", hw.device, first.hex(), second.hex())
    return second


class Wire:
    """Start from vendor initialization, no simulated camera or ready function."""

    def __init__(self, image, layout, source, *, role=3, gr=True, auxiliary=True, linked=False):
        self.layout = layout
        q, hw = boot(image, layout, source)
        self.q, self.hw = q, hw
        self.pos = hw.shoe + 0x18 + hw.first_row
        self.board = pin = contact.BOARDS[layout]
        self.labels = shutter_code.CONTACT_MODULES[layout, gr][0]
        self.radio, self.shots, self.durations, self.visits = [], [], [], []
        self.spi_reads, self.spi_writes, self.tx = [], [], bytearray()
        self.pending = None
        self.head, self.calculate = HEAD[layout]
        self.after_delay = None
        self.ready = hw.flash_state - 6
        pulse = self.ready + (22 if layout[-1] in "of" else 20)
        u = q.u

        def capture(cpu, pc, size, _):
            if pc == hw.short_send:
                self.radio.append(cpu.reg_read(R0))
            elif pc == self.head:
                self.shots.append(pc)
                return
            elif pc == hw.delay:
                if self.after_delay and cpu.reg_read(R0) == 40:
                    self.after_delay()
                return
            elif pc != WAIT[layout]:
                self.visits.append(pc)
                return
            cpu.reg_write(PC, cpu.reg_read(LR))

        for pc in (hw.short_send, WAIT[layout], hw.delay, self.head, hw.camera, hw.parser,
                   shutter.SITES[layout].accepted, contact.LINKS[layout].checksum,
                   shutter.SITES[layout].digital, *self.labels.values()):
            u.hook_add(UC_HOOK_CODE, capture, begin=pc, end=pc)
        u.hook_add(UC_HOOK_MEM_READ, lambda cpu, op, addr, *_: q.wr(addr, 0x10001, 4),
                   begin=0xE000E010, end=0xE000E010)
        u.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, op, addr, size, val, _: self.durations.append(val),
                   begin=pulse, end=pulse + 1)
        for op, log in ((UC_HOOK_MEM_READ, self.spi_reads), (UC_HOOK_MEM_WRITE, self.spi_writes)):
            u.hook_add(op, lambda cpu, event, addr, size, value, log: log.append(addr), log,
                       begin=0x40003C00, end=0x40003C1F)
        u.hook_add(UC_HOOK_MEM_WRITE, lambda u, op, a, n, v, _: self.tx.append(v & 255),
                   begin=0x40003C0C, end=0x40003C0C)

        # EXTI_PR is write-one-to-clear. A PB12 acknowledge must leave
        # a simultaneous PA15 request visible to the same IRQ handler.
        def acknowledge(u, op, a, n, v, _):
            if self.pending is not None:
                self.pending &= ~v

        def pending(u, op, a, n, v, _):
            if self.pending is not None:
                q.wr(a, self.pending, 4)

        u.hook_add(UC_HOOK_MEM_WRITE, acknowledge, begin=pin.pending, end=pin.pending)
        u.hook_add(UC_HOOK_MEM_READ, pending, begin=pin.pending, end=pin.pending)
        # GPIOB mapping and falling edge come from the actual startup call.
        init = branch(image, contact.STARTUP[layout].call - 0x6A)
        assert init == contact.STARTUP[layout].shoe_init
        q.call(init)
        assert q.rd(pin.imr) & pin.mask
        # PC8 has its own EXTI9_5 path. Exercise it as a second enabled
        # input without claiming it is physically wired to a given jack.
        if auxiliary:
            q.wr(pin.imr, q.rd(pin.imr) | pin.aux_mask, 4)
            q.wr(pin.aux_gpio, pin.aux_mask, 4)
        q.wr(pin.pending, 0, 4)
        q.wr(pin.gpio, 0, 4)
        self.spi_reads.clear()
        self.spi_writes.clear()
        if not linked:
            # Isolate manual edges even from the boot-time shoe constant.
            q.wr(hw.shoe + 9 + hw.first_row, 0)
            q.wr(hw.shoe + 5 + hw.first_row, 0)
        q.wr(hw.role, role)
        q.wr(hw.local_mode, bytes([1] * 6))
        q.wr(hw.flag_first, bytes([1] * 5))
        if layout == "v100c":
            q.wr(0x20000547, 1)
        self.power(30)

    def power(self, value):
        q, hw = self.q, self.hw
        q.wr(hw.power_first, bytes([value] * 5))
        q.wr(self.ready - 2, 495, 2)
        q.wr(self.ready, 1)
        self.clear()
        if self.calculate:
            q.call(self.calculate)

    def clear(self):
        self.radio.clear()
        self.shots.clear()
        self.durations.clear()

    def _exti(self, mask, vector=0xE0):
        q = self.q
        self.pending = mask
        q.u.reg_write(SP, q.sp)
        interrupt(q.u, q.rd(lvgl.BASE + vector) & ~1, lvgl.STOP)
        assert not self.pending, (self.layout, hex(self.pending))
        self.pending = None
        q.wr(self.board.pending, 0, 4)

    def edge(self, aux=False):
        if aux:
            self._exti(self.board.aux_mask, 0x9C)
        else:
            self._exti(self.board.mask)

    def press(self, ms=12, *, aux=False):
        release(self.q, self.layout, samples=ms, aux=aux)
        self.edge(aux)

    def strobe(self, high):
        q, pin = self.q, self.board
        assert q.rd(pin.imr) & 0x8000
        q.wr(0x40020010, int(high) << 15, 4)
        self._exti(0x8000)

    def spi(self, frame):
        q = self.q
        spi3 = q.rd(lvgl.BASE + (16 + 51) * 4) & ~1
        assert spi3 == contact.STARTUP[self.layout].spi_irq
        assert q.rd(0x40003C04) & 0x40
        for byte in frame:
            q.wr(0x40003C08, 3, 4)  # RXNE and TXE
            q.wr(0x40003C0C, byte, 4)
            interrupt(q.u, spi3, lvgl.STOP)

    def packet(self, cmd, *, middle=None, valid=True):
        """Enter the SPI3 IRQ byte-by-byte and optionally interrupt before checksum."""
        self.spi([cmd])
        size = self.q.rd(self.pos + 1, 1)
        assert 1 < size <= 25, (self.layout, cmd, size)
        self.spi([0] * (size - 2))
        if middle:
            middle()
        self.spi([(cmd + int(valid)) & 255])

    def settings(self):
        q, h = self.q, self.hw
        return tuple(bytes(q.u.mem_read(a, n)) for a, n in (
            (h.role, 32), (h.local_mode, 32), (h.power_first, 5), (h.flag_first, 5),
            (h.flash_state, 8), (self.ready, 1), (h.record, 80), (0x20000034, 2),
            (shutter.SITES[self.layout].state, 16), (h.status + contact.LATCH, 13),
        ))

    def check_isolation(self):
        self.check()
        assert not self.durations
        site = shutter.SITES[self.layout]
        for address in (site.accepted, site.digital, contact.LINKS[self.layout].checksum,
                        self.labels["contact_digital"], self.labels["contact_manual"]):
            assert address not in self.visits, hex(address)

    def check(self, n=0, *, head=None):
        expect = n if head is None else head
        assert len(self.shots) == expect, (self.layout, "head", self.shots, expect, self.radio)
        rf = [9] * n if self.q.rd(self.hw.role, 1) == 3 else []
        assert self.radio == rf, (self.layout, self.radio, rf)


def no_camera(image, layout, did, *, gr=True, single=True):
    w = Wire(image, layout, did, gr=gr)
    q, pin, hw = w.q, w.board, w.hw
    # Low through startup and charge completion is not a fresh closure.
    for elapsed in (0, 12, 20):
        tick(q, layout, elapsed)
        w.edge()
    w.check()
    w.press(3)
    w.check()
    w.press(4)
    w.check(1)
    # Re-inject the same low edge even with ready restored and time wrapped.
    for elapsed in (0, 9, 10, 11, 20, 120, 65536, 0xFFFFFFFE):
        q.wr(w.ready, 1)
        q.wr(hw.clock, elapsed, 4)
        w.edge()
        w.check(1)
    w.clear()
    w.press(4)
    w.check(1)
    w.power(30)
    w.press(9)
    w.check()
    w.press(4)
    w.check(1)
    durations = []
    for role in (0, 3):
        q.wr(hw.role, role)
        powers = []
        for power in (30, 50, 70):
            w.power(power)
            q.wr(hw.shoe + 5 + hw.first_row, int(power == 50))
            q.wr(hw.shoe + 9 + hw.first_row, 0xFF if power == 70 else 0)
            w.press()
            w.check(1)
            powers.append(w.durations[-1])
            assert q.rd(hw.power_first, 1) == power
        assert 0 < powers[2] < powers[1] < powers[0]
        durations.append(powers)
    q.wr(hw.shoe + 5 + hw.first_row, 0)
    q.wr(hw.shoe + 9 + hw.first_row, 0)
    # Explicitly arm a fresh edge for every rejection. Never treat a test
    # that forgot to re-arm the contact as evidence of a working guard.
    for address, bad in ((w.ready, 0), (w.ready, 2), (pin.busy - 7, 1), (pin.busy - 7, 2),
                         (pin.busy - 7, 3), (pin.inhibit, 1), (hw.role, 4), (hw.role + 21, 1),
                         (0x20000035, 128), (hw.local_mode, 17), (hw.local_mode, 2),
                         (hw.local_mode + 2, 0), (hw.flash_state, 26)):
        w.power(30)
        old = q.rd(address, 1)
        q.wr(address, bad)
        w.press()
        w.check()
        q.wr(address, old)
        w.edge()
        w.check()
    w.power(30)
    q.wr(hw.flag_first, 0)
    w.press()
    w.check(1, head=0)
    q.wr(hw.flag_first, 1)
    # A rejected low pulse cannot be delivered on wake, even if TIM5 was stopped.
    for asleep in (False, True):
        w.power(30)
        release(q, layout)
        q.wr(pin.busy, 1)
        if asleep:
            q.call(pin.suspend, end=pin.suspend + 4)
        else:
            w.edge()
        q.wr(pin.busy, 0)
        w.edge()
        w.check()
    # Losing the level, ready permission or inhibit during the original
    # 40 us delay must inhibit *both* the short command and head.
    for addr, value, size in ((pin.gpio, pin.mask, 4), (w.ready, 0, 1), (pin.inhibit, 1, 1)):
        w.power(30)
        w.after_delay = lambda: q.wr(addr, value, size)
        w.press()
        w.after_delay = None
        w.check()
        q.wr(addr, int(addr == w.ready), size)
    # A radio lock or disabled mode appearing during the native delay must
    # cancel the local path too. Returning role zero alone selects local M.
    for role in (0, 3):
        q.wr(hw.role, role)
        for addr, bad in ((0x20000035, 128), (hw.local_mode, 17)):
            w.power(30)
            old = q.rd(addr, 1)
            w.after_delay = lambda: q.wr(addr, bad)
            w.press()
            w.after_delay = None
            w.check()
            q.wr(addr, old)
            w.edge()
            w.check()
            w.press()
            w.check(1)
    # Simultaneous inputs, in both orders. Leave the sibling pending even
    # beyond the coincidence window. TIM5 must not preserve a stale claim.
    for aux_first in (True, False):
        for spacing in (0, 3, 9, 10, 12, 120):
            w.power(30)
            q.wr(pin.gpio, pin.mask, 4)
            q.wr(pin.aux_gpio, pin.aux_mask, 4)
            tick(q, layout, 12)
            q.wr(pin.gpio, 0, 4)
            q.wr(pin.aux_gpio, 0, 4)
            w.edge(aux_first)
            w.check(1)
            q.wr(w.ready, 1)
            q.wr(pin.pending, pin.mask if aux_first else pin.aux_mask, 4)
            tick(q, layout, spacing)
            w.edge(not aux_first)
            w.check(1)
            # After the window, a real electrical release on the other
            # line may start an independent exposure even if one is held.
            w.power(30)
            w.press(aux=not aux_first)
            w.check(1)
    for _ in range(16):
        w.power(50)
        w.press(10)
        w.edge()
        w.check(1)
    assert w.labels["contact_manual"] in w.visits and w.labels["contact_irq"] in w.visits
    assert shutter.SITES[layout].digital not in w.visits
    if single:
        assert hw.parser not in w.visits and hw.camera not in w.visits and not w.spi_writes
    return durations


def check_records(did, before, image, *, enhanced):
    """Boot each existing record, save on the new image, boot the old firmware again."""
    selector = 0x080BF3AC if did == "v100c" else 0x080BF3F0
    for group in range(16):
        old, hw = boot(before, did, did)
        old.wr(hw.role, 4)
        old.call(selector, group)
        original = save(old, hw)
        q, app = boot(image, M, did, original)
        assert q.call(0x080BF42C) == group, (did, group, "upgrade")
        # The loader must select the live BC slot, not just translate a
        # display label. A-E have independent slots, F/0..9 share one.
        rx = cm4_v100.NATIVE_TTL_RX_SPECS[M]
        dst = (group + 10) % 16
        slot = min(6, group + 1)
        assert q.rd(rx["cur_g"], 1) == slot and q.rd(rx["rx_s"] + 2, 1) == dst
        q.call(rx["fn"], dst, 0xBC, group + 40)
        q.call(rx["fn"], (dst + 1) % 16, 0xBC, 90)
        assert q.rd(app.power_first + slot, 1) == group + 40, (did, group, "BC isolation")
        restored = save(q, app)
        assert restored[9] == original[9] and restored[70] == original[70]
        previous, _ = boot(before, did, did, restored)
        assert previous.call(selector + 0x3C) == group, (did, group, "restore")
        assert previous.rd(hw.power_first + slot - int(did == "v100c"), 1) == group + 40
    for local, enabled, e_mode in ((0, 1, 1), (1, 0, 0), (1, 1, 2), (1, 1, 1)):
        old, hw = boot(before, did, did)
        old.wr(hw.role, 3)
        old.wr(hw.local_mode, b"\x01" * 6)
        old.wr(hw.power_first, bytes([10, 20, 30, 40, 50, 60, 70]))
        old.wr(hw.flag_first, b"\x01" * 5)
        old.wr(shutter.LOCAL_METER[did][-1], 1)
        if did == "v100c":
            old.wr(0x20000547, local)
            old.wr(hw.flag_first, enabled)
            old.wr(hw.mode + 4, e_mode)
            old.wr(hw.fec + 4, 6)
            old.wr(hw.enabled + 4, int(e_mode != 2))
        original = bytearray(save(old, hw))
        # Exercise KEY, optical, step and anti-replay bits independently
        # from Gr. Only S shares the low bits with the TCM selector.
        profile = devices.load(did).SPEC.ext_sl
        if enhanced:
            original[profile.thiery_persist_off] |= 0xE0
        original[profile.flash_last_off] = 0xAA
        q, app = boot(image, M, did, bytes(original))
        assert q.rd(shutter.LOCAL_METER[M][-1], 1) == 1
        assert q.rd(app.status + 0x10, 1) == q.rd(app.status + 0x11, 1) == int(enhanced)
        if did == "v100c":
            assert q.rd(app.flag_first, 1) == local * enabled
            assert q.rd(app.enabled, 1) == enabled
            assert q.u.mem_read(app.power, 4) == bytes([10, 20, 30, 40])
            assert q.rd(app.power + 4, 1) == 50
            assert q.rd(0x1000FD18 + 207, 1) == (114, 51, 0)[e_mode]
        restored = save(q, app)
        for pos in (9, 13, *range(16, 31), 59, 68, 70, 76, 77, 78, 79):
            assert restored[pos] == original[pos], (did, pos, restored[pos], original[pos])
        previous, _ = boot(before, did, did, restored)
        assert previous.rd(shutter.LOCAL_METER[did][-1], 1) == 1
        assert previous.u.mem_read(hw.power_first, 6) == bytes([10, 20, 30, 40, 50, 60])
        if did == "v100c":
            assert previous.rd(hw.mode + 4, 1) == e_mode
            assert previous.rd(hw.enabled + 4, 1) == int(e_mode != 2)
            assert previous.rd(0x20000547, 1) == local
            assert previous.rd(hw.flag_first, 1) == enabled
            again, app = boot(image, M, did, restored)
            assert again.rd(app.flag_first, 1) == local * enabled
            if local and not enabled:
                # Enabling only A in the common UI must not turn on the head.
                again.wr(app.enabled, 1)
                again.wr(app.mode, 1)
                changed = save(again, app)
                assert changed[41] & 1 and changed[8] == 0


class Single(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not __debug__:
            raise RuntimeError("Do not run these instruction checks with -O")
        example = devices.load("v100c").DEVICE["image"]
        cls.inputs = Path(common.resolve_repo_path(example)).parents[3]
        if not (cls.inputs / example).exists():
            if IMAGE is not None:
                raise FileNotFoundError("The five registered V100 inputs and RC9 baselines are required")
            raise unittest.SkipTest("No local V100 inputs")
        cls.bases = single.sources(cls.inputs)
        rebuilt = single.build(cls.inputs)
        cls.image = rebuilt if IMAGE is None else IMAGE.read_bytes()
        if rebuilt != cls.image:
            raise ValueError("Supplied V100 image differs from the reproducible build")
        cls.outputs = {}
        cls.stock = {}
        for did in NAMES:
            mod = devices.load(did)
            stock = cls.stock[did] = (cls.inputs / mod.DEVICE["image"]).read_bytes()
            for gr in (False, True):
                cls.outputs[did, gr] = mod.apply(stock, 0xD789, {"tx_gr_scroll": gr})[0]
        print("V100", len(cls.image), hashlib.sha256(cls.image).hexdigest(), flush=True)

    def test_image_contract(self):
        self.assertTrue(v100_image.detected(self.image))
        self.assertIn(b"Model: V100 M\0", self.image)
        self.assertIn("产品型号: V100 M\0".encode(), self.image)
        for label in (b"V100 O", b"+Godox", b"OEM"):
            self.assertNotIn(label, self.image)
        v100_image.validate(self.image)
        for pos in (0, v100_image.CALL, v100_image.OFFSET, v100_image.DIGEST,
                    v100_image.LIMIT - 1, single.SHOE, len(self.image) - 1):
            damaged = bytearray(self.image)
            damaged[pos] ^= 1
            self.assertTrue(v100_image.detected(damaged))
            with self.assertRaises(ValueError):
                v100_image.validate(damaged)
        for raw in self.outputs.values():
            self.assertFalse(v100_image.detected(raw))
        for n in (v100_image.CALL + 4, v100_image.DIGEST, len(self.image) - 1):
            self.assertTrue(v100_image.detected(self.image[:n]))
            with self.assertRaises(ValueError):
                v100_image.validate(self.image[:n])

    def test_identity(self):
        # None of these unknown words may turn a stale 0x7B into permission.
        for did in NAMES:
            with self.subTest(source=did):
                word = contact.STARTUP[did].word
                image = self.outputs[did, True]
                q, hw = boot(image, did, did)
                self.assertEqual(q.rd(hw.shoe + 9 + hw.first_row, 1), word & 255)
                for other in NAMES:
                    if other != did:
                        entry = contact.STARTUP[did].call
                        q.wr(contact.IDENTITY, contact.STARTUP[other].word, 4)
                        q.call(entry, end=entry+4)
                        self.assertFalse(q.rd(contact.BOARDS[did].busy - 4, 1))
                w = Wire(self.image, M, did)
                self.assertEqual(w.q.rd(contact.IDENTITY), word)
                for bad in (0, 0xFFFFFFFF, word & 255, word ^ 0x10000, 0x55101A00, 0x55101A06):
                    entry = contact.STARTUP[M].call
                    w.q.wr(contact.IDENTITY, bad, 4)
                    w.q.call(entry, end=entry+4)
                    self.assertEqual(w.q.rd(w.board.busy - 4, 1), 0)
                    w.press()
                    w.check()
                    identify(w.q, M, did)

    def test_peripherals_and_protection(self):
        expected = hardware(self.bases[M], M)
        manual = hardware(self.image, M)
        self.assertEqual(manual, expected)
        reads = sensors(self.image, M, targets.profile(M).flash_state - 6)
        self.assertEqual([len(t) for t in expected.values()], [454, 31, 71, 71, 23, 34, 64, 47, 116])
        self.assertEqual(self.image[single.SHOE:], b"\xff" * 32768)
        for silent in (False, True):
            self.assertEqual(shoe_trace(self.image, M, update=True, silent=silent), [b"\xc5\x01"])
        ext = devices.load(M).SPEC.ext_sl
        for did in NAMES:
            with self.subTest(source=did):
                hw = targets.profile(did)
                profile = devices.load(did).SPEC.ext_sl
                for raw in (self.stock[did], self.bases[did], self.outputs[did, True]):
                    self.assertEqual(hardware(raw, did), expected)
                    self.assertEqual(sensors(raw, did, hw.flash_state - 6), reads)
                carrier = single.carrier(did, self.bases[did], 0xD789)
                self.assertEqual(hardware(carrier, did), manual)
                self.assertEqual(shoe_trace(carrier, did, update=True), [b"\xc5\x01"])
                for name, count in (("m81_va", 81), ("m101_va", 101)):
                    table = single._slice(self.bases[did], getattr(profile, name), 2 * count)
                    self.assertEqual(single._slice(self.image, getattr(ext, name), 2 * count), table)
                # Positive control proves the shoe sender really transmits
                # the correct board image when given a nonempty slot.
                frames = shoe_trace(self.outputs[did, True], did, update=True)
                self.assertEqual(sum(p[0] == 0xC0 for p in frames), 512)
                self.assertEqual(sum(p[0] == 0xC1 for p in frames), 32)

    def test_resident_shoes(self):
        """Couple each unmodified shoe to the very same main image."""
        for did in NAMES:
            with self.subTest(source=did):
                w = Wire(self.image, M, did, linked=True)
                q, h = w.q, w.hw
                self.assertEqual(q.rd(h.shoe + 10, 1), contact.STARTUP[did].word & 255)
                # No reply to the startup sender. Its physical DR writes
                # must be bounded, with no update request even on timeout.
                q.wr(0x40003C08, 2, 4)
                q.call(contact.STARTUP[M].shoe_update)
                self.assertEqual(w.tx, b"\xc5\x01\xc7" * 3)
                self.assertEqual(q.rd(0x40020000) >> 30, 0)
                before = w.settings()
                shoe = Shoe(self.stock[did], did, w)
                p = shoe.spec
                shoe.wr(RAM + p.timer, 3999, 2)
                shoe.wr(RAM + p.fault, 1)
                shoe.invoke(p.start)
                hello, (request, data) = shoe.frames
                self.assertEqual(hello, (b"\xc7\x01\xc9", b"\xc7"))
                self.assertEqual(request, b"\xd0")
                self.assertEqual(len(data), 24)
                self.assertEqual(data[23], (0xD1 + sum(data[:23])) & 255)
                self.assertEqual((data[0], data[2]), (0x10, 1))
                self.assertEqual(shoe.decodes, 1)
                role, mode, timer, fault = shoe.state()
                self.assertEqual((role, mode & 3, timer, fault), (3, 1, 0, 0))
                self.assertEqual(q.rd(h.shoe + 2, 1), 20)
                # Execute the shoe's own B0 builder/sender and E0 check.
                self.assertEqual(shoe.invoke(p.report), 0)
                report, ack = shoe.frames[-1]
                self.assertEqual((report[0], len(report), ack), (0xB0, 25, b"\xb0"))
                # The real short senders select B1/B2 or use a command
                # argument (B5). The receiving layout must match each.
                self.assertEqual(shoe.invoke(p.short, 0xB5, 30), 0)
                short, ack = shoe.frames[-1]
                self.assertIn(short[0], (0xB1, 0xB2, 0xB5))
                self.assertEqual(ack, short[:1])
                shoe.wr(RAM + p.retries, 3)
                shoe.invoke(p.echo)
                self.assertEqual(shoe.frames[-1][0][0], 0xE0)
                self.assertEqual(shoe.rd(RAM + p.retries), 0)
                self.assertEqual(w.settings(), before)
                # Repeat, damage a changed status, then recover. Identical
                # frames service the watchdog without decoding twice.
                shoe.wr(RAM + p.timer, 99, 2)
                self.assertEqual(shoe.invoke(p.poll), 0)
                self.assertEqual((shoe.decodes, shoe.state()[2]), (1, 0))
                w.check_isolation()
                q.wr(h.role, 0)
                w.power(100)
                shoe.wr(RAM + p.timer, 123, 2)
                shoe.wr(RAM + p.fault, 1)
                shoe.corrupt = True
                self.assertEqual(shoe.invoke(p.poll), 1)
                self.assertEqual(shoe.state(), (3, mode, 123, 1))
                self.assertEqual(shoe.decodes, 1)
                shoe.corrupt = False
                self.assertEqual(shoe.invoke(p.poll), 0)
                self.assertEqual(shoe.state(), (0, mode, 0, 0))
                self.assertEqual(shoe.decodes, 2)
                self.assertEqual(shoe.frames[-1][1][14], 0x50)
                self.assertEqual(q.rd(h.power_first, 1), 100)
                w.check_isolation()
                # Digital traffic cannot grant ready or replay a rejected closure.
                analog = ANALOG[M]
                for sample, ready in ((401, 0), (495, 1)):
                    q.wr(analog.sample + 2, sample, 2)
                    for _ in range(12):
                        q.call(analog.ready)
                    shoe.invoke(p.poll)
                    self.assertEqual(q.rd(w.ready, 1), ready)
                    if not ready:
                        w.press()
                    else:
                        w.edge()  # held through charge completion
                    w.check()
                w.press()
                w.check(1)
                shoe.invoke(p.poll)
                w.edge()
                w.check(1)
                print(json.dumps(dict(shoe=did, mode=mode, polls=w.visits.count(h.camera),
                                      decodes=shoe.decodes, edges=len(w.shots))), flush=True)

    def test_link_isolation(self):
        for did in NAMES:
            native = single.carrier(did, self.bases[did], 0xD789)
            for layout, image in ((did, native), (M, self.image)):
                with self.subTest(source=did, layout=layout, universal=image is self.image):
                    w = Wire(image, layout, did, linked=True)
                    q, h = w.q, w.hw
                    w.clear()  # C/N precompute pulse widths during power setup
                    before = w.settings()
                    sizes = {**dict.fromkeys(range(0xB0, 0xBA), 3), 0xB0: 25, 0xB6: 9,
                             0xC2: 3, 0xC4: 3, 0xC7: 3, 0xC9: 3, 0xE0: 8}
                    sizes[contact.LINKS[did].four_byte] = 4
                    for cmd, size in sizes.items():
                        body = [cmd, *([0xD0, 0xB6, 0xFF, 0x01, 0x7B] * 5)[:size - 2]]
                        for valid in (False, True):
                            w.strobe(False)
                            w.tx.clear()
                            w.spi(body)
                            self.assertEqual(q.rd(w.pos, 1), size - 1)
                            self.assertFalse(w.tx)
                            w.spi([(sum(body) + int(valid)) & 255])
                            self.assertEqual(q.rd(w.pos, 1), 0)
                            self.assertEqual(len(w.tx), 2 if valid else 0)
                            if valid and cmd != 0xE0:
                                self.assertEqual(w.tx, bytes([cmd, 255]))
                            self.assertEqual(w.settings(), before)
                    # No image checksum response or application dispatcher.
                    w.tx.clear()
                    for unknown in (0x00, 0xC0, 0xC1, 0xC5, 0xCF, 0xD1, 0xFF):
                        w.strobe(False)
                        w.spi([unknown])
                        self.assertFalse(q.rd(w.pos, 1))
                    w.spi([0xB0, 0xD0, 0xB6])
                    self.assertEqual(q.rd(w.pos, 1), 3)
                    w.strobe(True)
                    w.strobe(False)
                    self.assertEqual(q.rd(w.pos, 1), 0)
                    self.assertFalse(w.tx)
                    self.assertNotIn(h.camera, w.visits)
                    w.spi([0xD0])
                    self.assertIn(h.camera, w.visits)
                    self.assertEqual(len(w.tx), 25)
                    self.assertEqual(w.tx[23], (0xD1 + sum(w.tx[:23])) & 255)
                    self.assertEqual(w.settings(), before)
                    w.check_isolation()
                    # No dependence on an idle parser. A real qualified
                    # contact during a B6 may fire once, its ACK never may.
                    w.strobe(False)
                    w.packet(0xB6, middle=w.press)
                    w.check(1)
                    w.edge()
                    w.check(1)
                    # Both lines on the shared EXTI vector, in the same IRQ.
                    w.power(30)
                    release(q, layout, samples=12)
                    w._exti(w.board.mask | 0x8000)
                    w.check(1)
                    w._exti(w.board.mask | 0x8000)
                    w.check(1)

    def test_link_standby(self):
        # Native wake tail: shoe init, internal pulse and RAM resets.
        wake = {"v100c": 0x0801FCC0, "v100n": 0x0801F420, "v100s": 0x0801FEE0,
                "v100f": 0x0801FDD8, "v100o": 0x0801F34C}
        for did in NAMES:
            native = single.carrier(did, self.bases[did], 0xD789)
            for layout, image in ((did, native), (M, self.image)):
                with self.subTest(source=did, layout=layout, universal=image is self.image):
                    w = Wire(image, layout, did, linked=True)
                    q, h, pin = w.q, w.hw, w.board
                    release(q, layout)
                    q.wr(h.shoe, 1)  # native request to suspend on the next poll
                    w.strobe(False)
                    w.spi([0xD0])
                    self.assertTrue(w.tx[0] & 1)
                    self.assertEqual(q.rd(pin.busy, 1), 1)
                    w.strobe(True)
                    w.edge()
                    w.check()
                    entry = wake[layout]
                    self.assertEqual(branch(image, entry), contact.STARTUP[layout].shoe_init)
                    self.assertEqual(branch(image, entry + 4), branch(image, contact.STARTUP[layout].shoe_update + 0x16))
                    q.call(entry, end=entry + 0x36)
                    self.assertEqual(q.rd(pin.busy, 1), 0)
                    w.strobe(False)
                    w.tx.clear()
                    w.spi([0xD0])
                    self.assertEqual((len(w.tx), w.tx[0] & 1), (25, 0))
                    w.edge()
                    w.check()
                    w.press()
                    w.check(1)

    def test_saved_settings(self):
        for did in NAMES:
            for name, source in (("RC9", self.bases[did]), ("brand", self.outputs[did, True])):
                with self.subTest(source=did, profile=name):
                    check_records(did, source, self.image, enhanced=name == "brand")

    def test_center_only(self):
        """Leave PA15 idle. The only external stimulus is PB12."""
        for did in NAMES:
            with self.subTest(source=did):
                w = Wire(self.image, M, did, auxiliary=False)
                p, q, hw = w.board, w.q, w.hw
                self.assertEqual(q.rd(p.imr), p.mask | 0x8000)
                reads = []
                for address in (p.aux_gpio, 0x40020010, hw.shoe + 5 + hw.first_row, hw.shoe + 9 + hw.first_row):
                    q.u.hook_add(UC_HOOK_MEM_READ, lambda u, op, a, *_: reads.append(a), begin=address, end=address)
                for role in (0, 3):
                    q.wr(hw.role, role)
                    for power, expected in ((30, 276), (50, 124), (70, 67)):
                        w.power(power)
                        w.press()
                        w.check(1)
                        self.assertEqual(w.durations[-1], expected)
                self.assertEqual(reads, [])
                self.assertEqual(w.spi_reads, [])
                self.assertEqual(w.spi_writes, [])

    def test_s_legacy_tcm_limit(self):
        # Stock RC9 does not mask the enhanced profile bits. Verify both
        # readers see exactly their pre-migration result. The enhanced
        # reader keeps TCM, while RC9's own validation falls back to OFF.
        did = "v100s"
        q, hw = boot(self.outputs[did, True], did, did)
        record = bytearray(save(q, hw))
        record[78] = 0xE1
        current, app = boot(self.image, M, did, record)
        restored = save(current, app)
        self.assertEqual(restored[78], 0xE1)
        for raw, result in ((self.bases[did], 0), (self.outputs[did, True], 1)):
            for candidate in (record, restored):
                old, _ = boot(raw, did, did, candidate)
                self.assertEqual(old.rd(shutter.LOCAL_METER[did][-1], 1), result)

    def test_mixed_inputs(self):
        for did in NAMES:
            for gr in (False, True):
                raw = self.outputs[did, gr]
                digital = shutter.SITES[did].digital
                for valid in (False, True):
                    with self.subTest(model=did, gr=gr, checksum=valid):
                        w = Wire(raw, did, did, gr=gr)

                        def partial():
                            w.press()
                            w.check()

                        # No manual frame during an incomplete packet.
                        # If the checksum arrives, dispatch exactly once.
                        w.packet(0xB6, middle=partial, valid=valid)
                        w.edge()
                        self.assertEqual(w.radio, [25] if valid else [])
                        self.assertFalse(w.shots)
                        self.assertEqual(w.visits.count(digital), int(valid))
                        if not valid:
                            w.packet(0xB6)
                            self.assertFalse(w.radio, "a later packet inherited a damaged edge")
                for elapsed in (0, 120):
                    with self.subTest(model=did, gr=gr, held=elapsed):
                        w = Wire(raw, did, did, gr=gr)
                        w.press()
                        w.check(1)
                        w.q.wr(w.ready, 1)
                        tick(w.q, did, elapsed)
                        w.packet(0xB6)
                        w.edge()
                        w.check(1)
                        self.assertNotIn(digital, w.visits)
                        w.packet(0xB7)
                        w.clear()
                        w.packet(0xB6)
                        w.press()
                        self.assertEqual(w.radio, [25])
                # A B7 ends the digital transaction. A qualified new
                # manual contact is usable again without cycling power.
                w = Wire(raw, did, did, gr=gr)
                w.packet(0xB7)
                w.press()
                w.check()
                w.q.wr(w.hw.clock, 252, 4)
                w.edge()
                w.check()
                w.press()
                w.check(1)

    def test_single_and_extensions(self):
        for did in NAMES:
            with self.subTest(source=did):
                result = no_camera(self.image, M, did)
                self.assertEqual(result, [[276, 124, 67]] * 2)
                for gr in (False, True):
                    native = single.carrier(did, self.bases[did], 0xD789, gr=gr, verify=True)
                    brand = self.outputs[did, gr]
                    labels, digest, blob, _ = shutter_code.CONTACT_MODULES[did, gr]
                    for raw in (native, brand):
                        self.assertEqual(single._slice(raw, contact.START, len(blob)), blob)
                    self.assertEqual(single._slice(native, shutter.SITES[did].start, 32), b"\xff" * 32)
                    self.assertEqual(no_camera(native, did, did, gr=gr), result)
                    self.assertEqual(no_camera(brand, did, did, gr=gr, single=False), result)
                    configure, replay, q = verify_sync.v100(did, brand, compact=not gr)
                    visits = []
                    q.u.hook_add(UC_HOOK_CODE, lambda *_: visits.append(1),
                                 begin=labels["contact_irq"], end=labels["contact_irq"])
                    for high in (0, 1):
                        configure("TTL", "M", 0)
                        row = replay("late", high, True, duplicate=True)
                        self.assertEqual(row["dispatch"], 1)
                        self.assertEqual(sum(f in ("d5", "d519") for f in row["frames"]), 1)
                        self.assertGreaterEqual(len(visits), 2)
                        visits.clear()
                print(json.dumps({"identity": did, "pulses": result, "tx": "D509"}), flush=True)


if __name__ == "__main__":
    if "--image" in sys.argv:
        index = sys.argv.index("--image")
        IMAGE = Path(sys.argv[index + 1])
        del sys.argv[index:index + 2]
    unittest.main()
