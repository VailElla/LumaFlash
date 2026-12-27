"""An isolated exposure with exact, verified files bound by device instance."""
from __future__ import annotations

import base64
from collections import OrderedDict
from dataclasses import dataclass
import secrets
import threading
import time

from .firmware_store import FirmwareStore
from .manager import StudioSimManager
from .tier1_ad100 import AD100Tier1Node
from .tier1_ad200 import AD200Tier1Node
from .tier1_x3 import X3Tier1Node
from .tier2_uc import Tier2UnicornNode
from .tier3_model import ProtocolModelNode


@dataclass(frozen=True)
class Selection:
    model: str
    mode: str
    image: bytes
    digest: str


class Selections:
    """Local-only, bounded memory. These handles cannot be used for flashing."""
    def __init__(self):
        self.lock = threading.Lock()
        self.running = threading.BoundedSemaphore(1)
        self.files = OrderedDict()

    def remember(self, selection):
        token = secrets.token_urlsafe(24)
        with self.lock:
            self.files[token] = (time.monotonic() + 1800, selection)
            while len(self.files) > 96 or sum(len(x.image) for _, x in self.files.values()) > 128 * 1024**2:
                self.files.popitem(last=False)
        return token

    def lookup(self, token, model, mode):
        with self.lock:
            record = self.files.get(token) if isinstance(token, str) else None
            if record:
                expiry, item = record
                if expiry > time.monotonic() and (model, mode) == (item.model, item.mode):
                    return item
        raise ValueError("模拟文件已过期或型号、配置已更换，请重新选择本地固件。")


class SelectedStore(FirmwareStore):
    def __init__(self, item):
        super().__init__()
        self.item = item

    def get_image(self, device_id, firmware_mode, **kwargs):
        item = self.item
        if (device_id, firmware_mode) != (item.model, item.mode):
            raise ValueError("模拟固件与当前设备不匹配。")
        return item.image, dict(available=True, firmware_mode=item.mode,
                                size=len(item.image), sha256=item.digest)

    def get_original(self, device_id):
        raise RuntimeError("Practice must never load another device file")


class Practice(StudioSimManager):
    def __init__(self, selections, key):
        super().__init__(default_key=key, protocol_only=True)
        self.selections = selections
        self.images = {}

    def bind(self, node_id, config, spec):
        if "imageToken" in config:
            self.images[node_id] = self.selections.lookup(
                config["imageToken"], spec["device_id"], spec["firmware_mode"])

    def _instantiate_node(self, node_id, device_id, kwargs):
        if node_id not in self.images:
            return super()._instantiate_node(node_id, device_id, kwargs)
        store = SelectedStore(self.images[node_id])
        try:
            if device_id == "ad100":
                return AD100Tier1Node(node_id, store, **kwargs)
            if device_id == "ad200":
                return AD200Tier1Node(node_id, store, **kwargs)
            if device_id in ("x3c", "x3s"):
                return X3Tier1Node(node_id, device_id, store, **kwargs)
            node = Tier2UnicornNode(node_id, device_id, store, **kwargs)
            if node.sync_from_firmware:
                return node
            node.close()
        except (ImportError, RuntimeError, ValueError, OSError, AttributeError, TypeError):
            pass
        return ProtocolModelNode(node_id, device_id, self.store,
                                 fallback_reason="此文件未取得固件执行结果", **kwargs)

    def evidence(self, name):
        node = self._get_node(name)
        item = self.images.get(name)
        if item is None:
            return {"execution": "model"}
        if isinstance(node, ProtocolModelNode):
            return {"execution": "fallback", "digest": item.digest}
        result = {"execution": "radio", "digest": item.digest}
        if node.device_id in ("x3c", "x3s"):
            result["execution"] = "tx"
        if node.device_id in ("ad100", "ad200", "x3c"):
            try:
                screen, _ = node.get_screen(boot_lcd=True)
                pixels = (screen.get("nonzero_bytes") or screen.get("segment_buffer", {}).get("lit_segments")
                          or screen.get("lcd_emu", {}).get("n_pixels"))
                if pixels:
                    if node.device_id == "x3c" and not any(node._lcd_bus.fb):
                        return result
                    image, _ = node.get_screen("png", scale=2, rotate=0)
                    result["screen"] = base64.b64encode(image).decode("ascii")
                    result["source"] = {"ad100": "OLED 帧缓冲", "ad200": "段码矩阵",
                                        "x3c": "启动 LCD 总线"}[node.device_id]
            except (ImportError, RuntimeError, ValueError, OSError, AttributeError, TypeError):
                pass
        return result
