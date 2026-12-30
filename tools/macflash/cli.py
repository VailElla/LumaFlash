#!/usr/bin/env python3
"""cli.py -- macOS 原生 G3 刷写器（VID 0x0483 / PID 0x572B，HID）。

替代 Windows 侧的官方 ``Godox V2.0``（G3）升级软件，直接把（补丁后）固件通过
HID 写入设备。协议见 ``keypatch/dev/g3/FINDINGS.md`` §4 / §8，本目录
``protocol.py`` 逐条实现。

--probe 只发送 0xA0 握手并读取设备类型。--dry-run 只做本地分块和校验。
--flash 缺少 --yes-i-understand 时在打开设备前退出。

ACK 判定策略（均跳过 0xA1 握手回包）

    --ack-policy any       任何 AA 55 回包都算 ack（不校验校验和，最宽松）
    --ack-policy tolerant  任何**校验和正确**的 AA 55 回包都算 ack（默认）
    --ack-policy strict    校验和正确且命令为 (发出 cmd | 0x01) 或 0xC2

启动帧、擦除帧或整块超时后最多重发 2 次。仍超时时用 --trace 检查收发帧。

退出码：0 成功 / 1 用法或文件校验失败 / 2 拒绝刷写（缺 --yes-i-understand）
        / 3 hidapi 不可用或找不到设备 / 4 刷写过程失败。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Optional

if __package__ in (None, ""):
    # 以脚本方式运行（python tools/macflash/cli.py）时，把本目录加进 sys.path
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:  # 作为包使用
    from . import container, protocol, transport
except ImportError:  # 作为脚本使用
    import container  # type: ignore
    import protocol  # type: ignore
    import transport  # type: ignore


EXIT_OK = 0
EXIT_USAGE = 1
EXIT_REFUSED = 2
EXIT_NO_DEVICE = 3
EXIT_FLASH_FAILED = 4

EPILOG = """\
示例:
  # 1) 枚举设备（不打开、不发送任何包）
  python tools/macflash/cli.py --list

  # 2) 只读探测：握手 0xA0，读 AA 55 A1 判定设备类型 + 取 device ID
  python tools/macflash/cli.py --probe

  # 3) 空跑：打印块数 / 每块 sum / 总帧数 / 是否容器（完全不碰 USB）
  python tools/macflash/cli.py --dry-run devices/x3s/firmware/X3_S_v1.25_app.bin

  # 4) 真刷（擦除后写入，务必先备份原版固件）
  python tools/macflash/cli.py --flash devices/x3s/firmware/X3_S_v1.25_app.bin --yes-i-understand

恢复原版:
  若设备不开机，按机型说明重新进入升级模式，用官方 G3 识别 0483:572B 后刷回原版 .bin。
  详见 docs/MACOS.md。
