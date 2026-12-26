# -*- coding: utf-8 -*-
"""Godox G2（STM32 ST DfuSe v1.1a）刷写协议实现。

完整对齐 STMicroelectronics AN3156 / UM0391 及官方 `Godox_G2.exe` (`FirmwareUpgrade.exe`)
底层调用的 `STDFU.dll` / `STDFUPRT.dll` 协议：
- VID 0x0483 / PID 0xDF11 (`STM Device in DFU Mode`)
- 解析 USB Interface String Descriptor 获取真实 Flash 扇区映射
  （如 `@Internal Flash  /0x08000000/64*002Kg` 或 `04*016Kg,01*064Kg,07*128Kg`）
- 按元素覆盖的地址范围，精确逐扇区擦除：
    DFU_DNLOAD(wValue=0, [0x41] + LE32(sector_addr)) -> GETSTATUS (等待擦除完成)
- 设置地址指针 + 分块下载：
    DFU_DNLOAD(wValue=0, [0x21] + LE32(element_addr)) -> GETSTATUS
    DFU_DNLOAD(wValue=2 + block_num, chunk) -> GETSTATUS
- 可选回读 Verify：
    DFU_DNLOAD(wValue=0, [0x21] + LE32(element_addr)) -> GETSTATUS -> ABORT
    DFU_UPLOAD(wValue=2 + block_num, len)
- 退出 DFU 并启动应用：
    DFU_DNLOAD(wValue=0, [0x21] + LE32(entry_addr)) -> GETSTATUS
    DFU_DNLOAD(wValue=0, b"") -> GETSTATUS（设备随即复位断开）
"""
from __future__ import annotations

import re
import struct
import time
from dataclasses import dataclass
from typing import Callable

from flasher.firmware_probe import FirmwareInfo
from flasher.usb_transport import (
    RECONNECT_HINT, DeviceDisconnected, DfuControlTransport, DfuInterface, TransportError, usb_step,
)

DFU_DNLOAD = 0x01
DFU_UPLOAD = 0x02
DFU_GETSTATUS = 0x03
DFU_CLRSTATUS = 0x04
DFU_GETSTATE = 0x05
DFU_ABORT = 0x06

DFUSE_CMD_GET_COMMANDS = 0x00
DFUSE_CMD_SET_ADDRESS = 0x21
DFUSE_CMD_ERASE = 0x41
DFUSE_CMD_READ_UNPROTECT = 0x92

STATE_DFU_IDLE = 2
STATE_DFU_DNLOAD_SYNC = 3
STATE_DFU_DNBUSY = 4
STATE_DFU_DNLOAD_IDLE = 5
STATE_DFU_MANIFEST_SYNC = 6
STATE_DFU_MANIFEST = 7
STATE_DFU_MANIFEST_WAIT_RESET = 8
STATE_DFU_UPLOAD_IDLE = 9
STATE_DFU_ERROR = 10


class G2ProtocolError(RuntimeError):
    """Godox G2 ST DfuSe 协议错误。"""


@dataclass(frozen=True)
class FlashSector:
    """STM32 内部 Flash 单个可擦除扇区描述。"""

    start: int
    size: int
    readable: bool = True
    erasable: bool = True
    writable: bool = True

    @property
    def end(self) -> int:
        return self.start + self.size


def parse_dfuse_memory_layout(desc: str) -> list[FlashSector]:
    """解析 ST DfuSe Interface String Descriptor 中的 Flash 扇区映射表。

    支持全部标准格式，例如：
    - ``@Internal Flash  /0x08000000/64*002Kg``
    - ``@Internal Flash  /0x08000000/04*016Kg,01*064Kg,07*128Kg``
    - ``@Internal Flash  /0x08000000/128*0001Kg``
    """
    if not desc or not desc.lstrip().startswith("@"):
        return []
    parts = desc.split("/")
    if len(parts) < 3 or len(parts) % 2 == 0:
        return []

    sectors: list[FlashSector] = []
    for idx in range(1, len(parts), 2):
        addr_str = parts[idx].strip()
        segs_str = parts[idx + 1].strip()
        if not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,8}", addr_str):
            return []
        addr = int(addr_str, 16)
        if sectors and addr < sectors[-1].end:
            return []

        for seg in segs_str.split(","):
            m = re.fullmatch(r"\s*([0-9]{1,5})\*([0-9]{1,10})\s*([BKMbkm]?)\s*([a-gA-G])\s*", seg)
            if not m:
                # 跳过损坏的段会把后续可写扇区错移至受保护的地址。
                return []
            count = int(m.group(1))
            sz_num = int(m.group(2))
            unit = m.group(3).upper()
            perm_ch = m.group(4).lower()
            mult = {"": 1, "B": 1, "K": 1024, "M": 1024 * 1024}[unit]
            sec_size = sz_num * mult
            if not count or not sec_size or len(sectors) + count > 65536 or addr + count * sec_size > 1 << 32:
                return []
            # ST 权限编码：a=1(R), b=2(E), c=3(RE), d=4(W), e=5(RW), f=6(EW), g=7(RWE)
            perm_val = ord(perm_ch) - ord("a") + 1
            r = bool(perm_val & 1)
            e = bool(perm_val & 2)
            w = bool(perm_val & 4)
            for _ in range(count):
                sectors.append(FlashSector(start=addr, size=sec_size, readable=r, erasable=e, writable=w))
                addr += sec_size
    return sectors


