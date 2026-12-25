# -*- coding: utf-8 -*-
"""Godox XProII-N V1.56 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ V9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xpro2n/firmware/XProIIN_V1.56.bin``（80,560 B，sha256 ``2b2e1174573f0cfa…``，基址 ``0x08003000``）。
* 独立 KEY 开关：C.Fn 第 2 页末尾新增 KEY 项（OFF / ON / AR 抗重放），原版 LIGHT 100% 保留。
* 全功率解锁：1/1024(0x64) .. 1/512(0x5A) .. 1/1(0x00) .. 1.1/1(0xFE)（单组与 ALL 均绝不跳过 1/1）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='xpro2n',
    name='Godox XProII-N',
    model='XProII-N',
    firmware_version='V9.1.2',
    image='devices/xpro2n/firmware/XProIIN_V1.56.bin',
    base=0x08003000,
    sha256='2b2e1174573f0cfa6fae8659aff7707ee833f87cdada0c47032660835908a6bc',
    image_size=80560,
    out_name='XProIIN_V1.56_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[19]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 V9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 V9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XProIIN_V1.56_key{key:04X}_container.bin',
    sync_fn=0x080113F0,
    orig_sync_hex='0c4a10b5411c1046f1f77afe0446010a042002f0fcfce1b2052002f0f8fc142002f09cfb332002f069fd7d20c00002f095fb10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x08013DFE,
    delay_us=0x08013B4C,
    strobe=0x08013EEC,
    tail_helper=0x080113D4,
    flag_addr=0x20001673,
    flag_on_val=1,
    id_addr=0x200001BC,
    reader_masks=(),
    pack_fn=0x080058B8,
    pack_hook=0x080058BA,
    pack_orig_hex='ee4b1970',
    pack_disp_rt=3,
    pack_disp_lit=0x20000144,
    pack_disp_ins2_hex='1970',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x0800DA14, '0f28', '1028', 'C.Fn CW 光标上限扩展至 KEY(16)'),
        (0x08006114, '0f20', '1020', 'C.Fn CCW 光标回绕上限扩展至 KEY(16)'),
        (0x08005F84, '02e0502700e05a27', '642700bf64276427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x0800DE0A, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x08006504, '02e0502700e05a27', '642700bf64276427', 'ALL 群控递减下限扩展至 1/1024(0x64)'),
        (0x08014CD8, '5a2b', '642b', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
        (0x08014D2A, '5a29', '6429', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
    ),
    xpro_kind='xpro2',
    xpro_settings_base=0x20001660,
    xpro_fb_addr=0x200005C4,
    xpro_light_reader_addr=0x080038DE,
    xpro_step_fn=0x08010EBC,
    xpro_step_orig=_fam.SourceRegion(616, '4771fc149b7e486a135b166e376aecd2064e7a71ad82bfc48400e9a09826d1a2'),
    xpro_dial_addr=0x2000015C,
    xpro_draw_main_fn=0x080079D4,
    xpro_draw_main_hook_orig='0c468db0',
    xpro_draw_zoom_fn=0x08009EA4,
    xpro_draw_zoom_hook_off=2,
    xpro_draw_zoom_hook_orig='0c4684b0',
    xpro_small_norm_fn=0x080086F0,
    xpro_small_shift_fn=0x0800879C,
    xpro_big_num_fn=0x0800849C,
    xpro_med_num_fn=0x08008320,
    xpro_cfn_chr_fn=0x08008740,
    xpro_ver_addr=0x08003C1C,
    xpro_ver_orig_hex='6d2100231f22102004f00cfd74210122102004f0c3fc7b2100234622102004f001fd05227e21102004f0b8fc06228521102004f0b3fc',
    xpro_ver_chr_fn=0x08008640,
    xpro_ver_dig_fn=0x080085B8,
    xpro_p2_bl_addr=0x08003E90,
    xpro_p2_bl_orig_hex='04f056fc',
    xpro_sub_b_addr=0x08003FC8,
    xpro_sub_b_orig_hex='27e6',
    xpro_sub_hi_fn=0x080055B0,
    xpro_key_cur=16,
    xpro_key_grid_x=0x3E,
    xpro_cfn_cur_addr=0x20000185,
    xpro_cfn_cw_max_addr=0x0800DA14,
    xpro_cfn_ccw_max_addr=0x08006114,
    xpro_cfn_cw_hook_addr=0x0800DA2C,
    xpro_cfn_cw_hook_orig='855c6d1c',
    xpro_cfn_cw_cur_reg=2,
    xpro_cfn_cw_val_reg=5,
    xpro_cfn_ccw_hook_addr=0x08006126,
    xpro_cfn_ccw_hook_orig='835c002b',
    xpro_cfn_ccw_val_reg=3,
    xpro_rst_hook_addr=0x0800585A,
    xpro_rst_hook_orig='c8732c46',
    xpro_rst_clear_off=0x0F,
    xpro_clamp_lp_addr=0x08005F9C,
    xpro_clamp_lp_orig='ba4200d90f54',
    xpro_rf_a9_fn=0x0800F724,
    xpro_unpack_fn=0x08014064,
    xpro_reset_fn=0x0800582C,
    xpro_unpack_cave_addr=0x08014076,
    xpro_unpack_cave_orig=_fam.SourceRegion(574, '8d6335d8bfcbf31f142aeae702b72896798e7d46eef50a0b0b4e0ae5b1a57de1'),
    xpro_unpack_dsts=(0x20001620, 0x200001D4, 0x20001630, 0x20001640, 0x20001650, 0x200015F0, 0x20001600),
    xpro_200j_addr=0x00000000,
    xpro_cc_init_fn=0x08013B68,
    xpro_cc_init_orig=_fam.SourceRegion(444, '7780193df9e7d5112974d240247808f96652f80c910fa5aa30bd121ec0998c74', bytes.fromhex('38b56ea0')),
    xpro_rf_ch_fn=0x080113A8,
    xpro_rf_ch_orig_hex='10b50446362002f09dfd0e48015d0d2002f021fd0b482030015d0e2002f01bfd08484030015d0f2002f015fd',
    xpro_ch_addr=0x200001BB,
    xpro_freq_tbl=0x080167F8,
    xpro_wt_fifo_fn=0x08013DF0,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f084f810bd',
    xpro_wb_fn=0x08013F04,
    xpro_ar_ctr_addr=0x200018FC,
    xpro_stx_delays=(
        (0x080121E4, '4b20', '7820', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x08012308, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
