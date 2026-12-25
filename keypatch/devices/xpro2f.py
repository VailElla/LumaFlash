# -*- coding: utf-8 -*-
"""Godox XProII-F V1.48 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ V9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xpro2f/firmware/XProIIF_V1.48.bin``（81,388 B，sha256 ``e06c0bef8478c283…``，基址 ``0x08003000``）。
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
    device_id='xpro2f',
    name='Godox XProII-F',
    model='XProII-F',
    firmware_version='V9.1.2',
    image='devices/xpro2f/firmware/XProIIF_V1.48.bin',
    base=0x08003000,
    sha256='e06c0bef8478c2831b81a3984015178994a433fba91db3571cd2dc7e38eb9258',
    image_size=81388,
    out_name='XProIIF_V1.48_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[19]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 V9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 V9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XProIIF_V1.48_key{key:04X}_container.bin',
    sync_fn=0x08011850,
    orig_sync_hex='0c4a10b5411c1046f1f74afc0446010a042002f0c0fce1b2052002f0bcfc142002f05ffb332002f02dfd7d20c00002f058fb10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x080141E6,
    delay_us=0x08013F32,
    strobe=0x080142D4,
    tail_helper=0x08011834,
    flag_addr=0x2000163F,
    flag_on_val=1,
    id_addr=0x200001BC,
    reader_masks=(),
    pack_fn=0x08005854,
    pack_hook=0x08005856,
    pack_orig_hex='ed4b1970',
    pack_disp_rt=3,
    pack_disp_lit=0x20000144,
    pack_disp_ins2_hex='1970',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x0800D8D6, '1028', '1128', 'C.Fn CW 光标上限扩展至 KEY(17)'),
        (0x0800602C, '1020', '1120', 'C.Fn CCW 光标回绕上限扩展至 KEY(17)'),
        (0x08005EB8, '02e0502700e05a27', '642700bf64276427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x0800DCD6, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x08006420, '02e0502700e05a27', '642700bf64276427', 'ALL 群控递减下限扩展至 1/1024(0x64)'),
        (0x0801509C, '5a2b', '642b', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
        (0x080150EE, '5a29', '6429', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
    ),
    xpro_kind='xpro2',
    xpro_settings_base=0x2000162C,
    xpro_fb_addr=0x20000590,
    xpro_light_reader_addr=0x080039A6,
    xpro_step_fn=0x0801131C,
    xpro_step_orig=_fam.SourceRegion(616, '0526126be8edc74d71b1ae71eba7965a1493e540aa25aa50a62173f50578bd8d'),
    xpro_dial_addr=0x2000015C,
    xpro_draw_main_fn=0x080078F0,
    xpro_draw_main_hook_orig='0c468db0',
    xpro_draw_zoom_fn=0x08009DA8,
    xpro_draw_zoom_hook_off=2,
    xpro_draw_zoom_hook_orig='0c4684b0',
    xpro_small_norm_fn=0x0800860C,
    xpro_small_shift_fn=0x080086B8,
    xpro_big_num_fn=0x080083B8,
    xpro_med_num_fn=0x0800823C,
    xpro_cfn_chr_fn=0x0800865C,
    xpro_ver_addr=0x08003CE4,
    xpro_ver_orig_hex='6d2100231f22102004f036fc74210122102004f0edfb7b2100234622102004f02bfc04227e21102004f0e2fb08228521102004f0ddfb',
    xpro_ver_chr_fn=0x0800855C,
    xpro_ver_dig_fn=0x080084D4,
    xpro_p2_bl_addr=0x08003F66,
    xpro_p2_bl_orig_hex='04f079fb',
    xpro_sub_b_addr=0x080040A2,
    xpro_sub_b_orig_hex='1ee6',
    xpro_sub_hi_fn=0x08005718,
    xpro_key_cur=17,
    xpro_key_grid_x=0x6E,
    xpro_cfn_cur_addr=0x20000184,
    xpro_cfn_cw_max_addr=0x0800D8D6,
    xpro_cfn_ccw_max_addr=0x0800602C,
    xpro_cfn_cw_hook_addr=0x0800D8EE,
    xpro_cfn_cw_hook_orig='445c641c',
    xpro_cfn_cw_cur_reg=1,
    xpro_cfn_cw_val_reg=4,
    xpro_cfn_ccw_hook_addr=0x0800603E,
    xpro_cfn_ccw_hook_orig='835c002b',
    xpro_cfn_ccw_val_reg=3,
    xpro_rst_hook_addr=0x080057F8,
    xpro_rst_hook_orig='08742c46',
    xpro_rst_clear_off=0x10,
    xpro_clamp_lp_addr=0x08005ED0,
    xpro_clamp_lp_orig='ba4200d90f54',
    xpro_rf_a9_fn=0x0800F63C,
    xpro_unpack_fn=0x0801444C,
    xpro_reset_fn=0x080057C8,
    xpro_unpack_cave_addr=0x0801445A,
    xpro_unpack_cave_orig=_fam.SourceRegion(574, '8d6335d8bfcbf31f142aeae702b72896798e7d46eef50a0b0b4e0ae5b1a57de1'),
    xpro_unpack_dsts=(0x200015EC, 0x200001D4, 0x200015FC, 0x2000160C, 0x2000161C, 0x200015BC, 0x200015CC),
    xpro_200j_addr=0x00000000,
    xpro_cc_init_fn=0x08013F50,
    xpro_cc_init_orig=_fam.SourceRegion(444, '6421b7a6fe934e2d7d4278d4cfa3a6d2a484e6de32829d186e76f972d6c42664', bytes.fromhex('38b56ea0')),
    xpro_rf_ch_fn=0x08011808,
    xpro_rf_ch_orig_hex='10b50446362002f061fd0e48015d0d2002f0e5fc0b482030015d0e2002f0dffc08484030015d0f2002f0d9fc',
    xpro_ch_addr=0x200001BB,
    xpro_freq_tbl=0x08016B3A,
    xpro_wt_fifo_fn=0x080141D8,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f084f810bd',
    xpro_wb_fn=0x080142EC,
    xpro_ar_ctr_addr=0x200018C4,
    xpro_stx_delays=(
        (0x080120A0, '4b20', '7820', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x08012120, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
