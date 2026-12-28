# -*- coding: utf-8 -*-
"""9 大设备家族引擎的真机机器码仿真桥接层（覆盖全部 107 台官网扩展设备）。

通过统一桥接 `keypatch/families/*.py` 已验证的机器码执行器：
- ARM Cortex-M0/M4（87 台）：Unicorn 2.1.4 真实执行打完补丁后的 Thumb 机器码
  * families.x3_family      (4 台: X3-N/F/O/L，含双发帧捕获 + 长按切密钥发 [D5 00])
  * families.x3pro_family   (3 台: X3 Pro-N/F/O，含双发帧捕获 + 长按切密钥发 [D5 00])
  * families.cm0_flash      (5 台: AD200A / AD400 / AD1200 / P2400 / TT350P)
  * families.cm0_speedlite  (12 台: V1 / V1Pro / V860III 全卡口)
  * families.trigger_cm0_m4 (20 台: XProII / XProP / X2T / X1R / XR 全卡口，含 STM32 EEPROM)
  * families.cm0_dfuse      (19 台: AD600Pro / AD200 / TT350 / V350 / XPro / X1T .dfu)
  * families.cm4_proii      (12 台: AD300/400/600ProII / AD600BMII / iT30Pro / iT32)
  * families.cm4_v100       (12 台: V100 / V480 / Lux Master / V1mid)
- ATxmega AVR（20 台）：`families.g1_fri.AvrEmu` 真实执行打完补丁后的 AVR 机器码
  * families.g1_fri         (20 台: AD600 / AD360II / V860II / TT685 / X1T / X1R .fri)
"""
from __future__ import annotations

import importlib
import struct
from typing import Any

from . import protocol

SUPPORTED_FAMILIES = frozenset((
    "families.x3_family",
    "families.x3pro_family",
    "families.cm0_flash",
    "families.cm0_speedlite",
    "families.trigger_cm0_m4",
    "families.cm0_dfuse",
    "families.cm4_proii",
    "families.cm4_v100",
    "families.g1_fri",
))


def detect_family(mod) -> tuple[str | None, Any]:
    """检测设备模块所属的家族引擎名及 SPEC 对象。"""
    if mod is None:
        return None, None
    spec = getattr(mod, "SPEC", None)
    if spec is None:
        return None, None
    spec_mod = getattr(type(spec), "__module__", "")
    if spec_mod in SUPPORTED_FAMILIES:
        return spec_mod, spec
    # dict SPEC（families.g1_fri / families.cm0_speedlite）
    if isinstance(spec, dict):
        for attr in ("_fam", "fam", "family"):
            fmod = getattr(mod, attr, None)
            fname = getattr(fmod, "__name__", "")
            if fname in SUPPORTED_FAMILIES:
                return fname, spec
    return None, None


