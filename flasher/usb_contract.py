"""USB identifiers and descriptors shared by the desktop and offline Android matcher."""
from __future__ import annotations

from dataclasses import dataclass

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


RECONNECT_HINT = "请重新连接并扫描，核对设备后从头完整刷入"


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
