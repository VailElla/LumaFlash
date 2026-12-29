"""Export LumaFlash platform icons from the Studio SVG and refresh offline artwork."""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT / "studio/static/favicon.svg"
MAC_POINTS = (16, 32, 128, 256, 512)
WINDOWS = (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 256)
PNG = {"apple-touch-icon.png": 180, "icon-192.png": 192, "icon-512.png": 512}
WEB = (*PNG, "favicon.ico")
ET.register_namespace("", "http://www.w3.org/2000/svg")


def layers():
    root = ET.parse(MASTER).getroot()
    return root, {e.get("id"): e for e in root.iter() if e.get("id")}


def image(size: int, platform: str = "desktop"):
    from PIL import Image
    import resvg_py

    root, ids = layers()
    if platform == "touch":
        del ids["tile"].attrib["clip-path"]
        ids["tile"].remove(ids["tile"][-1])  # iOS supplies the corner mask.
        pad = 0
    elif platform == "web":
        pad = 0
    else:
        pad = 1 if size == 16 else round(size * (.098 if platform == "mac" else .035))
    if size <= 32:
        root.remove(ids["facets"])
        ids["tile"][-1].set("stroke-width", str(1300 / size))
    side = size - pad * 2
    scale = 4 if size <= 256 else 2
    png = resvg_py.svg_to_bytes(svg_string=ET.tostring(root, encoding="unicode"),
                                width=side * scale, height=side * scale, skip_system_fonts=True)
    with Image.open(io.BytesIO(png)) as source:
        frame = source.resize((side, side), Image.Resampling.LANCZOS)
    if platform == "touch":
        return frame.convert("RGB")
    canvas = Image.new("RGBA", (size, size))
    canvas.paste(frame, (pad, pad))
    return canvas


def ico(sizes=WINDOWS) -> bytes:
    frames = [image(n) for n in reversed(sizes)]
    output = io.BytesIO()
    frames[0].save(output, format="ICO", sizes=[f.size for f in frames], append_images=frames[1:])
    return output.getvalue()


def app_icon(folder: Path, platform: str) -> Path:
    """Never silently fall back to the packager's icon."""
    folder.mkdir(parents=True, exist_ok=True)
    if platform == "darwin":
        iconset = folder / "LumaFlash.iconset"
        iconset.mkdir(exist_ok=True)
        for point in MAC_POINTS:
            for scale, suffix in ((1, ""), (2, "@2x")):
                name = f"icon_{point}x{point}{suffix}.png"
                image(point * scale, "mac").save(iconset / name)
        path = folder / "LumaFlash.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(path)], check=True)
    elif platform == "win32":
        path = folder / "LumaFlash.ico"
        path.write_bytes(ico())
    else:
        path = folder / "LumaFlash.svg"
        path.write_bytes(MASTER.read_bytes())
    return path


def install_mac_catalog(icon: Path, resources: Path, minimum: str) -> str | None:
    """Give Finder the native catalog as well as the backwards-compatible ICNS."""
    if not shutil.which("xcrun") or subprocess.run(
            ["xcrun", "--find", "actool"], capture_output=True).returncode:
        # Command Line Tools without Xcode can still produce an ICNS-only bundle.
        return None
    catalog = icon.with_suffix(".xcassets")
    app = catalog / f"{icon.stem}.appiconset"
    app.mkdir(parents=True, exist_ok=True)
    info = {"version": 1, "author": "xcode"}
    (catalog / "Contents.json").write_text(json.dumps({"info": info}), encoding="utf-8")
    images = []
    for source in sorted(icon.with_suffix(".iconset").glob("*.png")):
        size, _, scale = source.stem.removeprefix("icon_").partition("@")
        shutil.copyfile(source, app / source.name)
        images.append({"idiom": "mac", "filename": source.name, "size": size, "scale": scale or "1x"})
    (app / "Contents.json").write_text(json.dumps({"info": info, "images": images}), encoding="utf-8")
    output = icon.parent / "compiled-icons"
    output.mkdir(exist_ok=True)
    subprocess.run([
        "xcrun", "actool", str(catalog), "--compile", str(output), "--platform", "macosx",
        "--target-device", "mac", "--minimum-deployment-target", minimum, "--app-icon", icon.stem,
        "--output-partial-info-plist", str(output / "icons.plist"),
    ], check=True)
    shutil.copyfile(output / "Assets.car", resources / "Assets.car")
    return icon.stem


@lru_cache(maxsize=len(WEB))
def web_icon(name: str) -> bytes:
    if name == "favicon.ico":
        return ico((16, 24, 32, 48))
    output = io.BytesIO()
    image(PNG[name], "touch" if name == "apple-touch-icon.png" else "web").save(output, "PNG")
    return output.getvalue()


