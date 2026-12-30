"""Export LumaFlash platform icons from the Gemini Neon R4 SVGs and refresh offline artwork."""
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
MASTERS = {"light": MASTER, "dark": MASTER.with_name("favicon-dark.svg"), "mono": MASTER.with_name("favicon-mono.svg")}
MAC_POINTS = (16, 32, 128, 256, 512)
WINDOWS = (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 256)
PNG = {"apple-touch-icon.png": 180, "icon-192.png": 192, "icon-512.png": 512}
WEB = (*PNG, "favicon.ico")
ET.register_namespace("", "http://www.w3.org/2000/svg")


def layers(mode="light"):
    root = ET.parse(MASTERS[mode]).getroot()
    return root, {e.get("id"): e for e in root.iter() if e.get("id")}


def image(size: int, platform: str = "desktop", mode: str = "light"):
    from PIL import Image
    import resvg_py

    root, ids = layers(mode)
    if platform == "touch":
        # Apple supplies the mask. Extend the plate all the way into the corners.
        tile = ids["tile"]
        del tile.attrib["clip-path"]
        tile[0].set("d", "M0 0H1024V1024H0Z")
        tile.remove(tile[-1])
        root.remove(ids["outer-rim"])
        pad = 0
    elif platform == "web":
        pad = 0
    else:
        pad = 1 if size == 16 else round(size * (.098 if platform == "mac" else .035))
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
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(path)], check=True, capture_output=True)
    elif platform == "win32":
        path = folder / "LumaFlash.ico"
        path.write_bytes(ico())
    else:
        path = folder / "LumaFlash.svg"
        path.write_bytes(MASTER.read_bytes())
    return path


def mac_icon_document(icon: Path) -> Path:
    """Supply one full-bleed layer per appearance to Icon Composer (Xcode 26+)."""
    document = icon.with_suffix(".icon")
    assets = document / "Assets"
    assets.mkdir(parents=True, exist_ok=True)
    layers = []
    for mode in MASTERS:
        image(1024, "touch", mode).save(assets / f"{mode}.png")
        layers.append({
            "name": mode, "image-name": f"{mode}.png", "glass": False,
            "hidden-specializations": [
                {"value": mode != "light"},
                {"appearance": "dark", "value": mode != "dark"},
                {"appearance": "tinted", "value": mode != "mono"},
            ],
        })
    spec = {
        "fill": "automatic",
        "groups": [{"layers": layers, "specular": False, "shadow": {"kind": "neutral", "opacity": 0},
                    "translucency": {"enabled": False, "value": 0.5}}],
        "supported-platforms": {"squares": "shared"},
    }
    (document / "icon.json").write_text(json.dumps(spec), encoding="utf-8")
    return document


def mac_legacy_catalog(icon: Path) -> Path:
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
    return catalog


def install_mac_catalog(icon: Path, resources: Path, minimum: str) -> str | None:
    """Give Finder the native catalog as well as the backwards-compatible ICNS."""
    if not shutil.which("xcrun") or subprocess.run(
            ["xcrun", "--find", "actool"], capture_output=True).returncode:
        # Command Line Tools without Xcode can still produce an ICNS-only bundle.
        return None
    composer = subprocess.run(["xcrun", "--find", "ictool"], capture_output=True).returncode == 0
    catalog = mac_icon_document(icon) if composer else mac_legacy_catalog(icon)
    output = icon.parent / "compiled-icons"
    output.mkdir(exist_ok=True)
    subprocess.run([
        "xcrun", "actool", str(catalog), "--compile", str(output), "--platform", "macosx",
        "--target-device", "mac", "--minimum-deployment-target", minimum, "--app-icon", icon.stem,
        "--output-partial-info-plist", str(output / "icons.plist"),
    ], check=True, capture_output=True)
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


def stops(gradient):
    return [stop.attrib["stop-color"] for stop in gradient]


def android_background(mode: str) -> str:
    _, ids = layers(mode)
    top, middle, bottom = stops(ids["bgGrad"])
    return f"""<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <gradient android:angle="270" android:startColor="{top}"
        android:centerColor="{middle}" android:endColor="{bottom}"/>
</shape>
"""


