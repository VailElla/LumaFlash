"""X3 shoe metering. Keep raw values signed until the final E5 saturation.

The small controller has FEC live in r3 at the final addition. On Pro the
shoe parser has already resolved the camera flag and spilled FEC to SP+12.
"""
from native_ttl_rx import KEY_PRE_REF, KEY_RAW_B0, KEY_FEC, KEY_EFF

PREFLASH = bytes((0x23, 0x63, 0xA3, 0xE3, 0xE3))
THIRDS = bytes((0, 0, 3, 3, 3, 7, 7, 7, 7, 10))


def telemetry(a, group):
    for key, slot in ((KEY_PRE_REF, 8), (KEY_RAW_B0, 4), (KEY_FEC, 12), (KEY_EFF, 20)):
        a.mov(0, group)
        a.movs(1, key)
        if key == KEY_EFF and group == 4:
            a.mov(2, 5)
        else:
            a.ldr_sp(2, slot)
        a.bl("hlp_tx_delay")


def saturate(a):
    a.cmp_imm(0, 0)
    a.blt("ba_clamp_lo")
    a.cmp_imm(0, 255)
    a.bls("ba_clamp_ok")
    a.movs(0, 255)
    a.b_w("ba_clamp_ok")
    a.label("ba_clamp_lo")
    a.movs(0, 0)
    a.label("ba_clamp_ok")


def canon(a, sign_extend, done):
    a.movs(0, 0xA0)
    a.subs_reg(0, 0, 2)
    a.adds_reg(0, 1, 0)
    a.cmp_imm(7, 0)
    a.bne(done)
    sign_extend(3, 3)
    a.subs_reg(0, 0, 3)


def pro_fec(a):
    a.cmp_imm(7, 0)
    a.bne("ba_calc_done")
    a.mov(2, 0)
    a.ldr_sp(0, 12)
    a.bl("hlp_fec_to_e5")
    a.adds_reg(0, 2, 0)


def sony(a, *, pro):
    a.cmp_imm(6, 0)
    a.bne("se_hss")
    for hss, bias in enumerate((0x5A, 0x6C)):
        if hss:
            a.label("se_hss")
        a.lsls_imm(0, 1, 3 if hss else 1)
        if hss:
            a.bl("hlp_div3_round")
        if pro:
            a.adds_imm8(0, bias)
        else:
            a.adds_imm(0, 0, bias)
            a.adds_reg(0, 0, 3)
        if not hss:
            a.b_w("se_done")
    a.label("se_done")
    if pro:
        pro_fec(a)


def nikon(a, load_byte=None):
    """E12 = raw + 2*(144 - ISO - signed camera FEC - signed group FEC)."""
    pro = load_byte is None
    aux = 2 if pro else 3
    a.movs(0, 0x90)
    if not pro:
        load_byte(a, aux, 11, 3)
    a.subs_reg(0, 0, aux)
    if pro:
        a.ldrb(aux, 5, 4)
    else:
        load_byte(a, aux, 11, 4)
    a.sxtb(aux, aux)
    a.subs_reg(0, 0, aux)
    a.sxtb(3, 3 if pro else 2)
    a.subs_reg(0, 0, 3)
    a.lsls_imm(0, 0, 1)
    a.adds_reg(0, 0, 1)
    normal, high = 0x11A, 0x138
    if pro:
        a.movw(aux, normal)
    a.cmp_imm(6, 0)
    if pro:
        a.beq("nk_sub")
    else:
        a.bne("nk_hss")
        a.movw(aux, normal)
        a.b_w("nk_sub")
        a.label("nk_hss")
    a.movw(aux, high)
    a.label("nk_sub")
    a.subs_reg(0, 0, aux)
    a.lsls_imm(0, 0, 1)
    a.bl("hlp_div3_round")
    if pro:
        a.adds_imm8(0, 0x80)
    else:
        a.adds_imm(0, 0, 0x80)


