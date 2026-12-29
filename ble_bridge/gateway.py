#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
X3 Pro 五品牌灯光编程与 BLE / 串口网关。

compile 生成 B0..B6 和独立色温 BD 帧。--simulate 使用相同的编译、解析、
去重和灯具编码路径，无需第三方库。--hold-waits 停在首个等待快门的步骤。
GatewaySession 只将 B8 脉冲和 BA 步进转为控灯指令。B9、BB、BC 用于回传。
Godox 与 Amaran 走 Mesh，智云走 ZYBL，斯丹德支持 SIS 与 Nor_Photo，
INKEE 仅走广播。run 的 Bleak 传输只写 GATT，不能代发广播。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
import time
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from protocols import amaran_mesh, godox_mesh, inkee_gc, sidande_sis, x3pro_uart, zhiyun_zybl
from protocols.x3pro_uart import (
    B0GlobalConfig,
    B2RealtimeHsiFxFlash,
    B3TimelineWriteStep,
    B4TimelineCtrl,
    B5FlashSyncConfig,
    B6QueryStatus,
    B8EventFlashPulse,
    B9TelemetryStatus,
    BAEventTimelineDrive,
    BDLighting,
    BDTimeline,
    BrandMask,
    EngineEnableFlags,
    FlashSyncFlags,
    FlashSyncMode,
    LightMode,
    StepFlags,
    TimelineOp,
    X3ProFrame,
    X3ProUartParser,
    cct_100k_to_kelvin,
    decode_ext_payload,
    decode_frame,
    kelvin_to_cct_100k,
    ms_to_ticks,
)


# =============================================================================
# 1. 可选硬件依赖探测（优雅提示而不崩溃）
# =============================================================================

def has_bleak() -> bool:
    return importlib.util.find_spec("bleak") is not None


def has_pyserial() -> bool:
    return importlib.util.find_spec("serial") is not None


def _require_optional_deps(*, need_bleak: bool = False, need_serial: bool = False) -> bool:
    missing: List[str] = []
    if need_bleak and not has_bleak():
        missing.append("bleak")
    if need_serial and not has_pyserial():
        missing.append("pyserial")
    if missing:
        pkg_str = " ".join(missing)
        print(f"[提示] 当前 Python 环境未安装可选实机通信依赖: {pkg_str}")
        print("       如需连接 BLE 或串口设备，请先运行:")
        print(f"         {sys.executable} -m pip install {pkg_str}")
        print("       如需无硬件完整演练五品牌协议与灯光编程，请运行:")
        print(f"         {sys.executable} {Path(__file__).name} --simulate")
        return False
    return True


# =============================================================================
# 2. 灯光编程 JSON -> STM32U5 0xF0 0xB0..0xB6 帧序列编译器
# =============================================================================

_BRAND_NAME_TO_MASK: Dict[str, BrandMask] = {
    "godox_24g": BrandMask.GODOX_24G,
    "godox_mesh": BrandMask.GODOX_MESH,
    "zhiyun_zybl": BrandMask.ZHIYUN_ZYBL,
    "zhiyun": BrandMask.ZHIYUN_ZYBL,
    "sidande_sis": BrandMask.SIDANDE_SIS,
    "sidande": BrandMask.SIDANDE_SIS,
    "sidande_nor": BrandMask.SIDANDE_NOR_PHOTO,
    "nor_photo": BrandMask.SIDANDE_NOR_PHOTO,
    "amaran_mesh": BrandMask.AMARAN_MESH,
    "amaran": BrandMask.AMARAN_MESH,
    "pano60c": BrandMask.AMARAN_MESH,
    "aputure": BrandMask.AMARAN_MESH,
    "inkee_gc": BrandMask.INKEE_GC,
    "inkee": BrandMask.INKEE_GC,
    "goldcrow": BrandMask.INKEE_GC,
    "gc60": BrandMask.INKEE_GC,
    "gc150": BrandMask.INKEE_GC,
    "影器": BrandMask.INKEE_GC,
    "all_ble": BrandMask.ALL_BLE,
    "all": BrandMask.ALL,
}

_MODE_NAME_TO_ENUM: Dict[str, LightMode] = {
    "OFF": LightMode.OFF,
    "CCT": LightMode.CCT,
    "HSI": LightMode.HSI,
    "FX": LightMode.FX,
}

_SYNC_MODE_TO_ENUM: Dict[str, FlashSyncMode] = {
    "OFF": FlashSyncMode.OFF,
    "HYBRID": FlashSyncMode.HYBRID,
    "LED_ONLY": FlashSyncMode.LED_ONLY,
}


def parse_group_byte(value: Any) -> int:
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return x3pro_uart.radio.Group.from_wire(value).address()


def parse_brand_mask(val: Any) -> int:
    if isinstance(val, int) and not isinstance(val, bool) and 0 <= val <= int(BrandMask.ALL):
        return int(val)
    if isinstance(val, str):
        val = [val]
    if not isinstance(val, (list, tuple)):
        raise ValueError(f"Invalid brand mask: {val!r}")
    mask = 0
    for name in val:
        if not isinstance(name, str) or name.strip().lower() not in _BRAND_NAME_TO_MASK:
            raise ValueError(f"Unknown brand: {name!r}")
        mask |= int(_BRAND_NAME_TO_MASK[name.strip().lower()])
    return mask


def _integer(data: dict, key: str, default: int) -> int:
    value = data.get(key, default)
    if type(value) is not int:
        raise ValueError(f"{key} must be an integer")
    return value


def _flag(data: dict, key: str, default: bool = False) -> bool:
    value = data.get(key, default)
    if type(value) is not bool:
        raise ValueError(f"{key} must be true or false")
    return value


def _mode(value, modes, enum):
    if isinstance(value, str) and value.upper() in modes:
        return modes[value.upper()]
    if type(value) is int:
        return enum(value)
    raise ValueError(f"Invalid {enum.__name__}: {value!r}")


@dataclass(frozen=True)
class CompiledX3Command:
    cmd_name: str
    description: str
    frame: bytes


def _flash_temperature(data: dict, field: str, linked: int) -> int:
    if field not in data:
        return linked
    kelvin = data[field]
    if type(kelvin) is not int or (kelvin and (kelvin % 100 or not 1800 <= kelvin <= 10000)):
        raise ValueError(f"{field} requires a 100 K step from 1800 to 10000 K or 0 to hold")
    return kelvin // 100


