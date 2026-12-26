# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 零第三方依赖 USB 传输层与设备枚举器。

Windows 平台纯标准库 ctypes 直连系统 DLL / 原版驱动 IOCTL：
- G3 (0483:572B):  hid.dll + setupapi.dll + kernel32.dll（100% 免驱，支持 Overlapped 超时）
- G2 (0483:DF11):  原版 STTub30.sys IOCTL（0x222014 / 0x22200C / 0x222010 / 0x222030）
                   + WinUSB (winusb.dll) + 可选 pyusb
- G1 (03EB:2FEA /  原版 libusb0.sys IOCTL（0x222024 / 0x222054 / 0x222058）
      03EB:2FED):  + WinUSB (winusb.dll) + 可选 pyusb

Linux / macOS 平台自动检测并回退可选 `hidapi` (`hid`) 与 `pyusb` (`usb.core`)。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import errno
import hashlib
import os
import re
import struct
import sys
import time
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

# 目标设备 VID/PID 常量（经 G1/G2/G3 官方包静态解包核实）
G1_VID = 0x03EB
G1_PIDS: dict[int, str] = {
    0x2FEA: "atxmega128b1",
    0x2FED: "atxmega128a1u",
}
G2_VID = 0x0483
G2_PID = 0xDF11
G3_VID = 0x0483
G3_PID = 0x572B

KNOWN_TARGETS: dict[tuple[int, int], tuple[str, str]] = {
    (G1_VID, 0x2FEA): ("G1", "ATxmega128B1 USB DFU"),
    (G1_VID, 0x2FED): ("G1", "ATxmega128A1U USB DFU"),
    (G2_VID, G2_PID): ("G2", "STM32 DfuSe Bootloader"),
    (G3_VID, G3_PID): ("G3", "Godox G3 USB HID IAP"),
}


class TransportError(RuntimeError):
    """USB 底层打开或收发错误。"""


class DeviceDisconnected(TransportError):
    """后端已确认设备消失。仅在最后的应用跳转阶段可以视作预期复位。"""


def _transfer_error(message: str, cause: Exception | int) -> TransportError:
    # Win32 ERROR_DEVICE_NOT_CONNECTED / ERROR_NO_SUCH_DEVICE，libusb NO_DEVICE。
    winerror = cause if isinstance(cause, int) else getattr(cause, "winerror", None)
    if (isinstance(cause, DeviceDisconnected) or winerror in (1167, 433)
            or getattr(cause, "errno", None) in (errno.ENODEV, errno.ENXIO)
            or getattr(cause, "backend_error_code", None) == -4):
        return DeviceDisconnected(message)
    return TransportError(message)


RECONNECT_HINT = "请重新连接并扫描，核对设备后从头完整刷入"


@contextmanager
def usb_step(label: str):
    """保留失败的具体 USB 操作及等待时长。写入结果不明时不重发。"""
    started = time.monotonic()
    try:
        yield
    except (TransportError, OSError) as exc:
        message = f"{label}（耗时 {time.monotonic() - started:.3f}s）：{exc}"
        if RECONNECT_HINT not in message:
            message += f"。{RECONNECT_HINT}"
        raise _transfer_error(message, exc) from exc


@dataclass
class DeviceInfo:
    """扫描到的Godox刷机目标设备描述。"""

    id: str                         # 唯一标识（用于 CLI/API 选择设备）
    protocol: str                   # "G1" | "G2" | "G3"
    vid: int
    pid: int
    backend: str                    # "win_hid" | "sttub30" | "winusb" | "libusb0" | "pyusb" | "hidapi" | "none"
    path: str                       # OS 设备路径
    description: str                # 人类可读描述
    driver_service: str = ""        # Windows 内核服务名（如 STTub30 / WINUSB / libusb0 / HidUsb）
    driver_status: str = "ready"    # "ready" | "missing_driver" | "error"
    driver_message: str = ""
    mcu_hint: str = ""
    g3_v2: bool = False
    g3_device_id: str = ""
    product_string: str = ""
    manufacturer: str = ""
    serial_number: str = ""
    bcd_device: int = 0
    flash_layout: str = ""
    hardware_key: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def g3_selection(self) -> tuple[bool, str]:
        """仅允许以选中时的代次和 A1 型号进行开刷握手，未探测不能代作 Legacy。"""
        if self.backend in ("win_hid", "hidapi"):
            path = self.path.lower() if self.backend == "win_hid" else self.path
            keys = _g3_scan_keys(path, self.serial_number, self.g3_v2, self.g3_device_id,
                                 self.product_string, self.bcd_device)
            if (self.id, self.hardware_key) != keys:
                raise TransportError("G3 设备选择与扫描时的协议或型号不一致，请重新扫描并选择设备")
        return self.g3_v2, self.g3_device_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "protocol": self.protocol,
            "vid": f"0x{self.vid:04X}",
            "pid": f"0x{self.pid:04X}",
            "vid_int": self.vid,
            "pid_int": self.pid,
            "backend": self.backend,
            "path": self.path,
            "description": self.description,
            "driver_service": self.driver_service,
            "driver_status": self.driver_status,
            "driver_message": self.driver_message,
            "mcu_hint": self.mcu_hint,
            "g3_v2": self.g3_v2,
            "g3_device_id": self.g3_device_id,
            "product_string": self.product_string,
            "manufacturer": self.manufacturer,
            "serial_number": self.serial_number,
            "bcd_device": f"0x{self.bcd_device:04X}" if self.bcd_device else "",
            "flash_layout": self.flash_layout,
            "hardware_key": self.hardware_key or f"{self.protocol}:{self.vid:04X}:{self.pid:04X}:{self.serial_number or self.path}",
        }


# ---------------------------------------------------------------------------
# 传输抽象接口（生产后端与单元测试 Mock 设备共用）
# ---------------------------------------------------------------------------


class HidTransport(ABC):
    """G3 USB HID 报告传输抽象接口。"""

    @abstractmethod
    def write_report(self, data: bytes) -> int:
        """发送 65 字节输出报告（含首字节 ReportID 0x00）。"""

    @abstractmethod
    def read_report(self, timeout_ms: int = 1000) -> bytes:
        """读取设备返回报告（超时返回空 bytes）。"""

    @abstractmethod
    def close(self) -> None:
        """释放底层句柄。"""

    def __enter__(self) -> "HidTransport":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


@dataclass(frozen=True)
class DfuInterface:
    """同一份配置描述符中的 DFU 接口与功能声明。"""

    string_index: int | None
    transfer_size: int
    attributes: int

    @property
    def can_download(self) -> bool:
        return bool(self.attributes & 0x01)

    @property
    def can_upload(self) -> bool:
        return bool(self.attributes & 0x02)


