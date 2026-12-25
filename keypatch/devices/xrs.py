# -*- coding: utf-8 -*-
"""Godox XRS（Sony 接收器）V1.04 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm4_xr'）：
* 原版文件：``devices/xrs/firmware/XRS_V1.04.bin``（54,335 B，sha256 ``e941eec0106db5a3…``，基址 ``0x08005000``）。
* 开关机制：菜单中将 STBY（自动休眠）设为 OFF 开启私有密钥；设为 60 / 30 / 90 恢复原版公式。
* 兼容性：官方 CH 与 ID 100% 保持原版功能。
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
    device_id='xrs',
    name='Godox XRS',
    model='XRS',
    firmware_version='V9.1.2',
    image='devices/xrs/firmware/XRS_V1.04.bin',
    base=0x08005000,
    sha256='e941eec0106db5a35865d3809c402310eb37de60dd8d42758be85efea8c53422',
    image_size=54335,
    out_name='XRS_V1.04_key{key:04X}.bin',
    profile='cm4_xr',
    notes='菜单项数由 5 项扩展为 6 项（新增独立项 KEY，存入 menu[6] = RAM 0x200001CA，支持 OFF / ON / AR(抗重放) 三态，随原版 16 字节参数区自动读写 Flash 并支持出厂重置，原 STBY/自动休眠 100% 恢复原版功能零劫持）；内置原生 2-bpp LVGL 字符 K 字体，轮播与子菜单完整显示 KEY 与 OFF/ON/AR 三胶囊，按 +/- 即时刷新 CC2500 同步字与射频物理层；AR(抗重放) 档开启 12B SPECK-64/128 滚动码 + 32-bit MAC + W=4096 滑动窗 + 4 机位独立计数 + KeeLoq 双帧重同步 + ATK 重放告警 + 硬件白化 + 8B 前导 + 密钥频偏；版本号改为 V9.1.2；接收组别扩展至全 16 组（A..F=0x0A..0x0F、0..9=0x00..0x09、ALL=0x50）；Sony 功率映射支持 1.1/1(0xFE) 与 1/512..1/1024(0x5A..0x64)。输出重算 MD5 保持等长 G3 V2.0 容器。',
    usage={'on': '进入菜单翻到新增的独立 KEY 项，按 SET 进入后设为 ON 开启私有密钥，或设为 AR 开启 12B SPECK 抗重放；设为 OFF 恢复原版公式', 'tip': '原 STBY 自动休眠、CH、ID(OFF/01..99) 100% 保留原版功能；KEY 项支持 OFF / ON / AR 三态且按 +/- 立即刷新同步字与射频参数并断电记忆；AR 档同时支持 4 机位 TX_ID 0..3 并发；GR 支持全 16 组（A..F, 0..9）。', 'toggle': '菜单独立 KEY 项切换 OFF / ON / AR(抗重放)（按 +/- 即时生效）', 'on_state': 'ON 档：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR 档：同步字 + 12B SPECK-64/128 滚动码/MAC + 白化 + 8B 前导 + 密钥频偏', 'off_state': '恢复原版公式 50024/(ID+1) 及原版 4B 帧/频点，正常兼容原版引闪器', 'indicator': '菜单新增独立 KEY 项（OFF / ON / AR 三胶囊高亮框），Info 界面显示版本 V9.1.2', 'side_effect': '无（不劫持任何原版菜单项，STBY/BEEP/语言/复位 100% 原版功能）', 'persistence': '是（存入原版 16 字节 menu[6] 参数区自动存 Flash，恢复出厂同步清零）'},
    container_builtin=True,
    payload_size=54296,
    payload_sha256='983578c8a2b13cd3aa6e5bf7c29f9c746068675645f94b7b2fc79c3f8e21be04',
    embedded_name='XRS_V1.04.bin',
    sync_fn=0x08009888,
    orig_sync_hex='10b54cf26831401cb1fbf0f4210a042002f0ccfee1b2052002f0c8fe142002f027fbbde81040332002f034bf',
    write_reg=0x0800C634,
    delay_us=0x0800BEF8,
    strobe=0x0800C71C,
    flag_addr=0x200001CA,
    flag_on_val=1,
    id_addr=0x200000B9,
    reader_masks=(),
    dec_hook=0x08005F46,
    dec_orig_hex='401e5854',
    inc_hook=0x08007DBE,
    inc_orig_hex='491c1154',
    cave_addr=0x08005064,
    cave_orig_hex='6f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f520008',
    xr_menu_cur_max=0x08007DD0,
    xr_max_hook=0x08007DB6,
    xr_max_orig_hex='115c1b5c',
    xr_set_hook=0x080088B4,
    xr_set_orig_hex='0128e6d1',
    xr_set_is1=0x080088B8,
    xr_set_wr_dirty=0x08008884,
    xr_set_ret=0x08008886,
    xr_car_hook=0x0800702C,
    xr_car_orig_hex='052f42d1',
    xr_car_orig5=0x08007030,
    xr_car_ret=0x080070B6,
    xr_sub_hook=0x080057E8,
    xr_sub_orig_hex='052810d1',
    xr_sub_orig5=0x080057EC,
    xr_sub_ret=0x0800580E,
    xr_fill_rect=0x080082BC,
    xr_draw_rrect=0x0800743E,
    xr_draw_str=0x0800C9F0,
    xr_font_ascii=0x0800EE98,
    xr_font_group=0x0800F344,
    xr_get_gid=0x0800C160,
    xr_lcd_win=0x0800B9D6,
    xr_lcd_wr16=0x0800B7D4,
    xr_fill_low=0x0800C820,
    xr_fg_addr=0x2000005A,
    xr_bg_addr=0x20000058,
    xr_ui_dirty_addr=0x20000089,
    xr_is_xrs=True,
    xr_cave2_addr=0x080050A8,
    xr_cave2_orig_hex='6f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f520008',
    xr_cave3_addr=0x080050E8,
    xr_cave3_orig=_fam.SourceRegion(136, '6e3dad1e492d0d6d7b5141b0afe9f6271347a5b7a7c1f09358df500268066006'),
    xr_gr_addr=0x200000BA,
    xr_gr_inc_cmp=0x08005FA6,
    xr_gr_dec_addr=0x08007E1C,
    xr_gr_dec_orig_hex='10b1401e087000e00a70',
    xr_gr_str_addr=0x0800C130,
    xr_gr_str_orig_hex='4123002239b1012907d0022909d0032909d0042909d0037001e0422106e042707047432102e0442100e045210170f6e7',
    xr_rf_gr_hook=0x08009340,
    xr_rf_gr_orig_hex='24780a34',
    xr_rf_gr_reg=4,
    xr_ver_fn=0x08006C4C,
    xr_ver_buf=0x200001EE,
    xr_sprintf_fn=0x08005384,
    xr_pwr_pass_addr=0x08009260,
    xr_pwr_pass_orig=_fam.SourceRegion(200, '78e8b5673df11d1c571910504e4fc43a2fa759ac914f20893e8767ec96788174'),
    xr_pwr2_addr=0x08007994,
    xr_pwr2_orig=_fam.SourceRegion(412, 'd6fa869960e40651a0d285a9700f85353b96dd3504ae77cb9e18ebeb69eeccac'),
    xr_pwr2_mode='sony',
    xr_sony_flag_addr=0x2000006C,
    ver_patches=(
        (0x08006C50, '0424', '0c24', '版本号次版本 04 -> 12（1.2）'),
        (0x08006C6A, '0122', '0922', '版本号主版本 1 -> 9'),
        (0x08006C94, '5625642e2564256400000000', '5625642e25642e2564000000', '版本号格式串 V%d.%d%d -> V%d.%d.%d（V9.1.2）'),
    ),
    rx_ar_cc_init_fn=0x0800C3E8,
    rx_ar_cc_init_orig=_fam.SourceRegion(456, '863d9f71cde0b5ca708cce95d9e84b9a9d23064d1943435baf96c1b1b504c531', bytes.fromhex('38b56ea0')),
    rx_ar_rf_ch_fn=0x08009808,
    rx_ar_rf_ch_orig=_fam.SourceRegion(128, '5466201f67c9106560a5fd580e484b28f0223d88856749a3cea6801a9dfe5762'),
    rx_ar_rxf_fn=0x0800C5B0,
    rx_ar_rxf_orig_hex='0a460146ff2000f099b8',
    rx_ar_wr_orig_hex='012201a9',
    rx_ar_rb_fn=0x0800C6EC,
    rx_ar_wb_fn=0x0800C734,
    rx_ar_ch_addr=0x200000B8,
    rx_ar_freq_tbl=0x0800E598,
    rx_ar_state_addr=0x200004B0,
    rx_ar_k128_cave=0x0800501C,
    rx_ar_k128_orig_hex='00000000000000000000000000000000',
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
