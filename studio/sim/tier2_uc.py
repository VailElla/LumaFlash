# -*- coding: utf-8 -*-
"""Tier-2 通用真机 Unicorn 机器码执行器（支持既有 10 台 + 全部 100+ 官网新增设备）。

彻底消除硬编码白名单：自动探测任意 `keypatch/devices/<id>.py` 导出的标准 Unicorn 接口：
1. `sim_eval_sync(image, ident, key_on)`（通用钩子，可选配套 `sim_eval_tx`）
2. `uc_x3pro`：`TX4` + `SYNC_FN` + `_uc_run`（覆盖 X3 Pro-C、X3 Pro-S(含 keybtn 与 id99) 及所有 X3 Pro 卡口）
3. `uc_x3core` / `uc_x3c_style`：`SEND_SHORT` + `_uc_core_run`/`_uc_run`（覆盖所有 X3 全卡口新设备）
4. `_uc_run_sync_fn`（自动按参数签名适配 `(image, ident, flag)` / `(image, flag, ident)`）
5. `_uc_run_sync`（自动按参数签名适配 `(payload, flag, ident)` / `(image, ident, flag)`）
6. `_run_sync(image, ident, mode)`（覆盖 AD200ProII / Pro II 家族）
7. 通用地址级 Cortex-M Harness（只要导出 `SYNC_FN`/`SYNC_FUNC` + `KEY_FLAG_ADDR` + `WRITE_REG`）

exec_mode 标注约定：
- 既有 10 台专属设备：tier=2, exec_mode="unicorn_func"（100% 保持向后兼容）
- 所有新接入设备（走动态通用 Unicorn 适配器）：tier=2, exec_mode="core_uc"
"""
from __future__ import annotations

import inspect
from typing import Any

from . import family_bridge, protocol
from .firmware_store import (
    FirmwareStore,
    LEGACY_TIER2_DEVICES,
    detect_uc_capability,
)
from .tier3_model import BaseSimNode

# 保留常量导出兼容旧引用
TIER2_DEVICES = tuple(sorted(LEGACY_TIER2_DEVICES))


def _extract_sync_from_wreg_calls(calls: list[tuple]) -> tuple[int | None, list[str]]:
    hi = lo = None
    trace: list[str] = []
    for item in calls:
        kind = item[0]
        if kind == "wreg":
            reg, val = item[1], item[2] & 0xFF
            if reg == 4:
                hi = val
            elif reg == 5:
                lo = val
            trace.append("WriteReg(%d, 0x%02X)" % (reg, val))
        elif kind == "cmd":
            trace.append("WriteCmd(0x%02X)" % item[1])
        elif kind == "delay":
            trace.append("delay(%d)" % item[1])
    if hi is not None and lo is not None:
        return (hi << 8) | lo, trace
    return None, trace


def _extract_sync_from_x3pro_seq(seq: list[tuple]) -> tuple[int | None, list[str]]:
    hi = lo = None
    trace: list[str] = []
    for item in seq:
        kind = item[0]
        if kind == "sync":
            word = item[1] & 0xFFFF
            hi, lo = (word >> 8) & 0xFF, word & 0xFF
            trace.append("BurstSYNC(0x%04X)" % word)
        elif kind == "syncbyte":
            reg, val = item[1], item[2] & 0xFF
            if reg == 4:
                hi = val
            elif reg == 5:
                lo = val
            trace.append("WriteReg(%d, 0x%02X)" % (reg, val))
        elif kind == "fifo":
            trace.append("TX_FIFO(%dB)" % item[1])
        elif kind == "strobe":
            trace.append("Strobe(0x%02X)" % item[1])
        else:
            trace.append(str(item))
    if hi is not None and lo is not None:
        return (hi << 8) | lo, trace
    return None, trace


