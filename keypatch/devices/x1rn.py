# -*- coding: utf-8 -*-
"""Godox X1R-N (G3)（Nikon）V22 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_x1r'）：
* 原版文件：``devices/x1rn/firmware/X1R-N_app.bin``（25,040 B，sha256 ``7acda1a174715e2d…``，基址 ``0x08003000``）。
* 开关机制：按住 CH 键同时开机切换私有密钥开关（全屏段码闪 1 秒 = 已开启 KEY；直接正常显示 = 已关闭回原版）。
* 兼容性：官方 CH 与 ID 100% 保持原版功能。
"""
from __future__ import annotations

import display_version as dv
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x1rn',
    name='Godox X1R-N (G3)',
    model='X1R-N',
    firmware_version='V9.1.2',
    image='devices/x1rn/firmware/X1R-N_app.bin',
    base=0x08003000,
    sha256='7acda1a174715e2d04ccd3eacf6c26eac6857e811865bfdf08edc2c929833c82',
    image_size=25040,
    out_name='X1R-N_V22_key{key:04X}.bin',
    profile='cm0_x1r',
    notes='STM32L0/L1 Data EEPROM[6]（0x08080006，独立开关零占原功能）按住 CH 键开机三态循环切换密钥模式（0=OFF 原版不闪 / 1=ON 私有密钥全屏闪 1 秒 / 2=AR 抗重放全屏闪 2 秒，TEST 复位清零）；AR 档开启 12B SPECK-64/128 滚动码 + 32-bit MAC + W=4096 滑动窗 + 4 机位独立计数 + KeeLoq 双帧重同步 + ATK 告警 + 硬件白化 + 8B 前导 + 密钥频偏并封堵 0x1A 盲闪绕过；保留原版按住 GR+CH 开机设置无线 ID（00..99，写入 EEPROM[5] 后即时刷新同步字）；版本号改为 9.1（U 91）；接收组别扩展至全 16 组（A..F=0x0A..0x0F、0..9=0x00..0x09、ALL=0x50）；Nikon RF 两阶段功率映射扩展支持 1.1/1(0xFE) 与 1/512..1/1024(0x5A..0x64) 转发。',
    usage={'on': '按住 CH 键同时开机三态循环切换：OFF（不闪）-> ON 私有密钥（全屏闪 1 秒）-> AR 抗重放（全屏闪 2 秒）-> OFF', 'tip': '独立 EEPROM[6]（0x08080006）保存 0=OFF/1=ON/2=AR 三态；按住 GR+CH 开机调无线 ID（00..99）保存即时刷新同步字；AR 档同时支持 4 机位 TX_ID 0..3；GR 键循环切换全 16 组（A..F, 0..9）；按住 TEST 开机恢复出厂自动清零。', 'toggle': '按住 CH 键开机三态循环（ON 闪 1 秒 / AR 抗重放闪 2 秒 / OFF 不闪直接进主界面）', 'on_state': 'ON 档：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR 档：同步字 + 12B SPECK-64/128 滚动码/MAC + 白化 + 8B 前导 + 密钥频偏 + 封堵 0x1A 旁路', 'off_state': '恢复原版公式 50024/(ID+1) 及原版 4B 帧/频点，正常兼容原版引闪器', 'indicator': '按住 CH 开机切至 ON 闪约 1 秒、切至 AR 抗重放闪约 2 秒、切回 OFF 不闪；按住 GR 开机显示版本 U 91', 'side_effect': '仅复用原版隐藏按住 CH 开机全屏段码测试分支，CH/ID/GR 全部独立可用', 'persistence': '是（独立写入 STM32 Data EEPROM[6] = 0x08080006，按住 TEST 开机复位清零）'},
    container_name='X1R-N_V22_key{key:04X}_container.bin',
    sync_fn=0x080072A4,
    orig_sync_hex='0c4a10b5411c1046fbf720ff0446010a042001f022fce1b2052001f01efc142001f0e0fa332001f08dfc7d20c00001f0d9fa10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x08008AFE,
    delay_us=0x08008888,
    strobe=0x08008BE8,
    flag_addr=0x08080006,
    flag_on_val=1,
    id_addr=0x20000118,
    eread=0x08003954,
    ewrite=0x08003960,
    ch_pwr=0x0800386E,
    ch_orig_hex='0d493c20087007480670',
    lcd_flag=0x2000011D,
    lcd_test=0x2000011E,
    rst_bl=0x0800374E,
    rst_orig_hex='00f007f9',
    rst_cave=0x08003010,
    rst_cave_orig_hex='00000000000000000000000000000000',
    tog_cave=0x08003080,
    tog_cave_orig_hex='00000000e73000080000000000000000e730000800000000e7300008e7300008e7300008e7300008e7300008e7300008e7300008e730000800000000e7300008',
    x1r_ver_entry=0x08005F9A,
    x1r_ver_end=0x08005FB0,
    x1r_draw14_fn=0x08005DE0,
    x1r_draw7_fn=0x08005E68,
    x1r_gr_addr=0x20000119,
    x1r_gr_eeload_cmp=0x08006C76,
    x1r_gr_dec_wrap=0x0800365C,
    x1r_gr_inc_wrap=0x08005B12,
    x1r_gr_draw_start=0x080038F6,
    x1r_gr_draw_orig_hex='002809d0012809d002280bd003280bd0042806d10e2002e00a2000e00b2002f064fa',
    x1r_rf_gr_hook=0x08006DAA,
    x1r_rf_gr_orig_hex='24780a34',
    x1r_rf_gr_reg=4,
    x1r_id_save_bl=0x080071FA,
    x1r_id_save_orig_hex='fcf7b1fb',
    x1r_pwr1_addr=0x08006CCA,
    x1r_pwr1_orig=_fam.SourceRegion(200, '78e8b5673df11d1c571910504e4fc43a2fa759ac914f20893e8767ec96788174'),
    x1r_pwr1_mode='passthrough',
    x1r_pwr2_addr=0x08003E06,
    x1r_pwr2_orig=_fam.SourceRegion(198, 'f1c2d465bfd2ac18b4758ead50cff3af1d7abf3af2fe5265904c0593892102b4'),
    x1r_pwr2_mode='nikon',
    ver_patches=(
        (0x08005FA2, '0220', bytes((dv.TENS, 0x20)).hex(), f"版本 {dv.SEGMENT} 第 1 位"),
        (0x08005FAA, '0846', bytes((dv.ONES, 0x20)).hex(), f"版本 {dv.SEGMENT} 第 2 位"),
    ),
    rx_ar_cc_init_fn=0x080088A8,
    rx_ar_cc_init_orig=_fam.SourceRegion(432, 'a5b122f002c00df1293d7901872320324580497048b8f9d70735f5386009da2d', bytes.fromhex('38b56aa0')),
    rx_ar_rf_ch_fn=0x08007250,
    rx_ar_rf_ch_orig=_fam.SourceRegion(84, 'eb0ae590e8b58e501263839d196439f819dd497a81fb46426eadf57da71ee75c'),
    rx_ar_rxf_fn=0x08008A58,
    rx_ar_rxf_orig_hex='0a4610b50146ff2000f0acf810bd',
    rx_ar_wr_orig_hex='012201a9',
    rx_ar_rb_fn=0x08008BBC,
    rx_ar_wb_fn=0x08008C00,
    rx_ar_ch_addr=0x20000117,
    rx_ar_freq_tbl=0x08009034,
    rx_ar_state_addr=0x20000338,
    rx_ar_k128_cave=0x08003068,
    rx_ar_k128_orig_hex='e7300008e7300008e7300008e7300008',
    rx_ar_1a_hook=0x0800658C,
    rx_ar_1a_orig_hex='1a2844d0',
    rx_ar_1a_target=0x0800661A,
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