def compile_program_json(cfg: Dict[str, Any]) -> List[CompiledX3Command]:
    """
    将灯光编程 JSON 编译为 STM32U5 0xB0..0xB6 或 0xBD 帧序列（LEN<=16）。
    峰值和基线独立闪光色温分别使用 BD/15。含独立色温的整条时间轴使用 BD/14 与 BD/13。
    - global_config    -> 0xF0 0xB0
    - flash_sync       -> 0xF0 0xB5
    - timeline         -> 0xF0 0xB4 (STOP) + 0xF0 0xB3 × N + 可选 0xF0 0xB4 (PLAY)
    - manual_test_fire -> 0xF0 0xB2 (single_flash_trig=1)
    - query_status     -> 0xF0 0xB6 (可选)
    """
    if not isinstance(cfg, dict):
        raise ValueError("Program must be a JSON object")
    for section in ("global_config", "flash_sync", "timeline", "manual_test_fire"):
        if section in cfg and not isinstance(cfg[section], dict):
            raise ValueError(f"{section} must be a JSON object")
    out: List[CompiledX3Command] = []

    # 1) 全局使能与模式 (0xB0)
    default_mask = int(BrandMask.ALL_BLE)  # legacy program without a B0 command
    gcfg = cfg.get("global_config")
    if isinstance(gcfg, dict):
        enable = 0
        if _flag(gcfg, "enable_timeline", True):
            enable |= int(EngineEnableFlags.LED_TIMELINE)
        if _flag(gcfg, "enable_flash_sync", True):
            enable |= int(EngineEnableFlags.FLASH_SYNC)
        if _flag(gcfg, "enable_uart_push", True):
            enable |= int(EngineEnableFlags.UART_PUSH)
        if _flag(gcfg, "mute_xenon_in_led_only", False):
            enable |= int(EngineEnableFlags.LED_ONLY_MUTE_XENON)
        default_mask = parse_brand_mask(gcfg.get("brands", BrandMask.DEFAULT_FOUR))
        sm_raw = gcfg.get("sync_mode", "HYBRID")
        sync_mode = int(_mode(sm_raw, _SYNC_MODE_TO_ENUM, FlashSyncMode))
        fl_mode = _integer(gcfg, "flashlight_mode", 0xFF)
        f = B0GlobalConfig(enable=enable, brand_mask=default_mask, sync_mode=sync_mode, fl_mode=fl_mode).encode()
        out.append(
            CompiledX3Command(
                "0xB0",
                f"全局配置 enable=0x{enable:02X}, brand_mask=0x{default_mask:02X}, sync={FlashSyncMode(sync_mode).name}, fl_mode={fl_mode}",
                f,
            )
        )

    # 2) 快门常亮灯闪光同步参数 (0xB5)
    fsc = cfg.get("flash_sync")
    if isinstance(fsc, dict):
        pulse_ticks = ms_to_ticks(_integer(fsc, "pulse_ms", 60))
        peak_dim = _integer(fsc, "peak_dim", 100)
        peak_cct = kelvin_to_cct_100k(_integer(fsc, "peak_cct_k", 5600))
        base_dim = _integer(fsc, "base_dim", 0)
        base_cct = kelvin_to_cct_100k(_integer(fsc, "base_cct_k", 5600))
        flags = int(FlashSyncFlags.BLOCK_PREFLASH) if _flag(fsc, "block_preflash", True) else 0
        sync_gid = parse_group_byte(fsc.get("sync_gid", 0x0A))
        sync = B5FlashSyncConfig(
            pulse_ticks=pulse_ticks,
            peak_dim=peak_dim,
            peak_cct_100k=peak_cct,
            base_dim=base_dim,
            base_cct_100k=base_cct,
            flags=flags,
            sync_gid=sync_gid,
        )
        split_sync = "peak_flash_cct_k" in fsc or "base_flash_cct_k" in fsc
        if split_sync:
            f = BDLighting(
                sync, _flash_temperature(fsc, "peak_flash_cct_k", peak_cct),
                _flash_temperature(fsc, "base_flash_cct_k", base_cct),
            ).encode()
        else:
            f = sync.encode()
        out.append(
            CompiledX3Command(
                "0xBD" if split_sync else "0xB5",
                f"闪光同步配置 pulse={pulse_ticks*5}ms({pulse_ticks}t), peak={peak_dim}%/{peak_cct*100}K, "
                f"base={base_dim}%/{base_cct*100}K, gid=0x{sync_gid:02X}",
                f,
            )
        )

    # 3) 16 步时间轴编程 (0xB4 STOP + 0xB3 × N + 0xB4 PLAY)
    tl_cfg = cfg.get("timeline")
    if isinstance(tl_cfg, dict):
        steps = tl_cfg.get("steps", [])
        if not isinstance(steps, list) or not all(isinstance(step, dict) for step in steps):
            raise ValueError("Timeline steps must be a list of objects")
        if not (1 <= len(steps) <= 16):
            raise ValueError(f"时间轴步数必须为 1..16，实际 {len(steps)}")
        split = any("flash_cct_k" in step for step in steps)
        loops = _integer(tl_cfg, "loop_count", 1)
        if not 1 <= loops <= 255:
            raise ValueError("loop_count must be 1..254 or 255 for infinite playback")
        play = _flag(tl_cfg, "auto_play", True)
        if split:
            out.append(CompiledX3Command(
                "0xBD", "开始上传独立色温时间轴", BDTimeline(0, len(steps), loops).encode()
            ))
        else:
            out.append(
                CompiledX3Command(
                    "0xB4",
                    "停止时间轴以便写入自定义步进表 (op=STOP)",
                    B4TimelineCtrl(op=TimelineOp.STOP, preset_id=0xFF,
                                   loop_cnt=0 if play else loops, total_steps=0 if play else len(steps)).encode(),
                )
            )
        previous = None
        for idx, s in enumerate(steps):
            step_idx = _integer(s, "step_idx", idx)
            dur_ticks = ms_to_ticks(_integer(s, "dur_ms", 500))
            bmask = parse_brand_mask(s.get("brands", default_mask))
            gid = parse_group_byte(s.get("gid", 0x0A))
            if step_idx != idx:
                raise ValueError("Timeline steps must be contiguous and in order, starting at 0")
            mode = _mode(s.get("mode", "CCT"), _MODE_NAME_TO_ENUM, LightMode)
            dim = _integer(s, "dim", 0 if mode == LightMode.OFF else 100)
            cct_k = _integer(s, "cct_k", 5600)
            cct_100k = kelvin_to_cct_100k(cct_k)
            hue = _integer(s, "hue", 0)
            sat = _integer(s, "sat", 100 if mode == LightMode.HSI else 0)
            flags = 0
            if _flag(s, "fade"):
                flags |= int(StepFlags.FADE)
            if _flag(s, "wait_shutter_trigger"):
                flags |= int(StepFlags.WAIT_TRIG)
            fx_grp = _integer(s, "fx_grp", 0)
            fx_sub = _integer(s, "fx_sub", 0)
            st_obj = B3TimelineWriteStep(
                step_idx=step_idx,
                brand_mask=bmask,
                gid=gid,
                mode=int(mode),
                dim=dim,
                cct_100k=cct_100k,
                hue=hue,
                sat=sat,
                dur_ticks=dur_ticks,
                flags=flags,
                fx_grp=fx_grp,
                fx_sub=fx_sub,
            )
            note = ""
            if split:
                flash = _flash_temperature(s, "flash_cct_k", cct_100k)
                if "flash_cct_k" in s and flash and not bmask & BrandMask.GODOX_24G:
                    raise ValueError("flash_cct_k needs godox_24g in the step's brands")
                # Only a CCT fade needs to distinguish a linked target from
                # an explicitly fixed C3 equal to the final modeling CCT.
                linked = ("flash_cct_k" not in s and mode == LightMode.CCT
                          and bmask & BrandMask.GODOX_24G and _can_fade(st_obj, previous))
                f = BDLighting(st_obj, None if linked else flash).encode()
                note = "flash=linked, " if linked else (f"flash={flash*100}K, " if flash else "flash=hold, ")
            else:
                f = st_obj.encode(length=14)
            previous = st_obj
            out.append(
                CompiledX3Command(
                    "0xBD" if split else "0xB3",
                    f"写入步 #{step_idx:02d} ({mode.name}, dim={dim}%, cct={cct_100k*100}K, "
                    f"{note}hue={hue}, sat={sat}, dur={dur_ticks*5}ms, fx=({fx_grp},{fx_sub}), flags=0x{flags:02X})",
                    f,
                )
            )
        if split:
            out.append(CompiledX3Command(
                "0xBD", "提交并播放" if play else "提交并保持停止",
                BDTimeline(1 if play else 2, len(steps), loops).encode(),
            ))
        elif play:
            f_play = B4TimelineCtrl(
                op=TimelineOp.PLAY,
                preset_id=0xFF,  # 0xFF 保留刚写入的自定义步进表
                loop_cnt=loops,
                total_steps=len(steps),
            ).encode()
            out.append(
                CompiledX3Command(
                    "0xB4",
                    f"启动自定义时间轴播放 (preset=0xFF保持, loop={loops}, total_steps={len(steps)})",
                    f_play,
                )
            )

    # 4) 手动触发一次常亮灯闪光 (0xB2 single_flash_trig=1)
    mt_cfg = cfg.get("manual_test_fire")
    if isinstance(mt_cfg, dict) and _flag(mt_cfg, "enabled"):
        f = B2RealtimeHsiFxFlash(
            hue=_integer(mt_cfg, "hue", 0),
            sat=_integer(mt_cfg, "sat", 0),
            fx_grp=_integer(mt_cfg, "fx_grp", 0),
            fx_sub=_integer(mt_cfg, "fx_sub", 0),
            single_flash_trig=1,
        ).encode()
        out.append(CompiledX3Command("0xB2", "手动触发一次常亮灯闪光脉冲 (single_flash_trig=1)", f))

    # 5) 查询引擎状态 (0xB6)
    if _flag(cfg, "query_status", True):
        out.append(CompiledX3Command("0xB6", "查询 STM32U5 引擎状态 (触发回发 0xF0 0xB9)", B6QueryStatus(0).encode()))

    return out


