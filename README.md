<h1 align="center">LumaFlash</h1>

<p align="center">
<strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Build and verify firmware for flashes, radio triggers and receivers. LumaFlash covers **125 hardware targets** across three update protocols.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Download the apps**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.1) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.1/LumaFlash-2026.12.28.1-Android.apk) · [Firmware updates](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Choose an image

On desktop, choose the model, then the mount and board revision. **一键准备固件** checks local files first. All 125 targets have a download source. AD100 Pro II RF433 V1.07, AD600BM G3 V1.3 and V860II-N G3 V2.0 use individual public OneDrive links without sign-in. Other inputs come from the manufacturer or baseline author. The app verifies the exact file size and SHA-256 before use. X3 Pro N accepts both verified V1.14 inputs and preserves each shoe controller by default. Optional dual-controller TTL is experimental and rewrites the shoe. Never substitute a similar revision.

The desktop home screen and Android app separate device updates from on-screen flash practice. Choose the full model and board marking, prepare your file locally, then check the connected device. A real write requires a separate confirmation. The optional X3 Pro panel output has been exercised up to the emulated UART. Bluetooth delivery to LumaSync and light response still need hardware verification. See the [workflow guide](docs/USAGE.zh-CN.md) and [panel protocol](docs/X3PRO-LUMASYNC.md) in Chinese.

For an X3 Pro C, S, N, F or O, choose **LumaSync 联动试用版** after selecting your mount. For N, use automatic preparation or a local build in the desktop guide to preserve the shoe. The N changes bundled for Android also update the shoe. See the [mount-specific instructions](docs/PUBLIC_RELEASE.md). The standard edition keeps its original behavior.

1. Check the model, mount, board revision and input firmware version in the manifest. A single model can have several hardware revisions.
2. Use the [desktop flasher](flasher/ONLINE.md) or the [Android app](android_flasher/README.md) to download the change file. When prompted, select your own matching base file. The client rebuilds the image locally, verifies its SHA-256 and caches the result.
3. For offline use, download `LumaFlash-<version>.zip` and its `.zip.sha256` file. Verify the ZIP before extracting it. The included `SHA256SUMS` covers the manifest and 125 change files. Follow the [offline instructions](docs/PUBLIC_RELEASE.md) to build a single image.

> [Before writing](DISCLAIMER.md), check the board label, especially on AD200 Pro and X2T units. Manual selection can override a model warning. An offline check cannot confirm compatibility with your unit.

## Try Studio without hardware

From the project root, run the commands below with Python 3.12, then open `http://127.0.0.1:18780/?view=practice` in a browser. The demo needs no USB device or firmware files. Advanced tools remain available at `/advanced`.

```sh
python -m pip install -r requirements.txt
python studio/server.py --port 18780
```

## Build from source

The release contains no base firmware or ready-to-flash images. The five V100 targets and the standard iT32 require a separate local baseline. For a full rebuild, prepare the tools and authorized inputs in the [build guide](docs/FIRMWARE.md). The shared profile uses the public pairing value `6B21`. Use the [CLI](keypatch/README.md) to choose your own.

- [Developer guide](docs/DEVELOPMENT.zh-CN.md) · [Features and presets](docs/FEATURES.md) · [Shooting and exposure](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Source license [GPL-3.0-or-later](LICENSE) · [Credits](NOTICE) · [Rights and contact](LEGAL.md)