def validate_g2_range_against_sectors(
    sectors: list[FlashSector], start: int, size: int, *, verify: bool = False,
) -> list[int]:
    """严格核验写入区间 [start, start+size) 完全落在可擦可写 Flash 扇区内，杜绝越界或误擦 Bootloader。"""
    if not sectors:
        raise G2ProtocolError("未读取到完整、有效的 G2 Flash 分区表，禁止推测页大小擦除")
    end = start + size
    if size <= 0 or start < 0x08000000 or end > 0x09000000:
        raise G2ProtocolError("G2 写入区间为空或超出内部 Flash 地址范围")

    min_addr = min(s.start for s in sectors)
    max_addr = max(s.end for s in sectors)
    if start < min_addr or end > max_addr:
        raise G2ProtocolError(
            f"固件目标区间 0x{start:08X}..0x{end:08X}（{size}B）超出设备 Flash 物理边界 "
            f"0x{min_addr:08X}..0x{max_addr:08X}（{(max_addr - min_addr) // 1024}KB），已禁止擦除写入以防变砖"
        )

    overlapping = [s for s in sectors if s.start < end and s.end > start]
    if not overlapping:
        raise G2ProtocolError(
            f"目标地址 0x{start:08X}..0x{end:08X} 未命中任何有效 Flash 扇区，已拒绝擦除"
        )

    protected = [s for s in overlapping if not (s.erasable and s.writable)]
    if protected:
        p0 = protected[0]
        raise G2ProtocolError(
            f"目标地址 0x{start:08X}..0x{end:08X} 触及只读/受保护 Bootloader 分区 "
            f"(0x{p0.start:08X}..0x{p0.end:08X})，已拒绝擦除写入以防变砖"
        )
    if verify and any(not s.readable for s in overlapping):
        raise G2ProtocolError("目标扇区不支持回读，无法执行 G2 校验，已禁止擦除")

    # 校验区间连续覆盖无空洞
    ordered = sorted(overlapping, key=lambda s: s.start)
    covered = start
    for index, s in enumerate(ordered):
        if s.start < 0x08000000 or s.end > 0x09000000 or (index and s.start < covered):
            raise G2ProtocolError("G2 Flash 扇区重叠或超出内部 Flash 地址范围")
        if s.start > covered:
            raise G2ProtocolError(
                f"目标地址 0x{start:08X}..0x{end:08X} 在 0x{covered:08X} 处存在未映射 Flash 空洞，已拒绝擦除"
            )
        covered = max(covered, min(end, s.end))
    if covered < end:
        raise G2ProtocolError(
            f"目标地址 0x{start:08X}..0x{end:08X} 尾部 0x{covered:08X}..0x{end:08X} 超出可写 Flash，已拒绝擦除"
        )
    return [s.start for s in ordered]


def select_sectors_for_range(
    sectors: list[FlashSector], start: int, size: int,
) -> list[int]:
    """保留原有选区入口。缺少映射时无法判断保护区或真实扇区大小。"""
    return validate_g2_range_against_sectors(sectors, start, size)