# =============================================================================
# 3. 五品牌并发协议翻译引擎 (X3 Pro 0xB8 / 0xBA -> 五品牌原生 BLE 帧)
# =============================================================================

@dataclass
class DispatchedPacket:
    brand: str               # protocol name, including the two Sidande transports
    transport: str           # "MESH_PROXY_0x2ADD" | "MESH_ADV_0x2A" | "GATT_0xFEE9" | "GATT_0xC304" | "GATT_NUS_6E400002"
    description: str
    raw_frames: List[bytes]
    decoded_check: str


@dataclass
class TriBrandConfig:
    # Godox Mesh 参数（默认采用公开验证测试密钥，与 ESP32 协处理器默认参数 100% 一致）
    godox_net_key: bytes = field(default_factory=lambda: bytes.fromhex("bc6bf99f840f9ca379562468a110d2a9"))
    godox_app_key: bytes = field(default_factory=lambda: bytes.fromhex("9f360e3d7d27a7e9aa56ab7342f1e3e4"))
    godox_iv_index: int = 0
    godox_src_addr: int = 0x00F0       # 与手机 App (0x0001) 严格隔离，避免 SEQ 重放冲突
    godox_dst_addr: int = 0xC001       # 默认组播群控地址 0xC001
    godox_ttl: int = 10
    godox_use_v3_flash: bool = True    # True=V3 0xF7 硬件单次闪光; False=V2 0xF0 单包脉冲
    # 智云 ZYBL 参数
    zhiyun_profile: zhiyun_zybl.ZhiyunProfile = zhiyun_zybl.PROFILE_PL103_G60
    # 斯丹德 SIS 参数
    sidande_is_lcp: bool = False
    sidande_color_scale: int = 0       # G/M 色偏 (0=普通机型, 50=FS/L8H 中性)
    # 爱图仕 / Amaran Mesh 参数（Pano 60c 等，可通过 amaran_mesh.load_amaran_db() 导入实机密钥）
    amaran_net_key: bytes = field(default_factory=lambda: amaran_mesh.AMARAN_DEMO_NET_KEY)
    amaran_app_key: bytes = field(default_factory=lambda: amaran_mesh.AMARAN_DEMO_APP_KEY)
    amaran_iv_index: int = 0
    amaran_src_addr: int = amaran_mesh.AMARAN_LOCAL_SRC
    amaran_dst_addr: int = amaran_mesh.AMARAN_GROUP_ALL
    amaran_ttl: int = amaran_mesh.AMARAN_DEFAULT_TTL
    amaran_gm: int = 0
    # 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA12/GCA20U/GCA30C) BLE 广播参数 (AD 0xFF, 0x004E)
    inkee_uuid: bytes = inkee_gc.INKEE_DEFAULT_UUID
    inkee_group_id: int = inkee_gc.INKEE_DEFAULT_GROUP


