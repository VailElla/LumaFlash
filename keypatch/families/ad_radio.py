"""AD200/AD300 CC2500 assembly. Board addresses and capacities remain explicit."""
from dataclasses import dataclass
import struct

import antireplay


@dataclass(frozen=True)
class RadioLayout:
    assembler: type
    AR_STATE_BASE: int
    CC_INIT_FN: int
    CC_INIT_SIZE: int
    CC_INIT_TBL47: bytes
    CC_RXPKT_FN: int
    CC_WBURST_FN: int
    CUR_CH_ADDR: int
    DIG_BLOCK_BASE: int
    DIG_BLOCK_SIZE: int
    FLAG_IDX: int
    HELPER_DELAY: int
    HELPER_REG_WRITE: int
    HELPER_STROBE: int
    ID_IDX: int
    KEY_FLAG_AR_VALUE: int
    SEG7_TBL_ADDR: int
    SEG_SET_FN: int
    SETCH_FN: int
    SETTINGS_BASE: int

    def build_ar_dig_block(self, pktlen_addr: int) -> tuple[bytes, dict[str, int]]:
        """折叠 dig1/dig2/dig3 (0x08008F34..0x08009077, 324 B) 并嵌入 SPECK-64/128、频偏收尾、SYNC0 模式同步与 Ar/AtK UI。"""
        labels: dict[str, int] = {}

        # Sub-block 1 (0x08008F34..0x08008F9F, 108 B): dig1 + dig_common + ar_write_sync0_and_mode
        s1 = self.assembler(self.DIG_BLOCK_BASE)
        s1.label("dig1")
        s1.adr_lbl(2, "tbl_12")
        s1.branch("b", "dig_common")
        s1.label("dig_common")
        s1.push([4, 5, 6, 7], lr=True)
        s1.mov(6, 1)
        s1.mov(7, 2)
        s1.lsls_i(0, 0, 27)
        s1.lsrs_i(0, 0, 27)
        s1.ldr_lbl(1, "lit_7seg")
        s1.ldrb_r(4, 1, 0)
        s1.movs(5, 0)
        s1.label("dc_lp")
        s1.lsrs_i(4, 4, 1)
        s1.branch("bcc", "dc_nx")
        s1.ldrb_r(0, 7, 5)
        s1.movs(1, 1)
        s1.ands(1, 0)
        s1.adds_r(1, 1, 6)
        s1.uxtb(1, 1)
        s1.lsrs_i(0, 0, 1)
        s1.bl(self.SEG_SET_FN)
        s1.label("dc_nx")
        s1.adds_i(5, 5, 1)
        s1.cmp_imm(5, 8)
        s1.branch("blo", "dc_lp")
        s1.pop([4, 5, 6, 7], pc=True)

        # ar_write_sync0_and_mode(r1 = sync0): 写 SYNC0 + PKTCTRL0(0x40/0x00) + PKTLEN(12/4) + SetChannel(cur_ch)
        s1.label("ar_write_sync0_and_mode")
        s1.push([4], lr=True)
        s1.movs(0, 5)
        s1.bl(self.HELPER_REG_WRITE)
        s1.ldr_lbl(4, "lit_set1")
        s1.ldrb_i(4, 4, self.FLAG_IDX)
        s1.movs(1, 0)
        s1.cmp_imm(4, self.KEY_FLAG_AR_VALUE)
        s1.branch("bne", "asm_w8")
        s1.movs(1, antireplay.CC2500_WHITE_DATA_BIT)
        s1.label("asm_w8")
        s1.movs(0, 8)
        s1.bl(self.HELPER_REG_WRITE)
        s1.bl(pktlen_addr)
        s1.ldr_lbl(0, "lit_ch1")
        s1.ldrb_i(0, 0, 0)
        s1.bl(self.SETCH_FN)
        s1.pop([4], pc=True)

        s1.align4_zero()
        s1.label("tbl_12")
        s1.raw(bytes([7, 5, 3, 1, 0, 6, 4, 2]))
        s1.label("lit_7seg")
        s1.word(self.SEG7_TBL_ADDR)
        s1.label("lit_set1")
        s1.word(self.SETTINGS_BASE)
        s1.label("lit_ch1")
        s1.word(self.CUR_CH_ADDR)
        b1 = s1.finish()
        assert len(b1) <= 108, len(b1)
        b1 += b"\x00" * (108 - len(b1))
        labels.update(s1.labels)

        # Sub-block 2 (0x08008FA0..0x0800900B, 108 B): dig2 + speck64_128_enc(88B) + ar_f9_draw_ar(18B)
        s2 = self.assembler(self.DIG_BLOCK_BASE + 108)
        s2.label("dig2")
        s2.b_abs(self.DIG_BLOCK_BASE)
        s2.label("speck_enc")
        s2.raw(antireplay.emit_speck64_128_thumb1())
        s2.label("ar_f9_draw_ar")
        s2.movs(1, 3)
        s2.movs(0, 0x0A)                     # 'A'
        s2.bl(self.DIG_BLOCK_BASE)
        s2.movs(1, 5)
        s2.movs(0, 0x1F)                     # 'r' (SEG7_TBL[0x1F]=0x60)
        s2.bl(self.DIG_BLOCK_BASE)
        s2.pop([3, 4, 5, 6, 7], pc=True)     # 与 CFN_RENDER 尾栈帧一致
        b2 = s2.finish()
        assert len(b2) <= 108, len(b2)
        b2 += b"\x00" * (108 - len(b2))
        labels.update(s2.labels)

        # Sub-block 3 (0x0800900C..0x08009077, 108 B): dig3 + ar_write_freq_and_cal + ar_main_atk_ui
        s3 = self.assembler(self.DIG_BLOCK_BASE + 216)
        s3.label("dig3")
        s3.adr_lbl(2, "tbl_3")
        s3.b_abs(labels["dig_common"])

        s3.label("ar_write_freq_and_cal")
        s3.push([4], lr=True)
        s3.lsls_i(5, 5, 8)
        s3.movs(4, 0x0D)
        s3.label("awf_lp")
        s3.lsrs_i(1, 5, 24)
        s3.mov(0, 4)
        s3.bl(self.HELPER_REG_WRITE)
        s3.lsls_i(5, 5, 8)
        s3.adds_i(4, 4, 1)
        s3.cmp_imm(4, 0x10)
        s3.branch("blo", "awf_lp")
        s3.movs(0, 0x14)
        s3.bl(self.HELPER_DELAY)
        s3.movs(0, 0x33)
        s3.bl(self.HELPER_STROBE)
        s3.movs(0, 0x7D)
        s3.lsls_i(0, 0, 3)
        s3.bl(self.HELPER_DELAY)
        s3.pop([4], pc=True)

        # ar_main_atk_ui(r0 = LCD_BUF): 若 AR_STATE.atk_alarm!=0，清底行 3 位写入 "AtK"(07 e7 1e 60) + 无线天线(0x08@+15)
        s3.label("ar_main_atk_ui")
        s3.ldr_lbl(1, "lit_ar3")
        s3.ldrb_i(1, 1, 0)                   # atk_alarm (self.AR_STATE_BASE + 32)
        s3.cmp_imm(1, 0)
        s3.branch("beq", "ama_ret")
        s3.ldrb_i(1, 0, 1); s3.lsrs_i(1, 1, 4); s3.lsls_i(1, 1, 4); s3.adds_i(1, 1, 0x07); s3.strb_i(1, 0, 1)
        s3.movs(1, 0xE7); s3.strb_i(1, 0, 2)
        s3.movs(1, 0x1E); s3.strb_i(1, 0, 3)
        s3.ldrb_i(1, 0, 4); s3.lsls_i(1, 1, 28); s3.lsrs_i(1, 1, 28); s3.adds_i8(1, 0x60); s3.strb_i(1, 0, 4)
        s3.ldrb_i(1, 0, 15); s3.movs(2, 0x08); s3.orrs(1, 2); s3.strb_i(1, 0, 15)
        s3.label("ama_ret")
        s3.bx_lr()

        s3.align4_zero()
        s3.label("tbl_3")
        s3.raw(bytes([7, 5, 3, 1, 0, 4, 2, 0]))
        s3.label("lit_ar3")
        s3.word(self.AR_STATE_BASE + 32)
        b3 = s3.finish()
        assert len(b3) <= 108, len(b3)
        b3 += b"\x00" * (108 - len(b3))
        labels.update(s3.labels)

        blob = b1 + b2 + b3
        assert len(blob) == self.DIG_BLOCK_SIZE
        return blob, labels

    def build_ar_cc_block(self, key: int, speck_addr: int) -> tuple[bytes, dict[str, int]]:
        """折叠 CC2500_Init (0x0800C858, 432 B) 并嵌入 12B SPECK 验签/滑动窗/双帧重同步/0x1A 封堵引擎。"""
        a = self.assembler(self.CC_INIT_FN)

        # 1) 折叠版 CC2500_Init：冷启动魔数保护清零 AR_STATE（热重调保活 last_ctr）+ 47 寄存器循环 + PATABLE/SCAL/SPWD
        a.label("cc2500_init")
        a.push([3, 4, 5], lr=True)
        a.ldr_lbl(4, "lit_ar")
        a.ldr_i(1, 4, 36)                    # 读取冷启动魔数 AR_STATE+36
        a.movs(0, 0xA5)
        a.lsls_i(0, 0, 24)
        a.adds_i8(0, 0x5A)                   # 32-bit 冷启动魔数 0xA500005A
        a.cmp_reg(1, 0)
        a.branch("beq", "ci_skip")           # 运行中重调 CC2500_Init -> 保活 last_ctr/cand_ctr!
        a.str_i(0, 4, 36)
        a.mov(3, 4)
        a.adds_i8(3, 16)
        a.movs(0, 0)
        a.mvns(1, 0)
        a.movs(5, 16)
        a.label("ci_clr")
        a.subs_i8(5, 4)
        a.str_r(0, 4, 5)
        a.str_r(1, 3, 5)
        a.branch("bne", "ci_clr")
        a.strb_i(0, 3, 16)                   # atk_alarm = 0
        a.label("ci_skip")
        a.adr_lbl(5, "tbl_cc")
        a.movs(4, 0)
        a.label("ci_lp")
        a.ldrb_r(1, 5, 4)
        a.mov(0, 4)
        a.bl(self.HELPER_REG_WRITE)
        a.adds_i(4, 4, 1)
        a.cmp_imm(4, 47)
        a.branch("blo", "ci_lp")
        a.movs(0, 0xFE)
        a.str_sp(0, 0)
        a.movs(2, 1)
        a.emit(_halfword(0x4669))                   # mov r1, sp
        a.movs(0, 0x7E)
        a.bl(self.CC_WBURST_FN)
        a.movs(0, 0x33)
        a.bl(self.HELPER_STROBE)
        a.movs(4, 0x7D)
        a.lsls_i(4, 4, 3)
        a.mov(0, 4)
        a.bl(self.HELPER_DELAY)
        a.movs(0, 0x39)
        a.bl(self.HELPER_STROBE)
        a.mov(0, 4)
        a.bl(self.HELPER_DELAY)
        a.pop([3, 4, 5], pc=True)

        # 2) ar_rx_packet(r0=rx_buf, r1=4): F9!=2 尾跳原版 4B RxPacket；F9==2 执行 12B SPECK+MAC+W=4096+KeeLoq
        #    注意 AD200 RF_RX_BUF_ADDR=0x20000206 仅 2 字节对齐，解密写回必须逐字节 strb（零 HardFault）！
        a.label("ar_rx_packet")
        a.ldr_lbl(2, "lit_set")
        a.ldrb_i(2, 2, self.FLAG_IDX)
        a.cmp_imm(2, self.KEY_FLAG_AR_VALUE)
        a.branch("beq", "ar_do")
        a.b_abs(self.CC_RXPKT_FN)
        a.label("ar_do")
        a.push([4, 5, 6, 7], lr=True)
        a.mov(4, 0)
        a.sub_sp(20)
        a.emit(_halfword(0x4668))                   # mov r0, sp
        a.movs(1, antireplay.SECURE_PKTLEN)
        a.bl(self.CC_RXPKT_FN)
        a.ldr_sp(6, 4)                       # w1 = (meta<<24) | ctr24
        a.movs(1, 24)
        a.rors(6, 1)                         # r6 = x1 = (ctr24<<8) | meta
        a.str_sp(6, 12)
        a.ldr_lbl(1, "lit_ch")
        a.ldrb_i(1, 1, 0)
        a.adds_i(1, 1, 1)                    # ch = cur_ch + 1 (1..32)
        a.lsls_i(1, 1, 8)
        a.ldr_lbl(2, "lit_set")
        a.ldrb_i(2, 2, self.ID_IDX)               # rf_id (0..99)
        a.orrs(1, 2)
        a.lsls_i(1, 1, 8)
        a.adds_i8(1, 0xA5)
        a.lsls_i(1, 1, 8)
        a.adds_i8(1, 0x5A)                   # y1 = (ch<<24)|(rf_id<<16)|0xA55A
        a.str_sp(1, 16)
        a.add_sp_imm(0, 12)
        a.adr_lbl(1, "tbl_k128")
        a.bl(speck_addr)
        a.ldr_sp(2, 12)                      # ks_hi
        a.ldr_sp(7, 16)                      # ks_lo (KS4)
        a.ldr_sp(3, 0)                       # c_word
        a.eors(2, 3)                         # x2 = ks_hi ^ c_word
        a.mov(3, 7)
        a.eors(3, 6)                         # y2 = ks_lo ^ x1
        a.str_sp(2, 12)
        a.str_sp(3, 16)
        a.add_sp_imm(0, 12)
        a.adr_lbl(1, "tbl_k128")
        a.bl(speck_addr)
        a.ldr_sp(0, 12)
        a.ldr_sp(1, 16)
        a.eors(0, 1)                         # want_tag = tag_hi ^ tag_lo
        a.ldr_sp(1, 8)                       # rx_tag
        a.lsrs_i(5, 6, 8)                    # rx_ctr (24-bit)
        a.lsls_i(2, 6, 30)
        a.lsrs_i(2, 2, 28)                   # slot_off = (tx_id & 3) * 4
        a.ldr_lbl(6, "lit_ar")
        a.mov(3, 6)
        a.adds_i8(3, 16)                     # r3 = &cand_ctr[0]
        a.cmp_reg(0, 1)
        a.branch("bne", "ar_atk")
        # 24-bit 顶格防永锁拦截 (rx_ctr >= 0xFFFF00 -> 清 cand + 置 ATK 拒收)
        a.lsrs_i(0, 5, 8)
        a.adds_i8(0, 1)
        a.lsrs_i(0, 0, 16)
        a.branch("bne", "ar_rep")
        a.ldr_r(0, 6, 2)                     # prev = last_ctr[slot]
        a.cmp_reg(5, 0)
        a.branch("bls", "ar_rep")
        a.subs_r(1, 5, 0)
        a.subs_i(1, 1, 1)
        a.lsrs_i(1, 1, 12)                   # 1 <= diff <= 4096
        a.branch("beq", "ar_acc")
        a.ldr_r(0, 3, 2)                     # cand = cand_ctr[slot]
        a.adds_i(0, 0, 1)
        a.cmp_reg(5, 0)
        a.branch("beq", "ar_acc")
        a.str_r(5, 3, 2)
        a.branch("b", "ar_drop")
        a.label("ar_rep")
        a.movs(0, 0)
        a.mvns(0, 0)
        a.str_r(0, 3, 2)
        a.label("ar_atk")
        a.movs(0, 1)
        a.strb_i(0, 3, 16)                   # atk_alarm = 1
        a.label("ar_drop")
        a.movs(0, 0)
        a.strb_i(0, 4, 0)                    # rx_buf[0] = 0 -> 丢弃不引闪
        a.branch("b", "ar_ex")
        a.label("ar_acc")
        a.str_r(5, 6, 2)                     # last_ctr[slot] = rx_ctr
        a.movs(0, 0)
        a.mvns(0, 0)
        a.str_r(0, 3, 2)                     # cand_ctr[slot] = -1
        a.movs(0, 0)
        a.strb_i(0, 3, 16)                   # atk_alarm = 0
        a.ldr_sp(0, 0)
        a.eors(0, 7)                         # plain4 = c_word ^ ks_lo
        a.movs(1, 0)
        a.label("ar_cp")
        a.strb_r(0, 4, 1)                    # 逐字节写回，安全兼容 2B 对齐 0x20000206
        a.lsrs_i(0, 0, 8)
        a.adds_i(1, 1, 1)
        a.cmp_imm(1, 4)
        a.branch("blo", "ar_cp")
        a.label("ar_ex")
        a.add_sp(20)
        a.pop([4, 5, 6, 7], pc=True)

        # 3) ar_write_pktlen: F9==2 写 PKTLEN=12，否则 4（尾跳 WriteReg）
        a.label("ar_write_pktlen")
        a.ldr_lbl(0, "lit_set")
        a.ldrb_i(0, 0, self.FLAG_IDX)
        a.movs(1, 4)
        a.cmp_imm(0, self.KEY_FLAG_AR_VALUE)
        a.branch("bne", "awp_go")
        a.movs(1, antireplay.SECURE_PKTLEN)
        a.label("awp_go")
        a.movs(0, 6)
        a.b_abs(self.HELPER_REG_WRITE)

        # 4) ar_arm_1a (0x0800B308): F9==2 拒绝置 0x1A 预备态与 PKTLEN=1
        a.label("ar_arm_1a")
        a.ldr_lbl(0, "lit_set")
        a.ldrb_i(0, 0, self.FLAG_IDX)
        a.cmp_imm(0, self.KEY_FLAG_AR_VALUE)
        a.branch("beq", "aa1a_skip")
        a.strb_i(1, 4, 0)
        a.movs(1, 1)
        a.movs(0, 6)
        a.b_abs(self.HELPER_REG_WRITE)
        a.label("aa1a_skip")
        a.bx_lr()

        # 5) ar_check_1a_ok (0x0800A970): 仅当 [r5]==0x1A 且 F9!=2 返回 Z=1；F9==2 恒封堵盲闪绕过
        a.label("ar_check_1a_ok")
        a.ldrb_i(0, 5, 0)
        a.cmp_imm(0, 0x1A)
        a.branch("bne", "ac1a_no")
        a.ldr_lbl(0, "lit_set")
        a.ldrb_i(0, 0, self.FLAG_IDX)
        a.cmp_imm(0, self.KEY_FLAG_AR_VALUE)
        a.branch("beq", "ac1a_no")
        a.cmp_reg(0, 0)                      # Z=1
        a.bx_lr()
        a.label("ac1a_no")
        a.movs(0, 1)                         # Z=0
        a.bx_lr()

        a.align4_zero()
        a.label("tbl_k128")
        a.raw(struct.pack("<4I", *antireplay.derive_master_key_128(key)))
        a.label("tbl_cc")
        a.raw(self.CC_INIT_TBL47)
        a.align4_zero()
        a.label("lit_ar")
        a.word(self.AR_STATE_BASE)
        a.label("lit_set")
        a.word(self.SETTINGS_BASE)
        a.label("lit_ch")
        a.word(self.CUR_CH_ADDR)
        blob = a.finish()
        assert len(blob) <= self.CC_INIT_SIZE, (len(blob), self.CC_INIT_SIZE)
        blob += b"\x00" * (self.CC_INIT_SIZE - len(blob))
        return blob, dict(a.labels)


def _halfword(value):
    return struct.pack("<H", value & 0xFFFF)
