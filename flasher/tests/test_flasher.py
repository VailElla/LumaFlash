# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 统一刷固件工具全协议仿真与端到端测试套件。

使用严格逐字节核对的虚拟 Bootloader 硬件仿真器（MockG1XmegaDevice /
MockG2Stm32DfuSeDevice / MockG3HidDevice）对真实原版固件执行完整刷写 +
回读校验 + 安全防误刷拦截 + CLI + Studio HTTP API 集成测试。
"""
from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
import zipfile
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from flasher.auto_match import infer_catalog_g3_is_v2  # noqa: E402
from flasher.engine import FlasherManager, flash_firmware  # noqa: E402
from flasher.firmware_probe import (  # noqa: E402
    G3_CONTAINER_MAGIC,
    check_compatibility,
    inspect_firmware,
    pack_g3_v2_container,
    unpack_g3_v2_container,
)
from flasher.godox_flash import main as cli_main  # noqa: E402
from flasher.proto_g1 import ATMEL_XMEGA_FOOTER, build_xmega_flash_packet  # noqa: E402
from flasher.proto_g2 import parse_dfuse_memory_layout  # noqa: E402
from flasher.proto_g3 import (  # noqa: E402
    G3_BLOCK_SIZE,
    G3_CMD_BLOCK_LEGACY,
    G3_CMD_BLOCK_V2,
    G3_CMD_PREPARE,
    G3_CMD_PROBE,
    G3_CMD_START,
    G3_RESP_PROBE_V2,
    build_g3_frame,
    parse_g3_response,
    probe_g3_device,
)
from flasher.usb_transport import (  # noqa: E402
    DeviceDisconnected,
    DeviceInfo,
    DfuControlTransport,
    HidTransport,
    TransportError,
)


# =========================================================================== #
# 1. 硬件级 Mock Bootloader 仿真器（逐字节验证协议帧）
# =========================================================================== #


class MockG1XmegaDevice(DfuControlTransport):
    """严格仿真 ATxmega128B1 / ATxmega128A1U USB DFU Bootloader（FLIP v2）。"""

    def __init__(self, flash_size: int = 0x20000):
        self.flash = bytearray(b"\xAA" * flash_size)
        self.erased = False
        self.selected_unit: int | None = None
        self.current_page = 0
        self.state = 2  # dfuIDLE
        self.status = 0
        self.erase_busy_polls = 0
        self.read_range: tuple[int, int] | None = None
        self.app_started = False
        self.zero_dnload_after_start = False

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000,
    ) -> int:
        assert bm_request_type == 0x21
        if b_request == 4:  # CLRSTATUS
            self.status = 0
            self.state = 2
            return 0
        if b_request == 6:  # ABORT
            self.state = 2
            return 0
        assert b_request == 1, f"未预期 OUT 请求: {b_request}"

        if len(data) == 0:
            if self.app_started:
                self.zero_dnload_after_start = True
                # 模拟真实芯片复位断开 USB
                raise DeviceDisconnected("device reset after start_app")
            return 0

        cmd = data[0]
        if cmd == 0x06 and len(data) == 4 and data[1] == 0x03 and data[2] == 0x00:
            # SELECT_MEMORY_UNIT
            self.selected_unit = data[3]
            self.state = 5
            return len(data)

        if cmd == 0x06 and len(data) == 5 and data[1] == 0x03 and data[2] == 0x01:
            # XMEGA 5B SELECT_PAGE
            self.current_page = (data[3] << 8) | data[4]
            self.state = 5
            return len(data)

        if cmd == 0x04 and data == bytes([0x04, 0x00, 0xFF]):
            # CHIP ERASE
            self.flash[:] = b"\xFF" * len(self.flash)
            self.erased = True
            self.erase_busy_polls = 2  # 模拟 2 次擦除忙 (status=9, state=4)
            self.state = 4
            self.status = 9
            return len(data)

        if cmd == 0x04 and data == bytes([0x04, 0x03, 0x01, 0x00, 0x00]):
            # START_APP
            self.app_started = True
            self.state = 5
            return len(data)

        if cmd == 0x01:
            # PROGRAM: 严格检验 XMEGA 动态对齐 header + payload + 16B Footer
            assert self.erased, "擦除前尝试写入 G1 Flash"
            assert self.selected_unit == 0, "未先选 Flash unit 0"
            assert data[1] == 0x00, f"XMEGA header[1] 必须为 0x00，实际 {data[1]:#x}"
            start_16 = (data[2] << 8) | data[3]
            end_16 = (data[4] << 8) | data[5]
            assert end_16 >= start_16
            chunk_len = end_16 - start_16 + 1
            hdr_len = 0x40 + (start_16 & 0x3F)
            assert len(data) == hdr_len + chunk_len + 16, (
                f"写包总长不符: {len(data)} != {hdr_len}+{chunk_len}+16"
            )
            assert data[6:hdr_len] == b"\x00" * (hdr_len - 6), "header 填充必须全 0"
            assert data[-16:] == ATMEL_XMEGA_FOOTER, f"Footer 不匹配: {data[-16:].hex()}"
            payload = data[hdr_len : hdr_len + chunk_len]
            abs_addr = (self.current_page << 16) + start_16
            self.flash[abs_addr : abs_addr + chunk_len] = payload
            self.state = 5
            self.status = 0
            return len(data)

        if cmd == 0x03 and len(data) == 6 and data[1] == 0x00:
            # READ_MEMORY
            start_16 = (data[2] << 8) | data[3]
            end_16 = (data[4] << 8) | data[5]
            self.read_range = ((self.current_page << 16) + start_16, end_16 - start_16 + 1)
            self.state = 5
            return len(data)

        raise AssertionError(f"未识别 G1 命令包: {data[:16].hex()}")

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000,
    ) -> bytes:
        assert bm_request_type == 0xA1
        if b_request == 3:  # GETSTATUS
            if self.erase_busy_polls > 0:
                self.erase_busy_polls -= 1
                if self.erase_busy_polls == 0:
                    self.status = 0
                    self.state = 2
                    return bytes([0, 1, 0, 0, 2, 0])
                return bytes([9, 1, 0, 0, 4, 0])
            return bytes([self.status, 1, 0, 0, self.state, 0])
        if b_request == 2:  # UPLOAD
            assert self.read_range is not None
            addr, rlen = self.read_range
            assert rlen == length
            return bytes(self.flash[addr : addr + length])
        raise AssertionError(f"未预期 IN 请求: {b_request}")

    def close(self) -> None:
        pass


class MockG2Stm32DfuSeDevice(DfuControlTransport):
    """严格仿真 STM32 ROM Bootloader (ST DfuSe v1.1a)。"""

    def __init__(
        self,
        layout: str = "@Internal Flash  /0x08000000/64*002Kg",
        transfer_size: int = 2048,
    ):
        self.layout_str = layout
        self.sectors = parse_dfuse_memory_layout(layout)
        self.transfer_size = transfer_size
        self.flash_base = self.sectors[0].start
        self.flash_end = self.sectors[-1].end
        self.flash = bytearray(b"\x55" * (self.flash_end - self.flash_base))
        self.erased_sectors: set[int] = set()
        self.addr_ptr = self.flash_base
        self.state = 2  # dfuIDLE
        self.status = 0
        self.busy_once = False
        self.left_dfu = False
        self.leave_addr: int | None = None

    def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
        return self.layout_str if index == 4 else ""

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000,
    ) -> int:
        assert bm_request_type == 0x21
        if b_request == 4:  # CLRSTATUS
            self.status = 0
            self.state = 2
            return 0
        if b_request == 6:  # ABORT
            self.state = 2
            return 0
        assert b_request == 1, f"未预期 G2 OUT: {b_request}"

        if w_value == 0:
            if len(data) == 0:
                # Leave DFU
                self.left_dfu = True
                self.leave_addr = self.addr_ptr
                self.state = 7  # dfuMANIFEST
                return 0
            cmd = data[0]
            if cmd == 0x21 and len(data) == 5:
                self.addr_ptr = struct.unpack_from("<I", data, 1)[0]
                self.busy_once = True
                return len(data)
            if cmd == 0x41 and len(data) == 5:
                sec_addr = struct.unpack_from("<I", data, 1)[0]
                sec = next((s for s in self.sectors if s.start == sec_addr), None)
                assert sec is not None, f"擦除地址 0x{sec_addr:08X} 非合法扇区起点"
                off = sec.start - self.flash_base
                self.flash[off : off + sec.size] = b"\xFF" * sec.size
                self.erased_sectors.add(sec.start)
                self.busy_once = True
                return len(data)
            raise AssertionError(f"未识别 DfuSe 特殊命令: {data.hex()}")

        assert w_value >= 2, f"数据块 wValue 必须 >= 2，实际 {w_value}"
        write_addr = self.addr_ptr + (w_value - 2) * self.transfer_size
        # 验证所写区间覆盖的每个扇区都已先擦除
        for s in self.sectors:
            if s.start < write_addr + len(data) and s.end > write_addr:
                assert s.start in self.erased_sectors, f"写入前未擦除扇区 0x{s.start:08X}"
        off = write_addr - self.flash_base
        self.flash[off : off + len(data)] = data
        self.busy_once = True
        return len(data)

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000,
    ) -> bytes:
        # 仿真标准 USB GET_DESCRIPTOR (Configuration + Interface iInterface=4 + DFU Functional wTransferSize)
        if bm_request_type == 0x80 and b_request == 0x06 and (w_value >> 8) == 0x02:
            cfg = (
                bytes([9, 0x02, 27, 0, 1, 1, 0, 0x80, 50])
                + bytes([9, 0x04, 0, 0, 0, 0xFE, 0x01, 0x02, 4])
                + struct.pack("<BBBH H H".replace(" ", ""), 9, 0x21, 0x0B, 255, self.transfer_size, 0x011A)
            )
            return cfg[:length]
        assert bm_request_type == 0xA1
        if b_request == 3:  # GETSTATUS
            if self.left_dfu:
                raise DeviceDisconnected("STM32 jumped to application")
            if self.busy_once:
                self.busy_once = False
                self.state = 5  # 下一次查询进入 dfuDNLOAD_IDLE
                return bytes([0, 1, 0, 0, 4, 0])  # dfuDNBUSY, poll=1ms
            return bytes([self.status, 1, 0, 0, self.state, 0])
        if b_request == 2:  # UPLOAD
            assert w_value >= 2
            read_addr = self.addr_ptr + (w_value - 2) * self.transfer_size
            off = read_addr - self.flash_base
            return bytes(self.flash[off : off + length])
        raise AssertionError(f"未预期 G2 IN: {b_request}")

    def close(self) -> None:
        pass


class MockG3HidDevice(HidTransport):
    """严格仿真 Godox G3 Legacy 与 G3 V2.0 USB HID IAP Bootloader。"""

    def __init__(self, *, v2_mode: bool = False, device_id: str = ""):
        self.v2_mode = v2_mode
        self.device_id = device_id
        self._rx_queue: list[bytes] = []
        self.probe_count = 0
        self.saw_presync_zero = False
        self.prepared = False
        self.started = False
        self.blocks: dict[int, bytes] = {}
        self._pending_block_idx: int | None = None
        self._pending_block_sum: int | None = None
        self._pending_buf = bytearray()

    def _enqueue_resp(self, cmd: int, payload: bytes = b"") -> None:
        # 设备返回 64B 帧（或 65B 带 0x00 ReportID，两种交替覆盖测试兼容性）
        frame65 = build_g3_frame(cmd, payload)
        self._rx_queue.append(frame65[1:] if (len(self.blocks) % 2 == 0) else frame65)

    def write_report(self, data: bytes) -> int:
        assert len(data) == 65, f"G3 输出报告必须恰好 65B，实际 {len(data)}"
        assert data[0] == 0x00, "ReportID 必须为 0x00"

        # 接收块内 16×64B 数据分片
        if self._pending_block_idx is not None:
            self._pending_buf.extend(data[1:65])
            if len(self._pending_buf) == G3_BLOCK_SIZE:
                actual_sum = sum(self._pending_buf) & 0xFFFFFFFF
                assert actual_sum == self._pending_block_sum, (
                    f"第 {self._pending_block_idx} 块校验和不符: "
                    f"头=0x{self._pending_block_sum:08X}, 实算=0x{actual_sum:08X}"
                )
                self.blocks[self._pending_block_idx] = bytes(self._pending_buf)
                self._pending_block_idx = None
                self._pending_block_sum = None
                self._pending_buf.clear()
                self._enqueue_resp(0x09 if self.v2_mode else 0x05)
            return 65

        # 全 0 预同步报告
        if data == bytes(65):
            self.saw_presync_zero = True
            return 65

        parsed = parse_g3_response(data)
        assert parsed is not None, f"收到无效 G3 命令帧: {data[:16].hex()}"
        cmd, payload = parsed

        if cmd == G3_CMD_PROBE:
            self.probe_count += 1
            if self.v2_mode:
                id_bytes = self.device_id.encode("utf-8")[:31] + b"\x00"
                self._enqueue_resp(G3_RESP_PROBE_V2, id_bytes)
            return 65

        if cmd == G3_CMD_PREPARE:
            assert self.saw_presync_zero, "发送 cmd=0x00 前缺少 65B 全 0 预同步包"
            self.prepared = True
            self._enqueue_resp(0x01)
            return 65

        if cmd == G3_CMD_START:
            assert self.prepared, "发送 cmd=0x02 前未执行 cmd=0x00"
            self.started = True
            self._enqueue_resp(0x03)
            return 65

        assert self.started, "发送数据块前未执行 cmd=0x02"
        if self.v2_mode:
            assert cmd == G3_CMD_BLOCK_V2, f"V2.0 块头 cmd 应为 0x08，实际 0x{cmd:02X}"
            blk_idx, blk_sum = struct.unpack_from(">II", payload, 0)
        else:
            assert (cmd & 0x0F) == G3_CMD_BLOCK_LEGACY, f"Legacy 块头低 4 位应为 4，实际 0x{cmd:02X}"
            hi = (cmd & 0xF0) << 4
            blk_idx = hi | payload[0]
            blk_sum = struct.unpack_from(">I", payload, 1)[0]

        self._pending_block_idx = blk_idx
        self._pending_block_sum = blk_sum
        self._pending_buf.clear()
        return 65

    def read_report(self, timeout_ms: int = 1000) -> bytes:
        if self._rx_queue:
            return self._rx_queue.pop(0)
        return b""

    def reconstructed_flash(self, payload_len: int) -> bytes:
        nblocks = (payload_len + G3_BLOCK_SIZE - 1) // G3_BLOCK_SIZE
        buf = bytearray()
        for i in range(nblocks):
            buf.extend(self.blocks[i])
        # 核对尾部 EOF 填充字节全为 0xFF
        tail = buf[payload_len:]
        assert tail == b"\xFF" * len(tail), "最后一块超出 payload 的填充必须全 0xFF"
        return bytes(buf[:payload_len])

    def close(self) -> None:
        pass


# =========================================================================== #
# 2. 单元测试用例
# =========================================================================== #


def _samples(pattern: str) -> list[Path]:
    inputs = Path(os.environ.get("GODOX_DATA_DIR") or REPO / ".local/inputs")
    for root in (inputs / "devices", REPO / "devices", REPO / "work" / "godox_official_fw" / "extracted"):
        if not root.exists():
            continue
        hits = sorted(root.rglob(pattern))
        if hits:
            return hits
    raise unittest.SkipTest(f"原版固件样本未就位（CI 仓库不含厂商固件），跳过: {pattern}")


def _find_sample(pattern: str) -> Path:
    return _samples(pattern)[0]


def _synthetic_dfu(*elements: tuple[int, bytes], alt: int = 0, pid: int = 0xDF11) -> bytes:
    """生成校验正确的 DfuSe，以便在 CI 中把协议边界与容器 CRC 错误分开测。"""
    body = b"".join(struct.pack("<II", address, len(data)) + data for address, data in elements)
    target = struct.pack("<6sBI255sII", b"Target", alt, 1, b"Internal Flash", len(body), len(elements))
    prefix = struct.pack("<5sBIB", b"DfuSe", 1, 11 + len(target) + len(body), 1)
    suffix = struct.pack("<HHHH3sB", 0, pid, 0x0483, 0x011A, b"UFD", 16)
    image = prefix + target + body + suffix
    return image + struct.pack("<I", ~zlib.crc32(image) & 0xFFFFFFFF)


def _windows_usb():
    """加载真实的 Windows 分支，所有 DLL 均替换为内存桩，不访问本机 USB。"""
    from flasher import usb_transport

    spec = importlib.util.spec_from_file_location("_offline_windows_usb", usb_transport.__file__)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: module}), patch.object(sys, "platform", "win32"), \
            patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *_a, **_kw: mock.Mock()):
        spec.loader.exec_module(module)
        module._get_winusb()  # WinUSB 是延迟加载的，也要在 DLL 替身生效期间初始化。
    module.sys = SimpleNamespace(platform="win32")
    return module


class TestFirmwareProbeAndSafety(unittest.TestCase):
    """测试四类固件识别、ZIP 解包、V2.0 容器往返及跨代防误刷拦截。"""

    def test_inspect_all_four_real_formats(self) -> None:
        fri_fw = inspect_firmware(_find_sample("AD360IIC*.fri"))
        self.assertTrue(fri_fw.valid)
        self.assertEqual(fri_fw.protocol, "G1")
        self.assertEqual(fri_fw.format_id, "G1_FRI")
        self.assertIn(fri_fw.expected_pid, (0x2FEA, 0x2FED))

        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        self.assertTrue(dfu_fw.valid)
        self.assertEqual(dfu_fw.protocol, "G2")
        self.assertEqual(dfu_fw.format_id, "G2_DFU")
        self.assertEqual(dfu_fw.expected_vid, 0x0483)
        self.assertEqual(dfu_fw.expected_pid, 0xDF11)

        raw_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        self.assertTrue(raw_fw.valid)
        self.assertEqual(raw_fw.protocol, "G3")
        self.assertEqual(raw_fw.format_id, "G3_RAW_BIN")
        self.assertTrue(raw_fw.arm_vector_ok)

        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        self.assertTrue(v2_fw.valid)
        self.assertEqual(v2_fw.protocol, "G3")
        self.assertEqual(v2_fw.format_id, "G3_CONTAINER")
        self.assertTrue(v2_fw.g3_is_v2_container)
        self.assertIn("iT30ProC", v2_fw.g3_container_name)

    def test_zip_auto_extract_and_v2_roundtrip(self) -> None:
        raw_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        packed = pack_g3_v2_container(raw_fw.payload, "AD100Pro_V1.2.bin")
        unpacked = unpack_g3_v2_container(packed)
        assert unpacked is not None
        self.assertEqual(unpacked["payload"], raw_fw.payload)
        self.assertEqual(unpacked["name"], "AD100Pro_V1.2.bin")

        # 装进 ZIP 测自动提取
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("readme.txt", "test")
            zf.writestr("sub/AD100Pro_V1.2_v2.bin", packed)
        fw_from_zip = inspect_firmware(zbuf.getvalue(), filename="AD100Pro_V1.2.zip")
        self.assertTrue(fw_from_zip.valid)
        self.assertTrue(fw_from_zip.from_zip)
        self.assertEqual(fw_from_zip.format_id, "G3_CONTAINER")
        self.assertEqual(fw_from_zip.payload, raw_fw.payload)

    def test_sony_model_hints_and_it30pro_s_dry_run(self) -> None:
        payload = b"\x00\x00\x02\x20\x01\x01\x00\x08" + bytes(56)
        for filename, expected in (
            ("V100S_V1.06.bin", "V100S"),
            ("V860IIIS_V1.1_keyD789.bin", "V860IIIS"),
            ("X3pro_S_v1.11_app.bin", "X3pro_S"),
            ("X2T-S_Z01_V1.4_keyD789.bin", "X2T-S_Z01"),
        ):
            with self.subTest(filename=filename):
                self.assertEqual(inspect_firmware(payload, filename=filename).model_hint, expected)

        embedded = "iT30ProSiT30SV480S_V1.07.bin"
        packed = pack_g3_v2_container(payload, embedded)
        fw = inspect_firmware(packed, filename="iT30ProS_V9.1.2_keyD789.bin")
        self.assertEqual(fw.g3_container_name, embedded)
        self.assertEqual(fw.model_hint, "iT30ProS")
        for device_id in ("iT30ProS", "iT30ProC", "V480S"):
            dev = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 V2",
                             g3_v2=True, g3_device_id=device_id)
            self.assertEqual(check_compatibility(fw, dev)["compatible"], device_id == "iT30ProS")
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices", return_value=[]):
            path = Path(tmp) / fw.filename
            path.write_bytes(packed)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli_main(["flash", str(path), "--dry-run"]), 0)
            self.assertNotIn("已刷入", output.getvalue())

    def test_synthetic_dfu_and_fri_validate_hardware_before_open(self):
        from fri import encode_bytes

        ihex = b":0400000001020304F2\r\n:00000001FF\r\n"
        for flag, pid in ((0, 0x2FED), (1, 0x2FEA), (2, None)):
            header = b"AD360IIC\x00".ljust(15, b"\xff") + bytes([flag])
            fri = encode_bytes(header + hashlib.md5(ihex).digest() + ihex)
            fw = inspect_firmware(fri, filename="flash.fri")
            self.assertEqual(fw.valid, pid is not None)
            self.assertEqual(fw.expected_pid, pid)
            dev = DeviceInfo("mock", "G1", 0x03EB, 0x2FEA, "mock", "p", "G1")
            self.assertEqual(check_compatibility(fw, dev, force=True)["compatible"], flag == 1)
            self.assertFalse(inspect_firmware(fri[:-1], filename="bad.fri").valid)
        valid = _synthetic_dfu((0x08003000, b"data"))
        self.assertTrue(inspect_firmware(valid).valid)
        for data in (valid[:-1], _synthetic_dfu(), _synthetic_dfu((0x08003000, b"")),
                     _synthetic_dfu((0x08003000, b"data"), pid=0x572B),
                     _synthetic_dfu((0x08003000, b"data"), alt=1),
                     _synthetic_dfu((0xFFFFFFFE, b"data")),
                     _synthetic_dfu((0x08003003, b"x"), (0x08003000, b"data"))):
            fw = inspect_firmware(data)
            self.assertFalse(fw.valid)
            with patch("flasher.engine.open_device_transport") as opened, self.assertRaises(RuntimeError):
                flash_firmware(fw, DeviceInfo("mock", "G2", 0x0483, 0xDF11, "mock", "p", "G2"), force=True)
            opened.assert_not_called()

    def test_g3_tagged_rf_version_keeps_the_exact_model(self):
        name = "AD100ProII_RF433V1_07_keyD789_s123abc78_container.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), name), filename=name)
        self.assertEqual(fw.model_hint, "AD100ProII")
        for model in ("AD100ProII", "AD100Pro", "AD100"):
            dev = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "p", "G3",
                             g3_v2=True, g3_device_id=model)
            self.assertEqual(check_compatibility(fw, dev)["compatible"], model == "AD100ProII")

    def test_dry_run_requires_target_when_multiple_g3_devices_are_attached(self) -> None:
        devices = [
            DeviceInfo(name, "G3", 0x0483, 0x572B, "mock", "mock://" + name, name)
            for name in ("x3pros", "x2ts")
        ]
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices", return_value=devices):
            path = Path(tmp) / "X2T-S_Z01_V1.4.bin"
            path.write_bytes(struct.pack("<II", 0x20020000, 0x08000101) + bytes(512))
            args = ["flash", str(path), "--dry-run"]
            with redirect_stdout(io.StringIO()) as output, patch("flasher.godox_flash.flash_firmware") as flash:
                self.assertEqual(cli_main(args), 1)
                self.assertIn("--device", output.getvalue())
                flash.assert_not_called()
                flash.return_value = {"dry_run": True, "bytes_written": 520, "elapsed_sec": 0.1}
                self.assertEqual(cli_main([*args, "--device", "x2ts"]), 0)
                self.assertIs(flash.call_args.args[1], devices[1])
                self.assertTrue(flash.call_args.kwargs["dry_run"])

    def test_catalog_rechecks_replaced_g3_image_even_with_preserved_time_and_size(self) -> None:
        payload = struct.pack("<II", 0x20020000, 0x08000101) + bytes(512)
        packed = pack_g3_v2_container(payload, "iT30ProS_V1.07.bin")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "iT30ProS_V1.07.bin"
            row = {"firmware": {"path_abs": str(path)}}
            path.write_bytes(payload.ljust(len(packed), b"\x00"))
            stamp = path.stat().st_mtime_ns
            self.assertIs(infer_catalog_g3_is_v2(row), False)
            replacement = path.with_suffix(".tmp")
            replacement.write_bytes(packed)
            os.utime(replacement, ns=(stamp, stamp))
            os.replace(replacement, path)
            self.assertIs(infer_catalog_g3_is_v2(row), True)

    def test_x3pro_vector_layout_and_application_base(self) -> None:
        payload = struct.pack("<IIII", 0x20270000, 0x0803139D, 0x0803022D, 0x08030231)
        payload = payload.ljust(0x12000, b"\x00")
        for data in (payload, pack_g3_v2_container(payload, "X3ProS_V1.11.bin")):
            info = inspect_firmware(data)
            self.assertTrue(info.arm_vector_ok)
            self.assertEqual(info.base_addr, 0x08020000)
        # 相同的 SP 不能单独作为判据。
        self.assertFalse(inspect_firmware(payload[:128]).arm_vector_ok)
        self.assertFalse(inspect_firmware(payload[:8] + b"\x00" * 8 + payload[16:]).arm_vector_ok)

    def test_bad_g3_container_cannot_be_repacked(self) -> None:
        import container

        name = "iT30ProS_V1.07.bin"
        with self.assertRaises(ValueError):
            pack_g3_v2_container(b"", name)
        with self.assertRaises(ValueError):
            container.build(b"", name)
        packed = pack_g3_v2_container(b"firmware", name)
        bad = b"\xff" + packed[1:]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            src = Path(tmp) / name
            dst = Path(tmp) / "output.bin"
            for data in (b"", bad, packed[-8:]):
                src.write_bytes(data)
                self.assertFalse(inspect_firmware(src).valid)
                self.assertNotEqual(cli_main(["pack-v2", str(src), str(dst)]), 0)
                self.assertFalse(dst.exists())
            renamed = Path(tmp) / "renamed.bin"
            renamed.write_bytes(packed)
            self.assertEqual(cli_main(["pack-v2", str(renamed), str(dst)]), 0)
            self.assertEqual(dst.read_bytes(), packed)

    def test_zip_requires_one_unambiguous_firmware(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name in ("__MACOSX/._X2T-S_V1.4.bin", "sub/._X2T-S_V1.4.bin"):
                zf.writestr(name, bytes(256))
            zf.writestr("Z01/X2T-S_V1.4.bin", bytes(64))
        fw = inspect_firmware(buf.getvalue(), filename="single.zip")
        self.assertEqual(fw.zip_member, "Z01/X2T-S_V1.4.bin")
        with zipfile.ZipFile(buf, "a") as zf:
            zf.writestr("standard/X2T-S_V1.4.bin", bytes(128))
        with self.assertRaisesRegex(ValueError, "2 .*固件"):
            inspect_firmware(buf.getvalue(), filename="all.zip")
        with self.assertRaises(ValueError):
            inspect_firmware(b"invalid archive", filename="broken.zip")
        with tempfile.TemporaryDirectory() as tmp, patch("flasher.godox_flash.scan_devices") as scan:
            path = Path(tmp) / "all.zip"
            path.write_bytes(buf.getvalue())
            with redirect_stderr(io.StringIO()) as error:
                self.assertNotEqual(cli_main(["flash", str(path), "--dry-run"]), 0)
            self.assertIn("解压", error.getvalue())
            scan.assert_not_called()

    def test_corrupted_containers_rejected(self) -> None:
        # 破坏 G3 V2.0 容器 MD5
        v2_raw = bytearray(_find_sample("iT30ProC*.bin").read_bytes())
        v2_raw[100] ^= 0xFF
        bad_v2 = inspect_firmware(bytes(v2_raw), filename="bad_v2.bin")
        self.assertFalse(bad_v2.valid)
        self.assertTrue(any("MD5" in e for e in bad_v2.errors))

        # 破坏 G2 DFU CRC32
        dfu_raw = bytearray(_find_sample("AD200*.dfu").read_bytes())
        dfu_raw[300] ^= 0xFF
        bad_dfu = inspect_firmware(bytes(dfu_raw), filename="bad.dfu")
        self.assertFalse(bad_dfu.valid)

        # 破坏 G1 FRI MD5
        fri_raw = bytearray(_find_sample("AD360IIC*.fri").read_bytes())
        fri_raw[100] ^= 0xFF
        bad_fri = inspect_firmware(bytes(fri_raw), filename="bad.fri")
        self.assertFalse(bad_fri.valid)

    def test_cross_generation_always_blocked_even_with_force(self) -> None:
        fri_fw = inspect_firmware(_find_sample("AD360IIC*.fri"))
        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        g3_fw = inspect_firmware(_find_sample("AD100pro*.bin"))

        g1_dev = DeviceInfo("g1:0", "G1", 0x03EB, 0x2FEA, "libusb0", "p", "G1")
        g2_dev = DeviceInfo("g2:0", "G2", 0x0483, 0xDF11, "sttub30", "p", "G2")
        g3_dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "win_hid", "p", "G3")

        for fw, dev in ((fri_fw, g2_dev), (fri_fw, g3_dev), (dfu_fw, g1_dev), (dfu_fw, g3_dev), (g3_fw, g1_dev), (g3_fw, g2_dev)):
            c = check_compatibility(fw, dev, force=True)
            self.assertFalse(c["compatible"], f"跨代 {fw.protocol}->{dev.protocol} 必须被强制拦截")

    def test_g3_v2_device_id_mismatch_blocked_unless_forced(self) -> None:
        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        wrong_dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "win_hid", "p", "V2", g3_v2=True, g3_device_id="V480C")
        self.assertFalse(check_compatibility(v2_fw, wrong_dev, force=False)["compatible"])
        self.assertTrue(check_compatibility(v2_fw, wrong_dev, force=True)["compatible"])


class TestFullProtocolHardwareSimulation(unittest.TestCase):
    """用真实原版固件在硬件级 Mock Bootloader 上执行端到端刷写与逐字节验证。"""

    def test_g1_real_fri_flash_and_verify_both_arch(self) -> None:
        # 挑一个 >64KB (跨页!) 的真实 G1 固件和一个 <=64KB 的真实 G1 固件
        all_fris = _samples("*.fri")
        arch0 = None
        arch1 = None
        for p in all_fris:
            fw = inspect_firmware(p)
            if fw.g1_arch_flag == 0 and fw.payload_size > 65536 and arch0 is None:
                arch0 = fw
            if fw.g1_arch_flag == 1 and arch1 is None:
                arch1 = fw
            if arch0 and arch1:
                break
        self.assertIsNotNone(arch0, "缺少跨 64KB 页的 G1 arch_flag=0 样本")
        self.assertIsNotNone(arch1, "缺少 G1 arch_flag=1 样本")

        for fw in (arch0, arch1):
            assert fw is not None
            mock_hw = MockG1XmegaDevice(flash_size=0x20000)
            dev = DeviceInfo(
                "g1:0", "G1", fw.expected_vid or 0x03EB, fw.expected_pid or 0x2FED,
                "mock", "mock://g1", fw.target_mcu,
            )
            res = flash_firmware(fw, dev, verify=True, transport=mock_hw)
            self.assertEqual(res["bytes_written"], fw.payload_size)
            self.assertEqual(res["verified"], fw.payload_size)
            self.assertTrue(mock_hw.erased)
            self.assertTrue(mock_hw.app_started)
            self.assertTrue(mock_hw.zero_dnload_after_start)
            base = fw.base_addr or 0
            self.assertEqual(bytes(mock_hw.flash[base : base + fw.payload_size]), fw.payload)

    def test_g2_real_dfu_flash_and_verify(self) -> None:
        dfu_fw = inspect_firmware(_find_sample("AD200*.dfu"))
        mock_hw = MockG2Stm32DfuSeDevice(
            layout="@Internal Flash  /0x08000000/64*002Kg",
            transfer_size=2048,
        )
        dev = DeviceInfo("g2:0", "G2", 0x0483, 0xDF11, "mock", "mock://g2", "STM32 DFU")
        res = flash_firmware(dfu_fw, dev, verify=True, transport=mock_hw)
        self.assertEqual(res["bytes_written"], dfu_fw.payload_size)
        self.assertEqual(res["verified"], dfu_fw.payload_size)
        self.assertTrue(mock_hw.left_dfu)
        self.assertEqual(mock_hw.leave_addr, dfu_fw.base_addr)
        el = dfu_fw.g2_targets[0]["elements"][0]
        off = el["address"] - mock_hw.flash_base
        self.assertEqual(bytes(mock_hw.flash[off : off + el["size"]]), el["data"])

    def test_g2_f4_mixed_sector_layout_parser(self) -> None:
        secs = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/04*016Kg,01*064Kg,07*128Kg")
        self.assertEqual(len(secs), 12)
        self.assertEqual(secs[0].start, 0x08000000)
        self.assertEqual(secs[0].size, 16 * 1024)
        self.assertEqual(secs[4].start, 0x08010000)
        self.assertEqual(secs[4].size, 64 * 1024)
        self.assertEqual(secs[5].start, 0x08020000)
        self.assertEqual(secs[5].size, 128 * 1024)

    def test_g3_legacy_small_and_large_over_255_blocks(self) -> None:
        # 1) 小镜像（<=255 块）：AD100Pro (~50KB, 50 blocks)
        small_fw = inspect_firmware(_find_sample("AD100pro*.bin"))
        mock_small = MockG3HidDevice(v2_mode=False)
        dev_legacy = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 Legacy", g3_v2=False)
        res1 = flash_firmware(small_fw, dev_legacy, transport=mock_small)
        self.assertEqual(res1["bytes_written"], small_fw.payload_size)
        self.assertEqual(mock_small.reconstructed_flash(small_fw.payload_size), small_fw.payload)

        # 2) 大镜像（>255 块，测试高 4 位块号编码 `0x04 | ((idx>>4)&0xF0)`）：X3 (~1MB, ~1000 blocks)
        big_fw = inspect_firmware(_find_sample("X3*app*.bin"))
        self.assertGreater(big_fw.payload_size, 256 * 1024)
        mock_big = MockG3HidDevice(v2_mode=False)
        res2 = flash_firmware(big_fw, dev_legacy, transport=mock_big)
        self.assertEqual(res2["bytes_written"], big_fw.payload_size)
        self.assertEqual(mock_big.reconstructed_flash(big_fw.payload_size), big_fw.payload)

    def test_g3_v2_probe_and_container_flash(self) -> None:
        v2_fw = inspect_firmware(_find_sample("iT30ProC*.bin"))
        mock_v2 = MockG3HidDevice(v2_mode=True, device_id="iT30ProC")

        # 测试 A0 握手自动识别 V2.0 与 device_id
        is_v2, dev_id = probe_g3_device(mock_v2, timeout_ms=100)
        self.assertTrue(is_v2)
        self.assertEqual(dev_id, "iT30ProC")
        self.assertEqual(mock_v2.probe_count, 2)

        dev_v2 = DeviceInfo(
            "g3:0", "G3", 0x0483, 0x572B, "mock", "mock://g3v2", "G3 V2",
            g3_v2=True, g3_device_id="iT30ProC",
        )
        res = flash_firmware(v2_fw, dev_v2, transport=mock_v2)
        self.assertEqual(res["bytes_written"], v2_fw.payload_size)
        # 确认只写了净 payload，尾部容器魔数与 MD5 未写入 Flash
        flashed = mock_v2.reconstructed_flash(v2_fw.payload_size)
        self.assertEqual(flashed, v2_fw.payload)
        self.assertFalse(flashed.endswith(G3_CONTAINER_MAGIC))

    def test_g3_v2_slow_erase_ack_and_cancel_and_unparsed_hint(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        class _SlowEraseTransport(HidTransport):
            def __init__(self, *, mode: str):
                self.mode = mode
                self.reads = 0
                self.rx_queue: list[bytes] = []

            def write_report(self, data: bytes) -> int:
                if any(data) and data[1] == 0xAA and data[2] == 0x55:
                    cmd = data[3]
                    if cmd == G3_CMD_PROBE:
                        self.rx_queue.append(build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS".ljust(32, b"\x00")))
                    elif cmd == G3_CMD_PREPARE and self.mode == "slow_ok":
                        # 模拟 3 次空读 + 1 个残留 A1 + 最终有效 ACK
                        self.rx_queue.extend([
                            b"", b"", b"",
                            build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS".ljust(32, b"\x00")),
                            build_g3_frame(G3_CMD_PREPARE, b"\x01"),
                        ])
                    elif cmd == G3_CMD_PREPARE and self.mode == "unparsed":
                        self.rx_queue.append(b"\x00\xDE\xAD\xBE\xEF" + b"\x00" * 60)
                return len(data)

            def read_report(self, timeout_ms: int = 1000) -> bytes:
                self.reads += 1
                if self.rx_queue:
                    return self.rx_queue.pop(0)
                time.sleep(0.01)
                return b""

            def close(self) -> None:
                pass

        # 1) 多次空读 + 残留 A1 后到达 ACK 必须成功
        t_ok = _SlowEraseTransport(mode="slow_ok")
        fl_ok = G3Flasher(t_ok)
        t_ok.write_report(build_g3_frame(G3_CMD_PREPARE))
        rcmd, rpay = fl_ok._wait_ack("准备/擦除 (cmd=0x00)", device_id="iT30ProS", timeout_sec=1.0, poll_ms=50)
        self.assertEqual(rcmd, G3_CMD_PREPARE)
        self.assertEqual(rpay[0], 1)

        # 2) 非标准回包超时必须输出十六进制前缀诊断提示
        t_bad = _SlowEraseTransport(mode="unparsed")
        fl_bad = G3Flasher(t_bad)
        t_bad.write_report(build_g3_frame(G3_CMD_PREPARE))
        with self.assertRaises(G3ProtocolError) as ctx:
            fl_bad._wait_ack("准备/擦除 (cmd=0x00)", timeout_sec=0.06, poll_ms=20)
        self.assertIn("00deadbeef", str(ctx.exception))

        # 3) 擦除等待期间取消应立即中止
        t_cancel = _SlowEraseTransport(mode="cancel")
        fl_cancel = G3Flasher(t_cancel)
        with self.assertRaises(G3ProtocolError) as ctx2:
            fl_cancel._wait_ack("准备/擦除 (cmd=0x00)", timeout_sec=5.0, cancel_check=lambda: True)
        self.assertIn("用户中止", str(ctx2.exception))

    def test_win_sttub30_cntrpipe_struct_layout(self) -> None:
        usb = _windows_usb()
        WinStTub30Transport, _parse_vid_pid = usb.WinStTub30Transport, usb._parse_vid_pid
        # 核对 ST 官方 IoCode.h 全部 IOCTL 编码（避免回归 0x222030 错配与无超时挂起）
        self.assertEqual(WinStTub30Transport.IOCTL_GET_CONFIG_DESC, 0x00222004)
        self.assertEqual(WinStTub30Transport.IOCTL_GET_DEVICE_DESC, 0x00222008)
        self.assertEqual(WinStTub30Transport.IOCTL_GET_STRING_DESC, 0x0022200C)
        self.assertEqual(WinStTub30Transport.IOCTL_SELECT_INTERFACE, 0x00222010)
        self.assertEqual(WinStTub30Transport.IOCTL_CONTROL_PIPE_RQ, 0x00222014)
        self.assertEqual(WinStTub30Transport.IOCTL_SET_TIMEOUT, 0x0022201C)

        # 核对 XPro-C / STM32F0 1KB 页 + 只读 Bootloader 区 (0x08000000..0x08002FFF=a) 安全擦除筛选
        from flasher.proto_g2 import G2ProtocolError, select_sectors_for_range
        xpro_sectors = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/12*001Ka,52*001Kg")
        self.assertEqual(len(xpro_sectors), 64)
        self.assertFalse(xpro_sectors[0].erasable)
        self.assertTrue(xpro_sectors[12].erasable)
        self.assertEqual(xpro_sectors[12].start, 0x08003000)
        hits = select_sectors_for_range(xpro_sectors, 0x08003000, 53236)
        self.assertEqual(hits[0], 0x08003000)
        self.assertEqual(len(hits), 52)
        with self.assertRaises(G2ProtocolError):
            select_sectors_for_range(xpro_sectors, 0x08000000, 4096)

        # 核对反汇编 STDFU.dll @ 0x100015DE (STDFU_Upload):
        # +0x00 wFunction=0x001B, +0x04 Dir=1, +0x08 Req=2, +0x0A wValue=wVal, +0x0C wIndex=0, +0x10 Len=length
        raw = WinStTub30Transport._pack_cntrpipe_rq(WinStTub30Transport, 0xA1, 1, 2, 0x0003, 0, 2048)
        self.assertEqual(len(raw), 20)
        w_func, pad0, direction, req, pad1, val, idx, pad2, length = struct.unpack("<HHIBBHHHI", raw)
        self.assertEqual((w_func, direction, req, val, idx, length), (0x001B, 1, 2, 3, 0, 2048))
        # 回归测试：Windows SetupAPI 返回全小写接口路径（如 \\?\hid#vid_0483&pid_572b#...）必须可正确解析
        self.assertEqual(
            _parse_vid_pid(r"\\?\hid#vid_0483&pid_572b#6&9883de&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"),
            (0x0483, 0x572B),
        )
        self.assertEqual(_parse_vid_pid(r"USB\VID_0483&PID_DF11\123456"), (0x0483, 0xDF11))
        self.assertEqual(_parse_vid_pid(r"\\?\usb#vid_03eb&pid_2fea#..."), (0x03EB, 0x2FEA))


class TestCliAndStudioApi(unittest.TestCase):
    """测试 CLI 命令与 Studio /api/flasher/* 完整 HTTP 接口。"""

    @patch("flasher.godox_flash.scan_devices", new=lambda **_: [])
    def test_cli_inspect_and_dry_run_and_pack_v2(self) -> None:
        sample_bin = _find_sample("AD100pro*.bin")
        self.assertEqual(cli_main(["inspect", str(sample_bin), "--json"]), 0)
        self.assertEqual(cli_main(["flash", str(sample_bin), "--dry-run"]), 0)
        with tempfile.TemporaryDirectory() as td:
            out_v2 = Path(td) / "ad100_v2.bin"
            self.assertEqual(
                cli_main(["pack-v2", str(sample_bin), str(out_v2), "--name", "AD100Pro_V1.2.bin"]),
                0,
            )
            fw = inspect_firmware(out_v2)
            self.assertTrue(fw.valid and fw.g3_is_v2_container)
            self.assertEqual(fw.g3_container_name, "AD100Pro_V1.2.bin")

    @patch("flasher.engine.scan_devices", new=lambda **_: [])
    def test_studio_flasher_http_endpoints(self) -> None:
        if str(REPO / "studio") not in sys.path:
            sys.path.insert(0, str(REPO / "studio"))
        import studio.server as studio_server

        with tempfile.TemporaryDirectory() as td:
            srv = studio_server.make_server("127.0.0.1", 0, builds_dir=td)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. GET /api/flasher/devices
                with urllib.request.urlopen(f"{base}/api/flasher/devices?probe=0", timeout=5) as resp:
                    d_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(d_res["ok"])
                self.assertIsInstance(d_res["devices"], list)

                # 2. POST /api/flasher/inspect (上传真实 G1 .fri 字节流)
                fri_path = _find_sample("AD360IIC*.fri")
                req = urllib.request.Request(
                    f"{base}/api/flasher/inspect",
                    data=fri_path.read_bytes(),
                    headers={
                        "Content-Type": "application/octet-stream",
                        "X-Filename": fri_path.name,
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    ins_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ins_res["ok"])
                self.assertEqual(ins_res["firmware"]["protocol"], "G1")
                token = ins_res["token"]

                # 3. POST /api/flasher/start (dry-run 演练)
                start_req = urllib.request.Request(
                    f"{base}/api/flasher/start",
                    data=json.dumps({"token": token, "dry_run": True, "verify": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(start_req, timeout=5) as resp:
                    st_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(st_res["ok"])
                job_id = st_res["job"]["job_id"]

                # 4. 轮询 GET /api/flasher/status/<job_id> 至 done
                final_job = None
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{job_id}", timeout=5) as resp:
                        poll = json.loads(resp.read().decode("utf-8"))
                    final_job = poll["job"]
                    if final_job["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                assert final_job is not None
                self.assertEqual(final_job["status"], "done")
                self.assertTrue(final_job["result"]["dry_run"])

                # 5. 上传 G3 裸 .bin 并测 POST /api/flasher/pack-v2
                g3_path = _find_sample("AD100pro*.bin")
                req2 = urllib.request.Request(
                    f"{base}/api/flasher/inspect",
                    data=g3_path.read_bytes(),
                    headers={"Content-Type": "application/octet-stream", "X-Filename": g3_path.name},
                    method="POST",
                )
                with urllib.request.urlopen(req2, timeout=5) as resp:
                    tok2 = json.loads(resp.read().decode("utf-8"))["token"]
                pk_req = urllib.request.Request(
                    f"{base}/api/flasher/pack-v2",
                    data=json.dumps({"token": tok2, "embed_name": "AD100Pro_V1.2.bin"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(pk_req, timeout=5) as resp:
                    packed = resp.read()
                self.assertTrue(packed.endswith(G3_CONTAINER_MAGIC))

                # 6. 测试 POST /api/flasher/scan-match
                sm_req = urllib.request.Request(
                    f"{base}/api/flasher/scan-match",
                    data=json.dumps({"probe": False, "queue": ["x3pro", "ad200_v1"], "done": []}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sm_req, timeout=5) as resp:
                    sm_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(sm_res["ok"])
                self.assertIsInstance(sm_res["devices"], list)

                # 7. 测试 POST /api/flasher/direct-flash（免导出内存中实时打补丁直刷 x3pro + unified_config）
                df_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D789",
                        "unified_config": {
                            "anti_replay": True,
                            "touch_ui": True,
                            "led_suite": False,
                            "power_ext": True,
                            "tx_id": "2",
                        },
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(df_req, timeout=10) as resp:
                    df_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(df_res["ok"])
                self.assertEqual(df_res["device_id"], "x3pro")
                self.assertEqual(df_res["firmware"]["protocol"], "G3")
                self.assertEqual(df_res["applied_options"].get("tx_id"), "2")
                self.assertIs(df_res["applied_options"].get("anti_replay"), True)
                df_jid = df_res["job"]["job_id"]
                df_final = None
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{df_jid}", timeout=5) as resp:
                        df_final = json.loads(resp.read().decode("utf-8"))["job"]
                    if df_final["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                assert df_final is not None
                self.assertEqual(df_final["status"], "done")

                # 8. 后端防误刷自动匹配校验：注入模拟 G3 Legacy 设备
                fake_g3 = DeviceInfo(
                    "g3:sim0", "G3", 0x0483, 0x572B, "win_hid", "hid://sim0", "Godox_IAP",
                    driver_status="ready", g3_v2=False, product_string="Godox_IAP",
                )
                srv.remember_flasher_devices([fake_g3])
                # 8a. 队列含两台同代 G3 且不指定 device_id -> 必须 409 拦截防误刷
                amb_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D789",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": [],
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_409:
                    urllib.request.urlopen(amb_req, timeout=5)
                self.assertEqual(ctx_409.exception.code, 409)

                # 8b. 队列中标记 ad100 已完成，仅剩 x3pro 唯一待刷：
                #     因 G3 Legacy 底层不上报型号，未携带 user_confirmed_model 必须 409 拦截防误刷！
                unconfirmed_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D789",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": ["ad100"],
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_unconf:
                    urllib.request.urlopen(unconfirmed_req, timeout=5)
                self.assertEqual(ctx_unconf.exception.code, 409)

                # 8c. 用户显式核对型号后传 user_confirmed_model=True -> 允许演练通过
                auto_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "mode": "patch",
                        "key": "D789",
                        "usb_device_id": "g3:sim0",
                        "queue": ["x3pro", "ad100"],
                        "done": ["ad100"],
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(auto_req, timeout=10) as resp:
                    auto_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(auto_res["ok"])
                self.assertEqual(auto_res["device_id"], "x3pro")
                self.assertFalse(auto_res.get("hardware_verified"))
                self.assertTrue(bool(auto_res.get("usb_hardware_key")))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{auto_res['job']['job_id']}", timeout=5) as resp:
                        st = json.loads(resp.read().decode("utf-8"))["job"]
                    if st["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                self.assertEqual(st["status"], "done")

                # 8d. 硬件指纹变更（拔线换机）必须 409 拦截
                swap_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D789",
                        "usb_device_id": "g3:sim0",
                        "expected_hardware_key": "G3:0483:572B:DIFFERENT_HW",
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_swap:
                    urllib.request.urlopen(swap_req, timeout=5)
                self.assertEqual(ctx_swap.exception.code, 409)

                # 8e. 注入 G3 V2.0 硬件 (V480S)，即便显式指定 device_id='x3pro' 也必须 409 强拦截防变砖！
                fake_v480s = DeviceInfo(
                    "g3:simv2", "G3", 0x0483, 0x572B, "win_hid", "hid://simv2", "Godox G3 V2.0 (V480S)",
                    driver_status="ready", g3_v2=True, g3_device_id="V480S",
                    hardware_key="G3:0483:572B:v2=1:V480S::0000:hid://simv2",
                )
                srv.remember_flasher_devices([fake_v480s])
                wrong_model_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "x3pro",
                        "mode": "patch",
                        "key": "D789",
                        "usb_device_id": "g3:simv2",
                        "user_confirmed_model": True,
                        "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_wrong:
                    urllib.request.urlopen(wrong_model_req, timeout=5)
                self.assertEqual(ctx_wrong.exception.code, 409)
                # 清空模拟硬件缓存，避免后续 dry_run 演练仍被 V480S 防变砖规则拦截
                srv.remember_flasher_devices([])

                # 9. 验证 T.hiery iT32 贡献署名 + /api/key/random-ar + 独立 128-bit ar_secret 直刷差异
                with urllib.request.urlopen(f"{base}/api/devices", timeout=5) as resp:
                    devs_res = json.loads(resp.read().decode("utf-8"))
                for tid in ("it32", "it32r", "v100c", "v100n", "v100s", "v100f", "v100o"):
                    t_row = next((r for r in devs_res["devices"] if r["id"] == tid), None)
                    self.assertIsNotNone(t_row, tid)
                    assert t_row is not None
                    self.assertEqual(t_row.get("contributor"), "T.hiery", tid)

                rar_req = urllib.request.Request(
                    f"{base}/api/key/random-ar",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rar_req, timeout=5) as resp:
                    rar_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rar_res["ok"])
                ar_sec = rar_res["ar_secret"]
                self.assertEqual(len(ar_sec), 32)
                self.assertEqual(rar_res["ar_security"]["level"], "hex128")

                # 同一台 iT32 分别用兼容模式和独立 128-bit AR 密钥直刷演练，必须产出不同镜像且带指纹后缀
                it_legacy_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "it32", "mode": "patch", "key": "D789", "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(it_legacy_req, timeout=10) as resp:
                    it_leg = json.loads(resp.read().decode("utf-8"))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{it_leg['job']['job_id']}", timeout=5) as resp:
                        if json.loads(resp.read().decode("utf-8"))["job"]["status"] in ("done", "error", "cancelled"):
                            break
                    time.sleep(0.05)

                it_sec_req = urllib.request.Request(
                    f"{base}/api/flasher/direct-flash",
                    data=json.dumps({
                        "device_id": "it32", "mode": "patch", "key": "D789",
                        "ar_secret": ar_sec, "dry_run": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(it_sec_req, timeout=10) as resp:
                    it_sec = json.loads(resp.read().decode("utf-8"))
                for _ in range(40):
                    with urllib.request.urlopen(f"{base}/api/flasher/status/{it_sec['job']['job_id']}", timeout=5) as resp:
                        st_it = json.loads(resp.read().decode("utf-8"))["job"]
                    if st_it["status"] in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.05)
                self.assertEqual(st_it["status"], "done")
                self.assertEqual(it_sec["ar_security"]["level"], "hex128")
                self.assertIn("_s" + rar_res["ar_security"]["fingerprint"], it_sec["firmware"]["filename"])
                self.assertNotEqual(it_leg["firmware"]["sha256"], it_sec["firmware"]["sha256"])

                # 10. 防 DNS Rebinding (非本机 Host) 与 防跨站 CSRF (外部 Origin / null Origin) 强制 403 拦截
                reb_req = urllib.request.Request(
                    f"{base}/api/health",
                    headers={"Host": "evil.attacker.example:18780"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_reb:
                    urllib.request.urlopen(reb_req, timeout=5)
                self.assertEqual(ctx_reb.exception.code, 403)

                for bad_origin in ("https://evil.example", "null"):
                    csrf_req = urllib.request.Request(
                        f"{base}/api/flasher/direct-flash",
                        data=json.dumps({"device_id": "it32", "mode": "stock", "dry_run": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Origin": bad_origin},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_csrf:
                        urllib.request.urlopen(csrf_req, timeout=5)
                    self.assertEqual(ctx_csrf.exception.code, 403)
            finally:
                srv.shutdown()
                srv.server_close()

    @patch("flasher.engine.scan_devices", new=lambda **_: [])
    def test_studio_security_and_ar_secret_endpoints(self) -> None:
        """零原版固件依赖测试（CI 每次必跑）：防 DNS Rebinding、防 CSRF、128-bit AR 随机密钥与 T.hiery 署名。"""
        sys.path.insert(0, str(REPO / "studio"))
        import server as studio_server  # type: ignore

        with tempfile.TemporaryDirectory() as td:
            srv = studio_server.make_server("127.0.0.1", 0, td)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/flasher/devices?probe=0", timeout=5) as resp:
                    d_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(d_res["ok"])

                sm_req = urllib.request.Request(
                    f"{base}/api/flasher/scan-match",
                    data=json.dumps({"probe": False, "queue": ["x3pro", "ad200_v1"], "done": []}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sm_req, timeout=5) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

                with urllib.request.urlopen(f"{base}/api/devices", timeout=5) as resp:
                    devs_res = json.loads(resp.read().decode("utf-8"))
                for tid in ("it32", "it32r", "v100c", "v100n", "v100s", "v100f", "v100o"):
                    t_row = next((r for r in devs_res["devices"] if r["id"] == tid), None)
                    self.assertIsNotNone(t_row, tid)
                    assert t_row is not None
                    self.assertEqual(t_row.get("contributor"), "T.hiery", tid)

                rar_req = urllib.request.Request(
                    f"{base}/api/key/random-ar",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rar_req, timeout=5) as resp:
                    rar_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rar_res["ok"])
                self.assertEqual(len(rar_res["ar_secret"]), 32)
                self.assertEqual(rar_res["ar_security"]["level"], "hex128")

                # 防 DNS Rebinding (非本机 Host)
                reb_req = urllib.request.Request(
                    f"{base}/api/health",
                    headers={"Host": "evil.attacker.example:18780"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_reb:
                    urllib.request.urlopen(reb_req, timeout=5)
                self.assertEqual(ctx_reb.exception.code, 403)

                # 防跨站 CSRF (外部 Origin / null Origin)
                for bad_origin in ("https://evil.example", "null"):
                    csrf_req = urllib.request.Request(
                        f"{base}/api/flasher/direct-flash",
                        data=json.dumps({"device_id": "it32", "mode": "stock", "dry_run": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Origin": bad_origin},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_csrf:
                        urllib.request.urlopen(csrf_req, timeout=5)
                    self.assertEqual(ctx_csrf.exception.code, 403)
            finally:
                srv.shutdown()
                srv.server_close()


class TestAutoMatchAndUnifiedConfig(unittest.TestCase):
    """测试统一配置跨机型选项映射与分级硬件自动匹配防误刷逻辑。"""

    def test_map_unified_options_filters_unsupported_keys(self) -> None:
        from flasher.auto_match import map_unified_options

        x3pro_meta = {
            "id": "x3pro",
            "options": [
                {"id": "anti_replay", "type": "bool", "default": True},
                {"id": "touch_ui", "type": "bool", "default": True},
                {"id": "led_mgr", "type": "bool", "default": False},
                {"id": "unlock_1024", "type": "bool", "default": True},
                {
                    "id": "tx_id",
                    "type": "enum",
                    "default": "0",
                    "choices": [{"value": "0"}, {"value": "1"}, {"value": "2"}, {"value": "3"}],
                },
            ],
        }
        res_x3 = map_unified_options(
            x3pro_meta,
            {"anti_replay": False, "touch_ui": True, "led_suite": False, "power_ext": True, "tx_id": "3"},
        )
        self.assertEqual(
            res_x3,
            {"anti_replay": False, "touch_ui": True, "led_mgr": False, "unlock_1024": True, "tx_id": "3"},
        )

        # 不含任何扩展选项的纯密钥机型必须过滤无关项
        simple_meta = {"id": "tt685c", "options": [{"id": "anti_replay", "type": "bool", "default": True}]}
        res_simple = map_unified_options(
            simple_meta,
            {"anti_replay": True, "touch_ui": True, "led_suite": True, "tx_id": "2"},
        )
        self.assertEqual(res_simple, {"anti_replay": True})

        # 最低/最高功率精细自选 + 兼容 type 缺省的布尔选项（如 AD200ProII / X3-S）
        power_meta = {
            "id": "x3s",
            "options": [
                {"id": "unlock_1024", "default": True},  # 缺省 type
                {"id": "unlock_8192", "type": "bool", "default": False},
                {"id": "overdrive_11", "default": True},
                {"id": "overdrive_level", "type": "enum", "default": "1.1", "choices": [{"value": "off"}, {"value": "1.1"}, {"value": "1.3"}]},
                {"id": "led_flash_mode", "default": True},
                {"id": "usb_trigger", "type": "bool", "default": True},
            ],
        }
        self.assertEqual(
            map_unified_options(power_meta, {"min_power": "8192", "max_power": "1.3", "led_suite": False, "usb_trigger": False}),
            {"unlock_1024": True, "unlock_8192": True, "overdrive_11": True, "overdrive_level": "1.3", "usb_trigger": False},
        )
        self.assertEqual(
            map_unified_options(power_meta, {"min_power": "stock", "max_power": "stock", "led_suite": True, "usb_trigger": True}),
            {"unlock_1024": False, "unlock_8192": False, "overdrive_11": False, "overdrive_level": "off", "usb_trigger": True},
        )
        x3_meta = {
            "id": "x3c",
            "options": [
                {"id": "min_power", "type": "enum", "default": "1024", "choices": [
                    {"value": "stock"}, {"value": "1024"},
                    {"value": "2048"}, {"value": "4096"}, {"value": "8192"},
                ]},
                {"id": "overdrive_level", "type": "enum", "default": "1.1", "choices": [
                    {"value": "off"}, {"value": "1.1"}, {"value": "1.3"},
                ]},
            ],
        }
        self.assertEqual(
            map_unified_options(x3_meta, {"min_power": "stock", "max_power": "stock"}),
            {"min_power": "stock", "overdrive_level": "off"},
        )
        # 灯体机型（原版范围含 1/256，choices 无 "stock"）仍须映射为 256
        ad100_meta = {
            "id": "ad100proii",
            "options": [
                {"id": "min_power", "type": "enum", "default": "1024", "choices": [
                    {"value": "256"}, {"value": "512"}, {"value": "1024"},
                ]},
            ],
        }
        self.assertEqual(
            map_unified_options(ad100_meta, {"min_power": "stock"}),
            {"min_power": "256"},
        )
        self.assertEqual(
            map_unified_options(x3_meta, {"min_power": "2048", "max_power": "1.1"}),
            {"min_power": "2048", "overdrive_level": "1.1"},
        )

        # min_power="512" 映射：独立 unlock_512 机型走真 1/512，原生 1/512 机型不强开 1024，其余仅 unlock_1024 机型自动含 1/512
        ad200_v1_meta = {
            "id": "ad200_v1",
            "options": [
                {"id": "unlock_1024", "type": "bool", "default": True},
                {"id": "unlock_512", "type": "bool", "default": True},
                {"id": "unlock_8192", "type": "bool", "default": False},
            ],
        }
        self.assertEqual(
            map_unified_options(ad200_v1_meta, {"min_power": "512", "max_power": "1.1"}),
            {"unlock_1024": False, "unlock_512": True, "unlock_8192": False},
        )
        ad200proii_meta = {
            "id": "ad200proii_mask",
            "options": [
                {"id": "unlock_1024", "type": "bool", "default": True},
                {"id": "unlock_8192", "type": "bool", "default": False},
            ],
        }
        for minimum in ("stock", "512", "1024", "2048", "4096", "8192"):
            self.assertEqual(
                map_unified_options(ad200proii_meta, {"min_power": minimum}),
                {"unlock_1024": minimum not in ("stock", "512"),
                 "unlock_8192": minimum in ("2048", "4096", "8192")},
            )
        v860iiis_meta = {
            "id": "v860iiis",
            "options": [{"id": "unlock_1024", "type": "bool", "default": True}],
        }
        self.assertEqual(
            map_unified_options(v860iiis_meta, {"min_power": "512", "max_power": "1.1"}),
            {"unlock_1024": True},
        )

    def test_match_connected_device_hierarchy_and_safety(self) -> None:
        from flasher.auto_match import match_connected_device

        catalog = [
            {"id": "it30proc", "model": "iT30 Pro C", "name": "Godox iT30 Pro C", "firmware": {"path": "devices/it30proc/firmware/iT30ProC_V1.02.bin"}},
            {"id": "x3pro", "model": "X3 Pro C", "name": "Godox X3 Pro C", "firmware": {"path": "devices/x3pro/firmware/X3pro_C_v1.11_app.bin"}},
            {"id": "ad100", "model": "AD100 Pro", "name": "Godox AD100 Pro", "firmware": {"path": "devices/ad100pro/firmware/AD100pro_V1.2.bin"}},
            {"id": "ad200_v1", "model": "AD200", "name": "Godox AD200", "firmware": {"path": "devices/ad200/firmware/AD200_V2.5.dfu"}},
        ]

        # 1) G3 V2.0 硬件自报 device_id -> 无需在队列内也可 hardware_exact 自动安全直刷
        usb_v2 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "iT30ProC", "driver_status": "ready",
        }
        m_v2 = match_connected_device(usb_v2, catalog, queue_ids=[], done_ids=[])
        self.assertEqual(m_v2["confidence"], "hardware_exact")
        self.assertTrue(m_v2["auto_flash_safe"])
        self.assertTrue(m_v2["hardware_verified"])
        self.assertFalse(m_v2["requires_manual_confirm"])
        self.assertEqual(m_v2["matched_device_id"], "it30proc")
        for bad in (dict(catalog[0], identity={"matched": False}),
                    dict(catalog[0], firmware={**catalog[0]["firmware"], "present": True, "matches": False})):
            mismatch = match_connected_device(usb_v2, [bad], queue_ids=["it30proc"])
            self.assertFalse(mismatch["auto_flash_safe"])
            self.assertTrue(mismatch["blocked"])
            self.assertTrue(mismatch["hardware_verified"])
            self.assertEqual(mismatch["confidence"], "image_mismatch")

        # 2) 跨代队列 [x3pro(G3), ad200_v1(G2)] 接入 G2 -> queue_exact，但防变砖铁律禁止自动刷写！
        usb_g2 = {"protocol": "G2", "vid_int": 0x0483, "pid_int": 0xDF11, "driver_status": "ready"}
        m_g2 = match_connected_device(usb_g2, catalog, queue_ids=["x3pro", "ad200_v1"], done_ids=[])
        self.assertEqual(m_g2["confidence"], "queue_exact")
        self.assertFalse(m_g2["auto_flash_safe"])
        self.assertFalse(m_g2["hardware_verified"])
        self.assertTrue(m_g2["requires_manual_confirm"])
        self.assertEqual(m_g2["matched_device_id"], "ad200_v1")

        # 3) 同代双设备 [x3pro(G3), ad100(G3)] 接入 G3 Legacy -> 严禁瞎猜，必须 queue_ambiguous
        usb_g3 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": False, "product_string": "Godox_IAP", "driver_status": "ready",
        }
        m_amb = match_connected_device(usb_g3, catalog, queue_ids=["x3pro", "ad100"], done_ids=[])
        self.assertEqual(m_amb["confidence"], "queue_ambiguous")
        self.assertFalse(m_amb["auto_flash_safe"])
        self.assertIsNone(m_amb["matched_device_id"])
        self.assertEqual(m_amb["candidates"], ["x3pro", "ad100"])

        # 4) 其中一台标为 done 后，剩下 1 台同代 -> queue_exact，但 G3 Legacy 仍严禁 auto_flash_safe
        m_next = match_connected_device(usb_g3, catalog, queue_ids=["x3pro", "ad100"], done_ids=["x3pro"])
        self.assertEqual(m_next["confidence"], "queue_exact")
        self.assertFalse(m_next["auto_flash_safe"])
        self.assertTrue(m_next["requires_manual_confirm"])
        self.assertEqual(m_next["matched_device_id"], "ad100")

        # 5) 驱动未就绪时即使唯一识别也不允许 auto_flash_safe
        usb_nodrv = dict(usb_v2, driver_status="missing_driver")
        m_nodrv = match_connected_device(usb_nodrv, catalog)
        self.assertEqual(m_nodrv["confidence"], "hardware_exact")
        self.assertFalse(m_nodrv["auto_flash_safe"])


class TestAntiBrickSafetyInterlocks(unittest.TestCase):
    """零原版固件依赖（CI 必跑）的全面防变砖识别与底层互锁回归测试套件。"""

    def test_strict_g3_device_id_blocks_substring_collisions(self) -> None:
        from flasher.firmware_probe import g3_device_id_matches_text

        # 所有高危子串撞车场景必须严格返回 False
        must_reject = [
            ("XR", "XRS_V1.04.bin"),
            ("XRS", "XR_V1.04.bin"),
            ("X3Pro", "X3pro_S_v1.11_app.bin"),
            ("X3Pro", "X3pro_C_v1.22_app.bin"),
            ("X3", "X3_S_v1.25_app.bin"),
            ("X3", "X3pro_S_v1.11_app.bin"),
            ("AD200", "AD200ProII_V1.05.bin"),
            ("AD200", "AD200pro_V1.60.bin"),
            ("V1", "V100C_V1.11.bin"),
            ("V1", "V1C_V2.0.bin"),
            ("V1", "V1midN_V1.01.bin"),
            ("V480S", "iT30ProSiT30SV480S_V1.07.bin"),
            ("V480S", "iT30ProS_V1.07.bin"),
            ("X2TC_Z01", "X2TC_Z02_V1.01.bin"),
            ("X2TC", "X2TC_Z02_S_V1.01.bin"),
            ("iT30ProC", "iT30ProCiT32_V1.01.bin"),
            ("X?R", "XR_V1.04.bin"),
        ]
        for hw_id, tgt in must_reject:
            self.assertFalse(
                g3_device_id_matches_text(hw_id, tgt),
                f"防子串误匹配失败: 硬件 '{hw_id}' 绝不能匹配 '{tgt}'",
            )

        # 所有合法官方命名变体必须精确通过
        must_accept = [
            ("iT30ProC", "iT30ProC_V1.02.bin"),
            ("iT30ProS", "iT30ProSiT30SV480S_V1.07.bin"),
            ("iT30ProS", "iT30ProS_V1.07.bin"),
            ("V480S", "V480S_V1.03.bin"),
            ("iT32", "iT32_V1.18.bin"),
            ("iT32", "iT32_V1.18_王者荣耀.bin"),
            ("X3ProS", "X3pro_S_v1.11_app.bin"),
            ("X2TC_Z02", "X2TC_Z02_V1.01.bin"),
            ("X2TC", "X2TC_Z02_V1.01.bin"),
            ("XR", "XR_V1.04.bin"),
            ("XRS", "XRS_V1.04.bin"),
            ("AD100Pro", "AD100Pro_V1.2.bin"),
        ]
        for hw_id, tgt in must_accept:
            self.assertTrue(
                g3_device_id_matches_text(hw_id, tgt),
                f"合法型号匹配被误拒: 硬件 '{hw_id}' 应匹配 '{tgt}'",
            )

    def test_hardware_reported_id_never_falls_through_to_queue(self) -> None:
        from flasher.auto_match import match_connected_device

        catalog = [
            {"id": "x3pro", "model": "X3 Pro-C", "name": "Godox X3 Pro-C", "container_builtin": False, "firmware": {"path": "devices/x3pro/firmware/X3pro_C_v1.22_app.bin"}},
            {"id": "x3pros", "model": "X3 Pro S", "name": "Godox X3 Pro S", "container_builtin": False, "firmware": {"path": "devices/x3pros/firmware/X3pro_S_v1.11_app.bin"}},
            {"id": "it32", "model": "iT32", "name": "Godox iT32", "container_builtin": True, "firmware": {"path": "devices/it32/firmware/iT32_V1.18.bin"}},
            {"id": "it32_wz", "model": "iT32 王者荣耀版", "name": "Godox iT32 王者荣耀版", "container_builtin": True, "firmware": {"path": "devices/it32/firmware/iT32_V1.18_WZ.bin"}},
            {"id": "v480s", "model": "V480 S", "name": "Godox V480 S", "container_builtin": True, "firmware": {"path": "devices/v480s/firmware/V480S_V1.03.bin"}},
            {"id": "it30pros", "model": "iT30Pro S", "name": "Godox iT30Pro S", "container_builtin": True, "firmware": {"path": "devices/it30pros/firmware/iT30ProS_V1.07.bin"}},
        ]

        # 1) 未知新型号 V2.0 设备插入，尽管队列里只有 1 台 x3pro，也绝不允许跌落成 queue_exact！
        usb_unknown = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "FutureModel999", "driver_status": "ready",
        }
        m_unk = match_connected_device(usb_unknown, catalog, queue_ids=["x3pro"])
        self.assertEqual(m_unk["confidence"], "hardware_mismatch")
        self.assertFalse(m_unk["auto_flash_safe"])
        self.assertTrue(m_unk["blocked"])
        self.assertIsNone(m_unk["matched_device_id"])

        # 2) iT32 硬件接入：未在队列区分标准/王者版 -> hardware_ambiguous（绝不瞎猜）
        usb_it32 = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "iT32", "driver_status": "ready",
        }
        m_it32_amb = match_connected_device(usb_it32, catalog, queue_ids=[])
        self.assertEqual(m_it32_amb["confidence"], "hardware_ambiguous")
        self.assertFalse(m_it32_amb["auto_flash_safe"])
        self.assertEqual(set(m_it32_amb["candidates"]), {"it32", "it32_wz"})

        # 3) 队列明确只选了 it32_wz -> 收敛为 hardware_exact
        m_it32_wz = match_connected_device(usb_it32, catalog, queue_ids=["it32_wz"])
        self.assertEqual(m_it32_wz["confidence"], "hardware_exact")
        self.assertTrue(m_it32_wz["auto_flash_safe"])
        self.assertEqual(m_it32_wz["matched_device_id"], "it32_wz")

        # 4) V480S 硬件绝不撞到 iT30ProS
        usb_v480s = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": True, "g3_device_id": "V480S", "driver_status": "ready",
        }
        m_v480 = match_connected_device(usb_v480s, catalog, queue_ids=["it30pros"])
        self.assertEqual(m_v480["confidence"], "hardware_exact")
        self.assertEqual(m_v480["matched_device_id"], "v480s")

        # 5) G3 Legacy 硬件接入，但队列只有原生 V2.0 机型 it32 -> 严禁降级匹配，必须阻断！
        usb_legacy = {
            "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
            "g3_v2": False, "product_string": "Godox_IAP", "driver_status": "ready",
        }
        m_leg_v2 = match_connected_device(usb_legacy, catalog, queue_ids=["it32"])
        self.assertTrue(m_leg_v2["blocked"])
        self.assertFalse(m_leg_v2["auto_flash_safe"])
        self.assertIsNone(m_leg_v2["matched_device_id"])

        # 6) V860III-S 等 G3 Legacy 设备 USB ProductString 为 'st' / 'USB 输入设备' 等芯片或系统通用描述：
        #    绝不能误判为硬件直报型号触发 hardware_mismatch 锁死，必须进入人工核对 queue_exact！
        cat_v860 = catalog + [
            {
                "id": "v860iiis",
                "model": "V860III-S",
                "name": "Godox V860III-S",
                "container_builtin": False,
                "firmware": {"path": "devices/v860iiis/firmware/V860IIIS_V1.1.bin"},
            },
        ]
        for legacy_prod in ("st", "STM32 Custom HID", "USB 输入设备", "HID"):
            usb_v860 = {
                "protocol": "G3", "vid_int": 0x0483, "pid_int": 0x572B,
                "g3_v2": False, "g3_device_id": "", "product_string": legacy_prod,
                "driver_status": "ready",
            }
            m_v860 = match_connected_device(usb_v860, cat_v860, queue_ids=["v860iiis"])
            self.assertEqual(m_v860["confidence"], "queue_exact", f"prod={legacy_prod!r}")
            self.assertEqual(m_v860["matched_device_id"], "v860iiis")
            self.assertFalse(m_v860["blocked"])
            self.assertFalse(m_v860["auto_flash_safe"])
            self.assertTrue(m_v860["requires_manual_confirm"])

    def test_frozen_data_dir_resolve_and_v860iiis_verify(self) -> None:
        """模拟 PyInstaller 打包运行环境（_KEYPATCH_DIR 指向无固件的只读 _MEIPASS，原版固件在 GODOX_DATA_DIR）：
        确保 common.resolve_repo_path 与 cm0_speedlite.verify_spec (v860iiis) 离线验证 100% 通过。
        """
        import shutil
        sys.path.insert(0, str(REPO / "keypatch"))
        import common  # type: ignore
        from families import cm0_speedlite  # type: ignore
        from devices import v860iiis  # type: ignore

        with tempfile.TemporaryDirectory() as td:
            fake_data = Path(td) / "user_data"
            fake_meipass = Path(td) / "_MEI_empty" / "keypatch"
            fake_meipass.mkdir(parents=True, exist_ok=True)
            rel_img = v860iiis.DEVICE["image"]
            dst_img = fake_data / rel_img
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            real_src = Path(os.environ.get("GODOX_DATA_DIR") or REPO) / rel_img
            old_env = os.environ.get("GODOX_DATA_DIR")
            old_kp_dir = cm0_speedlite._KEYPATCH_DIR
            try:
                os.environ["GODOX_DATA_DIR"] = str(fake_data)
                cm0_speedlite._KEYPATCH_DIR = str(fake_meipass)
                if real_src.is_file():
                    shutil.copy2(real_src, dst_img)
                    self.assertEqual(
                        Path(common.resolve_repo_path(rel_img, fallback_root=str(fake_meipass.parent))).resolve(),
                        dst_img.resolve(),
                    )
                    raw = dst_img.read_bytes()
                    patched, _ = v860iiis.apply(raw, 0x5A3C)
                    ver = v860iiis.verify(patched, 0x5A3C)
                    fails = [m for ok, m in ver if not ok]
                    self.assertEqual(fails, [], f"模拟打包环境 v860iiis 离线验证失败: {fails}")
                else:
                    dst_img.write_bytes(b"dummy")
                    self.assertEqual(
                        Path(common.resolve_repo_path(rel_img, fallback_root=str(fake_meipass.parent))).resolve(),
                        dst_img.resolve(),
                    )
            finally:
                cm0_speedlite._KEYPATCH_DIR = old_kp_dir
                if old_env is None:
                    os.environ.pop("GODOX_DATA_DIR", None)
                else:
                    os.environ["GODOX_DATA_DIR"] = old_env

    def test_g3_live_reprobe_blocks_downgrade_and_swap_before_erase(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        raw_payload = b"\x00\x00\x02\x20\x01\x01\x00\x08" + b"\xAB" * 2040
        v2_container = pack_g3_v2_container(raw_payload, "iT30ProC_V1.02.bin")
        fw_raw = inspect_firmware(raw_payload, filename="X3pro_S_v1.11_app.bin")
        fw_v2 = inspect_firmware(v2_container, filename="iT30ProC_V1.02.bin")

        # 场景 A：上层以为是 G3 Legacy (v2_mode=False)，实际连着 G3 V2.0 (V480S) -> 必须在擦除前中止！
        mock_v2 = MockG3HidDevice(v2_mode=True, device_id="V480S")
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_v2).flash(fw_raw, v2_mode=False)
        self.assertFalse(mock_v2.prepared, "检测到 V2.0/Legacy 冲突时绝不能发送 cmd=0x00 擦除指令！")

        # 场景 B：上层以为是 V2.0 (iT30ProC)，实际实时握手变成 Legacy -> 绝不降级擦除！
        mock_leg = MockG3HidDevice(v2_mode=False)
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_leg).flash(fw_v2, v2_mode=True, device_id="iT30ProC")
        self.assertFalse(mock_leg.prepared, "V2.0 握手丢失时绝不能降级擦除！")

        # 场景 C：上层预期 iT30ProC，实际插成了 V480C -> 必须在擦除前中止！
        mock_swap = MockG3HidDevice(v2_mode=True, device_id="V480C")
        with self.assertRaises(G3ProtocolError):
            G3Flasher(mock_swap).flash(fw_v2, v2_mode=True, device_id="iT30ProC")
        self.assertFalse(mock_swap.prepared, "检测到换机冲突时绝不能发送擦除指令！")

    def test_g3_signature_and_ack_boundaries(self):
        from flasher.proto_g3 import G3Flasher, G3ProtocolError, build_g3_block_header

        frame = build_g3_frame(0x09)
        for malformed in (frame + b"\x00", frame[1:] + b"\x00", frame[:-1], b"\x01" + frame[1:]):
            self.assertIsNone(parse_g3_response(malformed))
        for idx, count, v2 in ((-1, 1, False), (1, 1, True), (0, 4097, False), (1 << 32, 1 << 32, True)):
            with self.assertRaises(ValueError):
                build_g3_block_header(idx, count, bytes(1024), v2_mode=v2)
        header = build_g3_block_header(4095, 4096, bytes(1024), v2_mode=False)
        self.assertEqual(header[3:5], b"\xf4\xff")
        tx = MockG3HidDevice()
        f = G3Flasher(tx)
        for cmd, reply in ((0, 1), (2, 3), (4, 5), (0x14, 0x15), (0x14, 5), (8, 9)):
            with self.subTest(cmd=cmd, reply=reply):
                tx._enqueue_resp(0xA1, b"XR")
                tx._enqueue_resp(0x07 if cmd == 0 else 0x01)
                tx._enqueue_resp(reply)
                self.assertEqual(f._wait_ack("test", sent_cmd=cmd, device_id="XR", timeout_sec=0.05)[0], reply)
                self.assertFalse(tx._rx_queue)
        for cmd, early in ((0, 3), (0, 9), (2, 9)):
            tx._enqueue_resp(early)
            with self.assertRaisesRegex(G3ProtocolError, "提前"):
                f._wait_ack("test", sent_cmd=cmd, timeout_sec=0.05)
        tx._enqueue_resp(0, b"\x01")
        self.assertEqual(f._wait_ack("test", sent_cmd=0, timeout_sec=0.05)[0], 0)
        tx._enqueue_resp(0x03)
        with self.assertRaisesRegex(G3ProtocolError, "其他阶段.*0x03"):
            f._wait_ack("块", sent_cmd=8, timeout_sec=0.01)

    def test_g3_corrupt_late_or_conflicting_a1_cannot_trigger_erase(self):
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        fw = inspect_firmware(bytes(1024), filename="XR.bin")
        damaged = bytearray(build_g3_frame(G3_RESP_PROBE_V2, b"XR"))
        damaged[-1] ^= 1
        tx = MockG3HidDevice()
        with patch.object(tx, "read_report", side_effect=lambda **_: bytes(damaged) if tx.probe_count else b""):
            with self.assertRaisesRegex(TransportError, "A1"):
                probe_g3_device(tx, timeout_ms=80, retries=1)
        with patch("flasher.proto_g3.probe_g3_device", return_value=(False, "")):
            tx._enqueue_resp(G3_RESP_PROBE_V2, b"XR")
            with self.assertRaisesRegex(G3ProtocolError, "A1"):
                G3Flasher(tx).flash(fw, v2_mode=False, force=True)
        self.assertFalse(tx.prepared)
        tx = MockG3HidDevice(v2_mode=True, device_id="XR")
        replies = [b"", build_g3_frame(0xA1, b"XR"), build_g3_frame(0xA1, b"XRS")]
        with patch.object(tx, "read_report", side_effect=replies):
            with self.assertRaisesRegex(G3ProtocolError, "A1"):
                G3Flasher(tx).flash(fw, v2_mode=True, device_id="XR", force=True)
        self.assertFalse(tx.prepared)

    def test_g3_protocol_conflicts_override_force_but_same_family_name_override_remains(self):
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), "XR_V1.04.bin"), filename="XR.bin")
        dev = DeviceInfo("g3", "G3", 0x0483, 0x572B, "mock", "p", "G3")
        self.assertFalse(check_compatibility(fw, dev, force=True)["compatible"])
        dev.g3_v2, dev.g3_device_id = True, "XRS"
        self.assertFalse(check_compatibility(fw, dev, force=True, expected_g3_v2=False)["compatible"])
        self.assertFalse(check_compatibility(fw, dev)["compatible"])
        self.assertTrue(check_compatibility(fw, dev, force=True)["compatible"])
        dev.pid = 0xDF11
        self.assertFalse(check_compatibility(fw, dev, force=True)["compatible"])

    def test_missing_g3_id_is_only_cached_briefly(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb

        hid = SimpleNamespace(enumerate=lambda *_: [{"path": b"test-hid"}])
        modules = {"hid": hid, "usb": None, "usb.core": None}
        with patch.dict(sys.modules, modules), patch.object(usb, "_G3_PROBE_CACHE", {}), \
                patch.object(usb, "HidApiTransport"), patch.object(usb.time, "monotonic", return_value=0) as now, \
                patch("flasher.proto_g3.probe_g3_device", side_effect=[(True, ""), (True, "iT30ProS")]) as probe:
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "")
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "")
            now.return_value = usb._G3_NEG_CACHE_TTL + 1
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "iT30ProS")
            now.return_value *= 2
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "iT30ProS")
            self.assertEqual(probe.call_count, 2)

    def test_invalid_g3_id_is_not_normalized_into_a_match(self):
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        name = "iT30ProS_V1.07.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), name), filename=name)
        for invalid in (b"iT30ProS\xff", b"iT30\x01ProS", b"---", b"iT30?ProS", "iT30中ProS".encode()):
            with self.subTest(invalid=invalid):
                tx = MockG3HidDevice(v2_mode=True)
                reply = build_g3_frame(G3_RESP_PROBE_V2, invalid)
                with patch.object(tx, "read_report", side_effect=[b"", reply]):
                    self.assertEqual(probe_g3_device(tx), (True, ""))
                with patch.object(tx, "read_report", side_effect=[b"", reply]):
                    with self.assertRaisesRegex(G3ProtocolError, "型号 ID"):
                        G3Flasher(tx).flash(fw, v2_mode=True, force=True)
                self.assertFalse(tx.prepared)

    def test_g3_reprobe_must_get_a_fresh_device_id_before_erase(self) -> None:
        from flasher.proto_g3 import G3Flasher, G3ProtocolError

        embedded = "iT30ProSiT30SV480S_V1.07.bin"
        fw = inspect_firmware(pack_g3_v2_container(bytes(64), embedded), filename="iT30ProS_V1.07.bin")
        unnamed = DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", "mock://g3", "G3 V2", g3_v2=True)
        for force in (False, True):
            self.assertFalse(check_compatibility(fw, unnamed, force=force)["compatible"])
            tx = MockG3HidDevice(v2_mode=True, device_id="")
            with self.assertRaisesRegex(G3ProtocolError, "型号 ID"):
                G3Flasher(tx).flash(fw, v2_mode=True, force=force)
            self.assertFalse(tx.prepared)
        # 上一次扫描遗留了正确的 A1，但新连接的设备型号不同，或新的 A1 没有型号。
        for actual, stale in (("V480S", True), ("", False)):
            with self.subTest(actual=actual, stale=stale):
                tx = MockG3HidDevice(v2_mode=True, device_id=actual)
                if stale:
                    tx._enqueue_resp(G3_RESP_PROBE_V2, b"iT30ProS\x00")
                with self.assertRaises(G3ProtocolError):
                    G3Flasher(tx).flash(fw, v2_mode=True, device_id="iT30ProS")
                self.assertGreaterEqual(tx.probe_count, 2)
                self.assertFalse(tx.prepared)

        # 同一台设备连续两次探测，第二次不能把第一轮多出来的回包当成新结果。
        tx = MockG3HidDevice(v2_mode=True, device_id="iT30ProS")
        self.assertEqual(probe_g3_device(tx), (True, "iT30ProS"))
        self.assertEqual(probe_g3_device(tx), (True, "iT30ProS"))
        self.assertEqual(tx.probe_count, 4)

        with patch.object(tx, "read_report", return_value=build_g3_frame(G3_RESP_PROBE_V2, b"iT30ProS")):
            with self.assertRaises(TransportError):
                probe_g3_device(tx)
        self.assertEqual(tx.probe_count, 4)

    def test_g2_flash_layout_overflow_and_partial_bootloader_overlap_blocked(self) -> None:
        from flasher.proto_g2 import G2ProtocolError, validate_g2_range_against_sectors

        xpro_sectors = parse_dfuse_memory_layout("@Internal Flash  /0x08000000/12*001Ka,52*001Kg")
        # 1) 合法区间 0x08003000..0x0800FFFF (52KB) -> 通过
        hits = validate_g2_range_against_sectors(xpro_sectors, 0x08003000, 52 * 1024)
        self.assertEqual(len(hits), 52)
        # 2) 越界溢出（如 68KB AD600Pro 试图刷入 64KB XPro-C）-> 必须硬阻断！
        with self.assertRaises(G2ProtocolError):
            validate_g2_range_against_sectors(xpro_sectors, 0x08003000, 68100)
        # 3) 部分跨过只读 Bootloader 区 (0x08002800..0x08004000) -> 必须硬阻断！
        with self.assertRaises(G2ProtocolError):
            validate_g2_range_against_sectors(xpro_sectors, 0x08002800, 6144)


class TestWindowsUsbDetection(unittest.TestCase):
    """模拟 SetupAPI 设备实例、驱动服务名与 USB 接口重排。"""

    def setUp(self):
        usb = self.usb = _windows_usb()
        self.nodes = {}
        self.paths = {}
        self.native_paths = {}
        self.pdos = {}
        usb._setupapi.SetupDiGetClassDevsW.return_value = 1
        usb._kernel32.CreateFileW.return_value = usb.INVALID_HANDLE_VALUE

        def get_node(_handle, index, node):
            if index >= len(self.nodes):
                return False
            node._obj.DevInst = list(self.nodes)[index]
            return True

        def interfaces(guid, *, instance=None):
            if guid is usb.GUID_DEVINTERFACE_USB_DEVICE:
                return [(p, "", "") for p in self.paths.get(instance, [])]
            if guid is usb.GUID_DEVINTERFACE_LIBUSB0 or guid is usb.GUID_DEVINTERFACE_STTUB30:
                return [(p, "", "") for p in self.native_paths.get(instance, [])]
            return []

        def read_property(_, node, prop):
            if prop == usb.SPDRP_SERVICE:
                return self.nodes[node.DevInst][1]
            if prop == 0x0E:  # SPDRP_PHYSICAL_DEVICE_OBJECT_NAME
                return self.pdos.get(node.DevInst, "")
            return ""

        usb._setupapi.SetupDiEnumDeviceInfo.side_effect = get_node
        usb._get_dev_reg_multi_str = lambda _, node, prop: [self.nodes[node.DevInst][0]]
        usb._get_dev_reg_str = read_property
        usb._enum_interface_paths = interfaces
        usb._get_winusb_interface_guids = lambda *_: []

    def _libusb_driver(self):
        """只模拟驱动边界，按 libusb-win32 driver_api.h 的常量和请求布局核对。"""
        usb = self.usb
        self.nodes[1] = ("USB\\VID_03EB&PID_2FEA", "libusb0")
        self.pdos[1] = r"\Device\USBPDO-12"
        self.slot = r"\\.\libusb0-0003"
        self.pdo = self.pdos[1]
        self.serial = "G1-A"
        self.pid = 0x2FEA
        self.writes = []
        self.descriptors = []

        def open_path(path, *_):
            return 7 if path == self.slot else usb.INVALID_HANDLE_VALUE

        def ioctl(handle, code, req, size, out, length, returned, ov):
            self.assertEqual((handle, size, ov), (7, 24, None))
            timeout, a, b, c, d, e = struct.unpack("<6I", req.raw)
            self.assertGreater(timeout, 0)
            if code == 0x222024:  # GET_DESCRIPTOR(type, index, language_id, recipient)
                self.assertEqual((d, e), (0, 0))
                self.descriptors.append((a, b, c))
                if a == 1:
                    self.assertEqual((b, c, length), (0, 0, 18))
                    raw = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0200, 0, 0, 0, 64,
                                      0x03EB, self.pid, 0x100, 0, 0, 6 if self.serial else 0, 1)
                elif (a, b, c) == (3, 0, 0):
                    raw = bytes([4, 3, 4, 8])
                else:
                    self.assertEqual((a, b, c), (3, 6, 0x0804))
                    text = self.serial.encode("utf-16-le")
                    raw = bytes([len(text) + 2, 3]) + text
            elif code == 0x222400:  # GET_DEVICE_PROPERTY(DevicePropertyPhysicalDeviceObjectName)
                self.assertEqual((a, b, c, d, e), (11, 0, 0, 0, 0))
                if not self.pdo:
                    return False
                raw = (self.pdo + "\x00").encode("utf-16-le")
            else:
                self.assertIn(code, (0x222004, 0x222054, 0x222058))
                self.assertEqual((b, c, d, e, out, length), (0, 0, 0, 0, None, 0))
                self.writes.append((code, a))
                return True
            self.assertLessEqual(len(raw), length)
            ctypes.memmove(out, raw, len(raw))
            returned._obj.value = len(raw)
            return True

        usb._kernel32.CreateFileW.side_effect = open_path
        usb._kernel32.DeviceIoControl.side_effect = ioctl

    def test_libusb0_real_descriptor_claim_release_and_pid_swap(self):
        usb = self.usb
        self._libusb_driver()
        self.assertEqual(usb._libusb0_vid_pid(7), (0x03EB, 0x2FEA))
        dev, = usb.scan_devices()
        self.assertEqual((dev.backend, dev.path, dev.serial_number), ("libusb0", self.slot, "G1-A"))
        self.assertFalse(self.writes)
        self.descriptors.clear()
        with usb.open_device_transport(dev):
            self.assertEqual(self.descriptors, [(1, 0, 0), (3, 0, 0), (3, 6, 0x0804)])
            self.assertEqual(self.writes, [(0x222004, 1), (0x222054, 0)])
        self.assertEqual(self.writes[-1], (0x222058, 0))
        self.writes.clear()
        self.pid = 0x2FED
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(dev)
        self.assertFalse(self.writes)
        usb._kernel32.CloseHandle.assert_called_with(7)

    def test_libusb0_same_pid_slot_reuse_requires_instance_pdo_and_serial(self):
        usb = self.usb
        self._libusb_driver()
        original, = usb.scan_devices()
        self.nodes[2] = self.nodes.pop(1)
        self.pdos[2] = self.pdos.pop(1)
        replaced, = usb.scan_devices()
        self.assertNotEqual(original.id, replaced.id)
        self.assertNotEqual(original.hardware_key, replaced.hardware_key)
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(original)
        self.serial = "G1-B"
        with self.assertRaisesRegex(usb.TransportError, "序列号"):
            usb.open_device_transport(replaced)
        new_serial, = usb.scan_devices()
        self.assertNotEqual(replaced.id, new_serial.id)
        self.pdo = r"\Device\USBPDO-23"
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(new_serial)
        for pdo in (r"\Device\USBPDO-23", ""):
            self.pdo = pdo
            self.assertEqual(usb.scan_devices()[0].backend, "none")
        self.pdo = self.pdos.pop(2)
        self.assertEqual(usb.scan_devices()[0].backend, "none")
        self.assertFalse(self.writes)

    def test_libusb0_named_interface_without_serial_is_bound_to_instance(self):
        usb = self.usb
        self._libusb_driver()
        self.slot = "usb#vid_03eb&pid_2fea#named"
        self.native_paths[1] = [self.slot]
        self.serial = ""
        self.pdos.clear()
        dev, = usb.scan_devices()
        self.assertEqual((dev.backend, dev.path, dev.serial_number), ("libusb0", self.slot, ""))
        self.assertFalse(self.writes)
        self.nodes[2] = self.nodes.pop(1)
        self.native_paths[2] = self.native_paths.pop(1)
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(dev)
        self.assertFalse(self.writes)
        live, = usb.scan_devices()
        self.assertNotEqual(live.id, dev.id)
        with usb.open_device_transport(live):
            pass
        self.assertEqual(self.writes, [(0x222004, 1), (0x222054, 0), (0x222058, 0)])

    def test_libusb0_instance_change_during_open_prevents_configuration(self):
        usb = self.usb
        self._libusb_driver()
        self.serial = ""
        dev, = usb.scan_devices()
        old_open = usb._kernel32.CreateFileW.side_effect

        def swap_during_open(*args):
            self.nodes[2] = self.nodes.pop(1)
            self.pdos[2] = self.pdos.pop(1)
            return old_open(*args)

        usb._kernel32.CreateFileW.side_effect = swap_during_open
        usb._kernel32.CloseHandle.reset_mock()
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(dev)
        self.assertFalse(self.writes)
        usb._kernel32.CloseHandle.assert_called_once_with(7)

    def test_unknown_service_fallback_validates_path_and_closes_probe(self):
        usb = self.usb
        self.nodes[1] = ("USB\\VID_03EB&PID_2FEA", "vendor-dfu")
        self.nodes[2] = ("USB\\VID_0483&PID_DF11", "")
        self.nodes[3] = ("USB\\VID_0483&PID_DF11", "unknown")
        self.paths[2] = ["usb#vid_0483&pid_572b#hid", "usb#vid_0483&pid_df11#busy", "usb#vid_0483&pid_df11#ok"]
        self.paths[3] = ["usb#vid_0483&pid_df11#denied"]
        probe = mock.MagicMock()
        usb.WinUsbControlTransport = mock.Mock(side_effect=[usb.TransportError("busy"), probe, OSError("denied")])
        devices = usb.scan_devices(probe_g3=False)
        self.assertEqual([d.backend for d in devices], ["none", "winusb", "none"])
        self.assertEqual(devices[1].path, self.paths[2][-1])
        self.assertEqual(devices[2].driver_status, "missing_driver")
        self.assertEqual(usb.WinUsbControlTransport.call_count, 3)
        probe.__exit__.assert_called_once()
        probe.control_out.assert_not_called()
        usb._kernel32.CreateFileW.assert_not_called()

    def test_same_pid_different_instances_never_fall_back_to_first_numeric_slot(self):
        usb = self.usb
        for number in (2, 1):
            self.nodes[number] = ("USB\\VID_03EB&PID_2FED", "other")
            self.paths[number] = [f"usb#vid_03eb&pid_2fed#{number}"]
            self.pdos[number] = f"\\Device\\USBPDO-{number}"
        usb.WinUsbControlTransport = mock.MagicMock()
        tx = usb.WinUsbControlTransport.return_value.__enter__.return_value
        tx.control_in.return_value = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x200, 0, 0, 0, 64,
                                                0x03EB, 0x2FED, 0, 0, 0, 0, 1)
        first = usb.scan_devices(probe_g3=False)
        self.nodes = dict(reversed(list(self.nodes.items())))
        second = usb.scan_devices(probe_g3=False)
        self.assertEqual([d.path for d in first], [self.paths[2][0], self.paths[1][0]])
        self.assertEqual([d.id for d in first], [d.id for d in reversed(second)])
        self.assertNotEqual(first[0].id, first[1].id)
        usb._kernel32.CreateFileW.assert_not_called()

    def test_winusb_prefers_the_matching_path_service_then_read_only_st_fallback(self):
        usb = self.usb
        self.nodes[1] = ("USB\\VID_0483&PID_DF11", "winusb")
        prefix = "usb#vid_0483&pid_df11#"
        self.native_paths[1] = [prefix + "st"]
        interfaces = usb._enum_interface_paths

        def paths(guid, *, instance=None):
            if guid is usb.GUID_DEVINTERFACE_USB_DEVICE:
                return [(prefix + "unknown", "", ""), (prefix + "win", "WinUSB", "")]
            return interfaces(guid, instance=instance)

        usb._enum_interface_paths = paths
        usb.WinUsbControlTransport = mock.Mock(side_effect=usb.TransportError("不可用"))
        usb._kernel32.CreateFileW.return_value = 11
        usb._kernel32.CreateEventW.return_value = 12
        raw = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0200, 0, 0, 0, 64, 0x0483, 0xDF11, 0, 0, 0, 0, 1)
        hw = MockG2Stm32DfuSeDevice()
        cfg = hw.control_in(0x80, 6, 0x0200, 0, 512)
        layout = hw.layout_str.encode("utf-16-le")
        descriptors = {0x222008: raw, 0x222004: cfg, 0x22200C: bytes([len(layout) + 2, 3]) + layout}

        def ioctl(_handle, code, _req, _size, out, length, count, _ov):
            self.assertIn(code, descriptors, "扫描不能发送设置超时、选择接口或 DFU 写命令")
            data = descriptors[code][:length]
            ctypes.memmove(out, data, len(data))
            count._obj.value = len(data)
            return True

        usb._kernel32.DeviceIoControl.side_effect = ioctl
        dev, = usb.scan_devices()
        self.assertEqual(usb.WinUsbControlTransport.call_args_list[0].args[0], prefix + "win")
        self.assertEqual((dev.backend, dev.path, dev.flash_layout), ("sttub30", prefix + "st", hw.layout_str))
        self.assertEqual(usb._kernel32.CloseHandle.call_count, 2)

    def test_winusb_prefers_known_service_and_falls_back_on_bad_metadata(self):
        usb = self.usb
        self.nodes[1] = ("USB\\VID_0483&PID_DF11", "WinUSB")
        prefix = "usb#vid_0483&pid_df11#"
        self.native_paths[1] = [prefix + "old-st-guid"]
        self.paths[1] = [prefix + suffix for suffix in ("busy", "other-interface", "dfu")]
        bad, good = MockG2Stm32DfuSeDevice(), MockG2Stm32DfuSeDevice()
        descriptor = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0200, 0, 0, 0, 64, 0x0483, 0xDF11, 0, 0, 0, 0, 1)
        for tx in (bad, good):
            read = tx.control_in
            tx.control_in = lambda *a, read=read, **kw: descriptor if a[2] == 0x0100 else read(*a, **kw)
            tx.control_out = mock.Mock(side_effect=AssertionError("扫描不允许改变设备状态"))
            tx.close = mock.Mock()
        bad.layout_str = "@Invalid"
        usb.WinStTub30Transport = mock.Mock(side_effect=AssertionError("不能先打开旧驱动"))
        usb.WinUsbControlTransport = mock.Mock(side_effect=[usb.TransportError("busy"), bad, good])
        dev, = usb.scan_devices()
        self.assertEqual((dev.backend, dev.path, dev.driver_status), ("winusb", self.paths[1][-1], "ready"))
        self.assertEqual(dev.flash_layout, good.layout_str)
        self.assertEqual([call.args[0] for call in usb.WinUsbControlTransport.call_args_list], self.paths[1])
        for tx in (bad, good):
            tx.close.assert_called_once()
            tx.control_out.assert_not_called()

    def test_winusb_only_uses_the_interface_with_the_dfu_class_and_number(self):
        usb = self.usb
        self.nodes[1] = ("USB\\VID_0483&PID_DF11", "WinUSB")
        self.paths[1] = [f"usb#vid_0483&pid_df11#{name}" for name in ("vendor", "other", "dfu")]
        usb._kernel32.CreateFileW.side_effect = [11, 12, 13]
        dll = usb._get_winusb()

        def initialize(handle, ptr):
            ptr._obj.value = handle
            return True

        def query(iface, alt, out):
            self.assertEqual(alt, 0)
            raw = bytes([9, 4, int(iface.value == 12), 0, 0, 0xFF if iface.value == 11 else 0xFE, 1, 2, 4])
            ctypes.memmove(out, raw, len(raw))
            return True

        dll.WinUsb_Initialize.side_effect = initialize
        dll.WinUsb_QueryInterfaceSettings.side_effect = query
        dev, = usb.scan_devices(probe_g3=False)
        self.assertEqual(dev.path, self.paths[1][2])
        self.assertEqual(dll.WinUsb_Free.call_count, 3)
        self.assertEqual(usb._kernel32.CloseHandle.call_count, 3)
        dll.WinUsb_ControlTransfer.assert_not_called()

    def test_winusb_rejects_previous_alt_setting_and_releases_handles(self):
        usb = self.usb
        usb._kernel32.CreateFileW.return_value = 11
        dll = usb._get_winusb()

        def initialize(_handle, ptr):
            ptr._obj.value = 12
            return True

        def get_alt(_iface, ptr):
            ptr._obj.value = 1
            return True

        dll.WinUsb_Initialize.side_effect = initialize
        dll.WinUsb_GetCurrentAlternateSetting.side_effect = get_alt
        with self.assertRaisesRegex(usb.TransportError, "AltSetting 0"):
            usb.WinUsbControlTransport("usb#vid_0483&pid_df11#unit")
        dll.WinUsb_ControlTransfer.assert_not_called()
        dll.WinUsb_Free.assert_called_once()
        usb._kernel32.CloseHandle.assert_called_once_with(11)

    def test_changed_g2_serial_and_failed_forced_refresh_invalidate_cached_identity(self):
        usb = self.usb
        self.nodes[1] = ("USB\\VID_0483&PID_DF11", "WinUSB")
        self.paths[1] = ["usb#vid_0483&pid_df11#unit"]
        tx = MockG2Stm32DfuSeDevice()
        serial = "unit-a"
        desc = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0200, 0, 0, 0, 64, 0x0483, 0xDF11, 0, 1, 5, 6, 1)
        old_control_in = tx.control_in
        tx.control_in = lambda *a, **kw: desc if a[2] == 0x0100 else old_control_in(*a, **kw)
        tx.get_string_descriptor = lambda idx: {4: tx.layout_str, 5: "STM32", 6: serial}[idx]
        tx.close = mock.Mock()
        usb.WinUsbControlTransport = mock.Mock(return_value=tx)
        first = usb.scan_devices()[0]
        self.assertEqual(first.serial_number, serial)
        self.assertEqual(first.flash_layout, tx.layout_str)
        serial = "unit-b"
        with self.assertRaisesRegex(usb.TransportError, "重新扫描"):
            usb.open_device_transport(first)
        self.assertEqual(tx.close.call_count, 2)
        second = usb.scan_devices()[0]
        self.assertNotEqual(first.id, second.id)
        usb.WinUsbControlTransport.side_effect = usb.TransportError("disconnected")
        self.assertEqual(usb.scan_devices(force_probe=True)[0].driver_status, "error")
        usb.WinUsbControlTransport.side_effect = None
        serial = "unit-c"
        self.assertEqual(usb.scan_devices()[0].serial_number, serial)


class TestUsbReliability(unittest.TestCase):
    """使用合成数据注入故障，CI 无需原版固件或 USB 设备。"""

    @staticmethod
    def target(proto):
        from flasher.firmware_probe import FirmwareInfo

        data = bytes(range(256)) * 16
        if proto == "G3":
            name = "iT30ProC_V1.02.bin"
            fw = inspect_firmware(pack_g3_v2_container(data, name), filename=name)
            return fw, DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "p", "G3",
                                  g3_v2=True, g3_device_id="iT30ProC")
        fmt, vid, pid = ("G1_FRI", 0x03EB, 0x2FEA) if proto == "G1" else ("G2_DFU", 0x0483, 0xDF11)
        fw = FirmwareInfo(proto, fmt, "test", len(data), len(data), "", "", payload=data)
        if proto == "G2":
            element = {"address": 0x08004000, "size": len(data), "data": data}
            fw.g2_targets = [{"alt_setting": 0, "elements": [element]}]
        return fw, DeviceInfo(f"{proto}:0", proto, vid, pid, "mock", "p", proto)

    def test_complete_with_synthetic_payload(self):
        for proto, tx in (("G1", MockG1XmegaDevice()), ("G2", MockG2Stm32DfuSeDevice()),
                          ("G3", MockG3HidDevice(v2_mode=True, device_id="iT30ProC"))):
            with self.subTest(proto=proto):
                fw, dev = self.target(proto)
                result = flash_firmware(fw, dev, transport=tx, verify=True)
                self.assertEqual(result["bytes_written"], fw.payload_size)

    def test_scan_id_survives_reordering_but_not_replacement(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb
        from flasher.godox_flash import _pick_device

        a = SimpleNamespace(bus=1, address=2, serial_number="a")
        b = SimpleNamespace(bus=1, address=3, serial_number="b")
        devices = [a, b]
        core = mock.Mock()
        core.find.side_effect = lambda **kw: devices if kw["idProduct"] == usb.G2_PID else []
        modules = {"hid": None, "usb": SimpleNamespace(core=core), "usb.core": core}
        with mock.patch.dict(sys.modules, modules), mock.patch.object(usb, "_get_pyusb_backend", return_value=None):
            selected = usb._scan_posix_devices()[1].id
            devices.reverse()
            self.assertEqual(_pick_device(usb._scan_posix_devices(), selected, "G2").serial_number, "b")
            b.serial_number = "replacement"
            with self.assertRaises(RuntimeError):
                _pick_device(usb._scan_posix_devices(), selected, "G2")

    def test_posix_same_path_replacement_force_failure_and_replug(self):
        from flasher import usb_transport as usb

        rows = [{"path": b"hid-A", "serial_number": "unit-a"}]
        modules = {"hid": SimpleNamespace(enumerate=lambda *_: rows), "usb": None, "usb.core": None}
        replies = [(True, "XR"), (True, "XRS"), OSError("disconnected"), (True, "V480C"), (True, "V480S")]
        with patch.dict(sys.modules, modules), patch.object(usb, "_G3_PROBE_CACHE", {}), \
                patch.object(usb, "HidApiTransport"), patch("flasher.proto_g3.probe_g3_device", side_effect=replies) as probe:
            a = usb._scan_posix_devices()[0]
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "XR")
            rows[0]["serial_number"] = "unit-b"
            b = usb._scan_posix_devices()[0]
            self.assertEqual((b.serial_number, b.g3_device_id), ("unit-b", "XRS"))
            self.assertNotEqual(a.id, b.id)
            self.assertNotEqual(a.hardware_key, b.hardware_key)
            failed = usb._scan_posix_devices(force_probe=True)[0]
            self.assertEqual(failed.driver_status, "error")
            self.assertNotIn("Legacy", failed.description)
            self.assertEqual(usb._scan_posix_devices()[0].g3_device_id, "V480C")
            rows.clear()
            self.assertEqual(usb._scan_posix_devices(), [])
            rows.extend([{"path": b"hid-A", "serial_number": "unit-b"}, {"path": b""},
                         {"path": b"other", "vendor_id": 0x1234, "product_id": 0x572B}])
            devices = usb._scan_posix_devices()
            self.assertEqual([d.g3_device_id for d in devices], ["V480S"])
            self.assertEqual(probe.call_count, 5)
            rows.append({"path": b"hid-A", "serial_number": "unit-c"})
            diagnostics = []
            self.assertFalse(usb._scan_posix_devices(diagnostics=diagnostics))
            self.assertIn("不同设备身份", diagnostics[0])
            self.assertFalse(usb._G3_PROBE_CACHE)

    def test_posix_hid_usage_collections_share_one_physical_probe(self):
        from flasher import usb_transport as usb

        rows = [{"path": b"/dev/hidraw2", "serial_number": "unit", "usage_page": 0xFF00, "usage": 1},
                {"path": b"/dev/hidraw2", "serial_number": "unit", "usage_page": 0xFF01, "usage": 2}]
        modules = {"hid": SimpleNamespace(enumerate=lambda *_: rows), "usb": None, "usb.core": None}
        tx = MockG3HidDevice(v2_mode=True, device_id="XR")
        with patch.dict(sys.modules, modules), patch.object(usb, "_G3_PROBE_CACHE", {}), \
                patch.object(usb, "HidApiTransport", return_value=tx) as opened:
            found, = usb._scan_posix_devices()
            self.assertEqual((found.path, found.serial_number, found.g3_device_id), ("/dev/hidraw2", "unit", "XR"))
            rows.reverse()
            self.assertEqual(usb._scan_posix_devices()[0].id, found.id)
            opened.assert_called_once()
            rows[0]["serial_number"] = "other"
            self.assertEqual(usb._scan_posix_devices(), [])
            self.assertFalse(usb._G3_PROBE_CACHE)

    def test_g3_selection_tracks_live_generation_and_model_without_serial(self):
        from flasher import usb_transport as usb
        from flasher.godox_flash import _pick_device

        win = _windows_usb()
        path = r"\\?\hid#vid_0483&pid_572b#same"
        win._enum_interface_paths = lambda *_: [(path, "HidUsb", "G3")]
        win._setupapi.SetupDiGetClassDevsW.return_value = 0
        win._read_win_hid_metadata = lambda _: ("", "", "", 0)
        modules = {"hid": SimpleNamespace(enumerate=lambda *_: [{"path": path.encode()}]),
                   "usb": None, "usb.core": None}
        for mod, scan, backend in ((usb, usb._scan_posix_devices, "HidApiTransport"),
                                   (win, win._scan_windows_devices, "WinHidTransport")):
            tx = MockG3HidDevice(v2_mode=True, device_id="XR")
            tx._handle = 7
            with self.subTest(backend=backend), patch.dict(sys.modules, modules), \
                    patch.object(mod, "_G3_PROBE_CACHE", {}), patch.object(mod, backend, return_value=tx):
                unprobed, = scan(probe_g3=False)
                original, = scan()
                self.assertEqual(original.g3_device_id, "XR")
                self.assertEqual(scan(force_probe=True)[0].id, original.id)
                tx.device_id = "XRS"
                other_model, = scan(force_probe=True)
                tx.v2_mode = False
                legacy, = scan(force_probe=True)
                self.assertFalse(legacy.g3_v2)
                snapshots = (unprobed, original, other_model, legacy)
                self.assertEqual(len({d.id for d in snapshots}), 4)
                self.assertEqual(len({d.hardware_key for d in snapshots}), 4)
                for replacement in (other_model, legacy):
                    with self.assertRaises(RuntimeError):
                        _pick_device([replacement], original.id, "G3")

                # 日志回调期间刷新设备对象，当前任务仍须用最初选中的 V2 复核。
                def refresh(_):
                    original.g3_v2, original.g3_device_id = False, ""

                fw = inspect_firmware(bytes(1024), filename="XR.bin")
                with self.assertRaisesRegex(RuntimeError, "拒绝降级"):
                    flash_firmware(fw, original, transport=tx, force=True, log_cb=refresh)
                self.assertFalse(original.g3_v2)
                # 上层误把新探测结果覆写到旧选择对象，也不能按 Legacy 启动下一次刷写。
                with self.assertRaisesRegex(RuntimeError, "重新扫描"):
                    flash_firmware(fw, original, transport=tx, force=True)
                self.assertFalse(tx.prepared)

    def test_pyusb_read_only_layout_survives_other_pid_failure_and_rechecks_at_open(self):
        from flasher import usb_transport as usb

        interface = SimpleNamespace(bInterfaceClass=0xFE, bInterfaceSubClass=1, bInterfaceProtocol=2, iInterface=4)
        dev = SimpleNamespace(bus=2, address=3, serial_number="A", get_active_configuration=lambda: {(0, 0): interface})
        layout = "@Internal Flash /0x08000000/12*001Ka,52*001Kg"
        core, util = mock.Mock(), mock.Mock()
        core.find.side_effect = [OSError("removed"), [], [dev]]
        util.get_string.return_value = layout
        modules = {"hid": None, "usb": SimpleNamespace(core=core, util=util), "usb.core": core, "usb.util": util}
        warnings = []
        with patch.dict(sys.modules, modules), patch.object(usb, "_get_pyusb_backend", return_value=None):
            scanned, = usb._scan_posix_devices(diagnostics=warnings)
            self.assertEqual(scanned.flash_layout, layout)
            self.assertTrue(any("removed" in message for message in warnings))
            util.claim_interface.assert_not_called()
            tx = MockG2Stm32DfuSeDevice()
            with patch.object(usb, "PyUsbControlTransport", return_value=tx), patch.object(tx, "close") as close:
                with self.assertRaisesRegex(TransportError, "分区表已变化"):
                    usb.open_device_transport(scanned)
                close.assert_called_once()
                self.assertFalse(tx.erased_sectors)

    def test_hid_open_rechecks_same_handle_serial_and_releases_failed_claim(self):
        from flasher import usb_transport as usb

        for style in ("cython", "pyhidapi"):
            handle = mock.Mock(serial_number="replaced")
            handle.get_serial_number_string.return_value = "replaced"
            constructor = mock.Mock(return_value=handle)
            hid = SimpleNamespace(**{"device" if style == "cython" else "Device": constructor})
            dev = DeviceInfo("d", "G3", 0x0483, 0x572B, "hidapi", "selected", "G3", serial_number="original")
            with self.subTest(style=style), patch.dict(sys.modules, {"hid": hid}), \
                    patch.object(usb, "_G3_PROBE_CACHE", {dev.path: object()}):
                with self.assertRaisesRegex(TransportError, "序列号"):
                    usb.open_device_transport(dev)
                self.assertNotIn(dev.path, usb._G3_PROBE_CACHE)
                handle.write.assert_not_called()
                handle.close.assert_called_once()
                handle.get_serial_number_string.return_value = handle.serial_number = "original"
                with usb.open_device_transport(dev):
                    pass
                self.assertEqual(handle.close.call_count, 2)

    def test_transport_factory_rejects_crossed_protocol_endpoint_and_driver(self):
        from flasher import usb_transport as usb

        for protocol, pid, driver in (("G2", 0x572B, "pyusb"), ("G2", 0xDF11, "hidapi"), ("G3", 0x572B, "pyusb")):
            dev = DeviceInfo("d", protocol, 0x0483, pid, driver, "p", "test")
            with self.assertRaisesRegex(TransportError, "不匹配"):
                usb.open_device_transport(dev)

    def test_pyusb_reopens_selected_device_only(self):
        from types import SimpleNamespace
        from flasher import usb_transport as usb

        first = mock.Mock(bus=2, address=3, serial_number="a")
        second = mock.Mock(bus=2, address=4, serial_number="b")
        second.is_kernel_driver_active.return_value = False
        core, util = mock.Mock(), mock.Mock()
        modules = {"usb": SimpleNamespace(core=core, util=util), "usb.core": core, "usb.util": util}
        dev = DeviceInfo("g2:1", "G2", 0x0483, 0xDF11, "pyusb", "bus2:addr4", "G2", serial_number="b")
        with mock.patch.dict(sys.modules, modules), mock.patch.object(usb, "_get_pyusb_backend", return_value=None):
            core.find.return_value = [first, second]
            with usb.open_device_transport(dev):
                util.claim_interface.assert_called_once_with(second, 0)
            util.release_interface.assert_called_once_with(second, 0)
            for candidates in ([first], [mock.Mock(bus=2, address=4, serial_number="c")], [second, second]):
                core.find.return_value = candidates
                with self.assertRaises(TransportError):
                    usb.open_device_transport(dev)
            self.assertEqual(util.claim_interface.call_count, 1)
            core.find.return_value = [second]
            util.claim_interface.side_effect = OSError("busy")
            second.is_kernel_driver_active.return_value = True
            with self.assertRaisesRegex(TransportError, "busy"):
                usb.open_device_transport(dev)
            second.attach_kernel_driver.assert_called_once_with(0)

    def test_pyusb_reused_configuration_must_have_internal_flash_selected(self):
        from flasher import usb_transport as usb

        dev, core, util = mock.Mock(), mock.Mock(), mock.Mock()
        dev.is_kernel_driver_active.return_value = False
        dev.set_configuration.side_effect = OSError("already configured")
        dev.ctrl_transfer.return_value = b"\x01"
        core.find.return_value = [dev]
        modules = {"usb": SimpleNamespace(core=core, util=util), "usb.core": core, "usb.util": util}
        with patch.dict(sys.modules, modules), patch.object(usb, "_get_pyusb_backend", return_value=None):
            with self.assertRaisesRegex(TransportError, "AltSetting 0"):
                usb.PyUsbControlTransport(usb.G2_VID, usb.G2_PID)
            dev.ctrl_transfer.assert_called_once_with(0x81, 0x0A, 0, 0, 1, timeout=1500)
            util.release_interface.assert_called_once_with(dev, 0)
            util.dispose_resources.assert_called_once_with(dev)
            dev.ctrl_transfer.return_value = b"\x00"
            with usb.PyUsbControlTransport(usb.G2_VID, usb.G2_PID):
                pass

    def test_missing_posix_drivers_reported_separately(self):
        from flasher.usb_transport import _scan_posix_devices

        warnings = []
        with mock.patch.dict(sys.modules, {"hid": None, "usb": None, "usb.core": None}):
            self.assertEqual(_scan_posix_devices(diagnostics=warnings), [])
        self.assertIn("hidapi", warnings[0])
        self.assertIn("libusb", warnings[1])

    def test_open_error_reports_zero_bytes(self):
        history = []
        with mock.patch("flasher.engine.open_device_transport", side_effect=TransportError("busy")):
            with self.assertRaisesRegex(TransportError, "busy"):
                flash_firmware(*self.target("G1"), progress_cb=history.append)
        self.assertEqual(history[-1].failed_stage, "open")
        self.assertEqual(history[-1].done_bytes, 0)

    def test_g1_waits_for_idle_and_bounds_busy(self):
        from flasher.proto_g1 import G1Flasher, G1ProtocolError

        flasher = G1Flasher(MockG1XmegaDevice())
        with mock.patch.object(flasher, "get_status", side_effect=[(0, 0, 4), (0, 1, 4), (0, 0, 5)]) as status:
            flasher._wait_dnload_done("写入")
            self.assertEqual(status.call_count, 3)
        with mock.patch.object(flasher, "get_status", return_value=(0, 60000, 4)):
            with self.assertRaisesRegex(G1ProtocolError, "超时"):
                flasher._wait_dnload_done("写入", timeout_sec=0.02)
            with self.assertRaisesRegex(G1ProtocolError, "超时"):
                flasher.erase_chip(timeout_sec=0.02)

    def test_g1_waits_for_memory_and_page_selection(self):
        from flasher.proto_g1 import G1Flasher

        flasher = G1Flasher(MockG1XmegaDevice())
        for select in (flasher.select_memory_unit, flasher.select_page):
            with mock.patch.object(flasher, "get_status", side_effect=[(0, 1, 4), (0, 0, 5)]) as status:
                select(0)
                self.assertEqual(status.call_count, 2)

    def test_g1_sync_busy_and_reconnect_only_poll_status(self):
        from flasher.proto_g1 import G1Flasher, G1ProtocolError

        f = G1Flasher(MockG1XmegaDevice())
        for erasing in (False, True):
            for ready in (2, 5):
                seq = [(0, 1, 3), (9 if erasing else 0, 1, 4), (0, 1, ready)]
                with self.subTest(erasing=erasing, ready=ready), patch.object(f, "get_status", side_effect=seq) as poll, \
                        patch.object(f, "dnload") as send, patch("flasher.proto_g1.time.sleep"):
                    if erasing:
                        f.erase_chip()
                        send.assert_called_once()
                    else:
                        f._wait_dnload_done("写入")
                        send.assert_not_called()
                    self.assertEqual(poll.call_count, 3)
        with patch.object(f, "get_status", side_effect=[(0, 0, 3), (9, 0, 4), (0, 0, 2), (0, 0, 2)]), \
                patch.object(f, "abort") as abort, patch.object(f, "clr_status") as clear:
            f.make_idle()
            abort.assert_not_called()
            clear.assert_not_called()
        for status, state, erasing in ((9, 3, False), (3, 4, True), (9, 5, True), (0, 10, False)):
            with self.subTest(status=status, state=state, erasing=erasing), \
                    patch.object(f, "get_status", return_value=(status, 0, state)) as poll:
                with self.assertRaisesRegex(G1ProtocolError, f"bStatus={status}, bState={state}"):
                    f._wait_dnload_done("擦除" if erasing else "写入", erasing=erasing)
                poll.assert_called_once()
        with patch.object(f, "get_status", return_value=(0, 60000, 3)) as poll:
            with self.assertRaisesRegex(G1ProtocolError, "超时"):
                f.erase_chip(timeout_sec=0.01)
            poll.assert_called_once()

    def test_dfu_deadline_prevents_repoll_before_the_clock_ticks(self):
        from flasher import proto_g1, proto_g2

        for module, flasher, error, options in (
            (proto_g1, proto_g1.G1Flasher(MockG1XmegaDevice()), proto_g1.G1ProtocolError,
             {"erasing": True, "poll_sleep": 0.01}),
            (proto_g2, proto_g2.G2Flasher(MockG2Stm32DfuSeDevice()), proto_g2.G2ProtocolError, {}),
        ):
            for reply in ((0, 60000, 3), (0, 10, 4), TransportError("busy")):
                # A 10 ms sleep can finish before Windows advances a coarse monotonic clock.
                clock = SimpleNamespace(monotonic=lambda: 0.0, sleep=mock.Mock())
                with self.subTest(protocol=module.__name__, reply=reply), patch.object(module, "time", clock), \
                        patch.object(flasher, "get_status", side_effect=[reply, (0, 0, 5)]) as poll:
                    with self.assertRaisesRegex(error, "超时"):
                        flasher._wait_dnload_done("写入", timeout_sec=0.01, **options)
                    poll.assert_called_once()
                    clock.sleep.assert_called_once_with(0.01)

    def test_g1_flash_bounds_and_page_crossing_without_stock_files(self):
        from flasher.proto_g1 import G1Flasher, G1ProtocolError, build_xmega_read_cmd

        fw, dev = self.target("G1")
        fw.base_addr = 0xFFFD
        tx = MockG1XmegaDevice()
        with patch("flasher.proto_g1.time.sleep"):
            result = flash_firmware(fw, dev, verify=True, transport=tx)
        self.assertEqual(result["blocks"], 5)
        self.assertEqual(result["verified"], fw.payload_size)
        self.assertEqual(tx.flash[0xFFFD:0xFFFD + fw.payload_size], fw.payload)
        for base in (-1, 0x20000 - fw.payload_size + 1, 1 << 32):
            fw.base_addr = base
            tx = MockG1XmegaDevice()
            self.assertFalse(check_compatibility(fw, dev, force=True)["compatible"])
            with self.assertRaisesRegex(G1ProtocolError, "应用区"):
                G1Flasher(tx).flash(fw)
            self.assertFalse(tx.erased)
        for offset, length in ((-1, 1), (0, 0), (0, 1025), (0xFFFF, 2)):
            with self.assertRaises(ValueError):
                build_xmega_read_cmd(offset, length)
            with self.assertRaises(ValueError):
                build_xmega_flash_packet(offset, bytes(length))

    def test_g1_fri_application_table_ends_immediately_before_boot(self):
        from fri import encode_bytes

        def record(offset, kind, data):
            body = struct.pack(">BHB", len(data), offset, kind) + data
            return b":" + (body + bytes([-sum(body) & 255])).hex().upper().encode() + b"\r\n"

        for flag, pid in ((0, 0x2FED), (1, 0x2FEA)):
            header = b"XMEGA".ljust(15, b"\0") + bytes([flag])
            dev = DeviceInfo("test", "G1", 0x03EB, pid, "mock", "p", "G1")
            table = record(0, 4, b"\0\1") + record(0xE000, 0, b"A") + record(0xFFFF, 0, b"Z")
            for extra in (b"", record(0, 4, b"\0\2") + record(0, 0, b"!")):
                ihex = table + extra + record(0, 1, b"")
                fw = inspect_firmware(encode_bytes(header + hashlib.md5(ihex).digest() + ihex),
                                      filename="application.fri")
                tx = MockG1XmegaDevice()
                with self.subTest(flag=flag, crosses_boot=bool(extra)), patch("flasher.proto_g1.time.sleep"):
                    if extra:
                        self.assertFalse(fw.valid)
                        with self.assertRaisesRegex(RuntimeError, "应用区"):
                            flash_firmware(fw, dev, transport=tx, force=True)
                        self.assertFalse(tx.erased)
                    else:
                        self.assertTrue(fw.valid, fw.errors)
                        result = flash_firmware(fw, dev, transport=tx, verify=True)
                        self.assertEqual(result["verified"], 0x2000)
                        self.assertEqual(tx.flash[0x1E000:], b"A" + b"\xFF" * 0x1FFE + b"Z")

    def test_g2_busy_does_not_hide_error_or_outlast_deadline(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        flasher = G2Flasher(MockG2Stm32DfuSeDevice())
        with mock.patch.object(flasher, "get_status", side_effect=[(3, 1, 4), (0, 0, 5)]):
            with self.assertRaisesRegex(G2ProtocolError, "bStatus=3"):
                flasher._wait_dnload_done("test")
        with mock.patch.object(flasher, "get_status", side_effect=[(0, 50, 4), (0, 0, 5)]) as status:
            with self.assertRaisesRegex(G2ProtocolError, "超时"):
                flasher._wait_dnload_done("test", timeout_sec=0.01)
            status.assert_called_once()
        with patch.object(flasher, "get_status", side_effect=[(0, 1, 3), (0, 1, 4), (0, 0, 5), (0, 0, 2)]), \
                patch.object(flasher, "abort") as abort, patch("flasher.proto_g2.time.sleep"):
            flasher.make_idle()
            abort.assert_not_called()
        with patch.object(flasher, "get_status", return_value=(0, 1, 7)):
            with self.assertRaisesRegex(G2ProtocolError, "bState=7"):
                flasher._wait_dnload_done("写入")

    def test_g2_mixed_usb_interfaces_use_only_dfu_function_and_alt_zero(self):
        tx = MockG2Stm32DfuSeDevice()
        descriptors = (
            bytes([9, 4, 1, 0, 0, 3, 0, 0, 8]) + bytes([9, 0x21, 0, 0, 0, 32, 0, 0, 0])
            + bytes([9, 4, 0, 0, 0, 0xFE, 1, 2, 4])
            + bytes([9, 4, 0, 1, 0, 0xFE, 1, 2, 5])
            + bytes([9, 0x21, 0, 0, 0, 0, 16, 0, 0])
        )
        cfg = bytes([9, 2, len(descriptors) + 9, 0, 2, 1, 0, 0x80, 50]) + descriptors
        with patch.object(tx, "control_in", side_effect=lambda *args, **kw: cfg[:args[4]]):
            self.assertEqual(DfuControlTransport.get_dfu_transfer_size(tx), 4096)
            self.assertEqual(tx.get_dfu_interface_string_index(), 4)
            self.assertEqual(tx.get_dfu_interface_string_index(1), 5)
            self.assertIsNone(tx.get_dfu_interface_string_index(0, 1))
            dfu = cfg
            cfg = cfg.replace(b"\xfe\x01\x02", b"\xfe\x01\x01")
            self.assertEqual(tx.get_dfu_transfer_size(), 0)
            self.assertIsNone(tx.get_dfu_interface_string_index())
            cfg = dfu
            cfg = cfg[:-1]
            self.assertEqual(DfuControlTransport.get_dfu_transfer_size(tx), 0)
            self.assertIsNone(tx.get_dfu_interface_string_index())

    def test_g2_duplicate_alt_zero_and_missing_capabilities_never_erase(self):
        from flasher.proto_g2 import G2ProtocolError

        alt0 = bytes([9, 4, 0, 0, 0, 0xFE, 1, 2, 4])

        def functional(attributes):
            return struct.pack("<BBBHHH", 9, 0x21, attributes, 255, 2048, 0x011A)

        for desc, verify, allowed in (
            (alt0[:-1] + b"\x05" + alt0 + functional(0x0B), False, False),
            (alt0 + bytes([9, 4, 0, 0, 0, 3, 0, 0, 7]) + functional(0x0B), False, False),
            (alt0 + functional(0x09) + functional(0x0B), True, False),
            (alt0 + functional(0x09), True, False),   # 可下载，不能回读
            (alt0 + functional(0x09), False, True),
            (alt0 + functional(0x0A), False, False),  # 仅可回读
        ):
            tx = MockG2Stm32DfuSeDevice()
            cfg = bytes([9, 2, 9 + len(desc), 0, 1, 1, 0, 0x80, 50]) + desc
            read = tx.control_in
            tx.control_in = lambda *a, **kw: cfg[:a[4]] if a[0] == 0x80 else read(*a, **kw)
            with self.subTest(descriptors=desc.hex(), verify=verify), patch("flasher.proto_g2.time.sleep"):
                if allowed:
                    result = flash_firmware(*self.target("G2"), transport=tx, verify=verify)
                    self.assertEqual(result["verified"], 0)
                    self.assertTrue(tx.left_dfu)
                    continue
                with self.assertRaises(G2ProtocolError):
                    flash_firmware(*self.target("G2"), transport=tx, verify=verify, force=True)
                self.assertFalse(tx.erased_sectors)
                self.assertFalse(tx.left_dfu)

    def test_g2_winusb_limit_checked_for_all_elements_before_erase(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        usb = _windows_usb()
        # 用真实 WinUSB 控制传输封包，DLL 端按 4096 B 上限转交虚拟 STM32。
        dll = usb._get_winusb()
        usb._kernel32.CreateFileW.return_value = 7
        hw = MockG2Stm32DfuSeDevice(transfer_size=8192)
        alt0 = bytes([9, 4, 0, 0, 0, 0xFE, 1, 2, 4])
        dll.WinUsb_QueryInterfaceSettings.side_effect = lambda _iface, _alt, out: ctypes.memmove(out, alt0, 9)

        def transfer(_iface, packet, buf, size, count, _ov):
            self.assertLessEqual(size, 4096, "WinUSB 不能提交超过 4096 字节的控制传输")
            args = (packet.RequestType, packet.Request, packet.Value, packet.Index)
            if packet.RequestType & 0x80:
                if packet.Value == 0x0304:
                    layout = hw.layout_str.encode("utf-16-le")
                    data = bytes([len(layout) + 2, 3]) + layout
                elif hw.left_dfu:
                    data = bytes([0, 0, 0, 0, 7, 0])
                else:
                    data = hw.control_in(*args, size)
                ctypes.memmove(buf, data, len(data))
                count._obj.value = len(data)
            else:
                count._obj.value = hw.control_out(*args, buf.raw if buf else b"")
            return True

        dll.WinUsb_ControlTransfer.side_effect = transfer
        fw = inspect_firmware(_synthetic_dfu((0x08000000, b"first"), (0x08001000, bytes(8193))))
        with usb.WinUsbControlTransport("usb#vid_0483&pid_df11#unit") as tx, patch("flasher.proto_g2.time.sleep"):
            with self.assertRaisesRegex(G2ProtocolError, "4096"):
                G2Flasher(tx).flash(fw, verify=True)
            self.assertFalse(hw.erased_sectors)
            hw.transfer_size = 4096
            result = G2Flasher(tx).flash(fw, verify=True)
            self.assertEqual((result["blocks"], result["verified"]), (4, fw.payload_size))

    def test_g2_linux_libusb_control_limit_rejects_oversized_tail_before_erase(self):
        from flasher import usb_transport as usb
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        hw = MockG2Stm32DfuSeDevice(transfer_size=8192)
        dev, core, util = mock.Mock(), mock.Mock(), mock.Mock()
        dev.is_kernel_driver_active.return_value = False
        core.find.return_value = [dev]
        modules = {"usb": SimpleNamespace(core=core, util=util), "usb.core": core, "usb.util": util}

        def transfer(bm, req, value, index, data, timeout):
            if value == 0x0304:
                raw = hw.layout_str.encode("utf-16-le")
                return bytes([len(raw) + 2, 3]) + raw
            if bm & 0x80:
                return hw.control_in(bm, req, value, index, data)
            return hw.control_out(bm, req, value, index, data)

        dev.ctrl_transfer.side_effect = transfer
        fw = inspect_firmware(_synthetic_dfu((0x08000000, bytes(4097))))
        with patch.dict(sys.modules, modules), patch.object(usb, "sys", SimpleNamespace(platform="linux")), \
                patch.object(usb, "_get_pyusb_backend", return_value=None), \
                usb.PyUsbControlTransport(0x0483, 0xDF11) as tx, patch("flasher.proto_g2.time.sleep"):
            with self.assertRaisesRegex(G2ProtocolError, "4096"):
                G2Flasher(tx).flash(fw)
            self.assertFalse(hw.erased_sectors)
            self.assertTrue(all(call.args[0] == 0x80 for call in dev.ctrl_transfer.call_args_list))

    def test_g2_exit_requires_manifest_or_confirmed_disconnect(self):
        from flasher.proto_g2 import G2ProtocolError

        for status, state in ((0, 6), (0, 8), (1, 7), (0, 7)):
            tx = MockG2Stm32DfuSeDevice()
            read = tx.control_in
            tx.control_in = lambda *a, **kw: (bytes([status, 1, 0, 0, state, 0]) if tx.left_dfu
                                              else read(*a, **kw))
            history = []
            with self.subTest(status=status, state=state), patch("flasher.proto_g2.time.sleep"):
                if (status, state) == (0, 7):
                    flash_firmware(*self.target("G2"), transport=tx, progress_cb=history.append)
                    self.assertEqual(history[-1].stage, "done")
                else:
                    with self.assertRaisesRegex(G2ProtocolError, f"bState={state}"):
                        flash_firmware(*self.target("G2"), transport=tx, progress_cb=history.append)
                    self.assertEqual(history[-1].failed_stage, "reset")
                    self.assertNotIn("done", [p.stage for p in history])

    def test_g2_uses_real_stride_and_snapshots_multi_element_plan(self):
        first, second = bytes(range(256)) * 17 + b"abc", b"tail"
        image = _synthetic_dfu((0x08004000, first), (0x08005200, second))
        for stride in (32, 2048, 4096):
            fw = inspect_firmware(image)
            tx = MockG2Stm32DfuSeDevice(transfer_size=stride)
            _, dev = self.target("G2")

            def alter_after_validation(progress):
                if progress.stage == "erase":
                    fw.g2_targets[0]["elements"][1]["address"] = 0x08000000

            with self.subTest(stride=stride), patch("flasher.proto_g2.time.sleep"):
                result = flash_firmware(fw, dev, transport=tx, verify=True, progress_cb=alter_after_validation)
                self.assertEqual(result["verified"], len(first) + len(second))
                self.assertEqual(result["sectors_erased"], 3)
                self.assertEqual(tx.flash[0x4000:0x4000 + len(first)], first)
                self.assertEqual(tx.flash[0x5200:0x5200 + len(second)], second)
                self.assertEqual(tx.leave_addr, 0x08004000)

    def test_g2_rejects_partial_unknown_or_unreadable_layout_before_first_erase(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        fw = inspect_firmware(_synthetic_dfu((0x08000000, b"first"), (0x08001000, b"last")))
        _, dev = self.target("G2")
        for layout in ("", "@Flash/0x08000000/1*2Kg,broken,4*2Kg",
                       "@Flash/0x08000000/999999999*2Kg", "@Flash/0x08000000/1*0Kg",
                       "@Flash/0x08000000/4*2Kg/0x08000800/1*2Kg",
                       "@Flash/0x08000000/1*2Kg/0x08002000/2*2Kg",
                       "@Flash/0x08000000/2*2Kg,1*2Ka", "@Flash/0x08000000/2*2Kg,1*2Kf"):
            with self.subTest(layout=layout):
                tx = MockG2Stm32DfuSeDevice()
                tx.layout_str = layout
                dev.flash_layout = layout
                if layout and not layout.endswith("Kf"):
                    self.assertFalse(check_compatibility(fw, dev, force=True)["compatible"])
                with self.assertRaises(G2ProtocolError):
                    G2Flasher(tx).flash(fw, verify=True)
                self.assertFalse(tx.erased_sectors)
        for size in (0, 4, 2048, 65536):
            tx = MockG2Stm32DfuSeDevice()
            if size == 2048:
                tx.transfer_size = 4096
            with self.assertRaisesRegex(G2ProtocolError, "wTransferSize"):
                G2Flasher(tx, transfer_size=size).flash(fw)
            self.assertFalse(tx.erased_sectors)
        fw.g2_targets[0]["elements"][1]["size"] = 1
        with self.assertRaisesRegex(G2ProtocolError, "长度"):
            G2Flasher(tx).flash(fw)
        self.assertFalse(tx.erased_sectors)

    def test_g2_lost_erase_ack_does_not_repeat_command(self):
        from flasher.proto_g2 import G2Flasher, G2ProtocolError

        flasher = G2Flasher(MockG2Stm32DfuSeDevice())
        with mock.patch.object(flasher, "dnload", wraps=flasher.dnload) as send, \
                mock.patch.object(flasher, "_wait_dnload_done", side_effect=G2ProtocolError("timeout")):
            with self.assertRaisesRegex(G2ProtocolError, "timeout"):
                flasher.erase_sector(0x08004000)
            send.assert_called_once()

    def test_dfu_short_write_stops_before_next_block(self):
        for proto, tx in (("G1", MockG1XmegaDevice()), ("G2", MockG2Stm32DfuSeDevice())):
            with self.subTest(proto=proto):
                history, writes = [], []
                original = tx.control_out

                def partial(bm, req, value, index, data, **kwargs):
                    if (proto == "G1" and data[:1] == b"\x01") or (proto == "G2" and value >= 2):
                        writes.append(data)
                        return len(data) - 1
                    return original(bm, req, value, index, data, **kwargs)

                with mock.patch.object(tx, "control_out", side_effect=partial):
                    with self.assertRaisesRegex(TransportError, "第 1 块.*短写"):
                        flash_firmware(*self.target(proto), transport=tx, progress_cb=history.append)
                self.assertEqual(len(writes), 1)
                self.assertEqual(history[-1].failed_stage, "write")
                self.assertEqual(history[-1].done_bytes, 0)

    def test_dfu_disconnected_after_write_never_resends_and_recovery_starts_at_zero(self):
        for proto, factory, stride in (("G1", MockG1XmegaDevice, 1024), ("G2", MockG2Stm32DfuSeDevice, 2048)):
            fw, dev = self.target(proto)
            tx = factory()
            original = tx.control_out
            history, writes = [], []

            def lose_confirmation(bm, req, value, index, data, **kwargs):
                sent = original(bm, req, value, index, data, **kwargs)
                if (proto == "G1" and data[:1] == b"\x01") or (proto == "G2" and value >= 2):
                    writes.append(data)
                    if len(writes) == 2:
                        raise DeviceDisconnected("unplugged")
                return sent

            with self.subTest(proto=proto), patch("time.sleep"), patch.object(tx, "control_out", side_effect=lose_confirmation):
                with self.assertRaisesRegex(TransportError, "第 2 块.*重新连接"):
                    flash_firmware(fw, dev, transport=tx, progress_cb=history.append)
                self.assertEqual(len(writes), 2)
                self.assertEqual((history[-1].failed_stage, history[-1].done_bytes), ("write", stride))
                self.assertNotIn("done", [p.stage for p in history])
                # 断开后需发起新的完整刷写，重新核验设备、擦除、写入及回读。
                recovery = factory()
                history.clear()
                restored = flash_firmware(fw, dev, verify=True, transport=recovery, progress_cb=history.append)
                self.assertEqual(restored["verified"], fw.payload_size)
                self.assertEqual(next(p.done_bytes for p in history if p.stage == "write"), 0)
                self.assertIn("erase", [p.stage for p in history])

    def test_dfu_erase_disconnect_is_terminal_and_not_a_poll_timeout(self):
        from flasher.proto_g1 import G1Flasher
        from flasher.proto_g2 import G2Flasher

        for flasher, erase in ((G1Flasher(MockG1XmegaDevice()), lambda f: f.erase_chip()),
                               (G2Flasher(MockG2Stm32DfuSeDevice()), lambda f: f.erase_sector(0x08004000))):
            with self.subTest(flasher=type(flasher).__name__), \
                    patch.object(flasher, "get_status", side_effect=DeviceDisconnected("offline")) as poll, \
                    patch.object(flasher, "dnload") as send:
                with self.assertRaisesRegex(TransportError, "offline"):
                    erase(flasher)
                send.assert_called_once()
                poll.assert_called_once()

    def test_dfu_reset_timeout_does_not_masquerade_as_expected_disconnect(self):
        class TimeoutG1(MockG1XmegaDevice):
            def control_out(self, bm, req, value, index, data, **kwargs):
                if self.app_started and not data:
                    raise TransportError("reset timeout")
                return super().control_out(bm, req, value, index, data, **kwargs)

        class TimeoutG2(MockG2Stm32DfuSeDevice):
            def control_in(self, *args, **kwargs):
                if self.left_dfu:
                    raise TransportError("reset timeout")
                return super().control_in(*args, **kwargs)

        for proto, tx in (("G1", TimeoutG1()), ("G2", TimeoutG2())):
            history = []
            with self.subTest(proto=proto), patch("time.sleep"), self.assertRaisesRegex(TransportError, "reset timeout"):
                flash_firmware(*self.target(proto), transport=tx, progress_cb=history.append)
            self.assertEqual((history[-1].stage, history[-1].failed_stage), ("error", "reset"))
            self.assertNotIn("done", [p.stage for p in history])

    def test_cancel_at_erase_or_during_verify_never_starts_app(self):
        for proto, factory in (("G1", MockG1XmegaDevice), ("G2", MockG2Stm32DfuSeDevice)):
            for stage in ("erase", "verify"):
                tx = factory()
                history = []

                def stop():
                    return history[-1].stage == stage and (stage == "erase" or history[-1].done_bytes > 0)

                with self.subTest(proto=proto, stage=stage), patch("time.sleep"):
                    with self.assertRaisesRegex(RuntimeError, "取消|中止"):
                        flash_firmware(*self.target(proto), verify=True, transport=tx,
                                       progress_cb=history.append, cancel_check=stop)
                    self.assertEqual(history[-1].failed_stage, stage)
                    self.assertEqual(bool(tx.erased if proto == "G1" else tx.erased_sectors), stage == "verify")
                    self.assertFalse(tx.app_started if proto == "G1" else tx.left_dfu)

    def test_g3_short_fragment_reports_exact_location(self):
        class Partial(MockG3HidDevice):
            def write_report(self, data):
                if self._pending_block_idx == 1 and len(self._pending_buf) == 128:
                    return 64
                return super().write_report(data)

        tx = Partial(v2_mode=True, device_id="iT30ProC")
        history = []
        with self.assertRaisesRegex(TransportError, "第 2/4 块 分片 3/16.*64/65"):
            flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
        self.assertEqual(history[-1].done_bytes, 1024)
        self.assertEqual(history[-1].percent, history[-2].percent)
        self.assertEqual(len(tx.blocks), 1)

    def test_g3_cancel_after_sync_never_erases(self):
        tx = MockG3HidDevice(v2_mode=True, device_id="iT30ProC")
        with self.assertRaisesRegex(RuntimeError, "取消"):
            flash_firmware(*self.target("G3"), transport=tx, cancel_check=lambda: tx.saw_presync_zero)
        self.assertFalse(tx.prepared)

    def test_g3_waiting_for_ack_checks_every_late_a1(self):
        from flasher.proto_g3 import G3ProtocolError

        class LateA1(MockG3HidDevice):
            def _enqueue_resp(self, cmd, payload=b""):
                if cmd == before:
                    self._rx_queue.append(late)
                super()._enqueue_resp(cmd, payload)

        matching = build_g3_frame(0xA1, b"iT30ProC")
        damaged = matching[:-1] + bytes([matching[-1] ^ 1])
        for before in (0x01, 0x03, 0x09):
            for late in (build_g3_frame(0xA1, b"iT30ProS")[1:], damaged, matching):
                tx = LateA1(v2_mode=True, device_id="iT30ProC")
                history = []
                with self.subTest(before=before, late=late[:12]), patch("flasher.proto_g3.time.sleep"):
                    if late == matching:
                        flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
                        self.assertEqual(history[-1].stage, "done")
                    else:
                        with self.assertRaisesRegex(G3ProtocolError, "A1"):
                            flash_firmware(*self.target("G3"), transport=tx, force=True, progress_cb=history.append)
                        self.assertEqual(history[-1].done_bytes, 0)
                        self.assertNotIn("done", [p.stage for p in history])
                        self.assertEqual(len(tx.blocks), int(before == 0x09))
                        if before == 0x01:
                            self.assertFalse(tx.started)

    def test_g3_early_start_or_duplicate_during_data_cannot_confirm_missing_ack(self):
        from flasher.proto_g3 import G3ProtocolError

        class EarlyAck(MockG3HidDevice):
            def _enqueue_resp(self, cmd, payload=b""):
                if (cmd == 0x03 and early == "start") or (cmd == 0x09 and early != "start" and len(self.blocks) == 2):
                    return  # 真正的 ACK 丢失
                super()._enqueue_resp(cmd, payload)
                if early == "start" and cmd == 0x01:
                    super()._enqueue_resp(0x03)

            def write_report(self, data):
                result = super().write_report(data)
                if self._pending_block_idx == 1 and len(self._pending_buf) == early:
                    super()._enqueue_resp(0x09)
                return result

        for early in ("start", 0, 15 * 64):
            tx = EarlyAck(v2_mode=True, device_id="iT30ProC")
            history = []
            with self.subTest(early=early), patch("flasher.proto_g3.time.sleep"):
                with self.assertRaisesRegex(G3ProtocolError, "提前|重复"):
                    flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
                self.assertEqual(history[-1].done_bytes, 0 if early == "start" else 1024)
                self.assertNotIn("done", [p.stage for p in history])
                self.assertEqual(tx.started, early != "start")
                self.assertNotIn(1, tx.blocks)

    def test_g3_it30pros_fixed_status_ack(self):
        from flasher.proto_g3 import G3ProtocolError

        # Archived traces record only AA 55 01/03/05 47 6F. The tail is synthetic.
        class FixedStatus(MockG3HidDevice):
            def _enqueue_resp(self, cmd, payload=b""):
                if cmd in (1, 3, 9):
                    payload = b"Godox"
                    if cmd == 9:
                        cmd = 5
                        if case == "changed" and len(self.blocks) == 2:
                            cmd, payload = 9, b""
                        if case == "different":
                            payload += b"!"
                    elif case == "setup" and cmd == 3:
                        payload += b"!"
                super()._enqueue_resp(cmd, payload)
                if cmd == 5 and case == "corrupt":
                    frame = self._rx_queue.pop()
                    self._rx_queue.append(frame[:-1] + bytes([frame[-1] ^ 1]))

            def read_report(self, timeout_ms=1000):
                if self.blocks and not self._rx_queue and timeout_ms > 1:
                    raise DeviceDisconnected("mock timeout")
                return super().read_report(timeout_ms)

        for case in ("ok", "setup", "different", "other_model", "changed", "corrupt"):
            model = "iT30ProC" if case == "other_model" else "iT30ProS"
            name = model + "_V1.07.bin"
            data = bytes(range(256)) * (4 * 672)
            fw = inspect_firmware(pack_g3_v2_container(data, name), filename=name)
            dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "p", "G3",
                             g3_v2=True, g3_device_id=model)
            tx = FixedStatus(v2_mode=True, device_id=model)
            history = []
            with self.subTest(case=case), patch("flasher.proto_g3.time.sleep"):
                if case == "ok":
                    result = flash_firmware(fw, dev, transport=tx)
                    self.assertEqual(result["blocks"], 672)
                    self.assertEqual(tx.reconstructed_flash(len(data)), data)
                else:
                    with self.assertRaises(G3ProtocolError):
                        flash_firmware(fw, dev, transport=tx, progress_cb=history.append)
                    self.assertEqual(history[-1].done_bytes, 1024 if case == "changed" else 0)

    def test_g3_numbered_ack_must_confirm_current_block(self):
        from flasher.proto_g3 import G3ProtocolError

        class Numbered(MockG3HidDevice):
            def _enqueue_resp(self, cmd, payload=b""):
                if cmd == 0x09:
                    idx = len(self.blocks) - 1
                    payload = struct.pack(">I", echo if idx == 2 else idx)
                super()._enqueue_resp(cmd, payload)

        for echo in (0, 1, 2, 3):
            tx = Numbered(v2_mode=True, device_id="iT30ProC")
            history = []
            with self.subTest(echo=echo), patch("flasher.proto_g3.time.sleep"):
                if echo == 2:
                    result = flash_firmware(*self.target("G3"), transport=tx)
                    self.assertEqual(result["blocks"], 4)
                else:
                    with self.assertRaisesRegex(G3ProtocolError, "块号"):
                        flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
                    self.assertEqual(history[-1].done_bytes, 2048)
                    self.assertEqual(len(tx.blocks), 3)

    def test_g3_duplicate_block_ack_cannot_confirm_lost_final_ack(self):
        class DuplicateAck(MockG3HidDevice):
            def _enqueue_resp(self, cmd, payload=b""):
                if cmd != 0x09 or len(self.blocks) < 4:
                    super()._enqueue_resp(cmd, payload)
                if cmd == 0x09 and len(self.blocks) == 3:
                    super()._enqueue_resp(cmd, payload)

            def read_report(self, timeout_ms=1000):
                if not self._rx_queue and len(self.blocks) == 4:
                    raise DeviceDisconnected("disconnected")
                return super().read_report(timeout_ms)

        history = []
        tx = DuplicateAck(v2_mode=True, device_id="iT30ProC")
        with self.assertRaisesRegex(RuntimeError, "第 4/4 块.*重新连接"):
            flash_firmware(*self.target("G3"), transport=tx, progress_cb=history.append)
        self.assertEqual(history[-1].done_bytes, 3072)
        self.assertNotIn("done", [p.stage for p in history])

    def test_g3_lost_last_ack_keeps_confirmed_progress_and_blocks_rescan(self):
        waiting, resume = threading.Event(), threading.Event()

        class Disconnected(MockG3HidDevice):
            def read_report(self, timeout_ms=1000):
                if len(self.blocks) == 4:
                    waiting.set()
                    resume.wait(3)
                    raise OSError("disconnected")
                return super().read_report(timeout_ms)

        tx = Disconnected(v2_mode=True, device_id="iT30ProC")
        manager = FlasherManager()
        fw, dev = self.target("G3")
        with mock.patch("flasher.engine.scan_devices", return_value=[dev]) as scan:
            manager.list_devices()
            job = manager.start_job(fw, dev, transport=tx)
            try:
                self.assertTrue(waiting.wait(3))
                self.assertEqual(manager.list_devices(force_probe=True), [dev])
                with self.assertRaisesRegex(RuntimeError, "正在刷写"):
                    manager.list_devices(force_probe=True, allow_cached=False)
                scan.assert_called_once()
                progress = job.progress.percent
            finally:
                resume.set()
            deadline = time.monotonic() + 3
            while job.status == "running" and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(job.status, "error")
        self.assertEqual(job.progress.to_dict()["failed_stage"], "write")
        self.assertEqual(job.progress.done_bytes, 3072)
        self.assertEqual(job.progress.percent, progress)
        self.assertIn("第 4/4 块", job.error)
        self.assertIn("disconnected", job.error)
        self.assertEqual(sum("disconnected" in msg for msg in job.logs), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
