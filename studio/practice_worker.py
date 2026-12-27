"""One-shot Windows firmware simulation. No device I/O or files from the caller."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import sys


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
    main()