def get_family_metadata(family_name: str, spec: Any) -> dict[str, Any]:
    """从家族 SPEC 精确提取架构、标志位阈值、双发模式与入口 PC。"""
    if family_name == "families.g1_fri":
        on_val = int(spec.get("key_on_val", 1))
        off_val = 0 if on_val != 0 else 1
        return {
            "arch": "ATxmega AVR",
            "key_flag_on": on_val,
            "key_flag_off": off_val,
            "dual_send": False,
            "pc": spec.get("sync_fn"),
            "flag_addr": spec.get("flag_addr"),
            "needs_unicorn": False,
        }

    if family_name == "families.trigger_cm0_m4":
        arch = "Cortex-M4" if "cm4" in str(getattr(spec, "profile", "")) else "Cortex-M0"
        on_val = int(getattr(spec, "flag_on_val", 1))
        return {
            "arch": arch,
            "key_flag_on": on_val,
            "key_flag_off": 0 if on_val != 0 else 1,
            "dual_send": False,
            "pc": getattr(spec, "sync_fn", None),
            "flag_addr": getattr(spec, "flag_addr", None),
            "needs_unicorn": True,
        }

    if family_name == "families.cm0_dfuse":
        on_val = int(getattr(spec, "flag_on_value", 2))
        return {
            "arch": "Cortex-M0",
            "key_flag_on": on_val,
            "key_flag_off": 0 if on_val != 0 else 1,
            "dual_send": False,
            "pc": getattr(spec, "sync_fn", None),
            "flag_addr": getattr(spec, "key_flag_addr", None),
            "needs_unicorn": True,
        }

    if family_name == "families.cm4_proii":
        if hasattr(spec, "sync2"):
            # ProIIStudioSpec: Mask >= 1 -> KEY
            return {
                "arch": "Cortex-M4",
                "key_flag_on": 2,
                "key_flag_off": 0,
                "dual_send": False,
                "pc": spec.sync2.fn_va,
                "flag_addr": spec.settings_addr + spec.mask_off,
                "needs_unicorn": True,
            }
        # IT30ProSpec: Trigger Dist 0-30m == 1 -> KEY
        return {
            "arch": "Cortex-M4",
            "key_flag_on": 1,
            "key_flag_off": 0,
            "dual_send": False,
            "pc": spec.s2.fn,
            "flag_addr": spec.settings_addr,
            "needs_unicorn": True,
        }

    if family_name == "families.cm0_speedlite":
        settings_base = spec.get("settings_base")
        return {
            "arch": "Cortex-M0",
            "key_flag_on": 2,
            "key_flag_off": 0,
            "dual_send": False,
            "pc": spec.get("sync_fn"),
            "flag_addr": (settings_base + 8) if isinstance(settings_base, int) else None,
            "needs_unicorn": True,
        }

    if family_name == "families.cm4_v100":
        on_val = int(getattr(spec, "flag_on_val", 1))
        return {
            "arch": "Cortex-M4",
            "key_flag_on": on_val,
            "key_flag_off": 0 if on_val != 0 else 1,
            "dual_send": False,
            "pc": spec.s2.fn,
            "flag_addr": getattr(spec, "flag_addr", None),
            "needs_unicorn": True,
        }

    if family_name == "families.cm0_flash":
        on_val = int(getattr(spec, "key_on_value", 2))
        off_vals = getattr(spec, "key_off_values", (0,))
        off_val = int(off_vals[0]) if off_vals else (0 if on_val != 0 else 1)
        return {
            "arch": "Cortex-M0",
            "key_flag_on": on_val,
            "key_flag_off": off_val,
            "dual_send": False,
            "pc": getattr(spec, "sync_fn", None),
            "flag_addr": getattr(spec, "key_flag_addr", None),
            "needs_unicorn": True,
        }

    if family_name == "families.x3_family":
        return {
            "arch": "Cortex-M4",
            "key_flag_on": 1,
            "key_flag_off": 0,
            "dual_send": True,
            "pc": getattr(spec, "sync_fn", None),
            "flag_addr": getattr(spec, "key_on_flag_ram", None),
            "needs_unicorn": True,
        }

    if family_name == "families.x3pro_family":
        return {
            "arch": "Cortex-M4",
            "key_flag_on": 1,
            "key_flag_off": 0,
            "dual_send": bool(getattr(spec, "dual_send", False)),
            "pc": getattr(spec, "sync_fn", None),
            "flag_addr": getattr(spec, "key_on_flag_ram", None),
            "needs_unicorn": True,
        }

    return {"arch": "Cortex-M0", "key_flag_on": 1, "key_flag_off": 0, "dual_send": False, "needs_unicorn": True}


def _wreg_sync_from_calls(calls: list[tuple]) -> tuple[int | None, list[str]]:
    hi = lo = None
    trace: list[str] = []
    for item in calls:
        kind = item[0]
        if kind == "wreg":
            reg, val = int(item[1]) & 0xFF, int(item[2]) & 0xFF
            if reg == 4:
                hi = val
            elif reg == 5:
                lo = val
            trace.append("WriteReg(%d, 0x%02X)" % (reg, val))
        elif kind in ("cmd", "strobe"):
            trace.append("Strobe(0x%02X)" % (int(item[1]) & 0xFF))
        elif kind == "delay":
            trace.append("delay(%d)" % int(item[1]))
    if hi is not None and lo is not None:
        return (hi << 8) | lo, trace
    return None, trace


