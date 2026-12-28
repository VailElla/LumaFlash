"""Isolated Windows firmware simulation. No device I/O or files from the caller."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time


def simulate_isolated(body, selections, root: Path):
    import guide

    lamps = body.get("lamps")
    if not isinstance(lamps, list) or not 1 <= len(lamps) <= 32:
        raise ValueError("请添加 1 到 32 台接收设备。")
    devices, files = [], {}
    for i, item in enumerate([body.get("sender"), *lamps]):
        _, spec = guide._practice_node(item, "receiver" if i else "transmitter")
        device = {k: item[k] for k in ("model", "channel", "radioId", "firmware", "group", "localPower")
                  if k in item}
        devices.append(device)
        if "imageToken" in item:
            files[i] = selections.lookup(item["imageToken"], spec["device_id"], spec["firmware_mode"])
    scene = dict(sender=devices[0], lamps=devices[1:], powers=body.get("powers"))
    if not files:
        return guide._simulate_rig(scene, selections)

    # Do not pass filenames, selection handles or binary data on the command line.
    # The child checks each image again against the registry and bundled manifest.
    header = json.dumps([scene, [(i, len(f.image)) for i, f in files.items()]]).encode()
    if len(header) > 65535:
        raise ValueError("模拟参数过长。")
    payload = b"".join([header, b"\n", *(f.image for f in files.values())])
    try:
        completed = subprocess.run(
            [str(root / "LumaFlashSim.exe"), "-I", "-S", "-B", "-X", "utf8",
             str(root / "studio" / "practice_worker.py")],
            input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=root, timeout=90, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result = json.loads(completed.stdout)
        evidence = [result["sender"], *result["lamps"]]
        if (result["simulated"] is True and len(evidence) == len(devices) and
                all(evidence[i].get("digest") == f.digest for i, f in files.items())):
            return result
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
    # A native emulator fault must never terminate the desktop app. Re-run
    # without any image references, preserving the UI's explicit fallback label.
    result = guide._simulate_rig(scene, selections)
    evidence = [result["sender"], *result["lamps"]]
    for i, item in files.items():
        evidence[i].update(execution="fallback", digest=item.digest)
    return result


class IsolatedDesk:
    """Keep the native interpreter outside the frozen Windows server for the tab's lifetime."""

    def __init__(self, files, root):
        self.files = files
        self.lock = threading.RLock()
        self.touched = time.monotonic()
        self.replies = queue.Queue(maxsize=2)
        self.proc = subprocess.Popen(
            [str(root / "LumaFlashSim.exe"), "-I", "-S", "-B", "-X", "utf8",
             str(root / "studio" / "practice_worker.py"), "--live"],
            cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for line in self.proc.stdout:
                if line.startswith(b"LF "):
                    self.replies.put(line[3:])
        finally:
            self.replies.put(None)

    def exchange(self, body):
        with self.lock:
            self.touched = time.monotonic()
            request = {k: body[k] for k in ("op", "node", "generation", "params", "action",
                                            "known", "input", "config") if k in body}
            config = request.get("config")
            if request.get("op") == "attach" and isinstance(config, dict) and "imageToken" in config:
                config = request["config"] = config.copy()
                mode = "original" if config.get("firmware") == "original" else "patched"
                image = self.files.lookup(config.pop("imageToken"), config.get("model"), mode)
                request["verifiedFile"] = base64.b64encode(image.image).decode("ascii")
            try:
                self.proc.stdin.write(json.dumps(request).encode("ascii") + b"\n")
                self.proc.stdin.flush()
                answer = self.replies.get(timeout=120)
                if answer is None:
                    raise OSError
                result = json.loads(answer)
            except (ValueError, OSError, queue.Empty) as exc:
                self.close()
                raise ValueError("固件进程已停止，请重新载入模拟工作室。") from exc
            if "error" in result:
                raise ValueError(result["error"])
            return result

    def close(self):
        with self.lock:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()


def live_main():
    import guide
    from sim.live import Desk
    from sim.practice import Selections

    stream, output = sys.stdin.buffer, sys.stdout.buffer
    files = Selections()
    desk = Desk(files)
    try:
        while line := stream.readline(24 * 1024 * 1024):
            if not line.endswith(b"\n"):
                break
            try:
                body = json.loads(line)
                if "verifiedFile" in body:
                    config = body["config"]
                    row = guide.target(config["model"])
                    profile = guide.practice_profile(dict(id=row["id"], filename=row["base"],
                                                          data=body.pop("verifiedFile")), files)
                    config["imageToken"] = profile["imageToken"]
                result = desk.exchange(body)
            except Exception as exc:
                result = dict(error=str(exc) if isinstance(exc, ValueError) and str(exc).endswith("。")
                              else "所选设备无法完成此操作。")
            output.write(b"LF " + json.dumps(result).encode("ascii") + b"\n")
            output.flush()
    finally:
        desk.close()


def main():
    import guide
    from sim.practice import Selections

    stream = sys.stdin.buffer
    header = stream.readline(65537)
    if len(header) > 65536 or not header.endswith(b"\n"):
        raise ValueError("Invalid simulation header")
    scene, images = json.loads(header)
    devices = [scene["sender"], *scene["lamps"]]
    if not 2 <= len(devices) <= 33 or not 1 <= len(images) <= len(devices):
        raise ValueError("Invalid simulation size")
    selections = Selections()
    for index, length in images:
        if (type(index) is not int or not 0 <= index < len(devices) or
                type(length) is not int or not 1 <= length <= guide.local_patch.LIMIT):
            raise ValueError("Invalid simulation file")
        device = devices[index]
        row = guide.target(device["model"])
        raw = stream.read(length)
        if len(raw) != length or "imageToken" in device:
            raise ValueError("Missing or duplicate simulation file")
        checked = guide.practice_profile(dict(id=row["id"], filename=row["base"],
                                              data=base64.b64encode(raw).decode("ascii")), selections)
        device["imageToken"] = checked["imageToken"]
    if stream.read(1):
        raise ValueError("Unexpected simulation data")
    result = guide._simulate_rig(scene, selections)
    sys.stdout.buffer.write(json.dumps(result).encode())


if __name__ == "__main__":
    live_main() if sys.argv[1:] == ["--live"] else main()