def android_mark(mode: str, *, status=False) -> str:
    """The 620-unit ring occupies 62 dp of Android's 66 dp safe disk."""
    _, ids = layers(mode)
    viewport, dp = (744, 24) if status else (1080, 108)
    pad = (viewport - 1024) // 2
    ring = ids["optical-ring"]
    lines = [
        f'<!-- Generated by studio/artwork.py from {MASTERS[mode].name}. -->',
        '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
        '    xmlns:aapt="http://schemas.android.com/aapt"',
        f'    android:width="{dp}dp" android:height="{dp}dp"',
        f'    android:viewportWidth="{viewport}" android:viewportHeight="{viewport}">',
        f'    <group android:translateX="{pad}" android:translateY="{pad}">',
    ]
    for kind, path, gradient in (
        ("stroke", " ".join(p.attrib["d"] for p in ring), ids["ringGrad"]),
        ("fill", ids["flash-impulse"].attrib["d"], ids["accentGrad"]),
    ):
        lines.append(f'        <path android:pathData="{path}"')
        if kind == "stroke":
            lines.append(f'            android:strokeWidth="{ring.attrib["stroke-width"]}" android:strokeLineCap="round"')
        if mode == "mono":
            # Material You and the status bar use alpha alone. Never include the tile.
            lines.append(f'            android:{kind}Color="#FFFFFF"/>')
        else:
            start, end = stops(gradient)
            y1, y2 = gradient.attrib["y1"], gradient.attrib["y2"]
            lines[-1] += ">"
            lines.extend([
                f'            <aapt:attr name="android:{kind}Color">',
                f'                <gradient android:startY="{y1}" android:endY="{y2}"',
                f'                    android:startColor="{start}" android:endColor="{end}"/>',
                '            </aapt:attr>',
                '        </path>',
            ])
    return "\n".join([*lines, "    </group>", "</vector>", ""])


def adaptive_icon(sdk: int) -> str:
    mono = '    <monochrome android:drawable="@drawable/ic_launcher_monochrome"/>\n' if sdk >= 33 else ""
    return f"""<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background"/>
    <foreground android:drawable="@drawable/ic_launcher_foreground"/>
{mono}</adaptive-icon>
"""


def compact_svg() -> str:
    """Use flat R4 colours on disconnected pages, including file:// previews."""
    _, light = layers()
    _, dark = layers("dark")
    ring = light["optical-ring"]
    arcs = " ".join(p.attrib["d"] for p in ring)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<style>@media(prefers-color-scheme:dark){'
        f'.r4-bg{{fill:{stops(dark["bgGrad"])[1]}}}.r4-ring{{stroke:{stops(dark["ringGrad"])[0]}}}'
        f'.r4-flash{{fill:{stops(dark["accentGrad"])[0]}}}}}</style>'
        f'<rect class="r4-bg" width="1024" height="1024" rx="230" fill="{stops(light["bgGrad"])[1]}"/>'
        f'<path class="r4-ring" fill="none" stroke="{stops(light["ringGrad"])[0]}" '
        f'stroke-width="{ring.attrib["stroke-width"]}" stroke-linecap="round" d="{arcs}"/>'
        f'<path class="r4-flash" fill="{stops(light["accentGrad"])[0]}" d="{light["flash-impulse"].attrib["d"]}"/></svg>'
    )


def resources():
    for app in ("android_flasher", "android_trigger"):
        res = ROOT / app / "app/src/main/res"
        for sdk in (26, 33):
            for name in ("ic_launcher", "ic_launcher_round"):
                yield res / f"mipmap-anydpi-v{sdk}/{name}.xml", adaptive_icon(sdk)
        for mode, folder in (("light", "drawable"), ("dark", "drawable-night")):
            yield res / folder / "ic_launcher_foreground.xml", android_mark(mode)
            yield res / folder / "ic_launcher_background.xml", android_background(mode)
        yield res / "drawable/ic_launcher_monochrome.xml", android_mark("mono")
        if app == "android_trigger":
            yield res / "drawable/ic_stat_trigger.xml", android_mark("mono", status=True)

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