def _run_trigger_cm0_m4_sync(spec, payload: bytes, ident: int, flag: int) -> dict[str, Any]:
    """在 Unicorn 上真实执行 trigger_cm0_m4 家族的 SYNC_FN（含 STM32 EEPROM 区域）。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    rom_base, rom_size = 0x08000000, 0x40000
    ram_base, ram_size = 0x20000000, 0x30000
    eeprom_base, eeprom_size = 0x08080000, 0x2000
    sentinel, stack_top = 0x2002F000, 0x2002E000

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(rom_base, rom_size)
    mu.mem_map(ram_base, ram_size)
    mu.mem_map(eeprom_base, eeprom_size)
    mu.mem_write(spec.base, payload)
    mu.mem_write(sentinel, b"\xfe\xe7")

    if spec.flag_addr >= eeprom_base:
        mu.mem_write(spec.flag_addr, bytes([flag & 0xFF]))
    else:
        mu.mem_write(spec.flag_addr, bytes([flag & 0xFF]))

    stubs: dict[int, str] = {
        spec.write_reg: "wreg",
        spec.delay_us: "delay",
        spec.strobe: "strobe",
    }
    if spec.profile == "cm0_x1r":
        stubs[spec.ewrite] = "ewrite"
        stubs[spec.eread] = "eread"

    for saddr in stubs:
        mu.mem_write(saddr, b"\x70\x47")

    calls: list[tuple] = []
    state = {"insn": 0, "error": None}

    def on_code(uc, address, _size, _user):
        state["insn"] += 1
        tag = stubs.get(address)
        if tag == "wreg":
            calls.append(("wreg", uc.reg_read(UC_ARM_REG_R0) & 0xFF, uc.reg_read(UC_ARM_REG_R1) & 0xFF))
        elif tag == "delay":
            calls.append(("delay", uc.reg_read(UC_ARM_REG_R0) & 0xFFFF))
        elif tag == "strobe":
            calls.append(("strobe", uc.reg_read(UC_ARM_REG_R0) & 0xFF))
        elif tag == "ewrite":
            off = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            val = uc.reg_read(UC_ARM_REG_R1) & 0xFF
            uc.mem_write(eeprom_base + off, bytes([val]))
        elif tag == "eread":
            off = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            val = uc.mem_read(eeprom_base + off, 1)[0]
            uc.reg_write(UC_ARM_REG_R0, val)

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM_REG_SP, stack_top)
    mu.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
    try:
        mu.emu_start(spec.sync_fn | 1, sentinel, count=20000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, mu.reg_read(UC_ARM_REG_PC))

    sync, trace = _wreg_sync_from_calls(calls)
    return {"sync": sync, "trace": trace, "insn": state["insn"], "error": state["error"]}


def eval_family_sync(
    family_name: str,
    spec: Any,
    payload: bytes,
    ident: int,
    flag: int,
    key_on: bool,
    private_key: int,
) -> dict[str, Any]:
    """在真实机器码仿真器（Unicorn / AvrEmu）中执行该家族的同步字函数。"""
    fmod = importlib.import_module(family_name)

    if family_name == "families.g1_fri":
        res = fmod._emu_run_sync(spec, payload, ident, flag)
        if not res.get("ok"):
            return {"sync": None, "trace": [], "insn": int(res.get("insns") or 0), "error": str(res.get("reason") or "AVR 仿真失败")}
        sync, trace = _wreg_sync_from_calls(res.get("calls") or [])
        return {
            "sync": sync,
            "trace": ["AvrEmu(ATxmega, %d insns)" % int(res.get("insns") or 0)] + trace,
            "insn": int(res.get("insns") or 50),
            "error": None,
        }

    if family_name == "families.trigger_cm0_m4":
        return _run_trigger_cm0_m4_sync(spec, payload, ident, flag)

    if family_name == "families.cm0_dfuse":
        res = fmod._uc_run_sync(spec, payload, ident, flag)
        if res.get("error"):
            return {"sync": None, "trace": [], "insn": int(res.get("insn") or 0), "error": res["error"]}
        sync, trace = _wreg_sync_from_calls(res.get("calls") or [])
        return {"sync": sync, "trace": trace, "insn": int(res.get("insn") or 120), "error": None}

    if family_name == "families.cm4_proii":
        if hasattr(spec, "sync2"):
            sync, strobes = fmod._emu_proii_sync(payload, spec, spec.sync2, ident, flag)
            trace = ["ProII RF2 SYNC=0x%04X" % sync] + ["Strobe(0x%02X)" % s for s in strobes]
            return {"sync": sync, "trace": trace, "insn": 180, "error": None}
        sync = fmod._emu_it_sync(payload, spec, spec.s2, ident, flag)
        return {"sync": sync, "trace": ["iT S2 SYNC=0x%04X" % (sync or 0)], "insn": 180, "error": None}

    if family_name == "families.cm0_speedlite":
        res = fmod._uc_run_sync_fn(spec, payload, ident, flag)
        if res.get("error"):
            return {"sync": None, "trace": [], "insn": int(res.get("insn") or 0), "error": res["error"]}
        sync, trace = _wreg_sync_from_calls(res.get("calls") or [])
        return {"sync": sync, "trace": trace, "insn": int(res.get("insn") or 120), "error": None}

    if family_name == "families.cm4_v100":
        res = fmod._uc_run_s2(spec, payload, ident, flag)
        if res.get("error"):
            return {"sync": None, "trace": [], "insn": 0, "error": res["error"]}
        sync, trace = _wreg_sync_from_calls(res.get("calls") or [])
        return {"sync": sync, "trace": trace, "insn": 180, "error": None}

    if family_name == "families.cm0_flash":
        reg_writes, cmd_writes, delays = fmod._run_sync_fn(spec, payload, ident, flag)
        calls = [("wreg", r, v) for r, v in reg_writes] + [("cmd", c) for c in cmd_writes] + [("delay", d) for d in delays]
        sync, trace = _wreg_sync_from_calls(calls)
        return {"sync": sync, "trace": trace, "insn": 120, "error": None}

    if family_name == "families.x3_family":
        kon = 1 if key_on else 0
        res = fmod._uc_core_run(spec, payload, spec.send_short, (protocol.CMD_TEST_FIRE,), ident, 0, kon)
        if res.get("error"):
            return {"sync": None, "trace": [], "insn": 0, "error": res["error"]}
        frames = extract_x3_frames(
            res.get("calls") or [],
            protocol.encode_short_frame(protocol.CMD_TEST_FIRE),
            protocol.encode_public_sync(ident),
            private_key,
            "core_uc",
            ident=ident,
        )
        if not frames:
            return {"sync": None, "trace": [], "insn": 400, "error": "固件未写入同步测试帧"}
        sync = frames[0]["sync"]
        trace = frames[-1]["trace"]
        return {"sync": sync, "trace": trace, "insn": 400, "error": None}

    if family_name == "families.x3pro_family":
        kon = 1 if key_on else 0
        res = fmod._uc_run(
            spec,
            payload,
            spec.sync_fn,
            regs={"mem": [(spec.settings, bytes([1, ident & 0xFF, 2, 3]))]},
            arg_r0=ident,
            key_on=kon,
        )
        if res.get("error"):
            return {"sync": None, "trace": [], "insn": 0, "error": res["error"]}
        sync, trace = _x3pro_sync_from_seq(res.get("seq") or [])
        return {"sync": sync, "trace": trace, "insn": 350, "error": None}

    return {"sync": None, "trace": [], "insn": 0, "error": "未知家族: %s" % family_name}


def x3_panel_limits(node) -> tuple[int, bool]:
    """Translate the configured Studio range to the native full-stop selector."""
    # Fractional Studio limits are enforced by the editor. The firmware
    # selector must contain the weakest selectable step.
    floor = 90 - node.min_power_tenths
    return max(70, (floor + 9) // 10 * 10), node.max_power_tenths > 90


def extract_x3_frames(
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
            # The flag probe on C/S reports no bytes. The shared sender
            # captures two or four. Preserve Studio's zero-padded D5 form.
            sent = payload if a is None else bytes(a)
            if kind == "send_short" and len(sent) == 2:
                sent = sent.ljust(len(payload), b"\x00")
            cur_sync = (sync_hi << 8) | sync_lo
            trace.append("%s (SYNC=0x%04X)" % (kind.upper(), cur_sync))
            tag = "single"
            if cur_sync == priv_sync:
                tag = "key_frame"
            elif frames and frames[0]["burst_tag"] == "key_frame":
                tag = "compat_public_frame"
            frames.append({
                "sync": cur_sync,
                "payload": sent,
                "burst_tag": tag,
                "uc_source": exec_mode,
                "trace": list(trace),
            })
        elif kind == "delay":
            trace.append("delay(%d)" % a)
    return frames


def _x3pro_sync_from_seq(seq: list[tuple]) -> tuple[int | None, list[str]]:
    hi = lo = None
    trace: list[str] = []
    for item in seq:
        kind = item[0]
        if kind == "sync":
            word = int(item[1]) & 0xFFFF
            hi, lo = (word >> 8) & 0xFF, word & 0xFF
            trace.append("BurstSYNC(0x%04X)" % word)
        elif kind == "syncbyte":
            reg, val = int(item[1]), int(item[2]) & 0xFF
            if reg == 4:
                hi = val
            elif reg == 5:
                lo = val
            trace.append("WriteReg(%d, 0x%02X)" % (reg, val))
        elif kind == "fifo":
            trace.append("TX_FIFO(%dB)" % int(item[1]))
        elif kind == "strobe":
            trace.append("Strobe(0x%02X)" % int(item[1]))
    if hi is not None and lo is not None:
        return (hi << 8) | lo, trace
    return None, trace


def eval_family_tx(
    family_name: str,
    spec: Any,
    payload: bytes,
    tx_bytes: bytes,
    kind: str,
    ident: int,
    channel: int,
    key_on: bool,
    private_key: int,
    exec_mode: str,
    *,
    panel_limits: tuple[int, bool] | None = None,
) -> list[dict[str, Any]] | None:
    """对 X3 / X3 Pro 家族执行真实 Unicorn 双发帧捕获；其他家族返回 None 走单发同步。"""
    fmod = importlib.import_module(family_name)
    pub_sync = protocol.encode_public_sync(ident)
    kon = 1 if key_on else 0

    if family_name == "families.x3_family":
        if kind == "prop" and len(tx_bytes) >= 4:
            entry = spec.send_prop
            args = (tx_bytes[1], tx_bytes[2], tx_bytes[3])
        else:
            entry = spec.send_short
            args = (tx_bytes[1] if len(tx_bytes) >= 2 else protocol.CMD_TEST_FIRE,)
        res = fmod._uc_core_run(spec, payload, entry, args, ident, 0, kon, panel_limits=panel_limits)
        if res.get("error"):
            raise RuntimeError("%s TX Unicorn 失败: %s" % (spec.device_id, res["error"]))
        frames = extract_x3_frames(res.get("calls") or [], tx_bytes, pub_sync, private_key, exec_mode, ident=ident)
        if not frames:
            raise RuntimeError(f"{spec.device_id}: 固件未写入发送缓冲区")
        return frames

    if family_name == "families.x3pro_family":
        # Studio stores a padded four-byte D5 record. The radio sends two.
        short = len(tx_bytes) < 4 or (kind == "short" and tx_bytes[:1] == b"\xD5")
        entry = spec.tx2 if short else spec.tx4
        fifo4 = (tx_bytes + b"\x00\x00\x00\x00")[:4]
        mem = [(spec.settings, bytes([channel - 1, ident & 0xFF, 2, 3])), (spec.tx_buf, fifo4)]
        if panel_limits is not None:
            from families.x3pro_panel import SAVED

            floor, boost = panel_limits
            mem.extend(((spec.extras.g_sys_cfg + 1, bytes([floor])),
                        (SAVED, bytes([0x96 if floor > 90 else 0x69, 0x4B if boost else 0xB4]))))
        res = fmod._uc_run(
            spec,
            payload,
            entry,
            regs={"mem": mem},
            key_on=kon,
        )
        if res.get("error"):
            raise RuntimeError("%s TX Unicorn 失败: %s" % (spec.device_id, res["error"]))
        cur_sync = pub_sync
        priv_sync = protocol.encode_private_sync(private_key, ident)
        frames: list[dict[str, Any]] = []
        trace: list[str] = []
        for item in res.get("seq") or []:
            k = item[0]
            if k == "sync":
                cur_sync = int(item[1]) & 0xFFFF
                trace.append("BurstSYNC(0x%04X)" % cur_sync)
            elif k == "syncbyte":
                if item[1] == 4:
                    cur_sync = ((int(item[2]) & 0xFF) << 8) | (cur_sync & 0xFF)
                elif item[1] == 5:
                    cur_sync = (cur_sync & 0xFF00) | (int(item[2]) & 0xFF)
                trace.append("WriteReg(%d, 0x%02X)" % (item[1], int(item[2]) & 0xFF))
            elif k == "fifo":
                # The panel may limit BC before writing to the radio.
                sent = res["fifo_payloads"][len(frames)]
                if len(sent) != item[1]:
                    raise RuntimeError(f"{spec.device_id}: inconsistent FIFO length")
                if short and len(sent) == 2:
                    sent = sent.ljust(len(tx_bytes), b"\x00")
                trace.append("TX_FIFO(%dB) @ SYNC=0x%04X" % (int(item[1]), cur_sync))
                tag = "single"
                if cur_sync == priv_sync:
                    tag = "key_frame"
                elif frames and frames[0]["burst_tag"] == "key_frame":
                    tag = "compat_public_frame"
                frames.append({
                    "sync": cur_sync,
                    "payload": sent,
                    "burst_tag": tag,
                    "uc_source": exec_mode,
                    "trace": list(trace),
                })
        if not frames:
            raise RuntimeError(f"{spec.device_id}: 固件未写入发送缓冲区")
        return frames

    return None


def _ordinary_key(node, spec, image, target, touch):
    """Use the registered callback from the live KEY page, never the distance page."""
    from families import x3_family as fw

    before = int(node.key_enabled)
    flag = spec.persisted_key_ram if node.build_caps["radio"]["touch_key"] else spec.legacy_key_on_flag_ram
    if touch:
        from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_SP as SP

        u, state = fw._uc_led_env(spec, image, key_on=before, ident=node.rf_id, flag_ram=flag)

        def call(address, first, second=0):
            u.reg_write(SP, fw.UC_STACK)
            u.reg_write(LR, fw.UC_SENTINEL | 1)
            u.reg_write(R0, first)
            u.reg_write(R1, second)
            u.emu_start(address | 1, fw.UC_SENTINEL, count=100_000)
            if u.reg_read(PC) != fw.UC_SENTINEL:
                raise RuntimeError("X3 KEY 页面未正常返回")

        call(spec.page_switch, 0x20050040, fw.LED_PAGE_ID + int(node.options.get("led_mgr", False)))
        button = int.from_bytes(u.mem_read(spec.key_ui_state_ram + (4 if target else 8), 4), "little")
        callbacks = [cb for obj, cb in state["ev_cbs"] if obj == button]
        if len(callbacks) != 1:
            raise RuntimeError("X3 KEY 页面没有有效的点击回调")
        event = 0x20045000
        u.mem_write(event, struct.pack("<4I", 0, button, 4, 0))
        call(callbacks[0], event)
        writes = [(a, b) for kind, a, b in state["rf"] if kind == "wreg"]
        packets = [a for kind, a, _ in state["rf"] if kind == "send_short"]
        details = dict(save_calls=state["save_calls"], touch_button="KEY ON" if target else "KEY OFF")
    else:
        u, state = fw._uc_btn_env(spec, image, ident=node.rf_id, flag_ram=flag)
        u.mem_write(flag, bytes([before]))
        ticks = spec.btn_ticks + spec.btn_debounce + 2
        for i in range(ticks + 1):
            if not fw._uc_scan(spec, u, state, pressed=i < ticks):
                raise RuntimeError("X3 KEY 按键扫描未完成")
        writes, packets = state["wregs"], state["beeps"]
        details = dict(ticks=ticks)
    regs = dict(writes[:2])
    sync = (regs[4] << 8) | regs[5] if packets else None
    return u.mem_read(flag, 1)[0], packets, sync, details


def _pro_key(node, spec, image, target):
    from families import x3pro_family as fw

    before = int(node.key_enabled)
    settings = bytes([node.channel - 1, node.rf_id, 0, 3])
    if fw._detect_touch_ui(spec, image):
        # DIST also owns the unmodified distance page. Select KEY explicitly
        # and stop at the renderer after the real presenter has applied it.
        presenter, model, event, view = 0x20004000, 0x20004100, 0x20004300, 0x20005000
        mem = [(spec.settings, settings), (fw.KEY_PAGE_FLAG_RAM, b"\1"),
               (presenter, struct.pack("<III", spec.ui_dist_presenter_vtbl, 0, model)),
               (event, struct.pack("<IIH", 0, 1, 0)),
               (view + 0x3C, struct.pack("<I", presenter)),
               (view + 0x2621, bytes([1 if target else 2, 0]))]
        res = fw._uc_run(spec, image, spec.ui_dist_click_fn, regs={"mem": mem}, arg_r0=view,
                         arg_r1=event, key_on=before, touch_ui=True, stop_at=spec.extras.dist_ref_fn)
        details = dict(touch_button="KEY ON" if target else "KEY OFF")
    else:
        count = latch = 0
        for i in range(spec.btn_ticks + 4):
            mem = [(spec.settings, settings), (spec.btn_cnt_ram, count.to_bytes(2, "little")),
                   (spec.btn_latch_ram, bytes([latch]))]
            res = fw._uc_run(spec, image, spec.keyscan_fn, regs={"mem": mem}, key_on=before,
                             gpio_pressed=True, stop_at=spec.keyscan_resume, touch_ui=False)
            count, latch = res["ram"]["cnt"], res["ram"]["latch"]
            if res["error"] or not res["hit_stop"] or res["ram"]["key_on"] != before:
                break
        details = dict(ticks=i + 1)
    if res["error"] or not res["hit_stop"]:
        raise RuntimeError(res["error"] or "X3 Pro KEY 操作未完成")
    sync, _ = _x3pro_sync_from_seq(res["seq"])
    return res["ram"]["key_on"], res["fifo_payloads"], sync, details


def key_action(node, spec, image, action, params):
    node._check_radio_action(action, params)
    before = node.key_enabled
    target = params.get("enabled", not before)
    touch = action == "touch_key_mode"
    if target == before and not touch:
        return {"result": {"action": action, "changed": False, "key_enabled": before}, "tx_burst": []}
    if type(spec).__module__ == "families.x3pro_family":
        after, packets, sync, details = _pro_key(node, spec, image, target)
    else:
        after, packets, sync, details = _ordinary_key(node, spec, image, target, touch)
    if after not in (0, 1) or (packets and sync is None):
        raise RuntimeError("KEY 回放没有可用的状态或同步字")
    node.configure({"key_enabled": bool(after)})
    trace = [f"{node.device_id} {action} KEY {int(before)} -> {after}"]
    node.last_uc_trace = trace
    burst = [dict(sync=sync, payload=p, burst_tag="key_beep_hint", uc_source=node.exec_mode,
                  trace=trace) for p in packets]
    node.tx_count += len(burst)
    result = dict(action=action, changed=bool(after) != before, key_on_before=int(before),
                  key_on_after=after, key_enabled=bool(after), beep_frame_sent=bool(burst),
                  tx_buf_hex=packets[0].hex().upper() if packets else None,
                  sync_hex=f"0x{node.sync_word:04X}", **details)
    node.last_event = {"kind": "action", "action": action, "result": result}
    return {"result": result, "tx_burst": burst}
