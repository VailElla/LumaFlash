"""Optional X3 Pro panel → LumaSync uplink, emitted as Thumb-2.

Only the local modelling controls enter this path. The model setter still owns
the state change. We compare committed values, coalesce rapid edits per group
and send at most one snapshot per 20 ms from the existing main-loop sender.
No writes to the radio, no changes to the Bluetooth module, no downlink.
"""

# TouchGFX Model::setGroupParam(this, group, field, value), all five builds.
# The installer checks the overwritten PUSH/MOV before applying the branch.
SETTERS = {
    "x3pro_c": (0x08080644, 1),
    "x3pro_s": (0x0807E004, 2),
    "x3pro_n": (0x0807E1C4, 3),
    "x3pro_f": (0x0807DEE4, 4),
    "x3pro_o": (0x0807DF48, 5),
}
PROLOGUE = bytes.fromhex("30 b5 05 46")
CMD = 0xBE
SLOTS = 0x400                 # 16 × (power|dim, kelvin/100, changed, reserved)
PENDING = SLOTS + 16 * 4      # u16 ready bit per group
CURSOR = PENDING + 2          # next group, round-robin
SEQ = CURSOR + 1              # wraps independently of B8/B9/BA
EPOCH = SEQ + 1               # u32 link generation
END = EPOCH + 4


def flush(a, base, zero, tmp):
    """Invalidate unsent and in-progress edits across a module reset or mute."""
    a.strh_w(zero, base, PENDING)
    a.ldr_w(tmp, base, EPOCH)
    a.adds_imm8(tmp, 1)
    a.str_w(tmp, base, EPOCH)


def _group_bit(a, dest, group):
    a.movs(dest, 1)
    a.emit((0x4080 | (group << 3) | dest).to_bytes(2, "little"))  # LSLS dest, group