class DfuControlTransport(ABC):
    """G1 / G2 USB Control Transfer 抽象接口。"""

    max_control_transfer = 0xFFFF  # USB wLength，后端可声明更小的双向控制传输上限

    @abstractmethod
    def control_out(
        self,
        bm_request_type: int,
        b_request: int,
        w_value: int,
        w_index: int,
        data: bytes = b"",
        *,
        timeout_ms: int = 5000,
    ) -> int:
        """发送主机到设备的 USB Control OUT 传输，返回发送字节数。"""

    @abstractmethod
    def control_in(
        self,
        bm_request_type: int,
        b_request: int,
        w_value: int,
        w_index: int,
        length: int,
        *,
        timeout_ms: int = 5000,
    ) -> bytes:
        """发送设备到主机的 USB Control IN 传输，返回读取数据。"""

    def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
        """读取 USB 字符串描述符（默认走标准 GET_DESCRIPTOR 控制请求）。"""
        raw = self.control_in(0x80, 0x06, (0x03 << 8) | (index & 0xFF), lang_id, 255, timeout_ms=2000)
        if len(raw) < 2 or raw[1] != 0x03 or not 2 <= raw[0] <= len(raw) or raw[0] % 2:
            return ""
        try:
            return raw[2:raw[0]].decode("utf-16-le").rstrip("\x00")
        except UnicodeDecodeError:
            return ""

    def checked_dnload(self, request: int, value: int, interface: int, data: bytes, timeout_ms: int) -> int:
        if not 0 <= value <= 0xFFFF or len(data) > 0xFFFF:
            raise TransportError("DFU 块号或传输长度超出 USB 控制请求的 16 位范围")
        sent = self.control_out(0x21, request, value, interface, data, timeout_ms=timeout_ms)
        if sent != len(data):
            raise TransportError(f"DFU 短写（实际 {sent}/{len(data)} 字节），已停止传输")
        return sent

    def get_dfu_interface(self, alt_setting: int = 0, interface: int = 0) -> DfuInterface | None:
        """只解析目标 DFU 接口。HID 也使用 0x21，不能把它当作 DFU 步长。"""
        hdr = self.control_in(0x80, 0x06, 0x0200, 0, 9, timeout_ms=1500)
        if len(hdr) != 9 or hdr[:2] != b"\x09\x02":
            return None
        total = struct.unpack_from("<H", hdr, 2)[0]
        if not 9 <= total <= self.max_control_transfer:
            return None
        cfg = self.control_in(0x80, 0x06, 0x0200, 0, total, timeout_ms=1500)
        if len(cfg) != total or cfg[:9] != hdr:
            return None
        pos = 9
        alts: set[int] = set()
        is_dfu = False
        index = None
        functional = None
        while pos < total:
            if pos + 2 > total:
                return None
            length, kind = cfg[pos:pos + 2]
            if length < 2 or pos + length > total:
                return None
            if kind == 0x04:
                if length < 9:
                    return None
                target = cfg[pos + 2] == interface
                alt = cfg[pos + 3]
                if target:
                    # 包括异类接口冒用同一 Alt 的情况。不能让后一个 iInterface 覆盖前一个。
                    if alt in alts:
                        return None
                    alts.add(alt)
                # bInterfaceProtocol=1 仍是运行态，不能按升级端点处理。
                is_dfu = target and cfg[pos + 5:pos + 8] == b"\xfe\x01\x02"
                if is_dfu and alt == alt_setting:
                    index = cfg[pos + 8]
            elif is_dfu and kind == 0x21:
                if length < 7:
                    return None
                # ST 的多个 AltSetting 可以共用末尾的一个 DFU 功能描述符。
                stride = struct.unpack_from("<H", cfg, pos + 5)[0]
                current = (stride, cfg[pos + 2])
                if not stride or (functional is not None and functional != current):
                    return None
                functional = current
            pos += length
        if index is None or functional is None:
            return None
        return DfuInterface(index or None, *functional)

    def get_dfu_transfer_size(self, interface: int = 0) -> int:
        """无法确认步长时返回 0，避免在写入时按猜测的块大小寻址。"""
        descriptor = self.get_dfu_interface(interface=interface)
        return descriptor.transfer_size if descriptor else 0

    def get_dfu_interface_string_index(self, alt_setting: int = 0, interface: int = 0) -> int | None:
        descriptor = self.get_dfu_interface(alt_setting, interface)
        return descriptor.string_index if descriptor else None

    @abstractmethod
    def close(self) -> None:
        """释放底层句柄。"""

    def __enter__(self) -> "DfuControlTransport":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Windows 原生 Win32 / SetupAPI / HID / WinUSB / STTub30 / libusb0 实现
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    _IS_64BIT = ctypes.sizeof(ctypes.c_void_p) == 8
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    ERROR_IO_PENDING = 997
    WAIT_OBJECT_0 = 0x00000000
    WAIT_TIMEOUT = 0x00000102
    DIGCF_PRESENT = 0x00000002
    DIGCF_ALLCLASSES = 0x00000004
    DIGCF_DEVICEINTERFACE = 0x00000010
    SPDRP_DEVICEDESC = 0x00000000
    SPDRP_HARDWAREID = 0x00000001
    SPDRP_SERVICE = 0x00000004
    SPDRP_PHYSICAL_DEVICE_OBJECT_NAME = 0x0000000E
    DICS_FLAG_GLOBAL = 0x00000001
    DIREG_DEV = 0x00000001
    KEY_READ = 0x20019

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wt.DWORD),
            ("Data2", wt.WORD),
            ("Data3", wt.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_string(cls, text: str) -> "GUID":
            u = uuid.UUID(text)
            g = cls()
            ctypes.memmove(ctypes.byref(g), u.bytes_le, 16)
            return g

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wt.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    class SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("ClassGuid", GUID),
            ("DevInst", wt.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Size", wt.ULONG),
            ("VendorID", wt.USHORT),
            ("ProductID", wt.USHORT),
            ("VersionNumber", wt.USHORT),
        ]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wt.DWORD),
            ("OffsetHigh", wt.DWORD),
            ("hEvent", wt.HANDLE),
        ]

    class WINUSB_SETUP_PACKET(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("RequestType", ctypes.c_ubyte),
            ("Request", ctypes.c_ubyte),
            ("Value", wt.USHORT),
            ("Index", wt.USHORT),
            ("Length", wt.USHORT),
        ]

    # GUID 常量
    GUID_DEVINTERFACE_USB_DEVICE = GUID.from_string("A5DCBF10-6530-11D2-901F-00C04FB951ED")
    # 反汇编 FirmwareUpgrade.exe @ 0x1A8600 实证的原版 STTub30 接口 GUID
    GUID_DEVINTERFACE_STTUB30 = GUID.from_string("3FE809AB-FB91-4CB5-A643-69670D52366E")
    # libusb-win32 设备接口 GUID
    GUID_DEVINTERFACE_LIBUSB0 = GUID.from_string("EB781AAF-9C70-4523-A5DF-642A87ECA567")

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    _hid = ctypes.WinDLL("hid", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    # kernel32 签名声明（避免 64 位 HANDLE 截断）
    _kernel32.CreateFileW.argtypes = [
        wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE
    ]
    _kernel32.CreateFileW.restype = wt.HANDLE
    _kernel32.CloseHandle.argtypes = [wt.HANDLE]
    _kernel32.CloseHandle.restype = wt.BOOL
    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    _kernel32.CreateEventW.restype = wt.HANDLE
    _kernel32.ResetEvent.argtypes = [wt.HANDLE]
    _kernel32.ResetEvent.restype = wt.BOOL
    _kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    _kernel32.WaitForSingleObject.restype = wt.DWORD
    _kernel32.CancelIo.argtypes = [wt.HANDLE]
    _kernel32.CancelIo.restype = wt.BOOL
    _kernel32.WriteFile.argtypes = [
        wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.WriteFile.restype = wt.BOOL
    _kernel32.ReadFile.argtypes = [
        wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.ReadFile.restype = wt.BOOL
    _kernel32.GetOverlappedResult.argtypes = [
        wt.HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wt.DWORD), wt.BOOL
    ]
    _kernel32.GetOverlappedResult.restype = wt.BOOL
    _kernel32.DeviceIoControl.argtypes = [
        wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD,
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.DeviceIoControl.restype = wt.BOOL

    # setupapi 签名声明
    _setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD
    ]
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wt.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)
    ]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
    _setupapi.SetupDiEnumDeviceInfo.argtypes = [
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    _setupapi.SetupDiEnumDeviceInfo.restype = wt.BOOL
    _setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVINFO_DATA), wt.DWORD,
        ctypes.POINTER(wt.DWORD), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)
    ]
    _setupapi.SetupDiGetDeviceRegistryPropertyW.restype = wt.BOOL
    _setupapi.SetupDiOpenDevRegKey.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVINFO_DATA), wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD
    ]
    _setupapi.SetupDiOpenDevRegKey.restype = wt.HKEY
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = wt.BOOL

    # advapi32 签名声明
    _advapi32.RegQueryValueExW.argtypes = [
        wt.HKEY, wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wt.DWORD),
        ctypes.c_void_p, ctypes.POINTER(wt.DWORD)
    ]
    _advapi32.RegQueryValueExW.restype = wt.LONG
    _advapi32.RegCloseKey.argtypes = [wt.HKEY]
    _advapi32.RegCloseKey.restype = wt.LONG

    # hid.dll 签名声明
    _hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    _hid.HidD_GetHidGuid.restype = None
    _hid.HidD_GetAttributes.argtypes = [wt.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    _hid.HidD_GetAttributes.restype = wt.BOOLEAN
    _hid.HidD_GetProductString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetProductString.restype = wt.BOOLEAN
    _hid.HidD_GetManufacturerString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetManufacturerString.restype = wt.BOOLEAN
    _hid.HidD_GetSerialNumberString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetSerialNumberString.restype = wt.BOOLEAN

    def _read_win_hid_metadata(handle: Any) -> tuple[str, str, str, int]:
        """读取 Windows HID 设备的 Product / Manufacturer / SerialNumber 与 VersionNumber。"""
        prod, mfg, serial, ver = "", "", "", 0
        try:
            attr = HIDD_ATTRIBUTES()
            attr.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
            if _hid.HidD_GetAttributes(handle, ctypes.byref(attr)):
                ver = int(attr.VersionNumber)
        except Exception:
            pass
        buf = ctypes.create_unicode_buffer(256)
        try:
            if _hid.HidD_GetProductString(handle, buf, ctypes.sizeof(buf)):
                prod = buf.value.strip()
        except Exception:
            pass
        try:
            buf.value = ""
            if _hid.HidD_GetManufacturerString(handle, buf, ctypes.sizeof(buf)):
                mfg = buf.value.strip()
        except Exception:
            pass
        try:
            buf.value = ""
            if _hid.HidD_GetSerialNumberString(handle, buf, ctypes.sizeof(buf)):
                serial = buf.value.strip()
        except Exception:
            pass
        return prod, mfg, serial, ver

    # winusb.dll 懒加载（Windows 8/10/11 原生内置）
    _winusb_dll: Any = None

    def _get_winusb() -> Any:
        global _winusb_dll
        if _winusb_dll is None:
            dll = ctypes.WinDLL("winusb", use_last_error=True)
            dll.WinUsb_Initialize.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
            dll.WinUsb_Initialize.restype = wt.BOOL
            dll.WinUsb_Free.argtypes = [ctypes.c_void_p]
            dll.WinUsb_Free.restype = wt.BOOL
            dll.WinUsb_GetCurrentAlternateSetting.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte)]
            dll.WinUsb_GetCurrentAlternateSetting.restype = wt.BOOL
            dll.WinUsb_QueryInterfaceSettings.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_void_p]
            dll.WinUsb_QueryInterfaceSettings.restype = wt.BOOL
            dll.WinUsb_ControlTransfer.argtypes = [
                ctypes.c_void_p, WINUSB_SETUP_PACKET, ctypes.c_void_p,
                wt.ULONG, ctypes.POINTER(wt.ULONG), ctypes.POINTER(OVERLAPPED)
            ]
            dll.WinUsb_ControlTransfer.restype = wt.BOOL
            dll.WinUsb_SetPipePolicy.argtypes = [
                ctypes.c_void_p, ctypes.c_ubyte, wt.ULONG, wt.ULONG, ctypes.c_void_p
            ]
            dll.WinUsb_SetPipePolicy.restype = wt.BOOL
            _winusb_dll = dll
        return _winusb_dll

    def _enum_interface_paths(class_guid: GUID, *, instance: int | None = None) -> list[tuple[str, str, str]]:
        """枚举指定设备接口 GUID 下的全部现存设备路径，返回 [(path, service, desc), ...]。"""
        hinfo = _setupapi.SetupDiGetClassDevsW(
            ctypes.byref(class_guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
        )
        if not hinfo or hinfo == INVALID_HANDLE_VALUE:
            return []
        results: list[tuple[str, str, str]] = []
        try:
            idx = 0
            detail_cb = 8 if _IS_64BIT else 6
            while True:
                if_data = SP_DEVICE_INTERFACE_DATA()
                if_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
                if not _setupapi.SetupDiEnumDeviceInterfaces(
                    hinfo, None, ctypes.byref(class_guid), idx, ctypes.byref(if_data)
                ):
                    break
                idx += 1

                req_size = wt.DWORD(0)
                _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hinfo, ctypes.byref(if_data), None, 0, ctypes.byref(req_size), None
                )
                if req_size.value < detail_cb + 2:
                    continue
                buf = ctypes.create_string_buffer(req_size.value)
                struct.pack_into("<I", buf, 0, detail_cb)
                dev_data = SP_DEVINFO_DATA()
                dev_data.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
                if not _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hinfo, ctypes.byref(if_data), buf, req_size.value, None, ctypes.byref(dev_data)
                ):
                    continue
                if instance is not None and dev_data.DevInst != instance:
                    continue
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                service = _get_dev_reg_str(hinfo, dev_data, SPDRP_SERVICE)
                desc = _get_dev_reg_str(hinfo, dev_data, SPDRP_DEVICEDESC)
                results.append((path, service, desc))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hinfo)
        return results

    def _get_dev_reg_str(hinfo: Any, dev_data: SP_DEVINFO_DATA, prop: int) -> str:
        buf = ctypes.create_unicode_buffer(512)
        req = wt.DWORD(0)
        ok = _setupapi.SetupDiGetDeviceRegistryPropertyW(
            hinfo, ctypes.byref(dev_data), prop, None, buf, ctypes.sizeof(buf), ctypes.byref(req)
        )
        return buf.value if ok else ""

    def _get_dev_reg_multi_str(hinfo: Any, dev_data: SP_DEVINFO_DATA, prop: int) -> list[str]:
        buf = ctypes.create_unicode_buffer(1024)
        req = wt.DWORD(0)
        ok = _setupapi.SetupDiGetDeviceRegistryPropertyW(
            hinfo, ctypes.byref(dev_data), prop, None, buf, ctypes.sizeof(buf), ctypes.byref(req)
        )
        if not ok:
            return []
        raw = ctypes.wstring_at(buf, req.value // 2)
        return [s for s in raw.split("\x00") if s]

    def _get_winusb_interface_guids(hinfo: Any, dev_data: SP_DEVINFO_DATA) -> list[str]:
        """读取设备注册表键里的 DeviceInterfaceGUIDs / DeviceInterfaceGUID（适配 Zadig WinUSB）。"""
        hkey = _setupapi.SetupDiOpenDevRegKey(
            hinfo, ctypes.byref(dev_data), DICS_FLAG_GLOBAL, 0, DIREG_DEV, KEY_READ
        )
        if not hkey or hkey == INVALID_HANDLE_VALUE:
            return []
        guids: list[str] = []
        try:
            for val_name in ("DeviceInterfaceGUIDs", "DeviceInterfaceGUID"):
                buf = ctypes.create_unicode_buffer(512)
                cb = wt.DWORD(ctypes.sizeof(buf))
                vtype = wt.DWORD(0)
                rc = _advapi32.RegQueryValueExW(
                    hkey, val_name, None, ctypes.byref(vtype), buf, ctypes.byref(cb)
                )
                if rc == 0 and cb.value >= 2:
                    raw = ctypes.wstring_at(buf, cb.value // 2)
                    for item in raw.split("\x00"):
                        item = item.strip()
                        if item.startswith("{") and item.endswith("}"):
                            guids.append(item)
        finally:
            _advapi32.RegCloseKey(hkey)
        return guids

    class WinHidTransport(HidTransport):
        """Windows 原生免驱 HID 传输实现（基于 Overlapped I/O，精确支持读写超时）。"""

        def __init__(self, path: str):
            self.path = path
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 G3 HID 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._ev_read = _kernel32.CreateEventW(None, True, False, None)
            self._ev_write = _kernel32.CreateEventW(None, True, False, None)
            if not self._ev_read or not self._ev_write:
                self.close()
                raise TransportError("无法创建 Windows HID 读写事件")

        def write_report(self, data: bytes) -> int:
            if not self._handle:
                raise TransportError("HID 句柄已关闭")
            _kernel32.ResetEvent(self._ev_write)
            ov = OVERLAPPED()
            ov.hEvent = self._ev_write
            buf = ctypes.create_string_buffer(data, len(data))
            written = wt.DWORD(0)
            ok = _kernel32.WriteFile(
                self._handle, buf, len(data), ctypes.byref(written), ctypes.byref(ov)
            )
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    raise _transfer_error(f"HID 写入失败，Win32 错误码 {err}", err)
                wres = _kernel32.WaitForSingleObject(self._ev_write, 3000)
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    # 取消也是异步的，等系统释放 OVERLAPPED 与缓冲区再返回。
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(written), True)
                    raise TransportError("HID 写入超时" if wres == WAIT_TIMEOUT else f"HID 写入等待异常: {wres}")
                if not _kernel32.GetOverlappedResult(
                    self._handle, ctypes.byref(ov), ctypes.byref(written), False
                ):
                    err = ctypes.get_last_error()
                    raise _transfer_error(f"HID 写入完成查询失败，Win32 错误码 {err}", err)
            return int(written.value)

        def read_report(self, timeout_ms: int = 1000) -> bytes:
            if not self._handle:
                raise TransportError("HID 句柄已关闭")
            _kernel32.ResetEvent(self._ev_read)
            ov = OVERLAPPED()
            ov.hEvent = self._ev_read
            buf = ctypes.create_string_buffer(65)
            nread = wt.DWORD(0)
            ok = _kernel32.ReadFile(
                self._handle, buf, 65, ctypes.byref(nread), ctypes.byref(ov)
            )
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    raise _transfer_error(f"HID 读取失败，Win32 错误码 {err}", err)
                wres = _kernel32.WaitForSingleObject(self._ev_read, max(1, int(timeout_ms)))
                if wres == WAIT_TIMEOUT:
                    _kernel32.CancelIo(self._handle)
                    ok2 = _kernel32.GetOverlappedResult(
                        self._handle, ctypes.byref(ov), ctypes.byref(nread), True
                    )
                    if ok2 and nread.value > 0:
                        return buf.raw[: nread.value]
                    if not ok2:
                        err = ctypes.get_last_error()
                        if err != 995:  # ERROR_OPERATION_ABORTED 是取消超时读取的正常结果
                            raise _transfer_error(f"HID 读取失败，Win32 错误码 {err}", err)
                    return b""
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(nread), True)
                    raise TransportError(f"HID 等待事件异常: {wres}")
                if not _kernel32.GetOverlappedResult(
                    self._handle, ctypes.byref(ov), ctypes.byref(nread), False
                ):
                    err = ctypes.get_last_error()
                    raise _transfer_error(f"HID 读取完成查询失败，Win32 错误码 {err}", err)
            return buf.raw[: nread.value]

        def close(self) -> None:
            for attr in ("_ev_read", "_ev_write", "_handle"):
                h = getattr(self, attr, None)
                if h and h != INVALID_HANDLE_VALUE:
                    _kernel32.CloseHandle(h)
                setattr(self, attr, None)

    class WinUsbControlTransport(DfuControlTransport):
        """Windows 原生 WinUSB (winusb.dll) Control Transfer 实现，兼容 Zadig WinUSB 驱动。"""

        max_control_transfer = 4096  # WinUsb_ControlTransfer 的 Buffer 最大为 4 KiB

        def __init__(self, path: str):
            self.path = path
            self._winusb = _get_winusb()
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 WinUSB 设备 ({path}), Win32 错误码 {err}")
            self._file = h
            self._iface = ctypes.c_void_p(0)
            if not self._winusb.WinUsb_Initialize(h, ctypes.byref(self._iface)):
                err = ctypes.get_last_error()
                _kernel32.CloseHandle(h)
                self._file = None
                raise TransportError(f"WinUsb_Initialize 失败，Win32 错误码 {err}")
            vp = _parse_vid_pid(path)
            if vp in KNOWN_TARGETS:
                alt = ctypes.c_ubyte()
                if not self._winusb.WinUsb_GetCurrentAlternateSetting(self._iface, ctypes.byref(alt)) or alt.value:
                    self.close()
                    raise TransportError("无法确认 WinUSB 当前为 AltSetting 0，请重新连接")
                # 配置描述符列出整台设备的接口。还必须确认当前句柄本身就是要操作的接口。
                iface = ctypes.create_string_buffer(9)
                if (not self._winusb.WinUsb_QueryInterfaceSettings(self._iface, 0, iface)
                        or iface.raw[:4] != b"\x09\x04\x00\x00"
                        or (vp == (G2_VID, G2_PID) and iface.raw[5:8] != b"\xfe\x01\x02")):
                    self.close()
                    raise TransportError("WinUSB 句柄未绑定到目标 DFU 接口 0，请重新扫描")
            self._timeout_ms = -1
            self._set_timeout(5000)

        def _set_timeout(self, timeout_ms: int) -> None:
            t = max(200, int(timeout_ms))
            if t == self._timeout_ms:
                return
            val = wt.ULONG(t)
            # PIPE_TRANSFER_TIMEOUT = 0x03 on default control pipe 0x00
            if self._winusb.WinUsb_SetPipePolicy(self._iface, 0x00, 0x03, ctypes.sizeof(val), ctypes.byref(val)):
                self._timeout_ms = t

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            if len(data) > self.max_control_transfer:
                raise TransportError(f"WinUSB Control OUT 超过 {self.max_control_transfer} 字节上限")
            self._set_timeout(timeout_ms)
            pkt = WINUSB_SETUP_PACKET(
                bm_request_type & 0xFF, b_request & 0xFF, w_value & 0xFFFF, w_index & 0xFFFF, len(data)
            )
            buf = ctypes.create_string_buffer(data, len(data)) if data else None
            xfer = wt.ULONG(0)
            ok = self._winusb.WinUsb_ControlTransfer(
                self._iface, pkt, buf, len(data), ctypes.byref(xfer), None
            )
            if not ok:
                err = ctypes.get_last_error()
                raise _transfer_error(f"WinUSB Control OUT 失败（req=0x{b_request:02X}, err={err}）", err)
            return int(xfer.value)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            if not 0 <= length <= self.max_control_transfer:
                raise TransportError(f"WinUSB Control IN 长度必须在 0..{self.max_control_transfer} 字节内")
            self._set_timeout(timeout_ms)
            pkt = WINUSB_SETUP_PACKET(
                bm_request_type & 0xFF, b_request & 0xFF, w_value & 0xFFFF, w_index & 0xFFFF, length
            )
            buf = ctypes.create_string_buffer(max(1, length))
            xfer = wt.ULONG(0)
            ok = self._winusb.WinUsb_ControlTransfer(
                self._iface, pkt, buf, length, ctypes.byref(xfer), None
            )
            if not ok:
                err = ctypes.get_last_error()
                raise _transfer_error(f"WinUSB Control IN 失败（req=0x{b_request:02X}, err={err}）", err)
            return buf.raw[: xfer.value]

        def close(self) -> None:
            if getattr(self, "_iface", None):
                self._winusb.WinUsb_Free(self._iface)
                self._iface = None
            if getattr(self, "_file", None):
                _kernel32.CloseHandle(self._file)
                self._file = None

    class WinStTub30Transport(DfuControlTransport):
        """原生对接Godox原版 G2 `STTub30.sys` 驱动（无需闭源 STDFU.dll）。

        IOCTL 控制码与 20 字节 `CNTRPIPE_RQ` 结构均与 ST 官方 `STTubeDevice/IoCode.h`、
        `STDevice.cpp` 及 `STDFU.cpp` 逐字节核对：
        - 0x00222004: PU_GET_CONFIG_DESCRIPTOR (输入 1B config_idx)
        - 0x00222008: PU_GET_DEVICE_DESCRIPTOR (输入空，输出 18B)
        - 0x0022200C: PU_GET_STRING_DESCRIPTOR (输入 3B [idx, lang])
        - 0x00222010: PU_CONFIG / SELECT_INTERFACE (输入 3B [cfg, iface, alt])
        - 0x00222014: PU_VENDOR_REQUEST / CONTROL_PIPE_REQUEST (输入 20B CNTRPIPE_RQ + OUT data)
        - 0x0022201C: PU_SET_TIMEOUT (输入 4B ULONG ms，防止擦除/卡死时驱动永久挂起)
        """

        IOCTL_GET_CONFIG_DESC = 0x00222004
        IOCTL_GET_DEVICE_DESC = 0x00222008
        IOCTL_GET_STRING_DESC = 0x0022200C
        IOCTL_SELECT_INTERFACE = 0x00222010
        IOCTL_CONTROL_PIPE_RQ = 0x00222014
        IOCTL_SET_TIMEOUT = 0x0022201C
        # 保留向后兼容别名（旧常量 0x222030 实为 PU_NB_FRAMES_BUFFER，已修正指向 PU_GET_CONFIG_DESCRIPTOR）
        IOCTL_GET_DESCRIPTOR = IOCTL_GET_CONFIG_DESC

        # URB_FUNCTION 映射（对照 STDFU.dll: Class Interface = 0x001B）
        URB_FUNC_CLASS_DEVICE = 0x001A
        URB_FUNC_CLASS_INTERFACE = 0x001B
        URB_FUNC_CLASS_ENDPOINT = 0x001C
        URB_FUNC_VENDOR_DEVICE = 0x0017
        URB_FUNC_VENDOR_INTERFACE = 0x0018

        def __init__(self, path: str, *, probe_only: bool = False):
            self.path = path
            self._overlapped = True
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                # 极少数旧版 STTub30 环境退回同步句柄（配合 PU_SET_TIMEOUT 驱动层超时）
                self._overlapped = False
                h = _kernel32.CreateFileW(
                    path,
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    0,
                    None,
                )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 STTub30 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._ev = _kernel32.CreateEventW(None, True, False, None) if self._overlapped else None
            if self._overlapped and not self._ev:
                self.close()
                raise TransportError("无法创建 STTub30 读写事件")
            self._driver_timeout_ms = -1
            if probe_only:
                # 枚举仅使用 GET_*_DESCRIPTOR，不能为识别候选接口而切换配置或分区。
                return
            self._set_driver_timeout(5000)
            # 选择 Configuration 0 / Interface 0 / AltSetting 0（Internal Flash）
            try:
                self._select_interface(0, 0, 0)
            except TransportError:
                self.close()
                raise

        def _ioctl(
            self,
            code: int,
            in_bytes: bytes | None,
            out_len: int,
            *,
            timeout_ms: int = 5000,
            op_desc: str = "IOCTL",
        ) -> tuple[bool, bytes, int]:
            in_buf = ctypes.create_string_buffer(in_bytes, len(in_bytes)) if in_bytes else None
            in_len = len(in_bytes) if in_bytes else 0
            out_buf = ctypes.create_string_buffer(max(1, out_len)) if out_len > 0 else None
            ret = wt.DWORD(0)

            if not self._overlapped or not self._ev:
                ok = _kernel32.DeviceIoControl(
                    self._handle, code, in_buf, in_len, out_buf, out_len, ctypes.byref(ret), None
                )
                if not ok:
                    return False, b"", int(ctypes.get_last_error())
                return True, (out_buf.raw[: ret.value] if out_buf is not None else b""), 0

            _kernel32.ResetEvent(self._ev)
            ov = OVERLAPPED()
            ov.hEvent = self._ev
            ok = _kernel32.DeviceIoControl(
                self._handle, code, in_buf, in_len, out_buf, out_len, ctypes.byref(ret), ctypes.byref(ov)
            )
            if not ok:
                err = int(ctypes.get_last_error())
                if err != ERROR_IO_PENDING:
                    return False, b"", err
                wait_ms = max(200, int(timeout_ms))
                wres = _kernel32.WaitForSingleObject(self._ev, wait_ms)
                if wres == WAIT_TIMEOUT:
                    _kernel32.CancelIo(self._handle)
                    # 系统释放 OVERLAPPED 和缓冲区前，不能返回或启动下一次读写。
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(ret), True)
                    raise TransportError(
                        f"STTub30 {op_desc} 超时（{wait_ms}ms 内设备无响应；请检查是否已拆下电池并关机、"
                        f"使用 USB-A 转 Type-C 数据线直插后置 USB 2.0 口，或用 Zadig 将 DFU 驱动切至 WinUSB）"
                    )
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(ret), True)
                    return False, b"", int(wres)
                if not _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(ret), False):
                    return False, b"", int(ctypes.get_last_error())
            return True, (out_buf.raw[: ret.value] if out_buf is not None else b""), 0

        def _set_driver_timeout(self, timeout_ms: int) -> None:
            t = max(500, int(timeout_ms))
            if t == self._driver_timeout_ms:
                return
            try:
                ok, _data, _err = self._ioctl(
                    self.IOCTL_SET_TIMEOUT,
                    struct.pack("<I", t),
                    0,
                    timeout_ms=1000,
                    op_desc="PU_SET_TIMEOUT",
                )
                if ok:
                    self._driver_timeout_ms = t
            except TransportError:
                pass

        def _select_interface(self, cfg_idx: int, iface_idx: int, alt_idx: int) -> None:
            ok, _, err = self._ioctl(
                self.IOCTL_SELECT_INTERFACE,
                bytes([cfg_idx, iface_idx, alt_idx]),
                0,
                timeout_ms=2000,
                op_desc="PU_CONFIG",
            )
            if not ok:
                raise _transfer_error(f"STTub30 无法选择内部 Flash 接口（err={err}）", err)

        @classmethod
        def _urb_function_from_bmreq(cls, bm_request_type: int) -> int:
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            if req_type == 1:  # Class
                return {
                    0: cls.URB_FUNC_CLASS_DEVICE,
                    1: cls.URB_FUNC_CLASS_INTERFACE,
                    2: cls.URB_FUNC_CLASS_ENDPOINT,
                }.get(recipient, cls.URB_FUNC_CLASS_INTERFACE)
            if req_type == 2:  # Vendor
                return {
                    0: cls.URB_FUNC_VENDOR_DEVICE,
                    1: cls.URB_FUNC_VENDOR_INTERFACE,
                }.get(recipient, cls.URB_FUNC_VENDOR_INTERFACE)
            return cls.URB_FUNC_CLASS_INTERFACE

        def _pack_cntrpipe_rq(
            self,
            bm_request_type: int,
            direction: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
        ) -> bytes:
            # 20 字节 CNTRPIPE_RQ（与 ST 官方 STDevice.cpp & STDFU.dll 逐字段核对）
            w_func = self._urb_function_from_bmreq(bm_request_type)
            return struct.pack(
                "<HHIBBHHHI",
                w_func,
                0,
                direction,
                b_request & 0xFF,
                0,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
                0,
                length & 0xFFFFFFFF,
            )

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            self._set_driver_timeout(timeout_ms)
            hdr = self._pack_cntrpipe_rq(bm_request_type, 0, b_request, w_value, w_index, len(data))
            payload = hdr + data
            ok, _out, err = self._ioctl(
                self.IOCTL_CONTROL_PIPE_RQ,
                payload,
                0,
                timeout_ms=timeout_ms,
                op_desc=f"Control OUT (req=0x{b_request:02X})",
            )
            if not ok:
                raise _transfer_error(f"STTub30 Control OUT 失败（req=0x{b_request:02X}, err={err}）", err)
            return len(data)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            # 拦截标准 GET_DESCRIPTOR 走 STTub30 专用 IOCTL（与 STDevice.cpp 一致）
            if bm_request_type == 0x80 and b_request == 0x06:
                desc_type = (w_value >> 8) & 0xFF
                desc_idx = w_value & 0xFF
                if desc_type == 0x03:
                    return b""  # 改由 get_string_descriptor 处理
                if desc_type == 0x01:
                    ok, raw, err = self._ioctl(
                        self.IOCTL_GET_DEVICE_DESC,
                        None,
                        max(18, length),
                        timeout_ms=timeout_ms,
                        op_desc="PU_GET_DEVICE_DESCRIPTOR",
                    )
                    if not ok:
                        raise _transfer_error(f"STTub30 GET_DEVICE_DESCRIPTOR 失败 (err={err})", err)
                    return raw[:length]
                if desc_type == 0x02:
                    # STDevice.cpp: PU_GET_CONFIG_DESCRIPTOR (0x222004), 输入 1 字节 config_idx
                    ok, raw, err = self._ioctl(
                        self.IOCTL_GET_CONFIG_DESC,
                        bytes([desc_idx & 0xFF]),
                        max(512, length),
                        timeout_ms=timeout_ms,
                        op_desc="PU_GET_CONFIG_DESCRIPTOR",
                    )
                    if not ok:
                        raise _transfer_error(f"STTub30 GET_CONFIG_DESCRIPTOR 失败 (err={err})", err)
                    return raw[:length]

            self._set_driver_timeout(timeout_ms)
            hdr = self._pack_cntrpipe_rq(bm_request_type, 1, b_request, w_value, w_index, length)
            ok, raw, err = self._ioctl(
                self.IOCTL_CONTROL_PIPE_RQ,
                hdr,
                max(1, length),
                timeout_ms=timeout_ms,
                op_desc=f"Control IN (req=0x{b_request:02X})",
            )
            if not ok:
                raise _transfer_error(f"STTub30 Control IN 失败（req=0x{b_request:02X}, err={err}）", err)
            return raw

        def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
            # ST 官方 STDevice.cpp 发送 [idx, 0x04, 0x09] (>BH)，部分新版封装发送 [idx, 0x09, 0x04] (<BH)；
            # 双字节序依次尝试，确保各版 STTub30 驱动均可准确读出 @Internal Flash 分区表。
            for fmt in (">BH", "<BH"):
                try:
                    ok, raw, _err = self._ioctl(
                        self.IOCTL_GET_STRING_DESC,
                        struct.pack(fmt, index & 0xFF, lang_id),
                        512,
                        timeout_ms=2000,
                        op_desc=f"PU_GET_STRING_DESCRIPTOR({index})",
                    )
                except TransportError:
                    continue
                if not ok or len(raw) <= 2:
                    continue
                if raw[1] == 0x03:
                    if not 2 <= raw[0] <= len(raw) or raw[0] % 2:
                        continue
                    raw = raw[2:raw[0]]
                try:
                    text = raw.decode("utf-16-le").rstrip("\x00")
                except UnicodeDecodeError:
                    continue
                if text:
                    return text
            return ""

        def close(self) -> None:
            if getattr(self, "_ev", None):
                _kernel32.CloseHandle(self._ev)
                self._ev = None
            if getattr(self, "_handle", None):
                _kernel32.CloseHandle(self._handle)
                self._handle = None

    class WinLibusb0Transport(DfuControlTransport):
        """原生对接 G1 libusb0.sys。命令与 24 字节请求布局见 libusb-win32 driver_api.h。"""

        IOCTL_SET_CONFIG = 0x00222004
        IOCTL_GET_DESCRIPTOR = 0x00222024
        IOCTL_VENDOR_WRITE = 0x00222030
        IOCTL_VENDOR_READ = 0x00222034
        IOCTL_CLAIM_INTERFACE = 0x00222054
        IOCTL_RELEASE_INTERFACE = 0x00222058
        IOCTL_GET_DEVICE_PROPERTY = 0x00222400

        def __init__(
            self, path: str, *, interface: int = 0, expected: tuple[int, int],
            pdo: str = "", selection: DeviceInfo | None = None, probe_only: bool = False,
        ):
            self.path = path
            self.interface = interface
            numeric = path.lower().startswith("\\\\.\\libusb0-")
            if numeric and (not pdo or (not probe_only and selection is None)):
                raise TransportError("libusb0 数字槽缺少设备实例，请重新扫描")
            if not numeric and _parse_vid_pid(path) != expected:
                raise TransportError("libusb0 接口路径与 VID/PID 不符，请重新扫描")
            h = _kernel32.CreateFileW(
                path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                None, OPEN_EXISTING, 0, None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 libusb0 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._claimed = False
            try:
                # 数字槽可以在扫描与打开之间被同 PID 的另一台设备复用。
                # 在实际执行 SET_CONFIGURATION 的同一句柄上重新读取物理设备对象名和序列号。
                if numeric and _libusb0_pdo(h) != pdo:
                    raise TransportError("libusb0 数字槽无法确认设备实例，请重新扫描")
                self.serial_number = _windows_g1_serial(self, expected)
                if probe_only:
                    return
                if selection is not None:
                    _check_windows_g1_selection(selection, self.serial_number)
                if not self._simple_ioctl(self.IOCTL_SET_CONFIG, struct.pack("<6I", 5000, 1, 0, 0, 0, 0)):
                    raise TransportError("libusb0 设置配置失败，请重新连接并扫描设备")
                if not self._simple_ioctl(self.IOCTL_CLAIM_INTERFACE, struct.pack("<6I", 5000, interface, 0, 0, 0, 0)):
                    raise TransportError("无法独占 libusb0 DFU 接口，请关闭其他升级程序并重新扫描")
                self._claimed = True
            except Exception:
                self.close()
                raise

        def _simple_ioctl(self, code: int, req24: bytes) -> bool:
            in_buf = ctypes.create_string_buffer(req24, len(req24))
            ret = wt.DWORD(0)
            return bool(
                _kernel32.DeviceIoControl(
                    self._handle, code, in_buf, len(req24), None, 0, ctypes.byref(ret), None
                )
            )

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            hdr = struct.pack(
                "<IIIIII",
                timeout_ms,
                req_type,
                recipient,
                b_request & 0xFF,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
            )
            payload = hdr + data
            in_buf = ctypes.create_string_buffer(payload, len(payload))
            ret = wt.DWORD(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                self.IOCTL_VENDOR_WRITE,
                in_buf,
                len(payload),
                None,
                0,
                ctypes.byref(ret),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise _transfer_error(f"libusb0 Control OUT 失败（req=0x{b_request:02X}, err={err}）", err)
            return len(data)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            if bm_request_type == 0x80 and b_request == 0x06:
                data = _libusb0_descriptor(self._handle, w_value, w_index, length, timeout_ms)
                if not data:
                    raise TransportError("无法核验 libusb0 描述符，请重新扫描")
                return data
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            hdr = struct.pack(
                "<IIIIII",
                timeout_ms,
                req_type,
                recipient,
                b_request & 0xFF,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
            )
            in_buf = ctypes.create_string_buffer(hdr, len(hdr))
            out_buf = ctypes.create_string_buffer(max(1, length))
            ret = wt.DWORD(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                self.IOCTL_VENDOR_READ,
                in_buf,
                len(hdr),
                out_buf,
                length,
                ctypes.byref(ret),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise _transfer_error(f"libusb0 Control IN 失败（req=0x{b_request:02X}, err={err}）", err)
            return out_buf.raw[: ret.value]

        def close(self) -> None:
            if getattr(self, "_handle", None):
                if getattr(self, "_claimed", False):
                    self._simple_ioctl(
                        self.IOCTL_RELEASE_INTERFACE,
                        struct.pack("<II", 2000, self.interface) + b"\x00" * 16,
                    )
                    self._claimed = False
                _kernel32.CloseHandle(self._handle)
                self._handle = None

    def _libusb0_read(handle: Any, code: int, request: bytes, length: int) -> bytes:
        buf = ctypes.create_string_buffer(request, len(request))
        out = ctypes.create_string_buffer(length)
        ret = wt.DWORD(0)
        if not _kernel32.DeviceIoControl(
            handle, code, buf, len(request), out, length, ctypes.byref(ret), None,
        ) or ret.value > length:
            return b""
        return out.raw[:ret.value]

    def _libusb0_descriptor(handle: Any, value: int, lang: int, length: int, timeout_ms: int = 1000) -> bytes:
        # libusb_request.descriptor: type, index, language_id, recipient
        request = struct.pack("<6I", timeout_ms, value >> 8, value & 0xFF, lang, 0, 0)
        return _libusb0_read(handle, WinLibusb0Transport.IOCTL_GET_DESCRIPTOR, request, length)

    def _libusb0_vid_pid(handle: Any) -> tuple[int, int] | None:
        return _descriptor_vid_pid(_libusb0_descriptor(handle, 0x0100, 0, 18))

    def _libusb0_pdo(handle: Any) -> str:
        # 内核 DevicePropertyPhysicalDeviceObjectName = 11，区别于 SetupAPI 的 SPDRP 值 14。
        request = struct.pack("<6I", 1000, 11, 0, 0, 0, 0)
        raw = _libusb0_read(handle, WinLibusb0Transport.IOCTL_GET_DEVICE_PROPERTY, request, 1024)
        try:
            return raw.decode("utf-16-le").rstrip("\0").casefold()
        except UnicodeDecodeError:
            return ""

    def _find_libusb0_symbolic_path(vid: int, pid: int, pdo: str) -> str | None:
        """老驱动无法证明槽位归属时不回退，单台同 VID/PID 也不例外。"""
        if not pdo:
            return None
        match = None
        for i in range(1, 65):
            path = f"\\\\.\\libusb0-{i:04d}"
            h = _kernel32.CreateFileW(
                path, GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None
            )
            if not h or h == INVALID_HANDLE_VALUE:
                continue
            try:
                if _libusb0_pdo(h) == pdo and _libusb0_vid_pid(h) == (vid, pid):
                    if match is not None:
                        return None
                    match = path
            finally:
                _kernel32.CloseHandle(h)
        return match


# ---------------------------------------------------------------------------
# 跨平台可选后端（Linux / macOS 或用户已安装 pyusb / hidapi 时自动启用）
# ---------------------------------------------------------------------------


def _get_pyusb_backend() -> Any:
    """为 macOS / Linux / 冻结态应用自动定位 libusb-1.0 动态库，避免 No backend available。"""
    try:
        import usb.backend.libusb1 as libusb1  # type: ignore[import-not-found]
    except ImportError:
        return None
    bundle_root = getattr(sys, "_MEIPASS", None)
    search_dirs: list[str] = []
    if bundle_root:
        search_dirs.append(bundle_root)
    if sys.platform == "darwin":
        search_dirs.extend(["/opt/homebrew/lib", "/usr/local/lib", "/opt/local/lib"])

    def _find_lib(name: str) -> str | None:
        for d in search_dirs:
            for cand in (f"lib{name}.dylib", f"lib{name}.0.dylib", f"lib{name}.so", f"lib{name}.so.0"):
                full = os.path.join(d, cand)
                if os.path.isfile(full):
                    return full
        return None

    be = libusb1.get_backend(find_library=_find_lib)
    return be or libusb1.get_backend()


def _scan_id(protocol: str, vid: int, pid: int, path: str, serial: str, *details: str) -> str:
    # scan 和 flash 会分别枚举。序号会随其它设备插拔而改变，不能用作刷写目标。
    identity = "\0".join((f"{vid:04X}:{pid:04X}", path, serial, *details)).encode("utf-8")
    return f"{protocol.lower()}:{hashlib.sha256(identity).hexdigest()[:20]}"


def _g3_scan_keys(
    path: str, serial: str, v2: bool | None, model: str, product: str, bcd: int,
) -> tuple[str, str]:
    """CLI 选择 ID 和 Studio 硬件指纹使用同一份探测结果。"""
    generation = "unknown" if v2 is None else str(int(v2))
    # V2 缺少 A1 型号时不能用产品字符串代替，否则可能命中上次的有效选择。
    label = model if v2 else product
    selection = _scan_id("G3", G3_VID, G3_PID, path, serial, generation, label.lower(), f"{bcd:04X}")
    hardware = f"G3:{G3_VID:04X}:{G3_PID:04X}:v2={generation}:{label}:{serial}:{bcd:04X}:{path}"
    return selection, hardware


def _pyusb_path(dev: Any) -> str:
    return f"bus{getattr(dev, 'bus', None)}:addr{getattr(dev, 'address', None)}"


def _pyusb_serial(dev: Any) -> str:
    try:
        return str(dev.serial_number or "").strip()
    except (AttributeError, ValueError, OSError, NotImplementedError):
        return ""


def _pyusb_g2_layout(dev: Any) -> str:
    """扫描只读当前配置，不为读取分区表切换配置或占用接口。开刷前仍需现场复核。"""
    try:
        interface = dev.get_active_configuration()[(0, 0)]
        if (interface.bInterfaceClass, interface.bInterfaceSubClass, interface.bInterfaceProtocol) != (0xFE, 1, 2):
            return ""
        if not interface.iInterface:
            return ""
        import usb.util  # type: ignore[import-not-found]
        return str(usb.util.get_string(dev, interface.iInterface) or "").strip()
    except (AttributeError, ImportError, KeyError, IndexError, ValueError, OSError, NotImplementedError):
        return ""


def _select_pyusb_device(devices, path: str, serial: str):
    # VID/PID 只确定引导程序类型。扫描后即使枚举顺序发生变化，也必须使用选中的端点。
    matches = [d for d in devices if not path or _pyusb_path(d) == path]
    if serial:
        matches = [d for d in matches if _pyusb_serial(d) == serial]
    if len(matches) != 1:
        raise TransportError("原 USB 设备已断开、发生变化或无法唯一识别，请重新扫描并选择设备")
    return matches[0]


class PyUsbControlTransport(DfuControlTransport):
    """基于可选第三方 `pyusb` (usb.core) 的跨平台 DFU 控制传输。"""

    def __init__(self, vid: int, pid: int, *, interface: int = 0, path: str = "", serial: str = ""):
        if sys.platform.startswith("linux") or sys.platform == "win32":
            # libusb linux_usbfs / windows_winusb 对控制传输的数据阶段限制为 4 KiB。
            self.max_control_transfer = 4096
        try:
            import usb.core  # type: ignore[import-not-found]
            import usb.util  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TransportError("未安装 pyusb") from exc
        backend = _get_pyusb_backend()
        try:
            devices = usb.core.find(find_all=True, idVendor=vid, idProduct=pid, backend=backend)
            dev = _select_pyusb_device(devices or (), path, serial)
        except (OSError, ValueError) as exc:
            raise _transfer_error(f"无法重新枚举 DFU 设备，请重新扫描：{exc}", exc) from exc
        self._usb_util = usb.util
        self._dev = dev
        self._interface = interface
        self._detached = False
        try:
            if dev.is_kernel_driver_active(interface):
                dev.detach_kernel_driver(interface)
                self._detached = True
        except Exception:
            pass
        configured = True
        try:
            dev.set_configuration()
        except Exception:
            # 部分系统拒绝重复设置已激活的配置。此时不能假定当前分区为 Alt 0。
            configured = False
        try:
            usb.util.claim_interface(dev, interface)
        except Exception as exc:
            self._dispose()
            raise TransportError(f"无法独占 DFU 接口，请关闭其他升级程序并检查 USB 权限：{exc}") from exc
        if not configured and (vid, pid) == (G2_VID, G2_PID):
            try:
                # 标准 GET_INTERFACE 返回当前有效的 Alternate Setting。
                if self.control_in(0x81, 0x0A, 0, interface, 1, timeout_ms=1500) != b"\x00":
                    raise TransportError("当前并非 G2 内部 Flash（AltSetting 0），请重新连接")
            except TransportError:
                self.close()
                raise

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000
    ) -> int:
        try:
            return int(
                self._dev.ctrl_transfer(
                    bm_request_type, b_request, w_value, w_index, data, timeout=timeout_ms
                )
            )
        except Exception as exc:
            raise _transfer_error(f"pyusb Control OUT 失败: {exc}", exc) from exc

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000
    ) -> bytes:
        try:
            res = self._dev.ctrl_transfer(
                bm_request_type, b_request, w_value, w_index, length, timeout=timeout_ms
            )
            return bytes(res)
        except Exception as exc:
            raise _transfer_error(f"pyusb Control IN 失败: {exc}", exc) from exc

    def close(self) -> None:
        if getattr(self, "_dev", None) is not None:
            try:
                self._usb_util.release_interface(self._dev, self._interface)
            except Exception:
                pass
            self._dispose()

    def _dispose(self) -> None:
        dev, self._dev = self._dev, None
        if self._detached:
            try:
                dev.attach_kernel_driver(self._interface)
            except (OSError, NotImplementedError):
                pass  # 复位后设备可能已经断开
        try:
            self._usb_util.dispose_resources(dev)
        except OSError:
            pass


class HidApiTransport(HidTransport):
    """基于可选 `hidapi` (`hid`) 的跨平台 HID 传输（兼容 cython-hidapi 与 pyhidapi）。"""

    def __init__(self, path: bytes | str, *, serial: str = ""):
        try:
            import hid  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TransportError("未安装 hidapi") from exc
        raw_path = path.encode("utf-8") if isinstance(path, str) else path
        try:
            if hasattr(hid, "device"):
                self._api_style = "cython"
                self._dev = hid.device()
                self._dev.open_path(raw_path)
            elif hasattr(hid, "Device"):
                self._api_style = "pyhidapi"
                self._dev = hid.Device(path=raw_path)
            else:
                raise TransportError("未知 hid 库接口，请安装 hidapi")
            if serial:
                live = (self._dev.get_serial_number_string() if self._api_style == "cython"
                        else self._dev.serial_number)
                if str(live or "").strip() != serial:
                    raise TransportError("G3 HID 设备序列号已变化，请重新扫描")
        except Exception as exc:
            self.close()
            raise _transfer_error(f"无法打开或核对 HID 设备：{exc}", exc) from exc

    def write_report(self, data: bytes) -> int:
        try:
            n = self._dev.write(data)
        except Exception as exc:
            raise _transfer_error(f"hidapi 写入失败：{exc}", exc) from exc
        if n < 0:
            raise TransportError("hidapi 写入失败")
        return int(n)

    def read_report(self, timeout_ms: int = 1000) -> bytes:
        try:
            if self._api_style == "pyhidapi":
                res = self._dev.read(65, timeout=timeout_ms)
            else:
                res = self._dev.read(65, timeout_ms)
        except Exception as exc:
            raise _transfer_error(f"hidapi 读取失败：{exc}", exc) from exc
        return bytes(res) if res else b""

    def close(self) -> None:
        if getattr(self, "_dev", None) is not None:
            try:
                self._dev.close()
            except Exception:
                pass
            self._dev = None


# ---------------------------------------------------------------------------
# 统一设备扫描与传输打开工厂
# ---------------------------------------------------------------------------


# G3 已探测设备路径缓存（避免 2s 自动热插拔轮询反复向同一已连接设备发 A0 探针）
# Windows 路径不区分大小写，POSIX 必须保留原始大小写。两次扫描之间同一端口可能已经换机。
_G3_PROBE_CACHE: dict[str, tuple[float, bool, str, str, str, str, int, str, str]] = {}
_G3_NEG_CACHE_TTL = 2.5
_PROBE_CACHE_TTL = 15.0

# G2 DfuSe Flash 分区表缓存（避免 2s 静默轮询反复打开 STTub30/WinUSB 句柄干扰 Bootloader）
_G2_META_CACHE: dict[str, tuple[float, int, str, tuple[str, str, str]]] = {}


def _cached_g3(path: str, force: bool, metadata: tuple[str, str, str, int] | None = None):
    cached = _G3_PROBE_CACHE.get(path)
    if cached is None:
        return None
    stamp, v2, model, *_ = cached
    ttl = _PROBE_CACHE_TTL if v2 and model else _G3_NEG_CACHE_TTL
    if force or time.monotonic() - stamp >= ttl or (metadata is not None and cached[3:7] != metadata):
        # 先淘汰再重试。强制探测失败后，下一轮不能复活之前的型号。
        _G3_PROBE_CACHE.pop(path, None)
        return None
    return cached


def _g3_label(probed: bool, status: str, v2: bool, model: str, product: str) -> str:
    if not probed or status != "ready":
        return "Godox G3 HID（未探测）" if not probed else "Godox G3 HID（探测失败）"
    if v2:
        return f"Godox G3 V2.0 ({model})" if model else "Godox G3 V2.0 HID（型号未知）"
    generic = ("godox", "godox_iap", "hid iap interface", "st", "stm", "stm32", "custom hid", "usb 输入设备")
    return f"Godox G3 HID ({product})" if product and product.lower() not in generic else "Godox G3 Legacy HID"


def clear_probe_caches() -> None:
    """清空 G3/G2 设备探测缓存（在强刷前或测试隔离时调用）。"""
    _G3_PROBE_CACHE.clear()
    _G2_META_CACHE.clear()


def _parse_vid_pid(text: str) -> tuple[int, int] | None:
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(?![0-9A-F])", text, re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1), 16), int(m.group(2), 16)


def _descriptor_vid_pid(desc: bytes) -> tuple[int, int] | None:
    if len(desc) != 18 or desc[:2] != b"\x12\x01":
        return None
    return struct.unpack_from("<HH", desc, 8)


def _windows_g1_serial(tx: DfuControlTransport, vp: tuple[int, int]) -> str:
    """在配置、占用接口之前核对设备描述符，并使用设备声明的语言和序列号索引。"""
    desc = tx.control_in(0x80, 0x06, 0x0100, 0, 18, timeout_ms=1500)
    if _descriptor_vid_pid(desc) != vp:
        raise TransportError("G1 USB 设备描述符无效或 VID/PID 已变化，请重新扫描")
    if not desc[16]:
        return ""
    langs = tx.control_in(0x80, 0x06, 0x0300, 0, 255, timeout_ms=1500)
    if len(langs) < 4 or langs[1] != 3 or not 4 <= langs[0] <= len(langs) or langs[0] % 2:
        raise TransportError("G1 序列号语言描述符无效，请重新扫描")
    serial = tx.get_string_descriptor(desc[16], struct.unpack_from("<H", langs, 2)[0]).strip()
    if not serial:
        raise TransportError("无法核对 G1 设备声明的序列号，请重新扫描")
    return serial


def _windows_g2_metadata(tx: DfuControlTransport) -> tuple[str, str, str]:
    """从同一已打开的端点读取真实的字符串索引，不能假定 3 就是序列号。"""
    from flasher.proto_g2 import parse_dfuse_memory_layout

    desc = tx.control_in(0x80, 0x06, 0x0100, 0, 18, timeout_ms=1500)
    if _descriptor_vid_pid(desc) != (G2_VID, G2_PID):
        raise TransportError("G2 USB 设备描述符无效或 VID/PID 已变化，请重新扫描")
    interface = tx.get_dfu_interface()
    if not interface or not interface.string_index or not interface.can_download:
        raise TransportError("G2 未提供内部 Flash 分区描述符")
    layout = tx.get_string_descriptor(interface.string_index).strip()
    if not parse_dfuse_memory_layout(layout):
        raise TransportError("G2 内部 Flash 分区描述符无效")
    product = tx.get_string_descriptor(desc[15]).strip() if desc[15] else ""
    serial = tx.get_string_descriptor(desc[16]).strip() if desc[16] else ""
    return layout, product, serial


def _windows_dfu_nodes(hinfo: Any) -> Iterator[tuple[Any, tuple[int, int]]]:
    idx = 0
    while True:
        node = SP_DEVINFO_DATA()
        node.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
        if not _setupapi.SetupDiEnumDeviceInfo(hinfo, idx, ctypes.byref(node)):
            return
        idx += 1
        for hwid in _get_dev_reg_multi_str(hinfo, node, SPDRP_HARDWAREID):
            vp = _parse_vid_pid(hwid)
            if vp in KNOWN_TARGETS and KNOWN_TARGETS[vp][0] in ("G1", "G2"):
                yield node, vp
                break


def _windows_dfu_paths(
    hinfo: Any, node: Any, vp: tuple[int, int], service: str, *, slot_pdo: str = "",
) -> Iterator[tuple[str, str]]:
    """优先匹配当前驱动服务，再尝试同一实例的其他接口。每条路径都要实际探测。"""
    native, native_guid = (("libusb0", GUID_DEVINTERFACE_LIBUSB0) if vp[0] == G1_VID
                           else ("sttub30", GUID_DEVINTERFACE_STTUB30))
    guids = []
    for name in _get_winusb_interface_guids(hinfo, node):
        try:
            guids.append(GUID.from_string(name))
        except ValueError:
            continue
    guids.append(GUID_DEVINTERFACE_USB_DEVICE)
    if service == "winusb":
        # 更换驱动后，WinUSB 有时仍以设备 GUID 注册。
        guids.append(native_guid)
    attempted = set()
    order = ("winusb", native) if service == "winusb" else (native, "winusb")
    for backend in order:
        candidates = []
        for guid in guids if backend == "winusb" else (native_guid,):
            for path, path_service, _ in _enum_interface_paths(guid, instance=node.DevInst):
                key = backend, path.lower()
                if _parse_vid_pid(path) != vp or key in attempted:
                    continue
                attempted.add(key)
                candidates.append((path, path_service.lower()))
        # 路径自身声明了匹配服务的优先。其余候选仍需逐一试开，不能按枚举顺序代选。
        for path, _ in sorted(candidates, key=lambda item: item[1] != backend):
            yield backend, path
        if backend == "libusb0" and slot_pdo:
            path = _find_libusb0_symbolic_path(*vp, slot_pdo)
            if path:
                yield backend, path


def _windows_g1_present(dev: DeviceInfo) -> bool:
    """重新枚举所选实例，防止同型号设备在两次扫描之间接替旧接口或数字槽。"""
    instance = dev.extra.get("devinst")
    pdo = dev.extra.get("pdo", "")
    if instance is None or dev.id != _scan_id("G1", dev.vid, dev.pid, dev.path.lower(),
                                              dev.serial_number, str(instance), pdo):
        return False
    hinfo = _setupapi.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if not hinfo or hinfo == INVALID_HANDLE_VALUE:
        return False
    try:
        for node, vp in _windows_dfu_nodes(hinfo):
            if node.DevInst != instance or vp != (dev.vid, dev.pid):
                continue
            if _get_dev_reg_str(hinfo, node, SPDRP_PHYSICAL_DEVICE_OBJECT_NAME).casefold() != pdo:
                return False
            if dev.backend == "libusb0" and dev.path.lower().startswith("\\\\.\\libusb0-"):
                # 槽位与该 PDO 的对应关系在实际打开的句柄上验证。
                return bool(pdo)
            return any(backend == dev.backend and path.lower() == dev.path.lower()
                       for backend, path in _windows_dfu_paths(hinfo, node, vp, dev.driver_service.lower()))
        return False
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(hinfo)


def _check_windows_g1_selection(dev: DeviceInfo, serial: str) -> None:
    # 必须在 CreateFileW 之后复核 DevInst，打开期间同一路径也可能换机。
    if not _windows_g1_present(dev):
        raise TransportError("G1 设备实例或接口已变化，请重新扫描")
    if serial != dev.serial_number:
        raise TransportError("G1 设备序列号已变化，请重新扫描")


def _probe_windows_dfu(
    backend: str, path: str, vp: tuple[int, int], instance: int, pdo: str, *, full: bool, force: bool,
) -> tuple[str, str, str]:
    """扫描只打开句柄、读取描述符，不配置设备、不占用接口、不发 DFU 指令。"""
    if backend == "libusb0":
        with WinLibusb0Transport(path, expected=vp, pdo=pdo, probe_only=True) as tx:
            return "", "", tx.serial_number
    if vp[0] == G1_VID:
        with WinUsbControlTransport(path) as tx:
            return "", "", _windows_g1_serial(tx, vp)

    key = path.lower()
    cached = _G2_META_CACHE.get(key)
    if (full and not force and cached and cached[1:3] == (instance, backend)
            and time.monotonic() - cached[0] < _PROBE_CACHE_TTL):
        return cached[3]
    _G2_META_CACHE.pop(key, None)
    with (WinStTub30Transport(path, probe_only=True) if backend == "sttub30"
          else WinUsbControlTransport(path)) as tx:
        if not full:
            if backend == "sttub30":
                # 仅 CreateFileW 成功无法鉴别设备驱动，须确认它响应正确的只读 IOCTL。
                desc = tx.control_in(0x80, 0x06, 0x0100, 0, 18, timeout_ms=1500)
                if _descriptor_vid_pid(desc) != vp:
                    raise TransportError("STTub30 设备描述符无效，请重新扫描")
            return "", "", ""
        metadata = _windows_g2_metadata(tx)
    _G2_META_CACHE[key] = (time.monotonic(), instance, backend, metadata)
    return metadata


def _scan_windows_devices(*, probe_g3: bool = True, force_probe: bool = False) -> list[DeviceInfo]:
    """Windows 原生全协议设备扫描（同步覆盖 G1 / G2 / G3，并汇报驱动状态）。"""
    devices: list[DeviceInfo] = []
    seen_paths: set[str] = set()

    # 1. 扫描 G3 HID (VID=0x0483, PID=0x572B) —— 100% 免驱
    hid_guid = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(hid_guid))
    g3_raw_hits: list[tuple[str, str, str]] = []
    live_g3_paths: set[str] = set()
    for path, service, desc in _enum_interface_paths(hid_guid):
        vp = _parse_vid_pid(path)
        if vp != (G3_VID, G3_PID):
            continue
        norm_p = path.lower()
        if norm_p in seen_paths:
            continue
        seen_paths.add(norm_p)
        live_g3_paths.add(norm_p)
        g3_raw_hits.append((path, service, desc))

    # 清理已拔出设备的探针缓存，确保拔出重插同一 USB 口时立即重新探测
    for stale in list(_G3_PROBE_CACHE.keys()):
        if stale not in live_g3_paths:
            _G3_PROBE_CACHE.pop(stale, None)

    for path, service, desc in g3_raw_hits:
        norm_p = path.lower()
        g3_v2 = False
        g3_dev_id = ""
        prod_str = ""
        mfg_str = ""
        serial_str = ""
        bcd_ver = 0
        driver_status = "ready"
        driver_msg = "Windows 免驱 HID 就绪"
        if probe_g3:
            cached = _cached_g3(norm_p, force_probe)
            if cached is not None:
                _, g3_v2, g3_dev_id, prod_str, mfg_str, serial_str, bcd_ver, driver_status, driver_msg = cached
            else:
                try:
                    from flasher.proto_g3 import probe_g3_device
                    with WinHidTransport(path) as tx:
                        prod_str, mfg_str, serial_str, bcd_ver = _read_win_hid_metadata(tx._handle)
                        g3_v2, g3_dev_id = probe_g3_device(tx, timeout_ms=420, retries=2)
                except TransportError as exc:
                    driver_status = "error"
                    driver_msg = f"HID 打开受阻（请关闭官方 G3 等占用软件）: {exc}"
                if driver_status == "ready":
                    _G3_PROBE_CACHE[norm_p] = (
                        time.monotonic(), g3_v2, g3_dev_id, prod_str, mfg_str, serial_str, bcd_ver, driver_status, driver_msg
                    )

        label = _g3_label(probe_g3, driver_status, g3_v2, g3_dev_id, prod_str)
        selection, hw_key = _g3_scan_keys(
            norm_p, serial_str, g3_v2 if probe_g3 and driver_status == "ready" else None, g3_dev_id, prod_str, bcd_ver,
        )
        devices.append(DeviceInfo(
            id=selection,
            protocol="G3",
            vid=G3_VID,
            pid=G3_PID,
            backend="win_hid",
            path=path,
            description=label,
            driver_service=service or "HidUsb",
            driver_status=driver_status,
            driver_message=driver_msg,
            mcu_hint="STM32 / AT32",
            g3_v2=g3_v2,
            g3_device_id=g3_dev_id,
            product_string=prod_str,
            manufacturer=mfg_str,
            serial_number=serial_str,
            bcd_device=bcd_ver,
            hardware_key=hw_key,
        ))

    # 2. 先收集当前设备实例。只有唯一且可验证 PDO 的 G1 才考虑 libusb0 数字槽。
    hinfo = _setupapi.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if hinfo and hinfo != INVALID_HANDLE_VALUE:
        try:
            nodes = list(_windows_dfu_nodes(hinfo))
            for node, vp in nodes:
                vid, pid = vp
                proto, default_desc = KNOWN_TARGETS[vp]
                service = _get_dev_reg_str(hinfo, node, SPDRP_SERVICE)
                desc = _get_dev_reg_str(hinfo, node, SPDRP_DEVICEDESC) or default_desc
                srv_low = service.lower()
                instance = node.DevInst
                pdo = (_get_dev_reg_str(hinfo, node, SPDRP_PHYSICAL_DEVICE_OBJECT_NAME).casefold()
                       if proto == "G1" else "")
                slot_pdo = pdo if pdo and sum(pair == vp for _, pair in nodes) == 1 else ""
                error = ""
                flash_layout = product = serial = ""
                for backend, dev_path in _windows_dfu_paths(hinfo, node, vp, srv_low, slot_pdo=slot_pdo):
                    if dev_path.lower() in seen_paths:
                        continue
                    try:
                        flash_layout, product, serial = _probe_windows_dfu(
                            backend, dev_path, vp, instance, pdo, full=probe_g3, force=force_probe,
                        )
                    except (OSError, TransportError) as exc:
                        if backend == srv_low or backend != "winusb" or probe_g3:
                            error = str(exc)
                        continue
                    driver_status = "ready"
                    driver_msg = {
                        "sttub30": "原版 G2 STTub30 驱动就绪",
                        "libusb0": "原版 G1 libusb0 驱动就绪",
                        "winusb": "WinUSB 驱动就绪",
                    }[backend]
                    if backend != srv_low:
                        driver_msg += "（按设备接口识别）"
                    break
                else:
                    backend = "none"
                    dev_path = f"usb://{vid:04X}:{pid:04X}#{instance}"
                    driver_status = "error" if error else "missing_driver"
                    native = "libusb0" if proto == "G1" else "STTub30"
                    driver_msg = (f"无法复核 {proto} 设备，请重新连接并扫描：{error}" if error else
                                  f"当前驱动 '{service or '未安装'}' 无法直连，请安装 Godox {proto} 驱动 "
                                  f"({native}) 或使用 Zadig 将该设备设为 WinUSB")

                norm_dev_p = dev_path.lower()
                seen_paths.add(norm_dev_p)
                binding = (str(instance), pdo) if proto == "G1" else ()
                devices.append(DeviceInfo(
                    id=_scan_id(proto, vid, pid, norm_dev_p, serial, *binding),
                    protocol=proto,
                    vid=vid,
                    pid=pid,
                    backend=backend,
                    path=dev_path,
                    description=desc,
                    driver_service=service,
                    driver_status=driver_status,
                    driver_message=driver_msg,
                    mcu_hint=G1_PIDS[pid] if proto == "G1" else "STM32 (ST DfuSe)",
                    flash_layout=flash_layout,
                    product_string=product,
                    serial_number=serial,
                    hardware_key=(f"{proto}:{vid:04X}:{pid:04X}:{flash_layout}:{serial}:{norm_dev_p}"
                                  if proto == "G2" else f"G1:{vid:04X}:{pid:04X}:{instance}:{pdo}:{serial}:{norm_dev_p}"),
                    extra={"devinst": instance, "pdo": pdo} if proto == "G1" else {},
                ))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hinfo)

    # 清理已拔出 G2 设备的分区缓存
    live_g2 = {d.path.lower() for d in devices if d.protocol == "G2"}
    for stale_g2 in list(_G2_META_CACHE.keys()):
        if stale_g2 not in live_g2:
            _G2_META_CACHE.pop(stale_g2, None)

    return devices


