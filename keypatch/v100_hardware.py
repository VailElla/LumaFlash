"""Read-only peripheral and protection comparisons on the five V100 images.

No probe, flash device or physical GPIO is involved. Addresses are tied to
the exact five vendor inputs and RC9 builds. These are register traces, not
measurements of analog voltages, component values or PCB connectivity.
"""
from __future__ import annotations

from typing import NamedTuple

import capstone
from unicorn import (
    Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
    UC_MEM_READ, UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB,
)
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_LR, UC_ARM_REG_PC,
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
)

from families.v100_contact import BOARDS, STARTUP
from families.v100_single import BASE, LAYOUT, SHOE, SIZE


class Analog(NamedTuple):
    dma: int
    sample: int
    process: int
    ready: int
    protect: int


ANALOG = {
    "v100c": Analog(0x200012EC, 0x200004EE, 0x0800EC8C, 0x0800E5A4, 0x08023710),
    "v100n": Analog(0x200012B0, 0x200004B0, 0x0800EA54, 0x0800E3EC, 0x08022F30),
    "v100s": Analog(0x200012F0, 0x200004F0, 0x0800F4E0, 0x0800EF00, 0x080238E8),
    "v100f": Analog(0x200012A0, 0x200004A0, 0x0800F638, 0x0800F058, 0x08023868),
    "v100o": Analog(0x200012EC, 0x200004EA, 0x0800EBCC, 0x0800E5EC, 0x08022D40),
}
INIT = (
    ("gpio", 0xB0, ()), ("dma", 0xAC, ()), ("adc", 0xA8, ()), ("dac", 0xA4, ()),
    ("timer1", 0x92, (240, 1000)), ("timer2", 0x86, (10, 480, 0)),
    ("timer3", 0x7A, (6, 2000, 0)), ("exti", 0x6A, ()),
)
DIS = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
DIS.detail = True


def branch(image, site):
    ins = next(DIS.disasm(image[site - BASE:site - BASE + 4], site))
    assert ins.mnemonic == "bl" and ins.size == 4, (hex(site), ins.mnemonic)
    return ins.operands[0].imm


class CPU:
    def __init__(self, image):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        for start, size in ((0x08000000, 0x200000), (0x20000000, 0x100000),
                            (0x40000000, 0x30000), (0xE000E000, 0x2000), (0x10000000, 0x10000)):
            u.mem_map(start, size)
        u.mem_write(BASE, image.ljust(SIZE, b"\xff"))
        u.reg_write(UC_ARM_REG_C1_C0_2, 0xf << 20)
        u.reg_write(UC_ARM_REG_FPEXC, 1 << 30)

    def wr(self, address, value, size=1):
        self.u.mem_write(address, value.to_bytes(size, "little"))

    def rd(self, address, size=1):
        return int.from_bytes(self.u.mem_read(address, size), "little")

    def run(self, address, *args, end=BASE):
        u = self.u
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.reg_write(UC_ARM_REG_SP, 0x2001F000)
        for i, n in enumerate(args):
            u.reg_write(UC_ARM_REG_R0 + i, n)
        u.emu_start(address | 1, end, count=1500000)
        assert u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == 0x2001F000, hex(address)
        return u.reg_read(UC_ARM_REG_R0)


def hardware(image, did):
    """Compare every write as well as read order. Normalize only DMA's SRAM pointer."""
    result = {}
    for name, offset, args in INIT:
        for alt in ((0, 1) if name == "adc" else (0,)):
            cpu = CPU(image)
            cpu.wr(0x20000045, alt)
            trace = []

            def observe(u, op, address, size, value, _):
                if op == UC_MEM_READ:
                    if address == 0x40012008:  # ADC calibration bits self-clear
                        cpu.wr(address, cpu.rd(address, 4) & ~12, 4)
                    value = cpu.rd(address, size)
                if address == 0x4002641C and value:
                    assert value == ANALOG[did].dma, hex(value)
                    value = "ADC buffer"
                trace.append((op, address, size, value))

            cpu.u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe,
                           begin=0x40000000, end=0xFFFFFFFF)
            cpu.run(branch(image, STARTUP[did].call - offset), *args)
            if name == "exti":
                pins = BOARDS[did]
                assert cpu.rd(0x4002040C, 4) >> 24 & 3 == 1  # original PB12 pull-up
                assert cpu.rd(pins.imr, 4) & pins.mask
                assert cpu.rd(pins.imr + 12, 4) & pins.mask  # falling
                assert not cpu.rd(pins.imr + 8, 4) & pins.mask  # no rising edge
                assert cpu.rd(0x40013814, 4) & 15 == 1  # EXTI12 -> GPIOB
                assert cpu.rd(0x40020000, 4) >> 30 == 0  # PA15 input
                assert cpu.rd(0x40013814, 4) >> 12 & 15 == 0
                for register in (0, 8, 12):  # PA15 both edges
                    assert cpu.rd(pins.imr + register, 4) & 0x8000
                assert cpu.rd(0x40020800, 4) >> 20 & 0x3F == 0x2A
                assert cpu.rd(0x40020824, 4) >> 8 & 0xFFF == 0x666  # PC10..12 AF6
                assert cpu.rd(0x40003C04, 4) & 0x40
                assert any(a == 0xE000E104 and v & (1 << 19) for _, a, _, v in trace)
            result[name + ("2" if alt else "")] = trace
    return result