class G2Flasher:
    """Godox G2 (STM32 ST DfuSe v1.1a) 刷写状态机。"""

    def __init__(
        self,
        transport: DfuControlTransport,
        *,
        interface: int = 0,
        transfer_size: int | None = None,
    ):
        self.tx = transport
        self.interface = interface
        self.transfer_size = transfer_size

    def get_status(self, *, timeout_ms: int = 5000) -> tuple[int, int, int]:
        raw = self.tx.control_in(0xA1, DFU_GETSTATUS, 0, self.interface, 6, timeout_ms=timeout_ms)
        if len(raw) != 6:
            raise G2ProtocolError(f"DFU_GETSTATUS 返回长度异常: {len(raw)}B")
        b_status = raw[0]
        poll_ms = raw[1] | (raw[2] << 8) | (raw[3] << 16)
        b_state = raw[4]
        return b_status, poll_ms, b_state

    def clr_status(self) -> None:
        self.tx.control_out(0x21, DFU_CLRSTATUS, 0, self.interface, b"", timeout_ms=2000)

    def abort(self) -> None:
        self.tx.control_out(0x21, DFU_ABORT, 0, self.interface, b"", timeout_ms=2000)

    def dnload(self, wvalue: int, data: bytes, *, timeout_ms: int = 5000) -> int:
        return self.tx.checked_dnload(DFU_DNLOAD, wvalue, self.interface, data, timeout_ms)

    def upload(self, wvalue: int, length: int, *, timeout_ms: int = 5000) -> bytes:
        return self.tx.control_in(
            0xA1, DFU_UPLOAD, wvalue, self.interface, length, timeout_ms=timeout_ms
        )

    def make_idle(self) -> None:
        for _ in range(5):
            status, poll, state = self.get_status()
            if state == STATE_DFU_IDLE and status == 0:
                return
            if state in (STATE_DFU_DNLOAD_SYNC, STATE_DFU_DNBUSY):
                self._wait_dnload_done("恢复就绪", first=(status, poll, state))
            elif state == STATE_DFU_ERROR:
                self.clr_status()
            elif status == 0 and state in (STATE_DFU_DNLOAD_IDLE, STATE_DFU_UPLOAD_IDLE):
                self.abort()
            else:
                raise G2ProtocolError(f"G2 初始化失败（bStatus={status}, bState={state}）")
        status, _poll, state = self.get_status()
        if state != STATE_DFU_IDLE or status != 0:
            raise G2ProtocolError(f"无法使 G2 STM32 进入 dfuIDLE（state={state}, status={status}）")

    def _wait_dnload_done(
        self,
        action_desc: str,
        *,
        timeout_sec: float = 15.0,
        min_poll_ms: int = 5,
        first: tuple[int, int, int] | None = None,
    ) -> None:
        """ST DfuSe 规范：每次 DNLOAD 后执行 GETSTATUS；若 DNBUSY 则按 bwPollTimeout 等待再查。"""
        deadline = time.monotonic() + timeout_sec
        min_wait = max(0.005, min_poll_ms / 1000.0)
        transient_errs = 0
        delay = 0.0
        while True:
            remaining = deadline - time.monotonic()
            if delay and remaining > 0:
                time.sleep(min(delay, remaining))
                # 等待已用完预算时，即使系统时钟还没前进也不能再发 GETSTATUS。
                if delay >= remaining:
                    break
                remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                status, poll_ms, state = first or self.get_status(timeout_ms=max(1, min(5000, int(remaining * 1000))))
                first = None
                transient_errs = 0
            except DeviceDisconnected:
                raise
            except TransportError as exc:
                transient_errs += 1
                if transient_errs > 2 or time.monotonic() >= deadline:
                    raise G2ProtocolError(
                        f"G2 {action_desc} 等待设备响应超时（{exc}）。"
                        f"{RECONNECT_HINT}。"
                    ) from exc
                delay = 0.1
                continue
            if status != 0 or state == STATE_DFU_ERROR:
                if state == STATE_DFU_ERROR:
                    self.clr_status()
                raise G2ProtocolError(
                    f"G2 {action_desc} 失败（bStatus={status}, bState={state}）"
                )
            if state in (STATE_DFU_DNLOAD_IDLE, STATE_DFU_IDLE):
                return
            if state not in (STATE_DFU_DNLOAD_SYNC, STATE_DFU_DNBUSY):
                raise G2ProtocolError(f"G2 {action_desc} 收到异常状态（bStatus={status}, bState={state}）")
            delay = max(min_wait, poll_ms / 1000.0)
        raise G2ProtocolError(f"G2 {action_desc} 超时")

    def set_address_pointer(self, addr: int) -> None:
        if not 0x08000000 <= addr < 0x09000000:
            raise G2ProtocolError("G2 地址指针超出内部 Flash 范围")
        cmd = struct.pack("<BI", DFUSE_CMD_SET_ADDRESS, addr)
        with usb_step(f"G2 设置地址指针 0x{addr:08X}"):
            self.dnload(0, cmd)
            self._wait_dnload_done(f"设置地址指针 0x{addr:08X}")

    def erase_sector(self, addr: int) -> None:
        if not 0x08000000 <= addr < 0x09000000:
            raise G2ProtocolError("G2 擦除地址超出内部 Flash 范围")
        cmd = struct.pack("<BI", DFUSE_CMD_ERASE, addr)
        # 同 Bank 擦页会短暂停顿 USB。只轮询状态，不能在确认丢失后重发擦除指令。
        with usb_step(f"G2 擦除扇区 0x{addr:08X}"):
            self.dnload(0, cmd)
            self._wait_dnload_done(f"擦除扇区 0x{addr:08X}", timeout_sec=15.0, min_poll_ms=50)

    def leave_dfu(self, entry_addr: int) -> None:
        """设置启动基址并发送 0 字节 DNLOAD 触发 STM32 跳转运行应用。"""
        self.set_address_pointer(entry_addr)
        self.dnload(0, b"")
        try:
            # 触发 manifest，芯片随即复位断开 USB
            status, _, state = self.get_status(timeout_ms=2000)
        except DeviceDisconnected:
            return
        # SYNC(6) 尚未开始执行，WAIT_RESET(8) 仍需复位。均不能证明已按 DfuSe 跳转。
        if status or state != STATE_DFU_MANIFEST:
            raise G2ProtocolError(f"G2 退出 DFU 失败（bStatus={status}, bState={state}）")

    def read_flash_layout(self, descriptor: DfuInterface | None = None) -> tuple[str, list[FlashSector]]:
        """读取 AltSetting 0 对应的内部 Flash 字符串描述符。"""
        if descriptor is None:
            descriptor = self.tx.get_dfu_interface(interface=self.interface)
        if not descriptor or not descriptor.string_index:
            raise G2ProtocolError("无法确定 G2 DFU AltSetting 0 的 Flash 分区表，已禁止擦除")
        layout = self.tx.get_string_descriptor(descriptor.string_index).strip()
        sectors = parse_dfuse_memory_layout(layout)
        if not sectors:
            raise G2ProtocolError("G2 Flash 分区表缺失或损坏，已禁止擦除，请重新连接并扫描设备")
        return layout, sectors

    def flash(
        self,
        fw: FirmwareInfo,
        *,
        verify: bool = False,
        progress_cb: Callable[[str, int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        """执行完整 G2 ST DfuSe 刷写流程（支持多 Target / 多 Element）。"""
        try:
            all_elements = fw.flash_segments("G2")
        except ValueError as exc:
            raise G2ProtocolError(str(exc)) from exc
        total_bytes = fw.payload_size

        def report(stage: str, done: int, tot: int, msg: str) -> None:
            if progress_cb:
                progress_cb(stage, done, tot, msg)

        report("init", 0, total_bytes, "初始化 G2 STM32 DfuSe 状态机")
        with usb_step("G2 初始化"):
            descriptor = self.tx.get_dfu_interface(interface=self.interface)
            if not descriptor:
                raise G2ProtocolError("G2 DFU AltSetting 0 或 wTransferSize 描述符缺失或冲突，已禁止擦除")
            if not descriptor.can_download:
                raise G2ProtocolError("G2 DFU 接口不支持下载，已禁止擦除")
            if verify and not descriptor.can_upload:
                raise G2ProtocolError("G2 DFU 接口不支持回读校验，已禁止擦除")
            # DfuSe 将 wTransferSize 作为地址步长。主机自行截成 2KB 会漏写甚至越界。
            xfer = descriptor.transfer_size
            if not isinstance(xfer, int) or not 5 <= xfer <= 0xFFFF:
                raise G2ProtocolError(f"G2 设备报告的 wTransferSize 无效（{xfer}），已禁止擦除")
            if self.transfer_size is not None and self.transfer_size != xfer:
                raise G2ProtocolError(f"G2 指定块长与设备 wTransferSize 不一致（{self.transfer_size}/{xfer}），已禁止擦除")
            if any(len(data) > 0xFFFE * xfer for _, data in all_elements):
                raise G2ProtocolError("G2 Element 块号超过 DFU wValue 上限，已禁止擦除")
            # 每个 Element 独立设置地址。只有最后一块可以比设备步长短，回读使用相同的块长。
            largest = max(min(xfer, len(data)) for _, data in all_elements)
            if largest > self.tx.max_control_transfer:
                raise G2ProtocolError(
                    f"G2 需要传输 {largest} 字节的块，超过后端上限 {self.tx.max_control_transfer} 字节，已禁止擦除"
                )
            self.make_idle()
            layout_str, sectors = self.read_flash_layout(descriptor)
        report("init", 0, total_bytes, f"已读取 Flash 分区表: {layout_str}（块长 {xfer} B）")

        # 计算全部需擦除的去重扇区列表
        erase_addrs: list[int] = []
        seen: set[int] = set()
        for addr, data in all_elements:
            for a in validate_g2_range_against_sectors(sectors, addr, len(data), verify=verify):
                if a not in seen:
                    seen.add(a)
                    erase_addrs.append(a)

        # 1. 擦除所有覆盖扇区
        for idx, sec_addr in enumerate(erase_addrs, 1):
            report(
                "erase",
                idx - 1,
                len(erase_addrs),
                f"正在擦除扇区 {idx}/{len(erase_addrs)} (0x{sec_addr:08X})",
            )
            if cancel_check and cancel_check():
                if idx == 1:
                    raise G2ProtocolError("刷写已在擦除前取消")
                raise G2ProtocolError("用户中止了 G2 擦除（芯片部分已擦，请重新完整刷入）")
            self.erase_sector(sec_addr)
        report("erase", len(erase_addrs), len(erase_addrs), f"已擦除 {len(erase_addrs)} 个 Flash 扇区")

        # 2. 写入每个 Element
        report("write", 0, total_bytes, "开始写入 G2 Flash")
        written = 0
        blocks_sent = 0
        for base, data in all_elements:
            if cancel_check and cancel_check():
                raise G2ProtocolError("用户中止了 G2 刷写（请重新完整刷入）")
            self.set_address_pointer(base)

            block_num = 0
            pos = 0
            while pos < len(data):
                if cancel_check and cancel_check():
                    raise G2ProtocolError("用户中止了 G2 刷写（请重新完整刷入）")
                chunk = data[pos : pos + xfer]
                # ST DfuSe 规范：数据块 wValue 从 2 起递增（wValue=0 留给命令，wValue=1 保留）
                with usb_step(f"G2 写入第 {blocks_sent + 1} 块，地址 0x{base + pos:08X}"):
                    self.dnload(2 + block_num, chunk)
                    self._wait_dnload_done(f"写入第 {blocks_sent + 1} 块，地址 0x{base + pos:08X}")
                pos += len(chunk)
                written += len(chunk)
                block_num += 1
                blocks_sent += 1
                report(
                    "write",
                    written,
                    total_bytes,
                    f"正在写入 G2 Flash ({written}/{total_bytes} 字节)",
                )

        # 3. 可选回读校验
        verified = 0
        if verify:
            report("verify", 0, total_bytes, "开始回读 G2 Flash")
            for base, data in all_elements:
                if cancel_check and cancel_check():
                    raise G2ProtocolError("用户中止了 G2 回读校验，未启动应用，请重新完整刷入")
                with usb_step("G2 回读前恢复就绪"):
                    self.make_idle()
                self.set_address_pointer(base)
                with usb_step("G2 切换回读模式"):
                    self.abort()  # DfuSe 规范：切入 Upload 前需 ABORT 回 dfuIDLE

                block_num = 0
                pos = 0
                while pos < len(data):
                    if cancel_check and cancel_check():
                        raise G2ProtocolError("用户中止了 G2 回读校验，未启动应用，请重新完整刷入")
                    chunk_len = min(xfer, len(data) - pos)
                    with usb_step(f"G2 回读 0x{base + pos:08X}"):
                        got = self.upload(2 + block_num, chunk_len)
                    if got != data[pos : pos + chunk_len]:
                        raise G2ProtocolError(
                            f"G2 回读校验失败（地址 0x{base + pos:08X}）"
                        )
                    pos += chunk_len
                    verified += chunk_len
                    block_num += 1
                    report("verify", verified, total_bytes, f"正在回读校验 ({verified}/{total_bytes} 字节)")

        # 4. 退出 DFU 并启动新固件
        entry_addr = all_elements[0][0]
        report("reset", total_bytes, total_bytes, f"刷写完成，跳转到 0x{entry_addr:08X} 重启设备")
        if cancel_check and cancel_check():
            raise G2ProtocolError("用户中止了 G2 刷写，未启动应用")
        with usb_step("G2 复位前恢复就绪"):
            self.make_idle()
        with usb_step("G2 退出 DFU"):
            self.leave_dfu(entry_addr)
        report("done", total_bytes, total_bytes, "G2 刷写成功")
        return {
            "bytes_written": written,
            "blocks": blocks_sent,
            "sectors_erased": len(erase_addrs),
            "verified": verified,
        }
