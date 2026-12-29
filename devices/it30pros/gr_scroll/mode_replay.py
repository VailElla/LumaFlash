"""Touch and wheel through real CC2500 FIFO bytes to a separate receiver."""
from __future__ import annotations

import struct

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R4 as R4, UC_ARM_REG_R6 as R6,
    UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC,
)

import antireplay
import mode_link
from devices import load
from families import cm4_proii as core, mode_radio, shutter
from lvgl import check
from menu import Menu, LINK, KEY_TILE, CN, EN
import settings
from targets import hw

S = load(hw.device).SPEC
CLOCK = shutter.SITES[hw.device].clock
ENTRY, SHOT = mode_radio.IT[hw.device]
IDENT = S.rf_state_addr + 3
MODE, STATE = core.EXT_RAM_KEY_MODE, mode_radio.IT_STATE
KEY = 0xD789
REGISTERS = (4, 5, 6, 8, 13, 14, 15, 19)


class Radio(Menu):
    physical = False

    def skip_io(self, u, addr, *_):
        if addr != hw.fifo or not self.physical:
            u.reg_write(PC, u.reg_read(LR))

    def __init__(self, image, *, receiver=False, start=0):
        super().__init__(image)
        self.frames.clear()
        self.wire = []
        self.reg = {}
        self.fifo = None
        self.rx_bytes = []
        self.physical = True
        self.byte(hw.role, 4 if receiver else 3)
        self.byte(hw.channel, 17)
        self.byte(hw.id, 5)
        self.byte(IDENT, 5)
        self.byte(MODE, start)
        self.byte(core.EXT_RAM_AR_SYNCED, 255)
        self.byte(hw.dirty, 0)
        for fn in (S.write_reg + 4, S.cs_wait, S.strobe, S.post_fn, S.ext.spi_rx_va):
            self.u.hook_add(UC_HOOK_CODE, self.hardware, begin=fn, end=fn)
        self.poll(0)
        if self.bl(S.ext.rx_read_va + 10) == S.ext.spi_rx_va:
            # Without the AR hooks, channel selection programs the frequency.
            # The standard four-byte radio format is fixed at initialization.
            self.reg.update({6: 4, 8: 0, 19: 0x22})
            self.call(S.ext.set_ch_va, self.byte(hw.channel))

    def hardware(self, u, pc, *_):
        if pc == S.write_reg + 4:
            sp = u.reg_read(SP)
            address, value, r4, r5, r6, lr = struct.unpack("<6I", u.mem_read(sp, 24))
            self.reg[address] = value & 255
            u.reg_write(SP, sp + 24)
            for i, val in enumerate((r4, r5, r6)):
                u.reg_write(R4 + i, val)
            u.reg_write(PC, lr)
            return
        if pc == S.ext.spi_rx_va:
            u.reg_write(R0, self.rx_bytes.pop(0))
        if pc == S.strobe:
            value = u.reg_read(R0)
            if self.fifo is None:
                if value == 0x7f:
                    self.fifo = bytearray()
            elif len(self.fifo) < self.reg[6]:
                self.fifo.append(value)
            else:
                check(value == 0x35, "Missing transmit strobe")
                self.wire.append((self.config(), bytes(self.fifo)))
                self.fifo = None
        u.reg_write(PC, u.reg_read(LR))

    def config(self):
        return tuple(self.reg[i] for i in REGISTERS)

    def poll(self, now):
        role = self.byte(hw.role)
        site = S.poll_tx_va if role == 3 else S.poll_rx_va
        self.u.mem_write(CLOCK, struct.pack("<I", now))
        self.u.reg_write(R6, hw.role)
        self.call(site, end=site + 18)

    def send(self, *, secure=True):
        saved = self.rd(hw.buf)
        self.wire.clear()
        self.frames.clear()
        # The display harness advances LVGL time during animation without
        # running the radio task. Replay its intervening foreground polls.
        now = self.rd(STATE + 4, 2)
        self.poll(now)
        check(not self.wire, "No settling interval")
        for i in range(15):
            self.poll(now + 100 + 6 * i)
            check(self.rd(hw.buf) == saved, "Shot FIFO was not restored")
        check(len(self.wire) == (37 if secure else 24), f"Expected one operation, got {len(self.wire)} packets")
        batches = ((2, 0, 13), (1, 13, 12), (0, 25, 12)) if secure else ((1, 0, 12), (0, 12, 12))
        for profile, offset, size in batches:
            batch = self.wire[offset:offset + size]
            sync = KEY ^ 5 if profile else 50024 // 6
            decoder = mode_link.Decoder()
            key = antireplay.derive_master_key_128(KEY, salt=mode_link.DOMAIN)
            for config, raw in batch:
                check(config[:2] == (sync >> 8, sync & 255), "Wrong carrier")
                if profile == 2:
                    checked = antireplay.unpack_secure_frame(KEY, raw, channel=18, rf_id=5)
                    check(checked["ok"], "Invalid protected packet")
                    raw = checked["payload4"]
                check(mode_link.fragment(raw), "Unexpected shot or property")
                decoder.feed(raw, key, 18, 5, 100)
            check(decoder.pending and decoder.pending.target == self.byte(MODE), "Target/label mismatch")
        return self.wire

    def listen(self, wire, now):
        # Filter by actual SYNC, length, whitening, frequency and preamble.
        self.u.mem_write(CLOCK, struct.pack("<I", now))
        received = 0
        for config, raw in wire:
            if config != self.config():
                continue
            self.rx_bytes = list(raw)
            ptr = 0x2001FC80
            self.u.reg_write(R6, ptr)
            # The same 24-byte call site either performs the four stock
            # single-byte reads or enters the authenticated burst routine.
            start = S.ext.rx_read_va + 10
            self.call(start, end=start + 24)
            packet = bytes(self.u.mem_read(ptr, 4))
            check(not self.rx_bytes and mode_link.fragment(packet), "RX FIFO rejected a matching packet")
            self.call(ENTRY, *packet[1:])
            received += 1
        check(received in (12, 13), f"Receiver matched {received} packets")


