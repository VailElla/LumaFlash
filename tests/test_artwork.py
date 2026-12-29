"""Offline checks for the shipped launchers, notification silhouette and browser icons."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw
import resvg_py

from studio import artwork

ANDROID = "{http://schemas.android.com/apk/res/android}"


def silhouette(vector):
    """Render a monochrome vector, including the viewfinder stroke and nested transforms."""
    def draw(node):
        def get(key, default="0"):
            return node.get(ANDROID + key, default)

        if node.tag == "path":
            return (f'<path d="{get("pathData")}" fill="{get("fillColor", "none")}" '
                    f'stroke="{get("strokeColor", "none")}" stroke-linecap="{get("strokeLineCap", "butt")}" '
                    f'stroke-width="{get("strokeWidth")}"/>')
        x, y = float(get("pivotX")), float(get("pivotY"))
        transform = (f'translate({float(get("translateX")) + x} {float(get("translateY")) + y}) '
                     f'scale({get("scaleX", "1")} {get("scaleY", "1")}) translate({-x} {-y})')
        return f'<g transform="{transform}">{"".join(map(draw, node))}</g>'

    side = vector.attrib[ANDROID + "viewportWidth"]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{side}" height="{side}">{draw(vector)}</svg>'
    return Image.open(io.BytesIO(resvg_py.svg_to_bytes(svg_string=svg))).getchannel("A")


class ArtworkTests(unittest.TestCase):
    def test_checked_in_art_matches_master(self):
        artwork.sync_resources()

    def test_ico_keeps_each_optically_adjusted_frame(self):
        for data, sizes in ((artwork.ico(), artwork.WINDOWS), (artwork.web_icon("favicon.ico"), (16, 24, 32, 48))):
            with Image.open(io.BytesIO(data)) as icon:
                self.assertEqual(icon.ico.sizes(), {(n, n) for n in sizes})
                for n in sizes:
                    frame = icon.ico.getimage((n, n)).convert("RGBA")
                    self.assertEqual(frame.tobytes(), artwork.image(n).tobytes(), n)
                    self.assertEqual(frame.getpixel((0, 0))[3], 0)
                    self.assertEqual(frame.getpixel((n // 2, n // 2))[3], 255)
                    # Both blades must survive the smallest raster.
                    self.assertGreater(frame.getpixel((n // 2, round(n * .29)))[1], 160)
                    self.assertGreater(frame.getpixel((n // 2, round(n * .5)))[0], 180)

    def test_web_exports_and_linux(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(artwork.app_icon(out, "linux").read_bytes(), artwork.MASTER.read_bytes())
            artwork.export_web(out)
            for name, size in artwork.PNG.items():
                with Image.open(out / name) as icon:
                    self.assertEqual(icon.size, (size, size))
                    if name == "apple-touch-icon.png":
                        self.assertEqual(icon.mode, "RGB")  # SpringBoard supplies the mask.
                    else:
                        self.assertEqual(icon.getpixel((0, 0))[3], 0)
            with self.assertRaises(KeyError):
                artwork.web_icon("unknown.png")

    def test_adaptive_icons_are_mask_safe_and_distinct(self):
        shapes = []
        for app in ("android_flasher", "android_trigger"):
            res = artwork.ROOT / app / "app/src/main/res"
            for sdk in (26, 33):
                icon = ET.parse(res / f"mipmap-anydpi-v{sdk}/ic_launcher.xml").getroot()
                self.assertEqual(icon.tag, "adaptive-icon")
                layers = {child.tag: child.attrib[ANDROID + "drawable"] for child in icon}
                self.assertEqual(layers["background"], "@drawable/ic_luma_background")
                self.assertEqual(layers["foreground"], "@drawable/ic_luma")
                self.assertEqual("monochrome" in layers, sdk >= 33)
                if sdk >= 33:
                    self.assertEqual(layers["monochrome"], "@drawable/ic_luma_mono")
            mono = ET.parse(res / "drawable/ic_luma_mono.xml").getroot()
            self.assertEqual(mono.attrib[ANDROID + "width"], "108dp")
            shape = silhouette(mono)
            shapes.append(shape.tobytes())
            self.assertIsNotNone(shape.getbbox())
            # Clear the Android 66 dp safe disk. No foreground pixels should remain outside.
            pad = round(shape.width * 21 / 108)
            ImageDraw.Draw(shape).ellipse((pad, pad, shape.width - pad, shape.height - pad), fill=0)
            self.assertIsNone(shape.getbbox(), app)
        self.assertTrue(shapes[0] != shapes[1])

    def test_status_icon_has_clear_margins(self):
        status = ET.fromstring(artwork.android_mark(True, status=True))
        self.assertEqual(status.attrib[ANDROID + "width"], "24dp")
        mask = silhouette(status)
        left, top, right, bottom = mask.getbbox()
        self.assertGreater(min(left, top, mask.width - right, mask.height - bottom), 0)

    def test_mac_without_xcode_keeps_icns_fallback(self):
        with patch.object(artwork.shutil, "which", return_value=None):
            self.assertIsNone(artwork.install_mac_catalog(Path("LumaFlash.icns"), Path("."), "11.3"))

    @unittest.skipUnless(sys.platform == "darwin", "iconutil is provided by macOS")
    def test_mac_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            icon = artwork.app_icon(out, "darwin")
            self.assertEqual(icon.read_bytes()[:4], b"icns")
            self.assertEqual(len(list(icon.with_suffix(".iconset").glob("*.png"))), 10)
            if artwork.install_mac_catalog(icon, out, "11.3"):
                self.assertGreater((out / "Assets.car").stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