def fuji(a, *, pro):
    # Generation zero is an 8-unit reading, generation one uses 6 units.
    base = 0x6C
    if pro:
        a.mov(0, 1)
    a.cmp_imm(2 if pro else 7, 0)
    a.bne("fj_g1")
    for gen, offsets in enumerate(((2, 10), (25, 31))):
        if gen:
            a.label("fj_g1")
        if not pro:
            a.mov(0, 1)
        label = f"fj_g{gen}h"
        a.cmp_imm(6, 0)
        a.bne(label)
        for hss, offset in enumerate(offsets):
            if hss:
                a.label(label)
            if not pro:
                a.subs_imm(0, 0, offset)
            elif gen:
                a.subs_imm8(0, offset)
            else:
                a.adds_imm8(0, base - offset)
            if not gen:
                a.b_w("fj_add")
            elif not hss:
                a.b_w("fj_g1d")
    a.label("fj_g1d")
    a.lsls_imm(0, 0, 2)
    a.bl("hlp_div3_round")
    if pro:
        a.adds_imm8(0, base)
    a.label("fj_add")
    if pro:
        pro_fec(a)
    else:
        a.adds_imm(0, 0, base)
        a.adds_reg(0, 0, 3)


def olympus(a, asrs=None):
    normal, high, threshold = 0x76, 0x67, 0x15
    if not asrs:
        a.mov(0, 1)
    a.cmp_imm(6, 0)
    a.bne("om_hss")
    if asrs:
        a.mov(0, 1)
        a.adds_imm(0, 0, normal)
        a.adds_reg(0, 0, 3)
    else:
        a.adds_imm8(0, normal)
    a.b_w("om_done")
    a.label("om_hss")
    if asrs:
        a.mov(0, 7)
        a.subs_imm(0, 0, threshold)
        a.cmp_imm(0, 0)
        a.blt("om_hp0")
        asrs(a, 0, 0, 1)
        a.b_w("om_hadd")
        a.label("om_hp0")
        a.movs(0, 0)
        a.label("om_hadd")
        a.adds_reg(0, 0, 1)
        a.adds_imm(0, 0, high)
        a.adds_reg(0, 0, 3)
    else:
        a.adds_imm8(0, high)
        a.cmp_imm(2, threshold)
        a.bls("om_done")
        a.subs_imm8(2, threshold)
        a.lsrs_imm(2, 2, 1)
        a.adds_reg(0, 0, 2)
    a.label("om_done")
    if not asrs:
        pro_fec(a)


def tcm(a, spec, address=None):
    """E5 -> tenths -> optional thirds. Re-clamp after snapping to the grid."""
    pro = address is None
    a.movs(1, 192)
    a.subs_reg(1, 1, 0)
    a.cmp_imm(1, 0)
    a.blt("tcm_full")
    if not pro:
        a.cmp_imm(1, 0)
    a.beq("tcm_full")
    if pro:
        a.mul10(1, 1)
        a.adds_imm3(1, 1, 4)
    else:
        a.movs(2, 10)
        a.muls(1, 2)
        a.adds_imm(1, 1, 4)
    a.lsrs_imm(0, 1, 3)
    if pro:
        a.mov_addr(2, spec.g_sys_cfg)
        a.ldrb(3, 2, 2)
        a.ldrb(2, 2, 1)
    else:
        address(a, 2, spec.min_power_ram)
        a.ldrb(2, 2, 0)
    a.cmp_reg(0, 2)
    a.bls("tcm_step")
    a.mov(0, 2)
    a.label("tcm_step")
    if not pro:
        address(a, 3, spec.step_mode_ram)
        a.ldrb(3, 3, 0)
    a.cmp_imm(3, 0 if pro else 1)
    a.bne("tcm_ret")
    a.movs(3, 10)
    a.udiv(1, 0, 3)
    if pro:
        a.mul10(1, 1)
    else:
        a.mov(3, 1)
        a.movs(1, 10)
        a.muls(1, 3)
    a.subs_reg(0, 0, 1)
    (a.mov_label if pro else a.addr_label)(3, "tcm_rem_tbl")
    a.ldrb_reg(0, 3, 0)
    a.adds_reg(0, 1, 0)
    a.cmp_reg(0, 2)
    a.bls("tcm_ret")
    a.mov(0, 2)
    a.b_w("tcm_ret")
    a.label("tcm_full")
    a.movs(0, 0)
    a.label("tcm_ret")
    a.bx_lr()
