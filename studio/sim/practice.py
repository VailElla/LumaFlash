"""Image identity and execution for isolated exposures and live desks."""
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
    release: str | None = None
    # A matched archive digest identifies the file, not its send policy.
    # Only an in-process build may declare this policy here.
    x3pro_legacy_compat: bool | None = None
    x3_key_isolation: bool = False


class Selections:
    """Local-only, bounded memory. These handles cannot be used for flashing."""
    def __init__(self):
        self.lock = threading.Lock()
        self.running = threading.BoundedSemaphore(1)
        self.files = OrderedDict()
        self.desks = OrderedDict()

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


    def close(self):
        with self.lock:
            desks = list(self.desks.values())
            self.desks.clear()
            self.files.clear()
        for desk in desks:
            desk.close()


class SelectedStore(FirmwareStore):
    def __init__(self, item):
        super().__init__()
        self.item = item
        self.selected_x3pro_legacy_compat = item.x3pro_legacy_compat
        self.selected_x3_key_isolation = item.x3_key_isolation
        # Only the vetted archive, never a UI parameter, sets this version.
        self.legacy_radio = item.release == "26.12.28.5"

    def get_image(self, device_id, firmware_mode, **kwargs):
        item = self.item
        if (device_id, firmware_mode) != (item.model, item.mode):
            raise ValueError("模拟固件与当前设备不匹配。")
        return item.image, dict(available=True, firmware_mode=item.mode,
                                size=len(item.image), sha256=item.digest)

    def get_original(self, device_id):
        raise RuntimeError("Practice must never load another device file")


class Practice(StudioSimManager):
    def __init__(self, selections, key, *, resolver=None):
        super().__init__(default_key=key)
        self.resolver = resolver
        self.reasons = {}
        self.selections = selections
        self.images = {}

    def bind(self, node_id, config, spec):
        if "imageToken" in config:
            self.images[node_id] = self.selections.lookup(
                config["imageToken"], spec["device_id"], spec["firmware_mode"])
        elif self.resolver:
            try:
                self.images[node_id] = self.resolver(spec["device_id"], spec["firmware_mode"])
            except (ImportError, ValueError, RuntimeError, OSError) as exc:
                self.reasons[node_id] = str(exc) if isinstance(exc, ValueError) else "无法准备已核验的固件。"

    def _instantiate_node(self, node_id, device_id, kwargs):
        if node_id not in self.images:
            return ProtocolModelNode(node_id, device_id, self.store,
                                     fallback_reason=self.reasons.get(node_id, "未绑定已核验的固件。"), **kwargs)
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
        except Exception as exc:
            self.reasons[node_id] = f"固件执行未完成 · {type(exc).__name__}"
        return ProtocolModelNode(node_id, device_id, store,
                                 fallback_reason=self.reasons.get(node_id, "未捕获固件同步字。"), **kwargs)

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
        from .panels import ScreenUnavailable
        try:
            panel = node.native_display()
            result.update(panel.describe())
            result["screen"] = base64.b64encode(panel.frame.png()).decode("ascii")
        except ScreenUnavailable as exc:
            result["screenReason"] = str(exc)
        return result

    def close(self):
        super().close()
        self.images.clear()
        self.reasons.clear()