def verify_mode(image, *, gr=True, strip=False, secure=True):
    # Without Gr the native TTL TX/RX tiles follow KEY, optical, shoot and PIN.
    slot = LINK if gr else KEY_TILE + 6
    modes = range(3 if secure else 2)
    tx = Radio(image)
    tx.tile_top = 60 if strip else 40
    tx.switch(3)
    if not gr:
        language = EN if tx.byte(hw.language) else CN
        for index in (4, 5):
            tx.goto(KEY_TILE + index)
            check(tx.caption() == language[index - 1][0], f"Unexpected TTL title {tx.caption()!r}")
    tx.goto(slot)
    check(tx.caption() == "Mode Link OFF", "Upgrade default")
    tx.menu_press()
    check(tx.caption() == "Mode Link ON" and tx.byte(hw.dirty), "Link toggle")
    tx.goto(KEY_TILE)
    for target in modes:
        if target:
            tx.click()
        check(tx.byte(MODE) == target, "Wheel commit")
        wire = tx.send(secure=secure)
        for start in modes:
            rx = Radio(image, receiver=True, start=start)
            rx.byte(SHOT, 1)
            rx.listen(wire, 10)
            rx.poll(20)
            check(rx.byte(MODE) == start and not rx.byte(hw.dirty), "Changed during exposure")
            rx.byte(SHOT, 0)
            rx.poll(40)
            check(rx.byte(MODE) == target and bool(rx.byte(hw.dirty)) == (start != target),
                  "Idle mode or duplicate write")
            check(rx.config() == tx.config() and not rx.wire, "Carrier mismatch or echoed command")
            check((rx.byte(hw.channel), rx.byte(IDENT), rx.byte(hw.id), rx.byte(hw.role)) == (17, 5, 5, 4),
                  "Unexpected address change")
            saved = settings._pack(rx.u)
            cold = settings._cpu(image)
            settings._boot(cold, saved)
            check(cold.mem_read(MODE, 1)[0] == target, "RX mode lost across reboot")
    if not secure:
        # A three-mode peer can request AR on either four-byte carrier.
        # A two-mode build must leave the selected radio and record intact.
        key = antireplay.derive_master_key_128(KEY, salt=mode_link.DOMAIN)
        props = mode_link.encode(key, 18, 5, mode_link.AR, 77, 1, 0)
        for start in modes:
            rx = Radio(image, receiver=True, start=start)
            before = rx.config()
            rx.listen([(before, p) for p in props], 10)
            rx.poll(40)
            check(rx.byte(MODE) == start and rx.config() == before and not rx.byte(hw.dirty),
                  "Unsupported AR request changed the receiver")
    record = settings._pack(tx.u)
    cold = settings._cpu(image)
    settings._boot(cold, record)
    check(cold.mem_read(STATE, 2) == b"\x01\x00" and cold.mem_read(MODE, 1)[0] == modes[-1],
          "Missing TX setting or phantom send")
    tx.goto(slot)
    tx.click()
    tx.wire.clear()
    tx.poll(tx.rd(CLOCK) + 120)
    check(tx.caption() == "Mode Link OFF" and not tx.wire, "Disable transmitted")
    rx.switch(3)
    check(rx.byte(rx.tile(slot) + 0x1c) & 1, "A receiver exposed the sender switch")
    return len(modes) ** 2