def sensors(image, did, ready):
    spec = ANALOG[did]
    cpu = CPU(image)
    for i, value in enumerate([400, 800, 1200, 1600, 2000] * 4):
        cpu.wr(spec.dma + 4 * i, value, 4)
    cpu.run(spec.process)
    channels = tuple(cpu.rd(spec.sample + off, 2) for off in range(2, 12, 2))
    assert channels == (400, 200, 100, 300, 500), channels
    # The native TIM3 handler mirrors readiness on PB13 *as an input*.
    # Exercise both transitions without assuming a PCB connection.
    cpu.run(STARTUP[did].shoe_init)
    for level, value, pull in ((401, 0, 1), (495, 1, 2), (401, 0, 1)):
        cpu.wr(spec.sample + 2, level, 2)
        for _ in range(12):
            cpu.run(spec.ready)
        assert cpu.rd(ready) == value
        cpu.wr(0x4000040C, 1, 4)
        cpu.wr(0x40000410, 1, 4)
        cpu.run(cpu.rd(BASE + 4 * (16 + 29), 4) & ~1)
        assert cpu.rd(0x40020400, 4) >> 24 & 15 == 0
        assert cpu.rd(0x4002040C, 4) >> 24 & 15 == (pull << 2) | 1
    levels = []
    for level in (401, 402, 447, 448, 504, 505, 509, 510):
        cpu = CPU(image)
        cpu.wr(ready, 1)
        cpu.wr(spec.sample + 2, level, 2)
        for _ in range(5):
            cpu.run(spec.ready)
        levels.append((cpu.rd(ready - 2, 2), cpu.rd(ready)))
    assert levels[:2] == [(401, 0), (402, 1)], levels
    protection = []
    state = BOARDS[did].busy - 7
    for value in (19, 20, 98, 99, 970, 971):
        cpu = CPU(image)
        cpu.wr(spec.sample + 6, value, 2)
        for _ in range(102):
            cpu.run(spec.protect)
        protection.append(cpu.rd(state))
        if value == 98:
            for next_value, expected in ((176, 1), (177, 0)):
                cpu.wr(spec.sample + 6, next_value, 2)
                for _ in range(102):
                    cpu.run(spec.protect)
                assert cpu.rd(state) == expected
    assert protection == [3, 1, 1, 0, 0, 2], protection
    return channels, levels, protection


def shoe_trace(image, layout, *, update=False, silent=False):
    """Run the native checksum loop and sender. Stub only transport and waits."""
    cpu = CPU(image)
    start = STARTUP[layout].shoe_update
    end = start + 0x2F4
    cpu.wr(BOARDS[layout].busy - 4, 0x7B)
    # LDR.W r9,[pc,#imm12] at +6 references the board's transfer state.
    inst = next(DIS.disasm(image[start + 6 - BASE:start + 10 - BASE], start + 6))
    assert inst.mnemonic == "ldr.w" and inst.op_str.startswith("sb, [pc")
    state = cpu.rd(((start + 6) & ~3) + 4 + inst.operands[1].mem.disp, 4)
    cpu.wr(state, int(not silent))
    send = branch(image, start + 0x54)
    calls = {ins.operands[0].imm for ins in DIS.disasm(image[start-BASE:end-BASE], start)
             if ins.mnemonic == "bl"}
    assert send in calls
    frames = []

    def stub(u, pc, size, _):
        if pc == send:
            addr, count = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)
            packet = bytes(u.mem_read(addr, count))
            frames.append(packet)
            if packet[0] == 0xC8:
                cpu.wr(state + 2, int(update))
                cpu.wr(state + 3, 0)
            if packet[0] == 0xC1:
                cpu.wr(state + 3, 0)
                cpu.wr(state + 4, 0)
            if packet[0] == 0xC5 and not silent:
                cpu.wr(state + 1, 1)
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for func in calls:
        cpu.u.hook_add(UC_HOOK_CODE, stub, begin=func, end=func)
    cpu.run(start)
    if update and not silent and any(f[0] == 0xC0 for f in frames):
        blocks = [f[4:68] for f in frames if len(f) == 70 and f[0] == 0xC0 and f[3] == 64]
        assert len(blocks) == 512
        assert b"".join(blocks) == image[SHOE:].ljust(SIZE - SHOE, b"\xff"), (
            blocks[0][:8].hex(), image[SHOE:SHOE+8].hex())
    return frames
