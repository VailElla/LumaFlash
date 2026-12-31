"""Run the resident V100 shoe applications on a second, isolated M-class CPU.

Exercise their GPIO bit loops, checksum, decoder and watchdog servicing.
The simulated bus is synchronous at byte boundaries. It models neither
interrupt latency nor any camera-facing electrical or protocol behaviour.
"""
from __future__ import annotations

from typing import NamedTuple

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

from v100_hardware import CPU, SHOE

FLASH = 0x08000000
RAM = 0x20000000
PA = 0x48000000
PB = PA + 0x400


class Resident(NamedTuple):
    # Offsets in the original shoe MCU's own address space.
    start: int
    poll: int
    decode: int
    report: int
    short: int
    delays: tuple[int, int, int]
    timer: int
    fault: int
    role: int
    mode: int
    retries: int

    @property
    def echo(self):
        return self.start - 0x128  # E0 request and response check


SHOES = {
    "v100c": Resident(0x548C, 0x567C, 0x7AB0, 0x5618, 0x5830, (0x77C4, 0x5342, 0x5320),
                      0x116, 0x14B, 0x10E, 0x100, 0x11A),
    "v100n": Resident(0x4CB8, 0x4E74, 0x6484, 0x4E10, 0x5024, (0x5FA0, 0x4B6E, 0x4B4C),
                      0x234, 0x265, 0x22E, 0x224, 0x236),
    "v100s": Resident(0x667C, 0x67C8, 0x91CC, 0x6750, 0x6A68, (0x7D78, 0x652E, 0x6508),
                      0x118, 0x14F, 0x111, 0x106, 0x11A),
    "v100f": Resident(0x4E98, 0x4FB0, 0x67F8, 0x4F4C, 0x51A0, (0x5FF8, 0x4D4E, 0x4D2C),
                      0x224, 0x259, 0x21F, 0x214, 0x226),
    "v100o": Resident(0x439C, 0x44B4, 0x5D64, 0x4450, 0x4690, (0x59A0, 0x4252, 0x4230),
                      0x15E, 0x194, 0x159, 0x14F, 0x160),
}


class Shoe(CPU):
    def __init__(self, stock, did, main):
        super().__init__(b"")
        self.spec = profile = SHOES[did]
        self.main = main
        self.u.mem_write(FLASH + 0x2000, stock[SHOE:])
        self.u.mem_map(PA, 0x2000)
        self.frames = []
        self.decodes = 0
        self.corrupt = False
        self.selected = False
        self.mosi = 0

        def wait(u, pc, size, _):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        def decoded(*_):
            self.decodes += 1

        for delay in profile.delays:
            self.u.hook_add(UC_HOOK_CODE, wait, begin=FLASH + delay, end=FLASH + delay)
        self.u.hook_add(UC_HOOK_CODE, decoded, begin=FLASH + profile.decode, end=FLASH + profile.decode)
        self.u.hook_add(UC_HOOK_MEM_WRITE, self._gpio, begin=PA, end=PB + 0x28)

    def _gpio(self, u, op, address, size, value, _):
        # PA15 frames each exchange. The original shoe shifts PB5 out and
        # samples PB4 on PB3 clocks. Deliver real main SPI3 DR writes back
        # to the GPIO input, including a damaged checksum on request.
        if address in (PA + 0x18, PA + 0x28) and value == 0x8000:
            high = address == PA + 0x18
            selected = not high
            if selected == self.selected:
                return
            self.main.strobe(high)
            if selected:
                self.main.tx.clear()
                self.request = bytearray()
                self.reply = bytearray()
                self.bits = self.byte = 0
            else:
                assert not self.bits
                self.frames.append((bytes(self.request), bytes(self.reply)))
            self.selected = selected
        if not self.selected:
            return
        if address in (PB + 0x18, PB + 0x28) and value == 32:
            self.mosi = int(address == PB + 0x18)
        if address != PB + 0x18 or value != 8:
            return
        self.byte = self.byte * 2 + self.mosi
        tx = self.main.tx
        index = len(self.reply)
        data = tx[index] if index < len(tx) else 0xFF
        if self.corrupt and index == 23:
            data ^= 1
        self.wr(PB + 0x10, ((data >> (7 - self.bits)) & 1) << 4, 4)
        self.bits += 1
        if self.bits == 8:
            if tx:
                self.reply.append(data)
            else:
                self.request.append(self.byte)
                self.main.spi([self.byte])
            self.bits = self.byte = 0

    def invoke(self, offset, *args):
        result = self.run(FLASH + offset, *args)
        assert not self.selected
        return result

    def state(self):
        p = self.spec
        return self.rd(RAM + p.role), self.rd(RAM + p.mode), self.rd(RAM + p.timer, 2), self.rd(RAM + p.fault)