"""


# ------------------------------------------------------------------ 输出小工具
def _hexdump(data: bytes, limit: int = 96) -> str:
    """把字节转成便于人读的 hex（超长截断）。"""
    chunk = data[:limit]
    text = chunk.hex(" ")
    if len(data) > limit:
        text += f" ...（共 {len(data)} 字节）"
    return text


def _load_image(path: str) -> tuple[bytes, bytes, Optional[dict]]:
    """读文件并做刷写前的校验（绝不触碰 USB）。

    Returns:
        ``(raw, payload, container_info)``。

    Raises:
        CliError: 文件不存在 / 为空 / 容器 MD5 错误。
    """
    if not os.path.isfile(path):
        raise CliError(f"文件不存在: {path}")
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw:
        raise CliError(f"文件为空: {path}")

    info = container.is_container(raw)
    if info is not None:
        if not info["md5_ok"]:
            raise CliError(
                "容器 MD5 校验失败：文件尾部嵌入的 MD5 与 payload 不匹配，"
                "G3 会判为「选择的固件与设备不匹配」，已拒绝。"
            )
        return raw, info["payload"], info
    return raw, raw, None


class CliError(Exception):
    """可读的 CLI 错误（不打 traceback）。"""


# ------------------------------------------------------------------ 子命令
def cmd_list() -> int:
    """列出 0483:572B 设备。"""
    devices = transport.enumerate()
    if not devices:
        print("未发现 0483:572B 设备（Godox 升级模式下的闪光灯 / 引闪器）。")
        print("  排查：")
        print("    1) USB 线是否连着、是否需要先让设备进入升级模式（部分机型按住按键上电）；")
        print("    2) macOS 不需要装驱动，但官方 G3 等程序会独占接口，请先全部关闭；")
        print("    3) 换一根数据线（部分线只有供电、无数据）。")
        return EXIT_OK

    print(f"发现 {len(devices)} 个 0483:572B 设备：")
    for index, device in enumerate(devices, start=1):
        serial = device.get("serial") or "(无序列号)"
        print(f"  [{index}] path={device['path']}  serial={serial}")
    return EXIT_OK


def cmd_probe(trace: bool = False) -> int:
    """只读探测：0xA0 握手 ×2 + 读回包，判定设备类型并 dump device ID。"""
    devices = transport.enumerate()
    if not devices:
        print("[probe] 未发现 0483:572B 设备，无法探测。先执行 --list 排查连接。")
        return EXIT_NO_DEVICE

    target = devices[0]
    print(f"[probe] 只读模式：仅发送 0xA0 握手 2 次，不发送 0x00/0x02/0x04/0x08。")
    print(f"[probe] 目标: path={target['path']}")

    handshake = protocol.build_frame(protocol.CMD_HANDSHAKE)
    got_a1 = False
    with transport.open(target["path"]) as dev:
        for attempt in (1, 2):
            if trace:
                print(f"  TX#{attempt}: {handshake.hex(' ')}")
            dev.write(handshake)
            time.sleep(0.02)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            data = dev.read(100)
            if data is None:
                continue
            print(f"  RX raw: {_hexdump(data)}")
            parsed = protocol.parse_response(data)
            if parsed is None:
                print("    -> 不是 AA 55 帧（或长度不足），忽略")
                continue
            print(
                f"    -> AA 55 帧, cmd=0x{parsed['cmd']:02X}, "
                f"checksum={'OK' if parsed['checksum_ok'] else 'BAD'}"
            )
            if parsed["cmd"] == protocol.CMD_HANDSHAKE_REPLY:
                got_a1 = True
                device_id = protocol.device_id_from_reply(parsed)
                print("    -> cmd 0xA1：设备为 V2.0（A1）型，只能刷容器格式")
                print(f"    -> payload 前 32 字节: {_hexdump(parsed['payload'][:32], 32)}")
                print(f"    -> device ID 字符串: {device_id!r}")
                print("       容器内嵌文件名必须【区分大小写】包含该子串。")

    if got_a1:
        print("[probe] 结论: V2.0 / A1 设备 -> 必须用 V2.0 容器（--dry-run 会标记 container）。")
    else:
        print("[probe] 结论: 未收到 AA 55 A1 -> 按 G3 的判定属于 legacy，可用裸 .bin 刷写。")
        print("        注意：该结论来自现场回包（A1 是唯一置位 G3 [+0x9a] 的条件），")
        print("        但「没收到 A1」也可能只是设备尚未进入升级模式，请确认设备状态。")
    return EXIT_OK


def cmd_dry_run(path: str, mode: str) -> int:
    """打印将发送的帧序列摘要（完全不接触 USB）。"""
    raw, payload, info = _load_image(path)
    summary = protocol.dry_run_summary(raw, mode=mode)

    print(f"[dry-run] 文件: {path}")
    print(f"  文件大小      : {summary['file_size']:,} B")
    if info is not None:
        print("  容器          : 是（G3 V2.0 容器）")
        print(f"    嵌入文件名  : {info['name']!r}（L={info['name_len']}）")
        print(f"    MD5         : {info['digest_hex']} -> {'OK' if info['md5_ok'] else 'BAD'}")
        print(f"    payload     : {info['payload_len']:,} B, footer {info['footer_len']} B（不写入设备）")
    else:
        print("  容器          : 否（raw app image，legacy 裸 bin 路径）")
    print(f"  刷写模式      : {summary['mode']}"
          f"{'（块头 cmd 0x08）' if summary['mode'] == 'v2' else '（块头 cmd 0x04）'}")
    print(f"  payload       : {summary['payload_len']:,} B")
    print(f"  块数          : {len(summary['blocks'])}（每块 1024 B）")
    print(
        "  总帧数        : "
        f"{summary['total_frames']} = 2(握手 A0×2) + 1(全 0 report) + 2(0x00/0x02)"
        f" + {len(summary['blocks'])}×(1 块头 + 16 数据包)"
    )
    print("  每块 sum 明细 :")
    for block in summary["blocks"]:
        if summary["mode"] == "v2":
            print(
                f"    block {block['index']:04d}  cmd=0x{block['v2_cmd']:02X}"
                f"  sum=0x{block['sum']:08X}  payload={block['v2_payload'].hex()}"
            )
        else:
            print(
                f"    block {block['index']:04d}  cmd=0x{block['legacy_cmd']:02X}"
                f"  sum=0x{block['sum']:08X}  payload={block['legacy_payload'].hex()}"
            )
    print("[dry-run] 未发送任何 USB 包。")
    _ = payload  # payload 已由 summary 覆盖，保留变量以强调「已解析」
    return EXIT_OK


def cmd_flash(
    path: str,
    confirmed: bool,
    ack_policy: str,
    mode: str,
    trace: bool,
    timeout_ms: int,
) -> int:
    """真正刷写。缺 --yes-i-understand 时在打开设备之前就拒绝。"""
    if not confirmed:
        print("[拒绝] 缺少 --yes-i-understand，未打开设备。")
        print("请先备份原版固件并核对型号。写入时保持供电，不要拔线。")
        print("若刷入后无法开机，请按 docs/MACOS.md 的恢复步骤刷回原版。")
        print(f"确认后重跑：python tools/macflash/cli.py --flash {path} --yes-i-understand")
        return EXIT_REFUSED

    # ---- 文件校验（发生在任何 USB 动作之前）
    try:
        raw, payload, info = _load_image(path)
    except CliError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return EXIT_USAGE

    resolved_mode = mode
    if mode == "auto":
        resolved_mode = "v2" if info is not None else "legacy"

    summary = protocol.dry_run_summary(raw, mode=resolved_mode)
    print(f"[flash] 文件: {path}（{len(raw):,} B）")
    if info is not None:
        print(f"[flash] 容器: 是，name={info['name']!r}，payload={info['payload_len']:,} B")
    else:
        print("[flash] 容器: 否（raw image）")
    print(f"[flash] 块数: {len(summary['blocks'])}，模式: {resolved_mode}，"
          f"ACK 策略: {ack_policy}")

    devices = transport.enumerate()
    if not devices:
        print("[错误] 未发现 0483:572B 设备，已中止（未发送任何包）。", file=sys.stderr)
        print("        排查：设备是否进入升级模式 / 官方 G3 是否仍占用接口 / 换数据线。",
              file=sys.stderr)
        return EXIT_NO_DEVICE
    if len(devices) > 1:
        print(f"[警告] 发现 {len(devices)} 个设备，使用第一个：{devices[0]['path']}")
    target = devices[0]

    def trace_cb(direction: str, data: bytes) -> None:
        print(f"  {direction}: {_hexdump(data)}")

    def progress(done: int, total: int) -> None:
        percent = 100.0 * done / total if total else 100.0
        sys.stdout.write(f"\r  [{done:4d}/{total:4d}] {percent:5.1f}%")
        sys.stdout.flush()

    print("[flash] 开始刷写，过程中请勿拔线/断电 ...")
    started = time.monotonic()
    try:
        with transport.open(target["path"]) as dev:
            stats = protocol.flash(
                dev,
                raw,
                progress_cb=progress,
                ack_policy=ack_policy,
                mode=resolved_mode,
                timeout_ms=timeout_ms,
                trace=trace_cb if trace else None,
            )
    except protocol.AckTimeout as exc:
        print()
        print(f"[失败] {exc}", file=sys.stderr)
        print("        设备可能仍处于 bootloader（可重试刷写），也可能已部分擦除。",
              file=sys.stderr)
        print("        请先执行 --probe 确认设备仍在；必要时按 docs/MACOS.md 的恢复步骤处理。",
              file=sys.stderr)
        return EXIT_FLASH_FAILED
    except transport.TransportError as exc:
        print()
        print(f"[失败] {exc}", file=sys.stderr)
        return EXIT_FLASH_FAILED

    elapsed = time.monotonic() - started
    print()
    print(f"[完成] 已发送 {stats['blocks']} 块 / {stats['payload_len']:,} B，"
          f"耗时 {elapsed:.1f} s。")
    if stats["device_id"]:
        print(f"[信息] 握手阶段设备上报 ID: {stats['device_id']!r}")
    print("[提示] 断电重启设备后确认版本/功能；若不启动，按 docs/MACOS.md 恢复原版。")
    return EXIT_OK


# ------------------------------------------------------------------ 入口
def build_parser() -> argparse.ArgumentParser:
    """构造 argparse 解析器。"""
    parser = argparse.ArgumentParser(
        prog="macflash",
        description="macOS G3 刷写器（0483:572B HID）。--probe 只读，--flash 需 --yes-i-understand。",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="列出 0483:572B 设备（只读）")
    group.add_argument(
        "--probe",
        action="store_true",
        help="只读探测：0xA0 握手 ×2 + 读回包，判定 legacy/V2.0 并 dump device ID",
    )
    group.add_argument(
        "--dry-run",
        metavar="FILE",
        help="只打印将要发送的帧序列摘要（块数/每块 sum/总帧数/是否容器），不碰 USB",
    )
    group.add_argument(
        "--flash",
        metavar="FILE",
        help="真正刷写（会擦除！必须同时给 --yes-i-understand）",
    )
    parser.add_argument(
        "--yes-i-understand",
        action="store_true",
        help="确认已备份原版固件并核对设备型号（--flash 必需）",
    )
    parser.add_argument(
        "--ack-policy",
        choices=list(protocol.ACK_POLICIES),
        default="tolerant",
        help=(
            "ACK 判定均跳过 0xA1 握手回包。any 接受其余 AA55 帧，tolerant（默认）还检查校验和，"
            "strict 进一步要求命令为 (发出 cmd | 0x01) 或 0xC2。超时后最多重发 2 次。"
        ),
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "legacy", "v2"],
        default="auto",
        help="块头格式：auto=容器走 v2、裸 bin 走 legacy（默认）；legacy=cmd 0x04；v2=cmd 0x08",
    )
    parser.add_argument("--trace", action="store_true", help="打印每个收/发帧（含重试）")
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=protocol.DEFAULT_TIMEOUT_MS,
        help=f"单次 ACK 超时（毫秒，默认 {protocol.DEFAULT_TIMEOUT_MS}，与 G3 的 5000 tick 对齐）",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """CLI 主入口，返回进程退出码。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.timeout_ms <= 0:
        parser.error("--timeout-ms 必须为正整数")

    try:
        if args.list:
            return cmd_list()
        if args.probe:
            return cmd_probe(trace=args.trace)
        if args.dry_run:
            return cmd_dry_run(args.dry_run, args.mode)
        return cmd_flash(
            args.flash,
            args.yes_i_understand,
            args.ack_policy,
            args.mode,
            args.trace,
            args.timeout_ms,
        )
    except transport.TransportUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_NO_DEVICE
    except CliError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return EXIT_USAGE
    except ValueError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