def _scan_posix_devices(*, probe_g3: bool = True, force_probe: bool = False,
                        diagnostics: list[str] | None = None) -> list[DeviceInfo]:
    """Linux / macOS 扫描（基于可选 hidapi 与 pyusb，带探针缓存与硬件描述符提取）。"""
    devices: list[DeviceInfo] = []
    # 1. G3 via hidapi (兼容 cython-hidapi `hid.device` 与 pyhidapi `hid.Device`)
    try:
        import hid  # type: ignore[import-not-found]
        live = {}
        ambiguous = set()
        for item in hid.enumerate(G3_VID, G3_PID) or ():
            if (item.get("vendor_id", G3_VID), item.get("product_id", G3_PID)) != (G3_VID, G3_PID):
                continue
            path = item.get("path")
            if not isinstance(path, (bytes, str)) or not path:
                continue
            raw_path = path.encode("utf-8") if isinstance(path, str) else path
            try:
                key = raw_path.decode("utf-8")
            except UnicodeDecodeError:
                key = "hid-bytes:" + raw_path.hex()
            # Linux hidapi 可为同一 hidraw 路径的每个 usage 分别返回一行。
            # 只比较物理身份与原始路径，不能因 usage / usage_page 不同而丢弃设备。
            metadata = (
                str(item.get("product_string") or "").strip(),
                str(item.get("manufacturer_string") or "").strip(),
                str(item.get("serial_number") or "").strip(),
                int(item.get("release_number") or 0),
            )
            if key in live and live[key] != (raw_path, metadata):
                ambiguous.add(key)
            live[key] = (raw_path, metadata)
        for key in ambiguous:
            del live[key]
        if ambiguous and diagnostics is not None:
            diagnostics.append("同一 HID 路径出现不同设备身份，已跳过，请重新连接并扫描")
        for stale in set(_G3_PROBE_CACHE) - live.keys():
            _G3_PROBE_CACHE.pop(stale, None)

        for path_str, (path_bytes, metadata) in live.items():
            prod_str, mfg_str, serial_str, bcd_ver = metadata
            g3_v2, g3_id = False, ""
            status, msg = "ready", "macOS / POSIX HID 就绪"
            if probe_g3:
                cached = _cached_g3(path_str, force_probe, metadata)
                if cached is not None:
                    g3_v2, g3_id = cached[1:3]
                else:
                    try:
                        from flasher.proto_g3 import probe_g3_device
                        with HidApiTransport(path_bytes, serial=serial_str) as tx:
                            g3_v2, g3_id = probe_g3_device(tx, timeout_ms=420, retries=2)
                    except Exception as exc:
                        status, msg = "error", f"HID 打开受阻（请关闭官方 G3 或授权输入监控）: {exc}"
                    if status == "ready":
                        _G3_PROBE_CACHE[path_str] = (
                            time.monotonic(), g3_v2, g3_id, prod_str, mfg_str, serial_str, bcd_ver, status, msg
                        )
            label = _g3_label(probe_g3, status, g3_v2, g3_id, prod_str)
            selection, hw_key = _g3_scan_keys(
                path_str, serial_str, g3_v2 if probe_g3 and status == "ready" else None, g3_id, prod_str, bcd_ver,
            )
            devices.append(DeviceInfo(
                id=selection,
                protocol="G3",
                vid=G3_VID,
                pid=G3_PID,
                backend="hidapi",
                path=path_str,
                description=label,
                driver_status=status,
                driver_message=msg,
                mcu_hint="STM32 / AT32",
                g3_v2=g3_v2,
                g3_device_id=g3_id,
                product_string=prod_str,
                manufacturer=mfg_str,
                serial_number=serial_str,
                bcd_device=bcd_ver,
                hardware_key=hw_key,
                extra={"hid_path": path_bytes},
            ))
    except (ImportError, OSError) as exc:
        _G3_PROBE_CACHE.clear()
        if diagnostics is not None:
            diagnostics.append(f"G3 扫描不可用，请检查 hidapi 和 USB 访问权限（{exc}）")

    # 2. G1 / G2 via pyusb (libusb-1.0)
    try:
        import usb.core  # type: ignore[import-not-found]
        backend = _get_pyusb_backend()
        for (vid, pid), (proto, desc) in KNOWN_TARGETS.items():
            if proto == "G3":
                continue
            try:
                found_devs = list(usb.core.find(
                    find_all=True, idVendor=vid, idProduct=pid, backend=backend,
                ) or ())
            except (OSError, ValueError) as exc:
                if diagnostics is not None:
                    diagnostics.append(f"{proto} {vid:04X}:{pid:04X} 枚举失败，请检查 pyusb、libusb 和 USB 权限（{exc}）")
                continue
            for dev in found_devs:
                bus_path = _pyusb_path(dev)
                serial = _pyusb_serial(dev)
                layout = _pyusb_g2_layout(dev) if proto == "G2" and probe_g3 else ""
                prod_str = ""
                try:
                    prod_str = str(getattr(dev, "product", "") or "").strip()
                except Exception:
                    pass
                devices.append(DeviceInfo(
                    id=_scan_id(proto, vid, pid, bus_path, serial),
                    protocol=proto,
                    vid=vid,
                    pid=pid,
                    backend="pyusb",
                    path=bus_path,
                    description=prod_str or desc,
                    driver_status="ready",
                    driver_message="pyusb/libusb 就绪",
                    mcu_hint=G1_PIDS.get(pid, "STM32"),
                    product_string=prod_str,
                    serial_number=serial,
                    flash_layout=layout,
                    hardware_key=(f"{proto}:{vid:04X}:{pid:04X}:{bus_path}"
                                  + (f":{serial}" if serial else "") + (f":{layout}" if layout else "")),
                ))
    except (ImportError, OSError, ValueError) as exc:
        if diagnostics is not None:
            diagnostics.append(f"G1/G2 扫描不可用，请检查 pyusb、libusb 和 USB 访问权限（{exc}）")
    return devices


