"""Interrupt a running Thumb camera parser without resetting its stack or data.

The whole exception frame is simulated.  Hardware priority and radio airtime
are outside this fixture.  The test never calls an output routine to *create*
a trigger.  Only a packet and a real input interrupt reach the controller.
"""
from __future__ import annotations

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0,
    UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
)


def interrupt(u, handler, end):
    """Run an ISR on the interrupted stack. Keep all writes, restore registers."""
    before = u.context_save()
    frame = (u.reg_read(UC_ARM_REG_SP) & ~7) - 32
    try:
        assert not u.reg_read(UC_ARM_REG_PRIMASK), "Cannot interrupt a masked section"
        # ITSTATE belongs to the interrupted thread and is stacked on exception entry.
        u.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        # A cached IT block from a different interruption point may skip the
        # first instruction in the called routine on M-class Unicorn.
        u.ctl_flush_tb()
        u.reg_write(UC_ARM_REG_SP, frame)
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.emu_start(handler | 1, end, count=1_000_000)
        assert u.reg_read(UC_ARM_REG_PC) == end
        assert u.reg_read(UC_ARM_REG_SP) == frame
        assert not u.reg_read(UC_ARM_REG_PRIMASK)
    except Exception as exc:
        raise AssertionError(f"Interrupted at {u.reg_read(UC_ARM_REG_PC):#x}") from exc
    finally:
        u.context_restore(before)


def interleave(u, entry, checksum, *, stack, end, arm, send, phase, edge, decoded=None):
    """Finish one verified input packet and inject a contact at a known boundary."""
    stop = None
    writes = []
    isr = False

    def record(cpu, _access, _addr, _size, value, _ctx):
        pc = cpu.reg_read(UC_ARM_REG_PC)
        # The O dispatcher can also store 0A/1A on the edge itself.
        if not isr and value in (10, 26, 42) and entry <= pc < entry + 0x1200:
            writes.append((value, pc))

    def boundary(cpu, pc, _size, _ctx):
        nonlocal stop
        prop, value = cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)
        if ((phase == "first" and not writes and not cpu.reg_read(UC_ARM_REG_PRIMASK)) or
                (phase == "last" and prop == 0xB4 and value == 2)):
            stop = pc
            cpu.emu_stop()

    hooks = [u.hook_add(UC_HOOK_MEM_WRITE, record, begin=arm, end=arm)]
    if phase == "armed" or decoded is not None:
        def after_store(cpu, addr, _size, _ctx):
            nonlocal stop
            nonlocal decoded
            if writes and decoded is not None:
                # Conditional probe: replace the completed decoder store,
                # before finish() snapshots it, never at the IRQ itself.
                cpu.mem_write(arm, bytes([decoded]))
                decoded = None
            if writes and phase == "armed":
                stop = addr
                cpu.emu_stop()
        hooks.append(u.hook_add(UC_HOOK_CODE, after_store))
    elif phase in ("first", "last"):
        hooks.append(u.hook_add(UC_HOOK_CODE, boundary, begin=send, end=send))
    elif phase not in ("late", "cancel"):
        raise ValueError(phase)
    u.reg_write(UC_ARM_REG_SP, stack)
    u.reg_write(UC_ARM_REG_LR, end | 1)
    u.reg_write(UC_ARM_REG_R0, checksum)
    try:
        u.emu_start(entry | 1, end, count=2_000_000)
    finally:
        for hook in hooks[1:]:
            u.hook_del(hook)
    if phase not in ("late", "cancel"):
        assert stop and stop == u.reg_read(UC_ARM_REG_PC), (phase, writes)
        isr = True
        edge()
        isr = False
        u.emu_start(stop | 1, end, count=2_000_000)
    u.hook_del(hooks[0])
    assert u.reg_read(UC_ARM_REG_PC) == end, (phase, hex(u.reg_read(UC_ARM_REG_PC)))
    assert u.reg_read(UC_ARM_REG_SP) == stack and not u.reg_read(UC_ARM_REG_PRIMASK)
    if phase == "late":
        edge()
    assert [v for v, _ in writes] in ([10], [26], [42], [10, 42]), (phase, writes)
    return writes[-1]


def checksum_edge(u, parser, checksum, stack, end, edge):
    """Preempt the checksum handler after entry, before it validates the packet."""
    u.reg_write(UC_ARM_REG_SP, stack)
    u.reg_write(UC_ARM_REG_LR, end | 1)
    u.reg_write(UC_ARM_REG_R0, checksum)
    u.emu_start(parser | 1, end, count=1)
    pc = u.reg_read(UC_ARM_REG_PC)
    assert pc != end and not u.reg_read(UC_ARM_REG_PRIMASK)
    edge()
    u.emu_start(pc | 1, end, count=2_000_000)
    assert u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == stack
    assert not u.reg_read(UC_ARM_REG_PRIMASK)


def manual_timing(clock, packet, edge, outputs, *, release_ms=0):
    """Start just after a real manual release, with the lamp recharged."""
    for elapsed, expected in ((9, 0), (10, 1)):
        clock(elapsed)
        packet("meter", True)
        packet("main", None)
        edge()
        assert outputs() == 0
        clock(1)
        packet(None, True)
        assert outputs() == expected, ("bounce", elapsed, outputs())
        if not expected:
            if release_ms:
                edge()
                assert outputs() == 0, "held contact at 10 ms is not a new exposure"
                clock(release_ms)
            edge()
            assert outputs() == 1, "a newly released edge after debounce must pass"
    for delay in (251, 65536):
        clock(30)
        packet("main", None)
        edge()
        assert outputs() == 0
        clock(delay)
        packet(None, True)
        assert outputs() == 0, ("stale checksum", delay)
        edge()
        assert outputs() == 1
    for op in ("meter", "main", "cancel"):
        clock(30)
        packet(op, None)
        edge()
        assert outputs() == 0
        clock(200)
        edge()
        assert outputs() == 0
        clock(51)
        edge()
        assert outputs() == 1, ("truncated", op)
        clock(30)
        packet("main", None)
        edge()
        packet(None, False)
        assert outputs() == 0
        packet("main", True)
        assert outputs() == 0
        if release_ms:
            clock(release_ms)
        edge()
        assert outputs() == 1, ("bad checksum recovery", op)