def _extract_frames_from_x3pro_seq(
    seq: list[tuple],
    payload: bytes,
    default_sync: int,
    private_key: int,
    exec_mode: str,
    ident: int = 0,
) -> list[dict[str, Any]]:
    cur_sync = default_sync
    priv_sync = protocol.encode_private_sync(private_key, ident)
    frames: list[dict[str, Any]] = []
    trace: list[str] = []
    for item in seq:
        kind = item[0]
        if kind == "sync":
            cur_sync = item[1] & 0xFFFF
            trace.append("BurstSYNC(0x%04X)" % cur_sync)
        elif kind == "syncbyte":
            if item[1] == 4:
                cur_sync = ((item[2] & 0xFF) << 8) | (cur_sync & 0xFF)
            elif item[1] == 5:
                cur_sync = (cur_sync & 0xFF00) | (item[2] & 0xFF)
            trace.append("WriteReg(%d, 0x%02X)" % (item[1], item[2] & 0xFF))
        elif kind == "fifo":
            trace.append("TX_FIFO(%dB) @ SYNC=0x%04X" % (item[1], cur_sync))
            tag = "single"
            if cur_sync == priv_sync:
                tag = "key_frame"
            elif frames and frames[0]["burst_tag"] == "key_frame":
                tag = "compat_public_frame"
            frames.append({
                "sync": cur_sync,
                "payload": payload,
                "burst_tag": tag,
                "uc_source": exec_mode,
                "trace": list(trace),
            })
        elif kind == "strobe":
            trace.append("Strobe(0x%02X)" % item[1])
    return frames


def _extract_frames_from_x3_calls(
    calls: list[tuple],
    payload: bytes,
    default_sync: int,
    private_key: int,
    exec_mode: str,
    ident: int = 0,
) -> list[dict[str, Any]]:
    sync_hi = (default_sync >> 8) & 0xFF
    sync_lo = default_sync & 0xFF
    priv_sync = protocol.encode_private_sync(private_key, ident)
    frames: list[dict[str, Any]] = []
    trace: list[str] = []
    for kind, a, b in calls:
        if kind == "wreg":
            if a == 4:
                sync_hi = b & 0xFF
            elif a == 5:
                sync_lo = b & 0xFF
            trace.append("WriteReg(%d, 0x%02X)" % (a, b))
        elif kind in ("send_short", "send_prop"):
            cur_sync = (sync_hi << 8) | sync_lo
            trace.append("%s (SYNC=0x%04X)" % (kind.upper(), cur_sync))
            tag = "single"
            if cur_sync == priv_sync:
                tag = "key_frame"
            elif frames and frames[0]["burst_tag"] == "key_frame":
                tag = "compat_public_frame"
            frames.append({
                "sync": cur_sync,
                "payload": payload,
                "burst_tag": tag,
                "uc_source": exec_mode,
                "trace": list(trace),
            })
        elif kind == "delay":
            trace.append("delay(%d)" % a)
    return frames


def _call_sync_helper_smart(fn, payload: bytes, ident: int, flag: int):
    """按参数名智能适配 `(image, ident, flag)` vs `(payload, flag, ident)` 两种签名。"""
    try:
        params = list(inspect.signature(fn).parameters.keys())
    except (TypeError, ValueError):
        params = []
    if len(params) >= 3:
        p1 = params[1].lower()
        p2 = params[2].lower()
        if p1 in ("flag", "mode", "key_on", "key_enabled") and p2 in ("ident", "id", "rf_id"):
            return fn(payload, flag, ident)
    return fn(payload, ident, flag)