class TriBrandTranslator:
    """将 STM32U5 实机发出的 0xF0 0xB8 / 0xBA 帧实时翻译为五品牌原生 BLE 报文并反向核验。"""

    def __init__(self, config: Optional[TriBrandConfig] = None, *, godox_seq_start: int = 0x0100, zhiyun_seq_start: int = 1, amaran_seq_start: int = 0x00C00000, inkee_seq_start: int = 1) -> None:
        self.cfg = config or TriBrandConfig()
        self.godox_seq: int = godox_seq_start
        self.zhiyun_seq: int = zhiyun_seq_start & 0xFFFF
        self.amaran_seq: int = amaran_seq_start
        self.inkee_seq: int = inkee_seq_start & 0xFF
        self._last_zhiyun_cct: Optional[int] = None

    def reset_link(self) -> None:
        """A new connection knows no lamp state. Preserve the protocol sequences."""
        self._last_zhiyun_cct = None

    def translate(self, obj):
        if isinstance(obj, B8EventFlashPulse):
            return self.translate_flash_pulse(obj)
        if isinstance(obj, BAEventTimelineDrive):
            return self.translate_drive_event(obj)
        return []

    def _next_inkee_seq(self) -> int:
        s = self.inkee_seq
        self.inkee_seq = (self.inkee_seq + 1) & 0xFF
        return s

    def _pack_inkee(self, mfr_frames: List[bytes], desc: str) -> List[DispatchedPacket]:
        ad_pdus = [inkee_gc.pack_ble_adv_pdu(f) for f in mfr_frames]
        checks = [inkee_gc.decode_frame(p) for p in ad_pdus]
        chk_s = ", ".join(f"{c.cmd_name}(seq={c.seq},grp={c.group_id})" for c in checks)
        return [
            DispatchedPacket(
                brand="inkee_gc",
                transport="BLE_ADV_0xFF_004E",
                description=f"{desc} (INKEE BLE 广播 {len(ad_pdus)}包, 0x004E)",
                raw_frames=ad_pdus,
                decoded_check=f"ADV 0x004E OK | {chk_s}",
            )
        ]

    def _pack_amaran(self, telink_10b: bytes, desc: str) -> List[DispatchedPacket]:
        seq = self.amaran_seq
        if not 0 <= seq < 0x1000000:
            warnings.warn("Amaran Mesh sequence exhausted. Configure a fresh IV index before sending.")
            return []
        self.amaran_seq += 1
        proxy_pdu = amaran_mesh.amaran_pack_proxy_pdu(
            telink_10b,
            self.cfg.amaran_net_key,
            self.cfg.amaran_app_key,
            self.cfg.amaran_iv_index,
            seq,
            self.cfg.amaran_src_addr,
            self.cfg.amaran_dst_addr,
            ttl=self.cfg.amaran_ttl,
        )
        adv_pdu = godox_mesh.mesh_pack_adv_bearer_pdu(proxy_pdu[1:])
        dec, raw_10b = amaran_mesh.amaran_decrypt_proxy_pdu(
            proxy_pdu, self.cfg.amaran_net_key, self.cfg.amaran_app_key, self.cfg.amaran_iv_index
        )
        assert raw_10b == telink_10b
        st = amaran_mesh.amaran_decode_status(raw_10b)
        return [
            DispatchedPacket(
                brand="amaran_mesh",
                transport="MESH_PROXY_0x2ADD",
                description=f"{desc} (Telink 0x26 Proxy 1包, seq={seq}, dst=0x{dec.dst:04X})",
                raw_frames=[proxy_pdu],
                decoded_check=f"AES-CCM OK | 0x26={telink_10b.hex().upper()} | {st}",
            ),
            DispatchedPacket(
                brand="amaran_mesh",
                transport="MESH_ADV_0x2A",
                description=f"{desc} (ADV 0x2A 无连接广播 1包, {len(adv_pdu)}B)",
                raw_frames=[adv_pdu],
                decoded_check=f"ADV 0x2A 解密核验 OK | dst=0x{dec.dst:04X}",
            ),
        ]

    def _next_zhiyun_seq(self) -> int:
        s = self.zhiyun_seq
        self.zhiyun_seq = (self.zhiyun_seq + 1) & 0xFFFF
        return s

    def _pack_godox(self, app_frame: bytes, desc: str) -> List[DispatchedPacket]:
        access = godox_mesh.godox_wrap_access_payload(app_frame)
        seg_cnt = 1 if len(access) <= 11 else ((len(access) + 4 + 11) // 12)
        seq = self.godox_seq
        if not 0 <= seq <= 0x1000000 - seg_cnt:
            warnings.warn("Godox Mesh sequence exhausted. Configure a fresh IV index before sending.")
            return []
        self.godox_seq += seg_cnt
        proxy_pdus = godox_mesh.mesh_pack_proxy_pdus(
            access,
            self.cfg.godox_net_key,
            self.cfg.godox_app_key,
            self.cfg.godox_iv_index,
            seq,
            self.cfg.godox_src_addr,
            self.cfg.godox_dst_addr,
            ttl=self.cfg.godox_ttl,
        )
        adv_pdus = [godox_mesh.mesh_pack_adv_bearer_pdu(p[1:]) for p in proxy_pdus]

        dec_proxy = godox_mesh.mesh_reassemble_and_decrypt_proxy_pdus(
            proxy_pdus, self.cfg.godox_net_key, self.cfg.godox_app_key, self.cfg.godox_iv_index
        )
        dec_adv = godox_mesh.mesh_reassemble_and_decrypt_adv_pdus(
            adv_pdus, self.cfg.godox_net_key, self.cfg.godox_app_key, self.cfg.godox_iv_index
        )
        assert dec_proxy.access_payload == access and dec_adv.access_payload == access

        return [
            DispatchedPacket(
                brand="godox_mesh",
                transport="MESH_PROXY_0x2ADD",
                description=f"{desc} (Proxy {len(proxy_pdus)}包, seq={seq}, dst=0x{self.cfg.godox_dst_addr:04X})",
                raw_frames=proxy_pdus,
                decoded_check=f"AES-CCM OK | app={app_frame.hex().upper()}",
            ),
            DispatchedPacket(
                brand="godox_mesh",
                transport="MESH_ADV_0x2A",
                description=f"{desc} (ADV 0x2A 无连接广播 {len(adv_pdus)}包, 每包<={max(len(x) for x in adv_pdus)}B)",
                raw_frames=adv_pdus,
                decoded_check=f"ADV 0x2A 解密核验 OK | dst=0x{dec_adv.dst:04X}",
            ),
        ]

    def translate_flash_pulse(self, evt: B8EventFlashPulse) -> List[DispatchedPacket]:
        """
        响应 STM32U5 0xF0 0xB8 快门闪光脉冲事件（LEN=9）：
        - phase=1: 上升沿 FIRE，evt.dim/evt.cct_100k 为峰值亮度/色温
        - phase=0: 脉宽到期 RESTORE，evt.dim/evt.cct_100k/evt.mode 已由 STM32U5 填好回暗基线！
        """
        packets: List[DispatchedPacket] = []
        kelvin = cct_100k_to_kelvin(evt.cct_100k) if evt.cct_100k >= 0x12 else 5600
        if evt.mode == LightMode.OFF:
            evt = replace(evt, dim=0)
        rising = (evt.phase == 1)
        mask = evt.brand_mask

        # 1) Godox BLE Mesh
        if mask & BrandMask.GODOX_MESH:
            if rising:
                if self.cfg.godox_use_v3_flash and evt.dim:
                    v3_fire = godox_mesh.godox_cmd_fx_v3_flash(
                        evt.dim,
                        speed=100,
                        trigger=godox_mesh.GodoxFxTriggerMode.MANUAL_FIRE_ONCE,
                        mode=1,
                        option=0,
                        option_value=kelvin // 100,
                    )
                    packets.extend(
                        self._pack_godox(v3_fire, f"Godox V3 0xF7 硬件单次闪光触发 ({evt.dim}%, {kelvin}K)")
                    )
                else:
                    v2_peak = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                    packets.extend(
                        self._pack_godox(v2_peak, f"Godox V2 0xF0 单包脉冲上升沿 ({evt.dim}%, {kelvin}K)")
                    )
            else:
                v2_base = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                packets.extend(
                    self._pack_godox(v2_base, f"Godox脉冲到期回暗基线 ({evt.dim}%, {kelvin}K)")
                )

        # 2) 智云 ZYBL (0xFEE9)
        if mask & BrandMask.ZHIYUN_ZYBL:
            zy_frames: List[bytes] = []
            target_k = zhiyun_zybl.zhiyun_clamp_kelvin(kelvin)
            if evt.dim and self._last_zhiyun_cct != target_k:
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_cct(target_k, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                self._last_zhiyun_cct = target_k
            zy_frames.append(
                zhiyun_zybl.zhiyun_cmd_brightness(float(evt.dim), seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
            )
            desc = f"智云 ZYBL {'峰值' if rising else '回暗'} -> {evt.dim}% ({target_k}K)"
            decoded = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in zy_frames]
            packets.append(
                DispatchedPacket(
                    brand="zhiyun_zybl",
                    transport="GATT_0xFEE9",
                    description=desc,
                    raw_frames=zy_frames,
                    decoded_check=" + ".join(f"cmd=0x{d.cmd:04X}(seq={d.seq})" for d in decoded),
                )
            )

        # 3) 斯丹德 SIS (0xA002 / 0xC304)
        if mask & BrandMask.SIDANDE_SIS:
            sis_k = sidande_sis.sis_clamp_kelvin(kelvin)
            f_sis = sidande_sis.sis_cmd_cct(evt.dim, sis_k, self.cfg.sidande_color_scale, is_lcp=self.cfg.sidande_is_lcp)
            u_sis = sidande_sis.sis_unpack_frame(f_sis)
            st_sis = sidande_sis.decode_light_state_payload(u_sis.payload)
            desc = (
                f"斯丹德 SIS 55AA 脉冲上升沿 -> {evt.dim}% ({sis_k}K)"
                if rising
                else f"斯丹德 SIS 55AA 脉冲回暗 -> {evt.dim}% ({sis_k}K)"
            )
            packets.append(
                DispatchedPacket(
                    brand="sidande_sis",
                    transport="GATT_0xC304",
                    description=desc,
                    raw_frames=[f_sis],
                    decoded_check=f"CRC16-MODBUS OK | {st_sis}",
                )
            )

        # 4) 斯丹德旧协议 Nor_Photo (NUS 6E400002)
        if mask & BrandMask.SIDANDE_NOR_PHOTO:
            nor_frames = sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_CCT)
            if evt.dim:
                nor_frames.extend(sidande_sis.nor_set_cct(sidande_sis.sis_clamp_kelvin(kelvin)))
            checks = [sidande_sis.nor_unpack_frame(fr) for fr in nor_frames]
            packets.append(
                DispatchedPacket(
                    brand="sidande_nor",
                    transport="GATT_NUS_6E400002",
                    description=f"斯丹德 Nor_Photo 6B 脉冲 -> dim={evt.dim}%",
                    raw_frames=nor_frames,
                    decoded_check=f"XOR OK | {checks}",
                )
            )

        # 5) 爱图仕 / Amaran Mesh (Pano 60c 等, Telink 0x26 单包极速脉冲)
        if mask & BrandMask.AMARAN_MESH:
            ak = amaran_mesh.amaran_clamp_kelvin(kelvin)
            t10 = (amaran_mesh.amaran_cmd_cct(float(evt.dim), ak, gm=self.cfg.amaran_gm)
                   if evt.dim else amaran_mesh.amaran_cmd_brightness(0))
            phase = "峰值" if rising else "回暗"
            packets.extend(self._pack_amaran(t10, f"Amaran Mesh {phase} -> {evt.dim}% / {ak}K"))

        # 6) INKEE sends CCT before brightness, in ascending sequence order.
        if mask & BrandMask.INKEE_GC:
            ik = inkee_gc.clamp_kelvin(kelvin)
            frames = []
            uuid, group = self.cfg.inkee_uuid, self.cfg.inkee_group_id
            if evt.dim:
                frames.append(inkee_gc.encode_cct(ik, uuid=uuid, group_id=group, seq=self._next_inkee_seq()))
            frames.append(inkee_gc.encode_brightness(evt.dim, uuid=uuid, group_id=group, seq=self._next_inkee_seq()))
            phase = "峰值" if rising else "回暗"
            packets.extend(self._pack_inkee(frames, f"影器 INKEE {phase} -> {evt.dim}% / {ik}K"))

        return packets

    def translate_drive_event(self, evt: BAEventTimelineDrive) -> List[DispatchedPacket]:
        """响应 STM32U5 0xF0 0xBA (LEN=12) 时间轴步进或实时广播帧，并发扇出五品牌原生 BLE 报文。"""
        packets: List[DispatchedPacket] = []
        mask = evt.brand_mask
        mode = LightMode(evt.mode)
        kelvin = cct_100k_to_kelvin(evt.cct_100k) if evt.cct_100k >= 0x12 else 5600

        # 1) Godox BLE Mesh
        if mask & BrandMask.GODOX_MESH:
            if mode == LightMode.OFF or evt.dim == 0:
                app_f = godox_mesh.godox_cmd_power(False)
                desc = "Godox Mesh 关灯 (0xFE 0x01)"
            elif mode == LightMode.CCT:
                app_f = godox_mesh.godox_cmd_cct(evt.dim, kelvin, curve=0)
                desc = f"Godox Mesh CCT ({evt.dim}%, {kelvin}K)"
            elif mode == LightMode.HSI:
                app_f = godox_mesh.godox_cmd_hsi(evt.dim, evt.hue, evt.sat)
                desc = f"Godox Mesh HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                if evt.fx_grp == 4:
                    app_f = godox_mesh.godox_cmd_fx_v3_color_chase(
                        evt.dim,
                        [
                            godox_mesh.GodoxColorBlock(1, 0, 100),
                            godox_mesh.GodoxColorBlock(1, 120, 100),
                            godox_mesh.GodoxColorBlock(1, 240, 100),
                        ],
                        speed=min(100, max(1, evt.fx_sub * 5 or 50)),
                    )
                    desc = f"Godox Mesh V3 RGB Chase 编程 ({evt.dim}%)"
                else:
                    spd = min(100, max(1, evt.fx_sub * 10 if evt.fx_sub else 50))
                    app_f = godox_mesh.godox_cmd_fx_v3_flash(
                        evt.dim,
                        speed=spd,
                        trigger=godox_mesh.GodoxFxTriggerMode.AUTO_LOOP,
                        mode=1,
                        option=0,
                        option_value=kelvin // 100,
                    )
                    desc = f"Godox Mesh V3 FX Flash ({evt.dim}%, spd={spd})"
            packets.extend(self._pack_godox(app_f, desc))

        # 2) 智云 ZYBL (0xFEE9)
        if mask & BrandMask.ZHIYUN_ZYBL:
            zy_frames: List[bytes] = []
            if mode == LightMode.OFF or evt.dim == 0:
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_brightness(0.0, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = "智云 ZYBL 安全灭灯 (0x1001=0.0%)"
            elif mode == LightMode.CCT:
                zk = zhiyun_zybl.zhiyun_clamp_kelvin(kelvin)
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_cct(zk, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile))
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_brightness(float(evt.dim), seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile))
                self._last_zhiyun_cct = zk
                desc = f"智云 ZYBL CCT ({evt.dim}%, {zk}K)"
            elif mode == LightMode.HSI:
                self.reset_link()
                zy_frames.append(
                    zhiyun_zybl.zhiyun_cmd_hsi(float(evt.hue), float(evt.sat), evt.dim, seq=self._next_zhiyun_seq(), profile=self.cfg.zhiyun_profile)
                )
                desc = f"智云 ZYBL Combo HSI (H={evt.hue}°, S={evt.sat}%, I={evt.dim}%)"
            else:
                self.reset_link()
                zy_frames.append(zhiyun_zybl.zhiyun_cmd_native_fx_mode(0, seq=self._next_zhiyun_seq()))
                desc = "智云 ZYBL 原生 FX PLAY (0x0A01)"
            decoded = [zhiyun_zybl.ZhiyunFrame.decode(fr) for fr in zy_frames]
            packets.append(
                DispatchedPacket(
                    brand="zhiyun_zybl",
                    transport="GATT_0xFEE9",
                    description=desc,
                    raw_frames=zy_frames,
                    decoded_check=" + ".join(f"cmd=0x{d.cmd:04X}(seq={d.seq})" for d in decoded),
                )
            )

        # 3) 斯丹德 SIS (0xA002)
        if mask & BrandMask.SIDANDE_SIS:
            sk = sidande_sis.sis_clamp_kelvin(kelvin)
            if mode == LightMode.OFF or evt.dim == 0:
                f_sis = sidande_sis.sis_cmd_cct(0, sk, 0, is_lcp=self.cfg.sidande_is_lcp)
                desc = "斯丹德 SIS 关灯 (brightness=0)"
            elif mode == LightMode.CCT:
                f_sis = sidande_sis.sis_cmd_cct(evt.dim, sk, self.cfg.sidande_color_scale, is_lcp=self.cfg.sidande_is_lcp)
                desc = f"斯丹德 SIS CCT ({evt.dim}%, {sk}K)"
            elif mode == LightMode.HSI:
                f_sis = sidande_sis.sis_cmd_hsi(evt.dim, evt.hue, evt.sat, is_lcp=self.cfg.sidande_is_lcp)
                desc = f"斯丹德 SIS HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                if self.cfg.sidande_is_lcp and evt.fx_grp == 4 and 1 <= evt.fx_sub <= 10:
                    f_sis = sidande_sis.sis_cmd_custom_flow(evt.dim, [0, 2], flow_mode=3, strobe_freq=evt.fx_sub)
                    freq_label = sidande_sis.STROBE_FREQ_TABLE[evt.fx_sub]
                    desc = f"斯丹德 SIS FS/LCP 自定义红蓝频闪 ({evt.dim}%, {freq_label})"
                else:
                    grp = max(1, min(9, evt.fx_grp or 1))
                    item = max(1, min(4, evt.fx_sub or 1))
                    f_sis = sidande_sis.sis_cmd_fx(evt.dim, grp, item, is_lcp=self.cfg.sidande_is_lcp)
                    desc = f"斯丹德 SIS 预设 FX ({evt.dim}%, grp={grp}, item={item})"
            u_sis = sidande_sis.sis_unpack_frame(f_sis)
            st_sis = sidande_sis.decode_light_state_payload(
                u_sis.payload,
                product_series="FS",
                product_type="LCP" if len(u_sis.payload) == 13 else "",
            )
            packets.append(
                DispatchedPacket(
                    brand="sidande_sis",
                    transport="GATT_0xC304",
                    description=desc,
                    raw_frames=[f_sis],
                    decoded_check=f"CRC16-MODBUS OK | {st_sis}",
                )
            )

        # 4) 斯丹德旧协议 Nor_Photo
        if mask & BrandMask.SIDANDE_NOR_PHOTO:
            nor_frames: List[bytes] = []
            if mode == LightMode.OFF or evt.dim == 0:
                nor_frames.extend(sidande_sis.nor_set_brightness(0, sidande_sis.MODE_CCT))
                desc = "斯丹德 Nor_Photo 关灯 (dim=0)"
            elif mode == LightMode.CCT:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_CCT))
                nor_frames.extend(sidande_sis.nor_set_cct(sidande_sis.sis_clamp_kelvin(kelvin)))
                desc = f"斯丹德 Nor_Photo CCT ({evt.dim}%, {kelvin}K)"
            elif mode == LightMode.HSI:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_HSI))
                nor_frames.extend(sidande_sis.nor_set_hue(evt.hue))
                nor_frames.extend(sidande_sis.nor_set_saturation(evt.sat))
                desc = f"斯丹德 Nor_Photo HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                nor_frames.extend(sidande_sis.nor_set_brightness(evt.dim, sidande_sis.MODE_FX))
                nor_frames.extend(sidande_sis.nor_set_fx(max(1, min(5, evt.fx_grp or 1)), max(1, min(3, evt.fx_sub or 1))))
                desc = f"斯丹德 Nor_Photo FX ({evt.dim}%, grp={evt.fx_grp or 1})"
            checks = [sidande_sis.nor_unpack_frame(fr) for fr in nor_frames]
            packets.append(
                DispatchedPacket(
                    brand="sidande_nor",
                    transport="GATT_NUS_6E400002",
                    description=desc,
                    raw_frames=nor_frames,
                    decoded_check=f"XOR OK | {len(checks)} frames",
                )
            )

        # 5) 爱图仕 / Amaran Mesh (Pano 60c 等全彩 Telink 0x26)
        if mask & BrandMask.AMARAN_MESH:
            ak = amaran_mesh.amaran_clamp_kelvin(kelvin)
            if mode == LightMode.OFF or evt.dim == 0:
                t10 = amaran_mesh.amaran_cmd_brightness(0.0) if evt.dim == 0 and mode != LightMode.OFF else amaran_mesh.amaran_cmd_power(False)
                desc = "Amaran Mesh 关灯 / 压暗 (0x8C/0x8F)"
            elif mode == LightMode.HSI:
                t10 = amaran_mesh.amaran_cmd_hsi(float(evt.dim), evt.hue, evt.sat)
                desc = f"Amaran Mesh HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            else:
                t10 = amaran_mesh.amaran_cmd_cct(float(evt.dim), ak, gm=self.cfg.amaran_gm)
                desc = f"Amaran Mesh CCT ({evt.dim}%, {ak}K, GM={self.cfg.amaran_gm:+d})"
            packets.extend(self._pack_amaran(t10, desc))

        # 6) 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA 系列无连接 BLE 广播 0x004E)
        if mask & BrandMask.INKEE_GC:
            ik = inkee_gc.clamp_kelvin(kelvin)
            u3, gid = self.cfg.inkee_uuid, self.cfg.inkee_group_id
            if mode == LightMode.OFF:
                frames = [inkee_gc.encode_power(False, uuid=u3, group_id=gid, seq=self._next_inkee_seq())]
                desc = "影器 INKEE 关灯 (0x42)"
            elif evt.dim == 0:
                frames = [inkee_gc.encode_brightness(0, uuid=u3, group_id=gid, seq=self._next_inkee_seq())]
                desc = "影器 INKEE 压暗至 0% (0x43)"
            elif mode == LightMode.HSI:
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_hsi(evt.hue, evt.sat, evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE HSI ({evt.dim}%, H={evt.hue}°, S={evt.sat}%)"
            elif mode == LightMode.FX:
                fx_id = max(1, int(evt.fx_grp))
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_fx(fx_id, max(1, evt.fx_sub * 10), evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE FX (id={fx_id}, dim={evt.dim}%)"
            else:
                frames = [
                    inkee_gc.encode_power(True, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_cct(ik, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                    inkee_gc.encode_brightness(evt.dim, uuid=u3, group_id=gid, seq=self._next_inkee_seq()),
                ]
                desc = f"影器 INKEE CCT ({evt.dim}%, {ik}K)"
            packets.extend(self._pack_inkee(frames, desc))

        return packets


@dataclass
class GatewayEvent:
    frame: X3ProFrame
    payload: Optional[x3pro_uart.ParsedExtPayload]
    packets: List[DispatchedPacket]


@dataclass
class UplinkRecord:
    """One accepted source event, shared by its in-window copies."""
    at_ms: int
    payload: bytes
    # All proxies on one Mesh must use the very same network sequence, even
    # if a newly connected proxy only received a repeated copy of the event.
    mesh_packets: Dict[str, List[DispatchedPacket]] = field(default_factory=dict)


class GatewaySession:
    """One UART stream. Never carry a partial frame or a cached lamp mode across links."""

    def __init__(self, translator: Optional[TriBrandTranslator] = None):
        self.translator = translator or TriBrandTranslator()
        self.parser = X3ProUartParser(role="host")
        self.recent: Dict[int, UplinkRecord] = {}
        self.generation = 0
        self._pending = []
        self.duplicates = 0
        self.invalid = 0

    def reset_link(self) -> None:
        self.parser.reset()
        self._pending.clear()
        self._reset_source()

    def _reset_source(self) -> None:
        self.generation += 1
        self.translator.reset_link()
        self.recent.clear()

    def incoming(self, chunk: bytes, *, at_ns: Optional[int] = None, recipients=()):
        """Validate and timestamp before translation or any slow GATT writes.

        A supplied timestamp is the arrival of one transport notification.
        Otherwise sample each frame separately. Keep the recipients at each
        possible F0 in the bounded suffix, including during CRC recovery.
        """
        starts = []
        frames = self.parser.feed(chunk, starts=starts)
        arrivals = self._pending + [(at_ns, recipients)] * len(chunk)
        # A bad outer frame can release a complete inner frame from an earlier
        # read. Use that frame's own final byte, not the resync time.
        times = []
        for frame, start in zip(frames, starts):
            end = start + (1 if frame.is_ack else len(frame.payload) + 3)
            stamp = arrivals[end][0]
            times.append(stamp if stamp is not None else time.monotonic_ns())
        pending = arrivals[len(arrivals) - self.parser.pending_bytes:]
        if pending and at_ns is None:
            at_ns = time.monotonic_ns()
        self._pending = [(t if t is not None else at_ns, peers) for t, peers in pending]
        for frame, start, end_ns in zip(frames, starts, times):
            now = (end_ns // 1_000_000) & 0xFFFFFFFF
            try:
                obj = decode_ext_payload(frame)
            except ValueError:
                self.invalid += 1
                continue
            if frame.cmd == x3pro_uart.X3ProCmd.MODULE_CTRL and frame.payload in (b"\x05", b"\x06"):
                self._reset_source()
            if frame.is_ack and frame.cmd == x3pro_uart.X3ProCmd.QUERY_STATUS:
                self.recent.pop(x3pro_uart.X3ProCmd.TELEMETRY_STATUS, None)
            # Like x3p_bridge_route, compare complete payloads including group,
            # phase, step and telemetry sequence. Never coalesce query requests.
            query = (isinstance(obj, x3pro_uart.BCGroupBindSync)
                     and obj.op == x3pro_uart.GroupBindOp.QUERY and obj.brand_mask is None)
            record = None
            duplicate = False
            if obj is not None and 0xB8 <= frame.cmd <= 0xBC and not query:
                window = {0xB8: 20, 0xBA: 5}.get(frame.cmd, 100)
                last = self.recent.get(frame.cmd)
                if last and last.payload == frame.payload and ((now - last.at_ms) & 0xFFFFFFFF) < window:
                    self.duplicates += 1
                    record, duplicate = last, True
                else:
                    record = self.recent[frame.cmd] = UplinkRecord(now, frame.payload)
            yield frame, obj, arrivals[start][1], record, duplicate

    def feed(self, chunk: bytes, *, now_ms: Optional[int] = None) -> List[GatewayEvent]:
        at_ns = None if now_ms is None else now_ms * 1_000_000
        return [GatewayEvent(frame, obj, self.translator.translate(obj))
                for frame, obj, _, _, duplicate in self.incoming(chunk, at_ns=at_ns) if not duplicate]


# =============================================================================
# 4. 离线全流程仿真模式 (--simulate)
# =============================================================================

def _can_fade(step: B3TimelineWriteStep, previous: Optional[B3TimelineWriteStep]) -> bool:
    return (
        previous is not None and step.flags == StepFlags.FADE and step.dur_ticks >= 80
        and step.mode in (LightMode.CCT, LightMode.HSI) and step.dim > 0 and previous.dim > 0
        and (step.gid, step.brand_mask, step.mode) == (previous.gid, previous.brand_mask, previous.mode)
    )


def _timeline_samples(step: B3TimelineWriteStep, previous: Optional[B3TimelineWriteStep]):
    """Yield (5 ms tick offset, state). Match the bounded U5 fade, including integer rounding."""
    if not _can_fade(step, previous):
        yield 0, step
        return

    for phase in range(1, 5):
        offset = (step.dur_ticks * phase + 3) // 4 - 1
        if phase == 4:
            yield offset, step
            continue

        def blend(a, b, phase=phase):
            return (a * (4 - phase) + b * phase) // 4

        values = {"dim": blend(previous.dim, step.dim)}
        if step.mode == LightMode.CCT:
            values["cct_100k"] = blend(previous.cct_100k, step.cct_100k)
        else:
            start, end = previous.hue, step.hue
            if start - end > 180:
                end += 360
            elif end - start > 180:
                start += 360
            values.update(hue=blend(start, end) % 360, sat=blend(previous.sat, step.sat))
        yield offset, replace(step, **values)


def run_simulation(program_path: Optional[Path] = None, *, verbose: bool = True,
                   trigger_waits: bool = True,
                   on_frame: Optional[Callable[[int, X3ProFrame], None]] = None) -> Dict[str, Any]:
    """Preview one downlink per tick. on_frame receives elapsed ms and a decoded uplink."""
    prog_file = program_path or (_THIS_DIR / "examples" / "sample_timeline_16step.json")
    cfg = json.loads(prog_file.read_text(encoding="utf-8"))
    compiled = compile_program_json(cfg)
    mcu_parser = X3ProUartParser(role="mcu")
    tx_stream = b"".join(c.frame for c in compiled)
    parsed = []
    for i in range(0, len(tx_stream), 5):
        parsed.extend(mcu_parser.feed(tx_stream[i:i + 5]))
    if [f.encode() for f in parsed] != [cc.frame for cc in compiled]:
        raise ValueError("UART command stream did not round-trip")

    session = GatewaySession()
    config = B0GlobalConfig(sync_mode=FlashSyncMode.OFF)
    sync = B5FlashSyncConfig()
    steps = []
    play_at = fire_at = query_at = None
    loops = 1
    if verbose:
        print(f"X3 Pro 五品牌离线仿真 · {prog_file.name} · {cfg.get('name', '')}")
    for tick, (cc, frame) in enumerate(zip(compiled, parsed)):
        obj = decode_ext_payload(frame)
        if isinstance(obj, BDLighting):
            obj = obj.source  # B8/BA report D8. Separate C3 stays on the 2.4 GHz path.
        if isinstance(obj, B0GlobalConfig):
            config = obj
        elif isinstance(obj, B5FlashSyncConfig):
            sync = obj
        elif isinstance(obj, B3TimelineWriteStep):
            steps.append(obj)
        elif isinstance(obj, B4TimelineCtrl):
            play_at, loops = tick if obj.op == TimelineOp.PLAY else None, obj.loop_cnt or 1
        elif isinstance(obj, BDTimeline):
            play_at, loops = tick if obj.op == 1 else None, obj.loops
        elif isinstance(obj, B2RealtimeHsiFxFlash):
            fire_at = tick if obj.single_flash_trig else None
        elif isinstance(obj, B6QueryStatus):
            query_at = tick
        if verbose:
            print(f"  >> {cc.frame.hex(' ').upper()}  {cc.description}")

    push = bool(config.enable & EngineEnableFlags.UART_PUSH)
    if not config.enable & EngineEnableFlags.LED_TIMELINE:
        play_at = None
    can_pulse = bool(config.enable & EngineEnableFlags.FLASH_SYNC and config.sync_mode)
    stats = {
        "compiled_count": len(compiled), "timeline_step_count": len(steps),
        "timeline_event_count": 0, "timeline_dispatch_count": 0,
        "pulse_event_count": 0, "pulse_dispatch_count": 0, "telemetry_count": 0,
        "loops_played": 0, "waiting_at": None, "trigger_count": 0,
        "infinite_preview": play_at is not None and loops == 255,
    }
    brands = {"timeline": set(), "pulse": set()}
    def report(obj, at_tick):
        raw = obj.encode()
        events = session.feed(raw[:3], now_ms=at_tick * 5) + session.feed(raw[3:], now_ms=at_tick * 5)
        if len(events) != 1 or events[0].payload != obj:
            raise ValueError(f"Unexpected UART event: {raw.hex()}")
        if on_frame:
            on_frame(at_tick * 5, events[0].frame)
        if verbose:
            print(f"  << {at_tick * 5:7d} ms  {raw.hex(' ').upper()}  {obj}")
        if isinstance(obj, B9TelemetryStatus):
            stats["telemetry_count"] += 1
            return
        kind = "pulse" if isinstance(obj, B8EventFlashPulse) else "timeline"
        stats[kind + "_event_count"] += 1
        for packet in events[0].packets:
            brands[kind].add(packet.brand)
            stats[kind + "_dispatch_count"] += 1
            if verbose:
                print(f"     [{packet.brand} / {packet.transport}] {packet.description}")
                print("     " + " | ".join(fr.hex(" ").upper() for fr in packet.raw_frames))
                print(f"     {packet.decoded_check}")

    # The compiler uploads steps before PLAY, then optionally sends B2 and
    # B6. Process those commands in their original slots. Within a tick the
    # U5 restores a pulse, handles a shutter, advances the step, then replies.
    samples = [dict(_timeline_samples(s, steps[i - 1] if i else None)) for i, s in enumerate(steps)]
    playing = waiting = False
    index = elapsed = fire_count = tick = 0
    restore_at = auto_at = None

    def pulse(phase):
        if push:
            dim = sync.peak_dim if phase else sync.base_dim
            cct = sync.peak_cct_100k if phase else sync.base_cct_100k
            report(B8EventFlashPulse(9, phase, config.brand_mask, sync.sync_gid,
                                     dim, cct, sync.pulse_ticks, int(phase or dim > 0)), tick)

    while True:
        if tick == play_at:
            playing = True
        if tick == restore_at:
            pulse(0)
            restore_at = None
        triggered = tick in (fire_at, auto_at)
        if triggered:
            auto_at = None
            stats["trigger_count"] += 1
            if can_pulse:
                fire_count += 1
                pulse(1)
                restore_at = tick + sync.pulse_ticks

        if playing:
            step = steps[index]
            done = waiting and triggered
            if not waiting and restore_at is None:
                st = samples[index].get(elapsed)
                if st and push:
                    report(BAEventTimelineDrive(st.step_idx, st.brand_mask, st.gid, st.mode, st.dim,
                                                st.cct_100k, st.hue, st.sat, st.fx_grp, st.fx_sub,
                                                st.flags), tick)
                if step.flags & StepFlags.WAIT_TRIG:
                    waiting = True
                    if trigger_waits:
                        auto_at = tick + 4  # outside the 20 ms debounce window
                else:
                    elapsed += 1
                    done = elapsed >= step.dur_ticks
            if done:
                elapsed, waiting = 0, False
                index += 1
                if index == len(steps):
                    index = 0
                    stats["loops_played"] += 1
                    playing = loops != 255 and stats["loops_played"] < loops

        if tick == query_at:
            running = playing or stats["infinite_preview"]
            seq = stats["timeline_event_count"] + stats["pulse_event_count"]
            # Cold C mount, no focused group. FF in B0 preserves the boot value.
            fl_mode = int(config.fl_mode == 1)
            report(B9TelemetryStatus(1, config.enable, config.brand_mask, config.sync_mode, int(running),
                                     0, index, len(steps) or 2, fl_mode, 0, fire_count & 255, seq & 255), tick)

        # Jump over idle ticks; the largest legal show has >260 million.
        upcoming = [t for t in (play_at, fire_at, query_at, restore_at, auto_at)
                    if t is not None and t > tick]
        advancing = playing and not waiting and restore_at is None
        if advancing:
            target = min((t for t in samples[index] if t >= elapsed), default=steps[index].dur_ticks - 1)
            upcoming.append(tick + 1 + target - elapsed)
        if not upcoming:
            break
        next_tick = min(upcoming)
        if advancing:
            elapsed += next_tick - tick - 1
        tick = next_tick
    if waiting:
        stats["waiting_at"] = index
    for kind, names in brands.items():
        stats[kind + "_brands"] = sorted(names)
    if verbose:
        print(f"仿真完成 · 下发 {len(compiled)} 帧 · 存储 {len(steps)} 步 · "
              f"完整回放 {stats['loops_played']} 轮 · 脉冲 {stats['pulse_event_count']} 帧 · "
              f"时间轴 {stats['timeline_event_count']} 帧 · 遥测 {stats['telemetry_count']} 帧")
        if stats["waiting_at"] is not None:
            print(f"停在第 {stats['waiting_at'] + 1} 步等待快门")
        elif stats["infinite_preview"]:
            print("无限循环仅预览一轮")
    return stats


# =============================================================================
# 5. 实机 BLE 扫描与串口/BLE 实时网关（依赖 bleak / pyserial，缺失时优雅提示）
# =============================================================================

async def scan_ble_devices(timeout: float = 6.0) -> List[Dict[str, Any]]:
    if not _require_optional_deps(need_bleak=True):
        return []
    from bleak import BleakScanner  # type: ignore

    print(f"[BLE 扫描] 正在扫描周围五品牌常亮灯与 X3 Pro 引闪器 ({timeout:.1f}s)...")
    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    matched: List[Dict[str, Any]] = []

    for addr, (dev, adv) in discovered.items():
        name = dev.name or adv.local_name or ""
        brand = None
        detail: Dict[str, Any] = {}

        if name == godox_mesh.GODOX_ADV_LOCAL_NAME:
            brand = "godox_mesh"
            for cid, md in adv.manufacturer_data.items():
                raw_md = cid.to_bytes(2, "little") + bytes(md)
                if len(raw_md) >= 18:
                    try:
                        detail = godox_mesh.godox_parse_adv_manufacturer_data(raw_md)
                    except ValueError:
                        pass
        elif name.startswith(("GD", "Ami-")) and "-" in name:
            brand = "godox_x3pro_trigger"
        elif inkee_gc.is_inkee_adv_name(name) or (
            inkee_gc.INKEE_MANUFACTURER_ID in adv.manufacturer_data and
            bytes(adv.manufacturer_data[inkee_gc.INKEE_MANUFACTURER_ID]).startswith(inkee_gc.INKEE_ADV_HEADER)
        ):
            # The advertisement may be from the controller. It is not an acknowledgement.
            brand = "inkee_gc"
            detail = {"transport": "ADV only"}
            try:
                message = inkee_gc.decode_frame(adv.manufacturer_data.get(inkee_gc.INKEE_MANUFACTURER_ID, b""))
                detail.update(group=message.group_id, command=message.cmd_name, seq=message.seq)
            except ValueError:
                if not inkee_gc.is_inkee_adv_name(name):
                    continue
        elif name.startswith("PL") or zhiyun_zybl.ZHIYUN_COMPANY_ID in adv.manufacturer_data:
            brand = "zhiyun_zybl"
            if zhiyun_zybl.ZHIYUN_COMPANY_ID in adv.manufacturer_data:
                raw_md = zhiyun_zybl.ZHIYUN_COMPANY_ID.to_bytes(2, "little") + bytes(
                    adv.manufacturer_data[zhiyun_zybl.ZHIYUN_COMPANY_ID]
                )
                try:
                    detail = zhiyun_zybl.zhiyun_parse_adv_manufacturer_data(raw_md)
                except ValueError:
                    pass
        elif name.startswith(("SIS", "Nor_Photo")):
            brand = "sidande_sis" if name.startswith("SIS") else "sidande_nor"
            raw_md = next(iter(adv.manufacturer_data.values()), None)
            try:
                parsed = sidande_sis.parse_advertisement(name, bytes(raw_md) if raw_md else None)
                if parsed:
                    detail = {
                        "protocol": parsed.protocol,
                        "series": parsed.product_series,
                        "type": parsed.product_type,
                        "mac": parsed.bluetooth_mac,
                        "is_lcp": parsed.is_lcp,
                    }
            except ValueError:
                pass

        elif amaran_mesh.is_amaran_adv_name(name):
            brand = "amaran_mesh"

        if brand:
            entry = {"brand": brand, "name": name, "address": addr, "rssi": adv.rssi, "detail": detail}
            matched.append(entry)
            print(f"  + [{brand:20s}] {name:18s} ({addr}, RSSI={adv.rssi}dBm) {detail}")

    if not matched:
        print("  (未发现匹配的灯具或引闪器)")
    return matched


async def run_live_gateway(
    *,
    serial_port: Optional[str] = None,
    x3pro_ble_addr: Optional[str] = None,
    program_path: Optional[Path] = None,
    scan_timeout: float = 5.0,
) -> int:
    need_serial = serial_port is not None
    if not _require_optional_deps(need_bleak=True, need_serial=need_serial):
        return 2

    from bleak import BleakClient  # type: ignore
    from bleak.exc import BleakError  # type: ignore
    from live_gateway import LightPool, SourceLink

    compiled = compile_program_json(json.loads(program_path.read_text(encoding="utf-8"))) if program_path else []
    found = await scan_ble_devices(timeout=scan_timeout)
    target = x3pro_ble_addr or next((d["address"] for d in found if d["brand"] == "godox_x3pro_trigger"), None)
    if not serial_port and not target:
        print("[错误] 未找到 X3 Pro，请指定 --serial 或 --x3pro-ble")
        return 1

    if any(d["brand"] == "inkee_gc" for d in found):
        print("[提示] INKEE 使用无连接广播，需支持 ADV 发送的外置桥接器。")
    pool = LightPool(GatewaySession(), [d for d in found if d["address"] != target],
                     BleakClient, errors=(OSError, BleakError, TimeoutError))
    source = SourceLink(pool, compiled)
    maintenance = None
    try:
        await pool.connect()
        maintenance = asyncio.create_task(pool.maintain())
        while True:
            try:
                if serial_port:
                    import serial  # type: ignore
                    await source.serial(serial.Serial, serial_port)
                else:
                    await source.ble(BleakClient, target)
            except (OSError, BleakError, TimeoutError) as exc:
                print(f"[X3 Pro 连接中断] {exc}。1 秒后重连，已开始的程序和试闪不会重发。")
                await asyncio.sleep(1)
    finally:
        if maintenance:
            maintenance.cancel()
            await asyncio.gather(maintenance, return_exceptions=True)
        await pool.close()


# =============================================================================
# 6. CLI 入口
# =============================================================================

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gateway.py",
        description="Godox X3 Pro 五品牌蓝牙常亮灯桥接网关与灯光编程 CLI（0xB0..0xBD）",
    )
    p.add_argument("--simulate", action="store_true", help="运行完整离线仿真（无需物理硬件）")
    p.add_argument("--hold-waits", action="store_true", help="仿真停在首个等待快门的步骤")
    p.add_argument("--program", type=Path, default=None, help="自定义灯光编程 JSON 路径")

    sub = p.add_subparsers(dest="command")

    p_comp = sub.add_parser("compile", help="将灯光编程 JSON 编译为 STM32U5 0xB0..0xB6 / 0xBD 下发帧")
    p_comp.add_argument("json_file", type=Path, help="灯光编程 JSON 文件路径")
    p_comp.add_argument("--out", type=Path, default=None, help="可选：将纯十六进制帧逐行输出至文件")

    p_scan = sub.add_parser("scan", help="实机 BLE 扫描五品牌灯具与 X3 Pro")
    p_scan.add_argument("--timeout", type=float, default=6.0, help="扫描秒数（默认 6.0）")

    p_run = sub.add_parser("run", help="启动实机 BLE/串口桥接网关")
    transport = p_run.add_mutually_exclusive_group()
    transport.add_argument("--serial", type=str, default=None, help="X3 Pro 串口设备（如 COM3 / /dev/ttyUSB0）")
    transport.add_argument("--x3pro-ble", type=str, default=None, help="X3 Pro BLE MAC/UUID 地址")
    p_run.add_argument("--program", type=Path, default=None, help="启动后自动下发的灯光编程 JSON")
    p_run.add_argument("--scan-timeout", type=float, default=5.0, help="扫描常亮灯超时秒数")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.simulate or args.command is None:
        run_simulation(args.program, verbose=True, trigger_waits=not args.hold_waits)
        return 0

    if args.command == "compile":
        cfg = json.loads(args.json_file.read_text(encoding="utf-8"))
        cmds = compile_program_json(cfg)
        print(f"已编译 {args.json_file} -> {len(cmds)} 条 STM32U5 0xF0 扩展帧（全部 LEN<=16）：")
        hex_lines: List[str] = []
        for idx, c in enumerate(cmds, 1):
            hx = c.frame.hex().upper()
            hex_lines.append(hx)
            f = decode_frame(c.frame)
            assert len(f.payload) <= 16
            print(f"  {idx:02d}. [{c.cmd_name}] ({len(c.frame):2d}B) {c.frame.hex(' ').upper()}  # {c.description}")
        if args.out:
            args.out.write_text("\n".join(hex_lines) + "\n", encoding="utf-8")
            print(f"已导出十六进制帧序列至: {args.out}")
        return 0

    if args.command == "scan":
        asyncio.run(scan_ble_devices(timeout=args.timeout))
        return 0

    if args.command == "run":
        return asyncio.run(
            run_live_gateway(
                serial_port=args.serial,
                x3pro_ble_addr=args.x3pro_ble,
                program_path=args.program,
                scan_timeout=args.scan_timeout,
            )
        )

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
