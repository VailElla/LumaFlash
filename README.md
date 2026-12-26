<h1 align="center">LumaFlash</h1>

<p align="center">
<strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Build and verify firmware for flashes, radio triggers and receivers. LumaFlash covers **125 hardware targets** across three update protocols.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Latest release**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Choose an image

1. Check the model, mount, board revision and input firmware version in the manifest. A single model can have several hardware revisions.
2. Use the [desktop flasher](flasher/ONLINE.md) or the [Android app](android_flasher/README.md) to download the change file. When prompted, select your own matching base file. The client rebuilds the image locally, verifies its SHA-256 and caches the result.
3. For offline use, download `LumaFlash-<version>.zip` and its `.zip.sha256` file. Verify the ZIP before extracting it. The included `SHA256SUMS` covers the manifest and 125 change files. Follow the [offline instructions](docs/PUBLIC_RELEASE.md) to build a single image.

> [Before writing](DISCLAIMER.md), check the board label, especially on AD200 Pro and X2T units. Manual selection can override a model warning. An offline check cannot confirm compatibility with your unit.

## Try Studio without hardware

From the project root, run the command below with Python 3.12, then open `http://127.0.0.1:18780/?mock=1` in a browser. The demo needs no USB device or firmware files.

```sh
python studio/server.py --port 18780
```

## Build from source

The release contains no base firmware or ready-to-flash images. The five V100 targets and the standard iT32 require a separate local baseline. For a full rebuild, prepare the tools and authorized inputs in the [build guide](docs/FIRMWARE.md). The shared profile uses the public pairing value `6B21`. Use the [CLI](keypatch/README.md) to choose your own.

- [Developer guide](docs/DEVELOPMENT.zh-CN.md) · [Features and presets](docs/FEATURES.md) · [Shooting and exposure](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Source license [GPL-3.0-or-later](LICENSE) · [Credits](NOTICE) · [Rights and contact](LEGAL.md)