def export_web(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for name in WEB:
        (folder / name).write_bytes(web_icon(name))


def export_preview(folder: Path):
    """Place the exported files at native pixel sizes on two neutral backgrounds."""
    from PIL import Image

    with Image.open(folder / "LumaFlash.ico") as ico_file:
        frames = [ico_file.ico.getimage((size, size)).convert("RGBA") for size in WINDOWS]
    for name in ("apple-touch-icon.png", "icon-192.png"):
        with Image.open(folder / "web" / name) as png:
            frames.append(png.convert("RGBA"))
    gap, height = 23, 320
    width = sum(frame.width for frame in frames) + gap * (len(frames) + 1)
    sheet = Image.new("RGB", (width, height * 2))
    for row, color in enumerate(("#edf2f8", "#131925")):
        sheet.paste(color, (0, row * height, width, (row + 1) * height))
        x = gap
        for frame in frames:
            sheet.paste(frame, (x, row * height + (height - frame.height) // 2), frame)
            x += frame.width + gap
    sheet.save(folder / "preview.png")


# The workstation adds two viewfinder corners. It stays distinct even without colour.
FINDER = "M163 388V289Q163 163 289 163H388M837 612V711Q837 837 711 837H612"
WORKSTATION = {
    "#fffdb2": "#ffefd4", "#ffde5b": "#ffaf54", "#ff931a": "#ff743c",
    "#ffbb33": "#ff9752", "#ff6820": "#ff515c", "#ff364e": "#ff4493",
}


def android_mark(trigger: bool, *, mono=False, status=False) -> str:
    """No baked-in launcher mask. Keep the art inside the 66 dp safe circle on 108 dp."""
    _, ids = layers()
    viewport, dp = (940, 24) if status else (1560, 108)
    pad = (viewport - 1000) // 2
    lines = [
        '<!-- Generated by studio/artwork.py from studio/static/favicon.svg. -->',
        '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
        '    xmlns:aapt="http://schemas.android.com/aapt"',
        f'    android:width="{dp}dp" android:height="{dp}dp"',
        f'    android:viewportWidth="{viewport}" android:viewportHeight="{viewport}">',
        f'    <group android:translateX="{pad}" android:translateY="{pad}">',
    ]
    plain = mono or status
    if trigger:
        ink = "#FFFFFF" if plain else "#FFF4DF"
        lines.extend([
            f'        <path android:strokeColor="{ink}" android:strokeWidth="72"',
            f'            android:strokeLineCap="round" android:pathData="{FINDER}"/>',
            '        <group android:pivotX="500" android:pivotY="500" android:scaleX=".76" android:scaleY=".76">',
        ])
    paths = list(ids["glyph"])
    if not plain:
        paths.extend(ids["facets"])
    indent = "            " if trigger else "        "
    for path in paths:
        outline = path.attrib["d"]
        if plain:
            lines.append(indent + f'<path android:fillColor="#FFFFFF" android:pathData="{outline}"/>')
            continue
        gradient = ids[path.attrib["fill"][5:-1]]
        x1, y1, x2, y2 = (gradient.attrib[k] for k in ("x1", "y1", "x2", "y2"))
        block = [
            f'<path android:pathData="{outline}">',
            '    <aapt:attr name="android:fillColor">',
            f'        <gradient android:startX="{x1}" android:startY="{y1}" android:endX="{x2}" android:endY="{y2}">',
        ]
        for stop in gradient:
            color = stop.attrib["stop-color"]
            if trigger:
                color = WORKSTATION.get(color, color)
            alpha = round(255 * float(stop.get("stop-opacity", "1")))
            argb = f"#{alpha:02x}" + color[1:]
            block.append(f'            <item android:offset="{stop.get("offset", "0")}" android:color="{argb}"/>')
        block.extend(["        </gradient>", "    </aapt:attr>", "</path>"])
        lines.extend(indent + value for value in block)
    if trigger:
        lines.append("        </group>")
    return "\n".join([*lines, "    </group>", "</vector>", ""])


def compact_svg() -> str:
    """Two solid planes for disconnected device pages that cannot fetch Studio assets."""
    _, ids = layers()
    upper, lower = (path.attrib["d"] for path in ids["glyph"])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<rect width="1000" height="1000" rx="230" fill="#25192b"/>'
        f'<path fill="#ffdf65" d="{upper}"/><path fill="#ff7440" d="{lower}"/></svg>'
    )


def resources():
    for app in ("android_flasher", "android_trigger"):
        target = ROOT / app / "app/src/main/res/drawable"
        trigger = app == "android_trigger"
        yield target / "ic_luma.xml", android_mark(trigger)
        yield target / "ic_luma_mono.xml", android_mark(trigger, mono=True)
        if trigger:
            yield target / "ic_stat_trigger.xml", android_mark(True, status=True)

    # Each of these tools is also served from its own directory, sometimes via file://.
    uri = "data:image/svg+xml," + quote(compact_svg(), safe="/:=,")
    favicon = f'<link rel="icon" type="image/svg+xml" href="{uri}">'
    for name in ("devices/ad100pro/webui/index.html", "devices/ad200pro/webui/index.html",
                 "devices/x3c/emu/webui/index.html", "scripts/firmware/catalog.html"):
        page = ROOT / name
        text = page.read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith('<link rel="icon"'))
        text = text.replace(line, favicon)
        if name == "scripts/firmware/catalog.html":
            brand = next(line for line in text.splitlines() if line.startswith('<span class="brand">'))
            mark = compact_svg().replace("<svg ", '<svg width="34" height="34" aria-hidden="true" ')
            text = text.replace(brand, f'<span class="brand">{mark}LumaFlash</span>')
        yield page, text


def sync_resources(write=False):
    for path, text in resources():
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            if not write:
                raise SystemExit(f"Stale {path.relative_to(ROOT)}. Run python studio/artwork.py --write")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true", help="refresh Android and stand-alone HTML artwork")
    action.add_argument("--check", action="store_true", help="detect stale source artwork")
    action.add_argument("--export", type=Path, help="export platform icons to a local directory")
    args = parser.parse_args()
    if args.export:
        export_web(args.export / "web")
        for target in ("win32", "linux"):
            app_icon(args.export, target)
        export_preview(args.export)
        if sys.platform == "darwin":
            app_icon(args.export, "darwin")
    else:
        sync_resources(args.write)
