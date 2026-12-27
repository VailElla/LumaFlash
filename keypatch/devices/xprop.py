# -*- coding: utf-8 -*-
"""Godox XPro-P V1.2 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ Ver 9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xprop/firmware/XproP_V1.2.bin``（49,028 B，sha256 ``771f2fa6ee2ee073…``，基址 ``0x08003000``）。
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

from families import compact_direct as native_ttl_mod  # noqa: E402
import common  # noqa: E402
from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='xprop',
    name='Godox XPro-P',
    model='XPro-P',
    firmware_version='V9.1.2',
    image='devices/xprop/firmware/XproP_V1.2.bin',
    base=0x08003000,
    sha256='771f2fa6ee2ee073caf34f4b192deee2992bb6f3420800f82ee41ebd62dd0922',
    image_size=49028,
    out_name='XproP_V1.2_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[11]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 Ver 9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 Ver 9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XproP_V1.2_key{key:04X}_container.bin',
    sync_fn=0x0800BE5C,
    orig_sync_hex='0c4a10b5411c1046f7f744f90446010a042001f094fbe1b2052001f090fb142001f066fa332001f0e5fb7d20c00001f05ffa10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x0800D59A,
    delay_us=0x0800D34C,
    strobe=0x0800D650,
    tail_helper=0x0800BE42,
    flag_addr=0x20000E03,
    flag_on_val=1,
    id_addr=0x20000E01,
    reader_masks=(),
    pack_fn=0x08004454,
    pack_hook=0x08004456,
    pack_orig_hex='44495c22',
    pack_disp_rt=1,
    pack_disp_lit=0x200001C4,
    pack_disp_ins2_hex='5c22',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x080098F0, '0a28', '0b28', 'C.Fn CW 光标上限扩展至 KEY(11)'),
        (0x0800475C, '0a25', '0b25', 'C.Fn CCW 光标回绕上限扩展至 KEY(11)'),
        (0x080049CA, '5027', '6427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x08009B4A, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x08004AF8, '0b28', '0c28', '恢复出厂清零循环 11 -> 12（复位清零 settings[11] KEY）'),
    ),
    xpro_kind='xprop',
    xpro_settings_base=0x20000DF8,
    xpro_fb_addr=0x20000398,
    xpro_light_reader_addr=0x080035A2,
    xpro_step_fn=0x0800BC2C,
    xpro_step_orig=_fam.SourceRegion(414, '66034c5110767036730a74240d3f5073614369d187f66e57b916f587635f7f71'),
    xpro_dial_addr=0x00000000,
    xpro_draw_main_fn=0x080050A4,
    xpro_draw_main_hook_orig='0f465020',
    xpro_draw_zoom_fn=0x0800664C,
    xpro_draw_zoom_hook_off=6,
    xpro_draw_zoom_hook_orig='',
    xpro_draw_zoom_orig=_fam.SourceRegion(332, 'f294c4da82b97414bf95451c7b36929c0f398d9efaff5520ce2f0059afc0f1ef'),
    xpro_small_norm_fn=0x08005988,
    xpro_small_shift_fn=0x08005A34,
    xpro_big_num_fn=0x0800581C,
    xpro_med_num_fn=0x08005768,
    xpro_cfn_chr_fn=0x080059D8,
    xpro_ver_addr=0x080036E0,
    xpro_ver_orig_hex='5a2100231f22112002f076f9002328226121112002f070f9002335226821112002f06af9002301227121112002f064f9002340227821112002f05ef9002302227b21112002f058f9',
    xpro_ver_chr_fn=0x00000000,
    xpro_ver_dig_fn=0x00000000,
    xpro_p2_bl_addr=0x08003FC8,
    xpro_p2_bl_orig_hex='01f006fd',
    xpro_sub_b_addr=0x00000000,
    xpro_sub_b_orig_hex='',
    xpro_sub_hi_fn=0x0800425C,
    xpro_key_cur=11,
    xpro_key_grid_x=0x13,
    xpro_cfn_cur_addr=0x2000012E,
    xpro_cfn_cw_max_addr=0x080098F0,
    xpro_cfn_ccw_max_addr=0x0800475C,
    xpro_cfn_cw_hook_addr=0x08009910,
    xpro_cfn_cw_hook_orig='092818d0',
    xpro_cfn_cw_cur_reg=0,
    xpro_cfn_cw_val_reg=0,
    xpro_cfn_ccw_hook_addr=0x080047A2,
    xpro_cfn_ccw_hook_orig='092b17d0',
    xpro_cfn_ccw_val_reg=0,
    xpro_rst_hook_addr=0x00000000,
    xpro_rst_hook_orig='',
    xpro_rst_clear_off=0x00,
    xpro_clamp_lp_addr=0x00000000,
    xpro_clamp_lp_orig='',
    xpro_rf_a9_fn=0x0800A9F4,
    xpro_unpack_fn=0x0800D754,
    xpro_reset_fn=0x08004AA8,
    xpro_unpack_cave_addr=0x0800D778,
    xpro_unpack_cave_orig=_fam.SourceRegion(160, '9721406bd6994418a738cf6dcb6264b37b6d453c936a48ee294a899b39484ec6'),
    xpro_pack_cave_addr=0x0800447A,
    xpro_pack_cave_orig=_fam.SourceRegion(154, '6966160db7b29192f70489a3357a843b00a6e722c1a731b444d30d54238c859d'),
    xpro_unpack_dsts=(0x20000DC8, 0x20000DD8, 0x20000DB8, 0x20000DE8, 0x20000E04, 0x20000145),
    xpro_200j_addr=0x08004006,
    xpro_200j_orig=_fam.SourceRegion(150, '3c1d158d13a1ca0aec443d82a1d9c2d3e0b0b985407a388ba2c3ca7d21804b4f'),
    xpro_cc_init_fn=0x0800D368,
    xpro_cc_init_orig=_fam.SourceRegion(426, 'bcb5315acffccb151403ab4b15c3b86ef12cde12315f2510e081d72a61f2cb79', bytes.fromhex('38b56aa0')),
    xpro_rf_ch_fn=0x0800BE1C,
    xpro_rf_ch_orig_hex='10b504460d48015d0d2001f0b8fb0b482030015d0e2001f0b2fb08484030015d0f2001f0acfb',
    xpro_ch_addr=0x2000011F,
    xpro_freq_tbl=0x0800ED6E,
    xpro_wt_fifo_fn=0x0800D58C,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f068f810bd',
    xpro_wb_fn=0x0800D668,
    xpro_ar_ctr_addr=0x20001034,
    xpro_stx_delays=(
        (0x0800C4B4, '4b20', '7820', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x0800C4E8, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)
DEVICE["options"] = list(DEVICE.get("options", [])) + [native_ttl_mod.NATIVE_TTL_OPTION]


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    norm = common.normalize_options(DEVICE, options)
    patched, log = _fam.apply(SPEC, data, key, options=norm)
    if bool(norm.get("native_ttl", True)):
        buf = bytearray(patched)
        nttl_regs = native_ttl_mod.build_native_ttl_patches("xprop", norm)
        for va, before, after, desc in nttl_regs:
            off = va - SPEC.base
            got = bytes(buf[off:off + len(before)])
            if got != before:
                raise ValueError(
                    "XPro-P native_ttl 0x%08X 原版字节不符 (期望 %s, 实际 %s)"
                    % (va, before.hex(), got.hex())
                )
            buf[off:off + len(after)] = after
            log.append({
                "addr": va,
                "offset": off,
                "before": before.hex(" ") if len(before) <= 8 else "%s …(%d B)" % (before[:4].hex(" "), len(before)),
                "after": after.hex(" ") if len(after) <= 8 else "%s …(%d B)" % (after[:4].hex(" "), len(after)),
                "desc": desc,
            })
        patched = bytes(buf)
        assert len(patched) == DEVICE["out_size"]
    return patched, log


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    norm = common.normalize_options(DEVICE, options)
    if len(patched) != DEVICE["out_size"]:
        return [(False, f"XPro-P 镜像长度 {len(patched)} != {DEVICE['out_size']}")]
    if options is None or "native_ttl" not in options:
        norm["native_ttl"] = native_ttl_mod.detect_native_ttl("xprop", patched)
    nttl_on = bool(norm.get("native_ttl", True))

    base_buf = bytearray(patched)
    nttl_byte_ok = True
    if nttl_on:
        for va, before, after, _desc in native_ttl_mod.build_native_ttl_patches("xprop", norm):
            off = va - SPEC.base
            if bytes(base_buf[off:off + len(after)]) != after:
                nttl_byte_ok = False
            base_buf[off:off + len(before)] = before
    base_bytes = bytes(base_buf)

    # Preserve inferred settings when verification has no build request.
    if options is None:
        from families import dial_usb, xpro_pages
        norm["led_mgr"] = xpro_pages.enabled(SPEC.xpro_cfn_chr_fn, base_bytes)
        norm["usb_trigger"] = dial_usb.detected("xprop", base_bytes)
        norm.update(_fam._detect_options(SPEC, base_bytes, key) or {})
    results = _fam.verify(SPEC, base_bytes, key, options=norm)
    if nttl_on:
        results.append((
            nttl_byte_ok,
            "XPro-P native_ttl 补丁区静态字节精确匹配且可 100% 逆向归还至原版 SHA256",
        ))
    results.extend(native_ttl_mod.verify_native_ttl("xprop", patched, base_bytes, norm))
    return results
