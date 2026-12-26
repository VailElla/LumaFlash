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
2. Use the [desktop flasher](flasher/ONLINE.md) or the [Android app](android_flasher/README.md) to search the same catalog. Both verify the selected file and cache it for offline use.
3. For a manual download, choose `LumaFlash-<version>.zip` and its `.zip.sha256` file. Compare the ZIP digest before extracting it. Inside the archive, `SHA256SUMS` covers the manifest and all 125 images.

> [Before writing](DISCLAIMER.md), check the board label, especially on AD200 Pro and X2T units. Manual selection can override a model warning. An offline check cannot confirm compatibility with your unit.

## Try Studio without hardware

From the project root, run the command below with Python 3.12, then open `http://127.0.0.1:18780/?mock=1` in a browser. The demo needs no USB device or firmware files.

```sh
python studio/server.py --port 18780
```

## Build from source

Follow the [build guide](docs/FIRMWARE.md) to prepare the toolchain and supply your own authorized input files. The ZIP contains modified images built from third-party firmware. Unmodified inputs are excluded. The shared build uses the public pairing value `6B21`. For your own pairing value, use the [CLI](keypatch/README.md).

- [Developer guide](docs/DEVELOPMENT.zh-CN.md) · [Features and presets](docs/FEATURES.md) · [Shooting and exposure](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Source license [GPL-3.0-or-later](LICENSE) · [Credits](NOTICE) · [Rights and contact](LEGAL.md)