def _generic_uc_run_sync_fn(mod, payload: bytes, ident: int, flag: int, base_override: int | None = None) -> dict:
    """通用 Cortex-M Unicorn 同步字执行器（当新模块只导出 SYNC_FN + KEY_FLAG_ADDR + WRITE_REG）。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )

    info = getattr(mod, "DEVICE", {}) or {}
    base = base_override or getattr(mod, "BASE", None) or info.get("base") or 0x08000000
    sync_fn = getattr(mod, "SYNC_FN", getattr(mod, "SYNC_FUNC", None))
    flag_addr = getattr(mod, "KEY_FLAG_ADDR", None)
    write_reg = getattr(mod, "WRITE_REG", getattr(mod, "HELPER_REG_WRITE", None))
    write_cmd = getattr(mod, "WRITE_CMD", getattr(mod, "HELPER_STROBE", None))
    delay_us = getattr(mod, "DELAY_US", getattr(mod, "HELPER_DELAY", None))

    rom_base = getattr(mod, "UC_ROM", getattr(mod, "UC_FLASH", base & ~0xFFFF))
    rom_end = max(rom_base + 0x40000, ((base + len(payload) + 0xFFFF) & ~0xFFFF))
    rom_size = getattr(mod, "UC_ROM_SIZE", getattr(mod, "UC_FLASH_SIZE", rom_end - rom_base))
    if rom_base + rom_size < base + len(payload):
        rom_size = ((base + len(payload) - rom_base) + 0xFFFF) & ~0xFFFF

    ram_base = getattr(mod, "UC_RAM", 0x20000000)
    ram_size = getattr(mod, "UC_RAM_SIZE", 0x40000)
    if isinstance(flag_addr, int) and flag_addr >= ram_base + ram_size:
        ram_size = ((flag_addr - ram_base) + 0x10000) & ~0xFFF

    sentinel = getattr(mod, "UC_SENTINEL", ram_base + ram_size - 0x400)
    stack = getattr(mod, "UC_STACK", ram_base + ram_size - 0x800)

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(rom_base, rom_size, UC_PROT_ALL)
    uc.mem_map(ram_base, ram_size, UC_PROT_ALL)
    uc.mem_write(base, payload)
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    if isinstance(flag_addr, int):
        uc.mem_write(flag_addr, bytes([flag & 0xFF]))
    settings_base = getattr(mod, "SETTINGS_BASE", getattr(mod, "SETTINGS", None))
    id_idx = getattr(mod, "ID_IDX", getattr(mod, "ID_OFF", None))
    if isinstance(settings_base, int) and isinstance(id_idx, int):
        uc.mem_write(settings_base + id_idx, bytes([ident & 0xFF]))

    stubs = [a for a in (write_reg, write_cmd, delay_us) if isinstance(a, int)]
    for addr in stubs:
        uc.mem_write(addr & ~1, bytes.fromhex("7047"))  # bx lr

    calls: list[tuple] = []
    state = {"error": None, "insn": 0, "returned": False}

    def hook(_uc, address, _size, _user):
        state["insn"] += 1
        if address == sentinel:
            state["returned"] = True
            _uc.emu_stop()
            return
        if isinstance(write_reg, int) and address == (write_reg & ~1):
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif isinstance(write_cmd, int) and address == (write_cmd & ~1):
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif isinstance(delay_us, int) and address == (delay_us & ~1):
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, stack)
    uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.reg_write(UC_ARM_REG_R3, 0)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)

    try:
        uc.emu_start(sync_fn | 1, 0, 0, 30000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR)
        )
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 30000 条指令内返回 (pc=0x%08X)" % uc.reg_read(UC_ARM_REG_PC)
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


class Tier2UnicornNode(BaseSimNode):
    """Tier-2 通用真机 Unicorn 机器码执行节点（兼容既有 10 台与 100+ 官网新设备）。"""

    tier = 2
    exec_mode = "core_uc"
    sync_source = "unicorn_sync_fn"

    def __init__(self, node_id: str, device_id: str, store: FirmwareStore, **kwargs):
        super().__init__(node_id, device_id, store, **kwargs)
        self._mod = store.get_module(device_id)
        self._uc_cap = detect_uc_capability(self._mod)
        if self._uc_cap is None:
            raise RuntimeError("设备 %s 模块未导出可用的 Unicorn 执行接口" % device_id)
        self._family_name, self._family_spec = family_bridge.detect_family(self._mod)
        # 既有 10 台保持 "unicorn_func"，G1 .fri 标注 "avr_emu"，其余新 ARM 设备标注 "core_uc"
        if self._uc_cap == "family:families.g1_fri":
            self.exec_mode = "avr_emu"
            self.sync_source = "avr_emu_sync_fn"
        elif device_id in LEGACY_TIER2_DEVICES:
            self.exec_mode = "unicorn_func"
        else:
            self.exec_mode = "core_uc"
        self._payload: bytes = b""
        self._fw_meta: dict[str, Any] = {}
        self._uc_insn_total = 0
        self._load_payload()
        self.refresh_sync()

    def _load_payload(self) -> None:
        payload, meta = self.store.get_flash_payload(
            self.device_id,
            firmware_mode=self.firmware_mode,
            key=self.key,
            options=self.options,
        )
        if payload is None:
            raise RuntimeError("%s 原版固件未就位" % self.device_id)
        self._payload = payload
        self._fw_meta = meta

    def _on_config_applied(self, rebuild_needed: bool) -> None:
        if rebuild_needed or not self._payload:
            self._load_payload()
        self.refresh_sync()

    def _flag_value(self) -> int:
        mod_off = getattr(self._mod, "KEY_OFF_VAL", getattr(self._mod, "KEY_FLAG_OFF", None))
        mod_on = getattr(self._mod, "KEY_ON_VAL", getattr(self._mod, "KEY_FLAG_ON", None))
        off_val = int(mod_off) if isinstance(mod_off, int) else int(self.profile.get("key_flag_off", 0))
        on_val = int(mod_on) if isinstance(mod_on, int) else int(self.profile.get("key_flag_on", 1))
        if self.firmware_mode == "original":
            return off_val
        if self.key_enabled:
            return on_val
        return off_val

    def _run_x3pro_uc(self, entry: int, *, fifo: bytes = b"\x11\x22\x33\x44", key_on: int = 0,
                      arg_r0: int | None = None, stop_at: int | None = None,
                      gpio_pressed: bool = False, extra_mem: list[tuple[int, bytes]] | None = None) -> dict:
        """统一调用 X3 Pro 系列（x3pro / x3pros / 未来 X3Pro 全卡口）的 _uc_run。"""
        mod = self._mod
        params = inspect.signature(mod._uc_run).parameters
        mem = list(extra_mem or [])
        if hasattr(mod, "SETTINGS"):
            mem.insert(0, (mod.SETTINGS, bytes([self.channel - 1, self.rf_id & 0xFF, 2, 3])))
        if hasattr(mod, "TX_BUF"):
            mem.append((mod.TX_BUF, (fifo + b"\x00\x00\x00\x00")[:4]))

        kw: dict[str, Any] = {}
        if "regs" in params:
            kw["regs"] = {"mem": mem}
        if "stop_at" in params and stop_at is not None:
            kw["stop_at"] = stop_at
        if "gpio_pressed" in params:
            kw["gpio_pressed"] = gpio_pressed
        if "arg_r0" in params and arg_r0 is not None:
            kw["arg_r0"] = arg_r0
        if "key_on" in params:
            kw["key_on"] = key_on
        if "ident" in params:
            kw["ident"] = self.rf_id
        if "fifo" in params:
            kw["fifo"] = (fifo + b"\x00\x00\x00\x00")[:4]
        return mod._uc_run(self._payload, entry, **kw)

    def refresh_sync(self) -> int:
        """在真实 Unicorn 上运行当前设备的同步字函数，读取实时 CC2500 SYNC1/SYNC0。"""
        mod = self._mod
        dev = self.device_id
        cap = self._uc_cap
        flag = self._flag_value()
        kon = 1 if (self.firmware_mode == "patched" and self.key_enabled) else 0
        sync: int | None = None
        trace: list[str] = []

        if cap == "sim_eval_sync":
            raw_res = mod.sim_eval_sync(self._payload, self.rf_id, bool(kon))
            if isinstance(raw_res, int):
                sync = raw_res & 0xFFFF
                trace = ["sim_eval_sync(id=%d, key_on=%d) -> 0x%04X" % (self.rf_id, kon, sync)]
            elif isinstance(raw_res, tuple) and len(raw_res) == 2:
                if isinstance(raw_res[1], (list, tuple)):
                    sync = int(raw_res[0]) & 0xFFFF
                    trace = [str(x) for x in raw_res[1]]
                else:
                    sync = ((int(raw_res[0]) & 0xFF) << 8) | (int(raw_res[1]) & 0xFF)
                    trace = ["sim_eval_sync -> SYNC1=0x%02X SYNC0=0x%02X" % (raw_res[0], raw_res[1])]
            elif isinstance(raw_res, dict):
                if raw_res.get("error"):
                    raise RuntimeError("%s sim_eval_sync 失败: %s" % (dev, raw_res["error"]))
                if raw_res.get("sync") is not None:
                    sync = int(raw_res["sync"]) & 0xFFFF
                elif raw_res.get("sync_word") is not None:
                    sync = int(raw_res["sync_word"]) & 0xFFFF
                elif raw_res.get("calls"):
                    sync, trace = _extract_sync_from_wreg_calls(raw_res["calls"])
                elif raw_res.get("seq"):
                    sync, trace = _extract_sync_from_x3pro_seq(raw_res["seq"])
                if raw_res.get("trace"):
                    trace = [str(x) for x in raw_res["trace"]]
                self._uc_insn_total += int(raw_res.get("insn") or 200)
            self._uc_insn_total += 200

        elif cap == "uc_x3pro":
            res = self._run_x3pro_uc(mod.SYNC_FN, key_on=kon, arg_r0=self.rf_id)
            if res.get("error"):
                raise RuntimeError("%s SYNC Unicorn 失败: %s" % (dev, res["error"]))
            sync, trace = _extract_sync_from_x3pro_seq(res.get("seq") or [])
            self._uc_insn_total += 400

        elif cap in ("uc_x3core", "uc_x3c_style"):
            pub_sync = protocol.encode_public_sync(self.rf_id)
            runner = mod._uc_core_run if cap == "uc_x3core" else mod._uc_run
            res = runner(self._payload, mod.SEND_SHORT, (protocol.CMD_TEST_FIRE,), self.rf_id, 0, kon)
            if res.get("error"):
                raise RuntimeError("%s Unicorn 失败: %s" % (dev, res["error"]))
            frames = _extract_frames_from_x3_calls(
                res.get("calls") or [],
                protocol.encode_short_frame(protocol.CMD_TEST_FIRE),
                default_sync=pub_sync,
                private_key=self.key,
                exec_mode=self.exec_mode,
                ident=self.rf_id,
            )
            if frames:
                sync = frames[0]["sync"]
                trace = frames[-1]["trace"]
            self._uc_insn_total += 400

        elif cap == "uc_run_sync_fn":
            res = _call_sync_helper_smart(mod._uc_run_sync_fn, self._payload, self.rf_id, flag)
            if isinstance(res, dict):
                if res.get("error"):
                    raise RuntimeError("%s SYNC Unicorn 失败: %s" % (dev, res["error"]))
                sync, trace = _extract_sync_from_wreg_calls(res.get("calls") or [])
                self._uc_insn_total += int(res.get("insn") or 200)
            elif isinstance(res, int):
                sync = res & 0xFFFF
                self._uc_insn_total += 200

        elif cap == "uc_run_sync":
            res = _call_sync_helper_smart(mod._uc_run_sync, self._payload, self.rf_id, flag)
            if isinstance(res, dict):
                if res.get("error"):
                    raise RuntimeError("%s SYNC Unicorn 失败: %s" % (dev, res["error"]))
                sync, trace = _extract_sync_from_wreg_calls(res.get("calls") or [])
                self._uc_insn_total += int(res.get("insn") or 200)
            elif isinstance(res, int):
                sync = res & 0xFFFF
                self._uc_insn_total += 200

        elif cap == "run_sync":
            res = _call_sync_helper_smart(mod._run_sync, self._payload, self.rf_id, flag)
            if isinstance(res, dict):
                if res.get("error"):
                    raise RuntimeError("%s _run_sync 失败: %s" % (dev, res["error"]))
                sync = int(res.get("sync", res.get("sync_word", 0))) & 0xFFFF
            else:
                sync = int(res) & 0xFFFF
            trace = ["%s._run_sync(id=%d, mode=%d) -> 0x%04X" % (dev, self.rf_id, flag, sync)]
            self._uc_insn_total += 300

        elif cap == "generic_sync_fn":
            res = _generic_uc_run_sync_fn(
                mod,
                self._payload,
                self.rf_id,
                flag,
                base_override=self._fw_meta.get("base_addr"),
            )
            if res.get("error"):
                raise RuntimeError("%s 通用 Unicorn SYNC 失败: %s" % (dev, res["error"]))
            sync, trace = _extract_sync_from_wreg_calls(res.get("calls") or [])
            self._uc_insn_total += int(res.get("insn") or 200)

        elif cap.startswith("family:") and self._family_name is not None:
            res = family_bridge.eval_family_sync(
                self._family_name,
                self._family_spec,
                self._payload,
                self.rf_id,
                flag,
                bool(kon),
                self.key,
            )
            if res.get("error"):
                raise RuntimeError("%s 家族机器码 SYNC 失败: %s" % (dev, res["error"]))
            sync = res.get("sync")
            trace = list(res.get("trace") or [])
            self._uc_insn_total += int(res.get("insn") or 120)

        self.sync_from_firmware = sync is not None
        if sync is None:
            sync = protocol.encode_public_sync(self.rf_id)
        self.sync_word = sync
        prefix = "%s[%s/%s] flag=%d id=%d -> SYNC=0x%04X" % (
            dev.upper(), self.firmware_mode, self.exec_mode, flag, self.rf_id, sync
        )
        self.last_uc_trace = [prefix] + trace
        return self.sync_word

    def build_tx_burst(self, payload: bytes, kind: str = "short") -> list[dict[str, Any]]:
        """对引闪器执行真实 Unicorn 发帧捕获（双发 2 帧 / 单发 1 帧）。"""
        mod = self._mod
        cap = self._uc_cap
        pub_sync = protocol.encode_public_sync(self.rf_id)
        kon = 1 if (self.firmware_mode == "patched" and self.key_enabled) else 0

        # 可选通用发帧钩子 sim_eval_tx
        sim_tx = getattr(mod, "sim_eval_tx", None)
        if callable(sim_tx):
            out = sim_tx(self._payload, payload, self.rf_id, bool(kon))
            if isinstance(out, list) and out:
                priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
                frames = []
                for idx, item in enumerate(out):
                    s = int(item.get("sync", pub_sync)) & 0xFFFF
                    p_bytes = bytes(item.get("payload", payload))
                    tag = item.get("burst_tag") or ("key_frame" if s == priv_sync else ("compat_public_frame" if idx > 0 else "single"))
                    frames.append({
                        "sync": s,
                        "payload": p_bytes,
                        "burst_tag": tag,
                        "uc_source": self.exec_mode,
                        "trace": list(item.get("trace") or ["sim_eval_tx SYNC=0x%04X" % s]),
                    })
                frames = self._filter_antireplay_burst(frames)
                self.sync_word = frames[0]["sync"]
                self.last_uc_trace = frames[-1]["trace"]
                return frames

        if cap == "uc_x3pro":
            short = len(payload) < 4 or (kind == "short" and payload[:1] == b"\xD5")
            entry = getattr(mod, "TX2", mod.TX4) if short else mod.TX4
            res = self._run_x3pro_uc(entry, fifo=payload, key_on=kon)
            if res.get("error"):
                raise RuntimeError("%s TX Unicorn 失败: %s" % (self.device_id, res["error"]))
            self._uc_insn_total += 600
            frames = _extract_frames_from_x3pro_seq(
                res.get("seq") or [],
                payload,
                default_sync=pub_sync,
                private_key=self.key,
                exec_mode=self.exec_mode,
                ident=self.rf_id,
            )
            if frames:
                frames = self._filter_antireplay_burst(frames)
                self.sync_word = frames[0]["sync"]
                self.last_uc_trace = frames[-1]["trace"]
                return frames

        if cap in ("uc_x3core", "uc_x3c_style"):
            runner = mod._uc_core_run if cap == "uc_x3core" else mod._uc_run
            if kind == "prop" and len(payload) >= 4 and hasattr(mod, "SEND_PROP"):
                entry = mod.SEND_PROP
                args = (payload[1], payload[2], payload[3])
            else:
                entry = mod.SEND_SHORT
                args = (payload[1] if len(payload) >= 2 else protocol.CMD_TEST_FIRE,)
            res = runner(self._payload, entry, args, self.rf_id, 0, kon)
            if res.get("error"):
                raise RuntimeError("%s TX Unicorn 失败: %s" % (self.device_id, res["error"]))
            self._uc_insn_total += 600
            frames = _extract_frames_from_x3_calls(
                res.get("calls") or [],
                payload,
                default_sync=pub_sync,
                private_key=self.key,
                exec_mode=self.exec_mode,
                ident=self.rf_id,
            )
            if frames:
                frames = self._filter_antireplay_burst(frames)
                self.sync_word = frames[0]["sync"]
                self.last_uc_trace = frames[-1]["trace"]
                return frames

        if cap.startswith("family:") and self._family_name is not None:
            fam_frames = family_bridge.eval_family_tx(
                self._family_name,
                self._family_spec,
                self._payload,
                payload,
                kind,
                self.rf_id,
                self.channel,
                bool(kon),
                self.key,
                self.exec_mode,
                panel_limits=(family_bridge.x3_panel_limits(self) if self._family_name in
                              ("families.x3_family", "families.x3pro_family") else None),
            )
            if fam_frames:
                fam_frames = self._filter_antireplay_burst(fam_frames)
                self._uc_insn_total += 500
                self.sync_word = fam_frames[0]["sync"]
                self.last_uc_trace = fam_frames[-1]["trace"]
                return fam_frames

        # 其他单发或通用模型引闪器（X2T-C / X2T-S / XPro / XProII 等）：跑真机 SYNC_FN 取实时同步字
        sync = self.refresh_sync()
        if self.is_anti_replay_active():
            return self._filter_antireplay_burst([{
                "sync": sync,
                "payload": payload,
                "burst_tag": "antireplay_frame",
                "uc_source": self.exec_mode,
                "trace": list(self.last_uc_trace),
            }])
        if self.firmware_mode == "patched" and self.key_enabled and self.profile.get("dual_send"):
            return [
                {
                    "sync": sync,
                    "payload": payload,
                    "burst_tag": "key_frame",
                    "uc_source": self.exec_mode,
                    "trace": list(self.last_uc_trace),
                },
                {
                    "sync": pub_sync,
                    "payload": payload,
                    "burst_tag": "compat_public_frame",
                    "uc_source": self.exec_mode,
                    "trace": ["DualCompat(2/2): SYNC=0x%04X" % pub_sync],
                },
            ]
        tag = "key_frame" if (self.firmware_mode == "patched" and self.key_enabled) else "single"
        return [{
            "sync": sync,
            "payload": payload,
            "burst_tag": tag,
            "uc_source": self.exec_mode,
            "trace": list(self.last_uc_trace),
        }]

    def _perform_action(self, action, params=None):
        if (self._family_name in ("families.x3_family", "families.x3pro_family")
                and self.firmware_mode == "patched" and not self._is_id99_mode()
                and action in ("toggle_key", "long_press_wheel", "touch_key_mode")):
            return family_bridge.key_action(self, self._family_spec, self._payload, action, params or {})
        return super()._perform_action(action, params)

    def mcu_summary(self) -> dict[str, Any]:
        mod = self._mod
        sync_fn = getattr(mod, "SYNC_FN", getattr(mod, "SYNC_FUNC", None))
        flag_addr = getattr(mod, "KEY_FLAG_ADDR", getattr(mod, "KEY_ON_FLAG_RAM", None))
        if self._family_name is not None:
            fmeta = family_bridge.get_family_metadata(self._family_name, self._family_spec)
            if sync_fn is None:
                sync_fn = fmeta.get("pc")
            if flag_addr is None:
                flag_addr = fmeta.get("flag_addr")
        watch: dict[str, Any] = {
            "rf_id": self.rf_id,
            "flag_val": self._flag_value(),
            "uc_capability": self._uc_cap,
            "patched_fw_version": self.effective_fw_version(),
            "container_stripped": bool(self._fw_meta.get("container_stripped")),
            "container_type": self._fw_meta.get("container_type"),
        }
        if isinstance(flag_addr, int):
            watch["flag_addr"] = "0x%08X" % flag_addr
        return {
            "arch": self.profile.get("arch", "ARM"),
            "pc": ("0x%08X" % sync_fn) if isinstance(sync_fn, int) else None,
            "insn_count": self._uc_insn_total,
            "ram_watch": watch,
        }
