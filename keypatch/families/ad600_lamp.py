"""Three local levels on the two G1 AD600 heads.

Keep the native ladder, PWM, saved step and protect decisions. Only the
active-low LED bit of the shared port is ours. Sample the last approved
level immediately before a main exposure, never at the B4 metering gates.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import g1_fri as v, lighting


@dataclass(frozen=True)
class Board:
    startup: int
    main: int
    key: int
    task: int
    saved: int
    live: int
    state: int
    first: int


# State lies after the startup data, group extension and RX journal buffer.
BOARDS = {
    "ad600": Board(0x10A4, 0x8AB8, 0x72E4, 0x8DEC, 0x2F2C, 0x33C3, 0x3458, 0x6516),
    "ad600m": Board(0x0F1C, 0x8284, 0x6B00, 0x85B8, 0x2EBC, 0x3354, 0x33C8, 0x5D72),
}
GATES = (0, 0x56, 0x10A, 0x194, 0x242, 0x2B0, 0x306, 0x3F8)
PORT = 0x644
# Use the same ratio to the native INTER timer as on the ARM studio heads.
# These are interrupt counts. Wall time depends on the board and the shot.
HOLD, WINDOW = 400, 2000


def configure(device):
    info = "先关闭 INTER。本机造型灯按到关闭后立即再开，进入闪光模式。按键切换三档，按到关闭或重启退出。"
    opt = lighting.pulse("本机造型灯键")
    opt["desc"] = info
    device["options"] = [*device.get("options", ()), opt]
    device["usage"]["tip"] += " " + info


def install(a, ops, rom, b):
    emit, load, store = a.emit, v._avr_lds, v._avr_sts
    imm, cmp, ret = v._avr_ldi, v._avr_cpi, v._avr_ret()
    armed, lo, hi, allow = range(b.state, b.state + 4)
    inter, blank = b.saved + 0x18, b.saved + 0x29

    def hook(site, old, replace):
        if rom[site:site + len(old)] != old or len(old) != len(replace) or site in ops:
            raise ValueError(f"Unexpected G1 lamp instruction at {site:#x}")
        ops[site] = replace

    def ticks(value):
        return imm(18, value & 255) + store(lo, 18) + imm(18, value >> 8) + store(hi, 18)

    empty = store(lo, 1) + store(hi, 1)
    reset = store(armed, 1) + empty + store(allow, 1)
    dark = load(18, PORT) + v._avr_ori(18, 4) + store(PORT, 18)
    hook(b.startup, v._avr_call(b.main), v._avr_call(a.pc))
    emit(reset + v._avr_jmp(b.main))

    # Enter after the original exit from C.Fn. Run the unmodified key
    # routine first so a normal ON still selects 1 and stores the step.
    hook(b.key, load(24, b.live), v._avr_jmp(a.pc))
    emit(v._avr_push(18) + v._avr_in(18, 0x3F) + bytes.fromhex("f894"))
    emit(v._avr_push(18) + v._avr_push(19))
    a.rcall("lamp_key")
    emit(load(18, b.live) + cmp(18, 0))
    a.brne("lamp_on")
    emit(load(18, armed) + cmp(18, 1))
    a.breq("lamp_exit")
    emit(ticks(WINDOW))
    a.rjmp("lamp_done")
    a.label("lamp_exit")
    emit(reset + dark)
    a.rjmp("lamp_done")
    a.label("lamp_on")
    emit(load(19, armed) + cmp(19, 1))
    a.breq("lamp_step")
    emit(cmp(18, 1))
    a.brne("lamp_cancel")
    emit(load(19, inter) + cmp(19, 1))
    a.brne("lamp_cancel")
    emit(load(18, lo) + load(19, hi) + v._avr_or(18, 19))
    a.breq("lamp_done")
    emit(imm(18, 1) + store(armed, 18))
    a.label("lamp_step")
    emit(dark + store(allow, 1))
    a.label("lamp_cancel")
    emit(empty)
    a.label("lamp_done")
    emit(v._avr_pop(19) + v._avr_pop(18) + v._avr_out(0x3F, 18) + v._avr_pop(18) + ret)
    a.label("lamp_key")
    emit(load(24, b.live) + v._avr_jmp(b.key + 4))

    # This task runs in the timer interrupt. Only its two LED-enable
    # instructions can grant permission, after the native safety checks.
    hook(b.task, load(24, blank), v._avr_jmp(a.pc))
    emit(load(18, armed) + cmp(18, 1))
    a.brne("lamp_count")
    emit(load(18, inter) + cmp(18, 1))
    a.breq("lamp_check")
    emit(reset)
    a.rjmp("lamp_continue")
    a.label("lamp_check")
    # A wireless OFF, protection cut or step change cancels the
    # remaining interval. A later ON must wait for another exposure.
    emit(load(18, b.live) + load(19, allow) + v._avr_cp(18, 19))
    a.brne("lamp_cut")
    for addr in (b.live - 0x0E, b.live - 0x32):
        emit(load(18, addr) + cmp(18, 1))
        a.breq("lamp_cut")
    a.rjmp("lamp_count")
    a.label("lamp_cut")
    emit(empty)
    a.rjmp("lamp_continue")
    a.label("lamp_count")
    emit(load(24, lo) + load(25, hi) + v._avr_sbiw(24, 0))
    a.breq("lamp_continue")
    emit(v._avr_sbiw(24, 1) + store(lo, 24) + store(hi, 25))
    a.label("lamp_continue")
    emit(store(allow, 1) + load(24, blank) + v._avr_jmp(b.task + 4))
    for reg, offset in ((24, 0x8C), (25, 0x98)):
        # ST Z,rN. Do not disturb r24 on the PWM branch.
        write = (0x8200 | (reg << 4)).to_bytes(2, "little")
        on = v._avr_andi(reg, 0xFB) + write
        hook(b.task + offset, on, v._avr_call(a.pc))
        emit(load(18, b.live) + store(allow, 18) + load(18, armed) + cmp(18, 1))
        a.brne(f"drive{reg}")
        emit(load(18, lo) + load(19, hi) + v._avr_or(18, 19))
        a.brne(f"drive{reg}")
        emit(v._avr_ori(reg, 4) + write + ret)
        a.label(f"drive{reg}")
        emit(on + ret)

    # Each site runs with interrupts masked. Keep the pulse-width
    # instructions and all shared-port operations inside the gate intact.
    y = imm(28, 0x44) + imm(29, 6)
    for offset in GATES:
        site = b.first + offset
        if rom[site + 4:site + 10] != bytes.fromhex("888188608883"):
            raise ValueError(f"Unexpected G1 release at {site:#x}")
        hook(site, y, v._avr_call(a.pc))
    emit(v._avr_push(18) + v._avr_in(18, 0x3F) + v._avr_push(18) + v._avr_push(19))
    emit(load(18, armed) + cmp(18, 1))
    a.brne("lamp_return")
    emit(load(18, inter) + cmp(18, 1))
    a.brne("lamp_block")
    for addr in (b.live - 0x0E, b.live - 0x32):
        emit(load(18, addr) + cmp(18, 1))
        a.breq("lamp_block")
    emit(load(18, allow) + cmp(18, 1))
    a.brcs("lamp_block")
    emit(cmp(18, 4))
    a.brcc("lamp_block")
    emit(load(19, b.live) + v._avr_cp(18, 19))
    a.brne("lamp_block")
    emit(ticks(HOLD) + load(18, PORT) + v._avr_andi(18, 0xFB) + store(PORT, 18))
    a.rjmp("lamp_return")
    a.label("lamp_block")
    emit(empty + dark)
    a.label("lamp_return")
    emit(v._avr_pop(19) + v._avr_pop(18) + v._avr_out(0x3F, 18) + v._avr_pop(18))
    emit(y + ret)