def emit(a, spec, *, ram, magic, enabled, ticks, tx):
    setter, model = SETTERS[spec.ver_id]
    a.align(4)
    a.label("Panel_SetGroup")
    a.cmp_imm(1, 15)
    a.bhi_w("Panel_StockSetter")
    a.cmp_imm(2, 4)
    a.beq_w("panel_capture")
    a.cmp_imm(2, 8)
    a.bne_w("Panel_StockSetter")  # includes flash-only colour, field 9

    a.label("panel_capture")
    a.push_w(0x47F0)  # r4..r10, lr. Keep SP 8-byte aligned for the model.
    a.mov(4, 1)
    a.mov(5, 2)
    a.movs(7, 10)
    a.mul(6, 4, 7)
    a.mov32(7, spec.g_groups)
    a.add_reg(6, 7)
    a.ldrb_reg(7, 6, 5)
    a.mov32(8, ram)
    a.ldr_w(8, 8, EPOCH)
    a.bl("Panel_StockSetter")
    a.mov(9, 0)
    a.ldrb_reg(1, 6, 5)
    a.eors(7, 1)
    a.beq_w("panel_return")  # repeat, rejected edit or unchanged value
    a.cmp_imm(5, 8)
    a.bne_w("panel_dim")
    a.movs(5, 4)
    a.b_w("panel_flags_ready")
    a.label("panel_dim")
    a.movs(5, 0)
    a.tst_imm8(7, 0x80)
    a.beq_w("panel_no_power_change")
    a.movs(5, 1)
    a.label("panel_no_power_change")
    a.tst_imm8(7, 0x7F)
    a.beq_w("panel_flags_ready")
    a.orr_imm8(5, 5, 2)
    a.label("panel_flags_ready")
    a.mov32(1, ram)
    a.ldr(2, 1)
    a.mov32(3, magic)
    a.cmp_reg(2, 3)
    a.bne_w("panel_return")
    _group_bit(a, 7, 4)
    a.lsls_imm(4, 4, 2)
    a.add_reg(4, 1)
    a.addw(4, 4, SLOTS)
    a.mask_irqs(0)
    a.ldr_w(2, 1, EPOCH)
    a.cmp_reg(2, 8)
    a.bne_w("panel_unlock")
    a.ldrb_w(2, 1, enabled)
    a.tst_imm8(2, 4)
    a.beq_w("panel_unlock")
    a.ldrb(2, 6, 4)
    a.ldrb(3, 6, 8)
    a.and_imm8(6, 2, 127)
    a.cmp_imm(6, 100)
    a.bhi_w("panel_invalid")
    a.cmp_imm(3, 18)
    a.bcc_w("panel_invalid")
    a.cmp_imm(3, 100)
    a.bhi_w("panel_invalid")
    a.strb(2, 4, 0)
    a.strb(3, 4, 1)
    a.ldrh_w(6, 1, PENDING)
    a.tst(6, 7)
    a.beq_w("panel_store")
    a.ldrb(2, 4, 2)
    a.orrs(5, 2)
    a.label("panel_store")
    a.strb(5, 4, 2)
    a.orrs(6, 7)
    a.b_w("panel_update")
    a.label("panel_invalid")
    a.ldrh_w(6, 1, PENDING)
    a.bics(6, 7)  # never forward an older edit after an invalid snapshot
    a.label("panel_update")
    a.strh_w(6, 1, PENDING)
    a.label("panel_unlock")
    a.restore_irqs(0)
    a.label("panel_return")
    a.mov(0, 9)
    a.pop_w(0x87F0)
    a.label("Panel_StockSetter")
    a.emit(PROLOGUE)
    a.b_w(setter + len(PROLOGUE))

    # Main tick owns the UART buffer. Neither the setter nor an interrupt
    # touches it. The search uses a fixed bitmap and cannot spin on reset.
    a.label("Panel_Drain")
    a.ldrh_w(3, 4, PENDING)
    a.cmp_imm(3, 0)
    a.beq_w("panel_idle")
    a.ldr(0, 4, ticks)
    a.tst_imm8(0, 3)
    a.bne_w("panel_idle")
    a.push_w(0x41F0)
    a.ldrb_w(5, 4, CURSOR)
    a.label("panel_search")
    _group_bit(a, 2, 5)
    a.tst(3, 2)
    a.bne_w("panel_claim")
    a.adds_imm8(5, 1)
    a.and_imm8(5, 5, 15)
    a.b_w("panel_search")
    a.label("panel_claim")
    a.mask_irqs(6)
    a.ldrh_w(3, 4, PENDING)
    a.tst(3, 2)
    a.beq_w("panel_abort")
    a.bics(3, 2)
    a.strh_w(3, 4, PENDING)
    a.ldrb_w(0, 4, enabled)
    a.tst_imm8(0, 4)
    a.beq_w("panel_abort")
    a.ldr_w(8, 4, EPOCH)
    a.adds_imm3(0, 5, 1)
    a.and_imm8(0, 0, 15)
    a.strb_w(0, 4, CURSOR)
    a.lsls_imm(7, 5, 2)
    a.add_reg(7, 4)
    a.addw(7, 7, SLOTS)
    a.addw(1, 4, tx + 3)
    a.movs(0, 1)
    a.strb(0, 1, 0)
    a.movs(0, model)
    a.strb(0, 1, 1)
    a.ldrb_w(0, 4, SEQ)
    a.adds_imm8(0, 1)
    a.strb_w(0, 4, SEQ)
    a.strb(0, 1, 2)
    a.adds_imm8(5, 10)
    a.and_imm8(5, 5, 15)
    a.strb(5, 1, 3)
    a.ldrb(0, 7, 0)
    a.lsrs_imm(2, 0, 7)
    a.strb(2, 1, 4)
    a.and_imm8(0, 0, 127)
    a.strb(0, 1, 5)
    a.ldrb(0, 7, 1)
    a.strb(0, 1, 6)
    a.ldrb(0, 7, 2)
    a.strb(0, 1, 7)
    a.restore_irqs(6)
    a.ldr_w(0, 4, EPOCH)
    a.cmp_reg(0, 8)
    a.bne_w("panel_done")
    a.movs(0, CMD)
    a.movs(1, 8)
    a.bl("Send_Uart_Frame")
    a.b_w("panel_done")
    a.label("panel_abort")
    a.restore_irqs(6)
    a.label("panel_done")
    a.pop_w(0x81F0)
    a.label("panel_idle")
    a.bx_lr()
