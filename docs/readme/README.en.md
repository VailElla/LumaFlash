<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <strong>English</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> With limited time for maintenance, **we only handle bug reports and can’t answer usage questions**. For help using LumaFlash, please consult the documentation or ask an AI assistant. Thanks for understanding.

Build and verify firmware for flashes, radio triggers and receivers. LumaFlash covers **125 hardware targets** across three update protocols.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Download the apps**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) · [Firmware updates](https://github.com/VailElla/LumaFlash/tree/firmware) · [manifest.json](https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/manifest.json) · [SHA256SUMS](https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/SHA256SUMS)

## Choose an image

Open the [firmware library](https://github.com/VailElla/LumaFlash/tree/firmware) and choose a category, family and hardware revision. The **125 ready-to-flash images** cover 40 families. Each version includes an `info.json` with the source commit, size and SHA-256. The five X3 Pro mounts also offer a **LumaSync 联动试用版** in a separate subfolder. Bluetooth forwarding and physical light response still need hardware testing.

1. Check the mount and board. The current source build of Studio and Android downloads one complete image. **默认配置** uses the same public pairing KEY `D798` as the manual download. **自定义 KEY** accepts four hexadecimal digits, updates the image locally and rechecks its container. Use the same value across the kit.
2. For manual installation, use **Download raw file** or extract the [full or category ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) first. Compare the file with its SHA-256 and select the matching `.bin`, `.dfu` or `.fri`. Never flash a ZIP.
3. **Both X3 Pro N downloads modify the shoe controller.** To preserve it, use a desktop local build with dual-controller TTL off. Older installed apps can still use [the compatibility package](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) with a matching input and KEY `6B21`. See [release details](../PUBLIC_RELEASE.md).

> [Before writing](../../DISCLAIMER.md), check the board label, especially on AD200 Pro and X2T units. Manual selection can override a model warning. An offline check cannot confirm compatibility with your unit.

## Try Studio without hardware

From the project root, run the commands below with Python 3.12, then open `http://127.0.0.1:18780/?view=practice` in a browser. The demo needs no USB device or firmware files. Advanced tools remain available at `/advanced`.

```sh
python -m pip install -r requirements.txt
python studio/server.py --port 18780
```

## Build from source

Unmodified inputs and external baselines are kept out of the public tree and release assets. For source builds, follow the [build guide](../FIRMWARE.md) and [distribution steps](../PUBLIC_RELEASE.md). The legacy regression profile uses `6B21`. The full image builder uses `D798`.

- [Developer guide](../DEVELOPMENT.zh-CN.md) · [Features and presets](../FEATURES.md) · [Shooting and exposure](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Source license [GPL-3.0-or-later](../../LICENSE) · [Credits](../../NOTICE) · [Rights and contact](../../LEGAL.md)
