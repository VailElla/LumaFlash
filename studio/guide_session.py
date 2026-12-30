"""Short lived, model-bound selections for the guided desktop flow."""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

import guide
from flasher.auto_match import match_connected_device


@dataclass
class Prepared:
    target: str
    firmware: Any
    expires: float
    pairing_profile: str | None = None
    proof: tuple | None = None


class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.files = {}

    def select(self, body):
        details = {}
        fw, description, offline = guide.prepare(body, details=details)
        profile = body.get("pairingProfile")
        token = secrets.token_urlsafe(20)
        with self.lock:
            now = time.monotonic()
            self.files = {k: f for k, f in self.files.items() if f.expires > now}
            while len(self.files) >= 4:
                del self.files[next(iter(self.files))]
            self.files[token] = Prepared(body["id"], fw, now + 1800, pairing_profile=profile)
        result = dict(token=token, name=description, offline=offline, size=len(fw.raw_bytes),
                      filename=fw.filename, digest=fw.sha256)
        if fw.v100_single:
            result["singleContact"] = True
        result.update(details)
        if profile is not None:
            result["pairingProfile"] = profile
        return result

    def lookup(self, body):
        token = body.get("token")
        with self.lock:
            item = self.files.get(token) if isinstance(token, str) else None
            if not item or item.target != body.get("id") or item.expires < time.monotonic():
                raise ValueError("文件已过期或设备已更换。请重新选择固件。")
            if body.get("pairingProfile") != item.pairing_profile or "pairingKey" in body:
                raise ValueError("配对选择与已准备的固件不符。请重新准备固件。")
            return item

    @staticmethod
    def _scan(manager, row, fw, catalog, root):
        devices = manager.list_devices(probe_g3=True, force_probe=True, allow_cached=False)
        if not devices:
            if any(row["generation"] in w for w in manager.scan_warnings):
                raise ValueError("电脑缺少设备连接支持或没有访问权限。请检查驱动和权限后重新启动。")
            raise ValueError("没有找到设备。请使用可传输数据的线，按设备说明进入升级模式，再点一次检查。")
        if len(devices) != 1:
            raise ValueError("发现多台设备。为免选错，请只连接要刷写的那一台。")
        dev = devices[0]
        guide.validate_device(row, fw, dev)
        if fw.v100_single or row.get("singleContact"):
            # Legacy has no trustworthy mount ID. Keep endpoint, protocol,
            # driver, one-device and fresh connection checks on both scans.
            return dev, (dev.id, dev.to_dict()["hardware_key"], True)
        match = match_connected_device(dev.to_dict(), catalog(), repo_root=root)
        confidence = match["confidence"]
        if (confidence == "hardware_mismatch"
                or confidence == "hardware_exact" and match["matched_device_id"] != row["id"]
                or confidence == "hardware_ambiguous" and row["id"] not in match["candidates"]):
            raise ValueError("连接的设备和所选型号不符。请重新核对型号和卡口。")
        manual = confidence != "hardware_exact" or not match.get("hardware_verified")
        return dev, (dev.id, dev.to_dict()["hardware_key"], manual)

    def action(self, op, body, manager, catalog, root):
        item = self.lookup(body)
        row = guide.target(item.target)
        fw = item.firmware
        if op == "rehearse":
            dev = guide.rehearsal(fw)
            guide.validate_device(row, fw, dev)
        elif op == "connect":
            with self.lock:
                item.proof = None
            _, identity = self._scan(manager, row, fw, catalog, root)
            nonce = secrets.token_urlsafe(20)
            with self.lock:
                item.proof = (nonce, identity, time.monotonic() + 120)
            return {"confirmation": nonce, "manual": identity[2]}
        elif op == "flash":
            if body.get("confirmed") is not True or body.get("model") != row["name"]:
                raise ValueError("请核对设备、版本和固件，确认后再继续。")
            with self.lock:
                proof, item.proof = item.proof, None
            if not proof or proof[0] != body.get("confirmation") or proof[2] < time.monotonic():
                raise ValueError("连接检查已过期。请重新检查设备。")
            dev, identity = self._scan(manager, row, fw, catalog, root)
            if identity != proof[1]:
                raise ValueError("设备已经变化。请重新连接并仔细核对型号。")
        else:
            raise ValueError("不支持这项操作。")
        job = manager.start_job(fw, dev, verify=fw.protocol in ("G1", "G2"),
                                force=False, dry_run=(op == "rehearse"),
                                expected_g3_v2=row["container"])
        return {"job": job.job_id, "simulated": op == "rehearse"}
