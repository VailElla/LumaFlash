# -*- coding: utf-8 -*-
"""Godox XProII-O V1.48 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ V9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xpro2o/firmware/XProIIO_V1.48.bin``（75,040 B，sha256 ``ca420d386c0e5297…``，基址 ``0x08003000``）。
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
    device_id='xpro2o',
    name='Godox XProII-O',
    model='XProII-O',
    firmware_version='V9.1.2',
    image='devices/xpro2o/firmware/XProIIO_V1.48.bin',
    base=0x08003000,
    sha256='ca420d386c0e52972f2da0e858f5fbefa12b7adb673a0601c27acfe124efde7a',
    image_size=75040,
    out_name='XProIIO_V1.48_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[19]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 V9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 V9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XProIIO_V1.48_key{key:04X}_container.bin',
    sync_fn=0x080107C4,
    orig_sync_hex='0c4a10b5411c1046f2f790fc0446010a042002f0e4f8e1b2052002f0e0f8142001f083ff332002f051f97d20c00001f07cff10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x080129A2,
    delay_us=0x080126EE,
    strobe=0x08012A90,
    tail_helper=0x080107A8,
    flag_addr=0x2000155F,
    flag_on_val=1,
    id_addr=0x200001BC,
    reader_masks=(),
    pack_fn=0x080057E0,
    pack_hook=0x080057E2,
    pack_orig_hex='ed4b1970',
    pack_disp_rt=3,
    pack_disp_lit=0x20000144,
    pack_disp_ins2_hex='1970',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x0800D44E, '0f28', '1028', 'C.Fn CW 光标上限扩展至 KEY(16)'),
        (0x08005FB8, '0f20', '1020', 'C.Fn CCW 光标回绕上限扩展至 KEY(16)'),
        (0x08005E44, '02e0502700e05a27', '642700bf64276427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x0800D84E, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x080063AA, '02e0502700e05a27', '642700bf64276427', 'ALL 群控递减下限扩展至 1/1024(0x64)'),
        (0x08013880, '5a2b', '642b', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
        (0x080138D2, '5a29', '6429', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
    ),
    xpro_kind='xpro2',
    xpro_settings_base=0x2000154C,
    xpro_fb_addr=0x200004B0,
    xpro_light_reader_addr=0x08003A46,
    xpro_step_fn=0x08010290,
    xpro_step_orig=_fam.SourceRegion(616, 'b8443caa4b2b01037df0cc49ffe10430f3c884fdc167df5486db274b309f43a7'),
    xpro_dial_addr=0x2000015C,
    xpro_draw_main_fn=0x08007878,
    xpro_draw_main_hook_orig='0c468db0',
    xpro_draw_zoom_fn=0x08009D48,
    xpro_draw_zoom_hook_off=2,
    xpro_draw_zoom_hook_orig='0c4684b0',
    xpro_small_norm_fn=0x08008594,
    xpro_small_shift_fn=0x08008640,
    xpro_big_num_fn=0x08008340,
    xpro_med_num_fn=0x080081C4,
    xpro_cfn_chr_fn=0x080085E4,
    xpro_ver_addr=0x08003D84,
    xpro_ver_orig_hex='6d2100231f22102004f0aafb74210122102004f061fb7b2100234622102004f09ffb04227e21102004f056fb08228521102004f051fb',
    xpro_ver_chr_fn=0x080084E4,
    xpro_ver_dig_fn=0x0800845C,
    xpro_p2_bl_addr=0x08003FF6,
    xpro_p2_bl_orig_hex='04f0f5fa',
    xpro_sub_b_addr=0x08004130,
    xpro_sub_b_orig_hex='27e6',
    xpro_sub_hi_fn=0x080056A4,
    xpro_key_cur=16,
    xpro_key_grid_x=0x3E,
    xpro_cfn_cur_addr=0x20000184,
    xpro_cfn_cw_max_addr=0x0800D44E,
    xpro_cfn_ccw_max_addr=0x08005FB8,
    xpro_cfn_cw_hook_addr=0x0800D466,
    xpro_cfn_cw_hook_orig='445c641c',
    xpro_cfn_cw_cur_reg=1,
    xpro_cfn_cw_val_reg=4,
    xpro_cfn_ccw_hook_addr=0x08005FCA,
    xpro_cfn_ccw_hook_orig='855c002d',
    xpro_cfn_ccw_val_reg=5,
    xpro_rst_hook_addr=0x08005782,
    xpro_rst_hook_orig='c8732c46',
    xpro_rst_clear_off=0x0F,
    xpro_clamp_lp_addr=0x08005E5C,
    xpro_clamp_lp_orig='ba4200d90f54',
    xpro_rf_a9_fn=0x0800F184,
    xpro_unpack_fn=0x08012C08,
    xpro_reset_fn=0x08005754,
    xpro_unpack_cave_addr=0x08012C16,
    xpro_unpack_cave_orig=_fam.SourceRegion(574, '8d6335d8bfcbf31f142aeae702b72896798e7d46eef50a0b0b4e0ae5b1a57de1'),
    xpro_unpack_dsts=(0x2000150C, 0x200001D4, 0x2000151C, 0x2000152C, 0x2000153C, 0x200014DC, 0x200014EC),
    xpro_200j_addr=0x00000000,
    xpro_cc_init_fn=0x0801270C,
    xpro_cc_init_orig=_fam.SourceRegion(444, '6421b7a6fe934e2d7d4278d4cfa3a6d2a484e6de32829d186e76f972d6c42664', bytes.fromhex('38b56ea0')),
    xpro_rf_ch_fn=0x0801077C,
    xpro_rf_ch_orig_hex='10b50446362002f085f90e48015d0d2002f009f90b482030015d0e2002f003f908484030015d0f2002f0fdf8',
    xpro_ch_addr=0x200001BB,
    xpro_freq_tbl=0x080152FE,
    xpro_wt_fifo_fn=0x08012994,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f084f810bd',
    xpro_wb_fn=0x08012AA8,
    xpro_ar_ctr_addr=0x200017A4,
    xpro_stx_delays=(
        (0x08010FE4, '4b20', '7820', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x08011010, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