def scan_devices(*, probe_g3: bool = True, force_probe: bool = False,
                 diagnostics: list[str] | None = None) -> list[DeviceInfo]:
    """扫描当前连接至电脑的全部 Godox G1 / G2 / G3 设备。"""
    if sys.platform == "win32":
        return _scan_windows_devices(probe_g3=probe_g3, force_probe=force_probe)
    return _scan_posix_devices(probe_g3=probe_g3, force_probe=force_probe, diagnostics=diagnostics)


def open_device_transport(dev: DeviceInfo) -> HidTransport | DfuControlTransport:
    """按 DeviceInfo 的后端类型打开对应的底层 USB 传输通道。"""
    if dev.driver_status != "ready":
        raise TransportError(dev.driver_message or f"设备驱动未就绪: {dev.driver_status}")

    vp = (dev.vid, dev.pid)
    backends = {
        "G1": ("winusb", "libusb0", "pyusb"),
        "G2": ("winusb", "sttub30", "pyusb"),
        "G3": ("win_hid", "hidapi"),
    }
    if (not dev.path or vp not in KNOWN_TARGETS or KNOWN_TARGETS[vp][0] != dev.protocol
            or dev.backend not in backends[dev.protocol]):
        raise TransportError("USB 设备路径、VID/PID、协议或驱动不匹配，请重新扫描")

    # 实际打开后可能立刻复位或掉线，下一次扫描必须重新探测。
    if dev.protocol == "G3":
        _G3_PROBE_CACHE.pop(dev.path.lower() if dev.backend == "win_hid" else dev.path, None)
    elif dev.protocol == "G2":
        _G2_META_CACHE.pop(dev.path.lower(), None)

    if sys.platform == "win32" and dev.backend not in ("pyusb", "hidapi"):
        if dev.backend == "libusb0":
            return WinLibusb0Transport(dev.path, expected=vp, pdo=dev.extra.get("pdo", ""), selection=dev)
        if _parse_vid_pid(dev.path) != vp:
            raise TransportError("Windows 接口路径与设备 VID/PID 不匹配，请重新扫描")
        if dev.backend == "win_hid":
            hid_tx = WinHidTransport(dev.path)
            if dev.serial_number and _read_win_hid_metadata(hid_tx._handle)[2] != dev.serial_number:
                hid_tx.close()
                raise TransportError("G3 HID 设备序列号已变化，请重新扫描")
            return hid_tx
        tx = WinStTub30Transport(dev.path) if dev.backend == "sttub30" else WinUsbControlTransport(dev.path)
        try:
            if dev.protocol == "G1":
                _check_windows_g1_selection(dev, _windows_g1_serial(tx, vp))
            if dev.protocol == "G2" and (dev.serial_number or dev.flash_layout):
                layout, _, serial = _windows_g2_metadata(tx)
                if (dev.serial_number and dev.serial_number != serial) or (dev.flash_layout and dev.flash_layout != layout):
                    raise TransportError("G2 序列号或 Flash 分区表已变化，请重新扫描")
        except Exception:
            tx.close()
            raise
        return tx

    if dev.backend == "hidapi":
        return HidApiTransport(dev.extra.get("hid_path", dev.path), serial=dev.serial_number)
    if dev.backend == "pyusb":
        tx = PyUsbControlTransport(dev.vid, dev.pid, path=dev.path, serial=dev.serial_number)
        if dev.protocol == "G2" and dev.flash_layout:
            try:
                idx = tx.get_dfu_interface_string_index(0)
                if not idx or tx.get_string_descriptor(idx).strip() != dev.flash_layout:
                    raise TransportError("G2 Flash 分区表已变化，请重新扫描")
            except Exception:
                tx.close()
                raise
        return tx

    raise TransportError(f"不支持的传输后端: {dev.backend}")
