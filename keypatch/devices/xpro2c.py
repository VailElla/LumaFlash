# -*- coding: utf-8 -*-
"""Godox XProII-C V1.52 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ V9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xpro2c/firmware/XProIIC_V1.52.bin``（86,264 B，sha256 ``b21988ee0325a14b…``，基址 ``0x08003000``）。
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
    device_id='xpro2c',
    name='Godox XProII-C',
    model='XProII-C',
    firmware_version='V9.1.2',
    image='devices/xpro2c/firmware/XProIIC_V1.52.bin',
    base=0x08003000,
    sha256='b21988ee0325a14b515acbba7171a08ee1fe507a6835800d2ae19a86f48b2f5d',
    image_size=86264,
    out_name='XProIIC_V1.52_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[19]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 V9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 V9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XProIIC_V1.52_key{key:04X}_container.bin',
    sync_fn=0x08011A28,
    orig_sync_hex='0c4a10b5411c1046f1f75efb0446010a042003f006fde1b2052003f002fd142003f0a4fb332003f073fd7d20c00003f09dfb10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x0801544A,
    delay_us=0x08015194,
    strobe=0x08015538,
    tail_helper=0x08011A0C,
    flag_addr=0x20001537,
    flag_on_val=1,
    id_addr=0x200001BC,
    reader_masks=(),
    pack_fn=0x08005B18,
    pack_hook=0x08005B1A,
    pack_orig_hex='ed4b1970',
    pack_disp_rt=3,
    pack_disp_lit=0x20000144,
    pack_disp_ins2_hex='1970',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x0800DC64, '0f28', '1028', 'C.Fn CW 光标上限扩展至 KEY(16)'),
        (0x080062C8, '0f20', '1020', 'C.Fn CCW 光标回绕上限扩展至 KEY(16)'),
        (0x08006156, '02e0502700e05a27', '642700bf64276427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x0800E05C, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x080066B8, '02e0502700e05a27', '642700bf64276427', 'ALL 群控递减下限扩展至 1/1024(0x64)'),
        (0x080163B8, '5a2b', '642b', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
        (0x0801640A, '5a29', '6429', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
    ),
    xpro_kind='xpro2',
    xpro_settings_base=0x20001524,
    xpro_fb_addr=0x20000478,
    xpro_light_reader_addr=0x080036EE,
    xpro_step_fn=0x080114F4,
    xpro_step_orig=_fam.SourceRegion(616, 'feeb266a4eb0f9b51999ead251bed93bf62a9ceb44ddb0fc19e40f4f91f59658'),
    xpro_dial_addr=0x2000015C,
    xpro_draw_main_fn=0x08007BA8,
    xpro_draw_main_hook_orig='0c468db0',
    xpro_draw_zoom_fn=0x0800A0A8,
    xpro_draw_zoom_hook_off=2,
    xpro_draw_zoom_hook_orig='0c4684b0',
    xpro_small_norm_fn=0x080088C4,
    xpro_small_shift_fn=0x08008970,
    xpro_big_num_fn=0x08008670,
    xpro_med_num_fn=0x080084F4,
    xpro_cfn_chr_fn=0x08008914,
    xpro_ver_addr=0x08003FD0,
    xpro_ver_orig_hex='6d2100231f22102004f01cfc74210122102004f0d3fb7b2100234622102004f011fc05227e21102004f0c8fb02228521102004f0c3fb',
    xpro_ver_chr_fn=0x08008814,
    xpro_ver_dig_fn=0x0800878C,
    xpro_p2_bl_addr=0x08004244,
    xpro_p2_bl_orig_hex='04f066fb',
    xpro_sub_b_addr=0x0800437C,
    xpro_sub_b_orig_hex='27e6',
    xpro_sub_hi_fn=0x08005964,
    xpro_key_cur=16,
    xpro_key_grid_x=0x3E,
    xpro_cfn_cur_addr=0x20000185,
    xpro_cfn_cw_max_addr=0x0800DC64,
    xpro_cfn_ccw_max_addr=0x080062C8,
    xpro_cfn_cw_hook_addr=0x0800DC7C,
    xpro_cfn_cw_hook_orig='845c641c',
    xpro_cfn_cw_cur_reg=2,
    xpro_cfn_cw_val_reg=4,
    xpro_cfn_ccw_hook_addr=0x080062DA,
    xpro_cfn_ccw_hook_orig='835c002b',
    xpro_cfn_ccw_val_reg=3,
    xpro_rst_hook_addr=0x08005ABA,
    xpro_rst_hook_orig='c8732c46',
    xpro_rst_clear_off=0x0F,
    xpro_clamp_lp_addr=0x0800616E,
    xpro_clamp_lp_orig='ba4200d90f54',
    xpro_rf_a9_fn=0x0800FC2C,
    xpro_unpack_fn=0x080156B0,
    xpro_reset_fn=0x08005A8C,
    xpro_unpack_cave_addr=0x080156BE,
    xpro_unpack_cave_orig=_fam.SourceRegion(574, '8d6335d8bfcbf31f142aeae702b72896798e7d46eef50a0b0b4e0ae5b1a57de1'),
    xpro_unpack_dsts=(0x200014E4, 0x200001D4, 0x200014F4, 0x20001504, 0x20001514, 0x200014B4, 0x200014C4),
    xpro_200j_addr=0x00000000,
    xpro_cc_init_fn=0x080151B4,
    xpro_cc_init_orig=_fam.SourceRegion(444, '4a9a2c70900daeb4f38b1e0ce80d540dd7836c910379abd94fd1eebef5fed77c', bytes.fromhex('38b56ea0')),
    xpro_rf_ch_fn=0x080119E0,
    xpro_rf_ch_orig_hex='10b50446362003f0a7fd0e48015d0d2003f02bfd0b482030015d0e2003f025fd08484030015d0f2003f01ffd',
    xpro_ch_addr=0x200001BB,
    xpro_freq_tbl=0x08017F18,
    xpro_wt_fifo_fn=0x0801543C,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f084f810bd',
    xpro_wb_fn=0x08015550,
    xpro_ar_ctr_addr=0x20001734,
    xpro_stx_delays=(
        (0x08013F12, '4b24', '7824', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x08013FC4, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
