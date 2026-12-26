<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <strong>简体中文</strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash 用于构建和校验闪光灯、引闪器与接收器固件。三种升级协议共覆盖 **125 个硬件目标**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下载最新版本**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## 选择固件

1. 在清单中核对型号、卡口、板型和底包版本。同一型号可能对应多种硬件。
2. 用[桌面刷写器](flasher/ONLINE.md)或 [Android 应用](android_flasher/README.md)搜索同一份目录。两端都会校验所选文件并缓存，断网后仍可载入。
3. 手动下载请选 `LumaFlash-<version>.zip` 和同名的 `.zip.sha256` 文件。先核对整包摘要再解压。包内的 `SHA256SUMS` 可校验清单和全部 125 份镜像。

> [写入前](DISCLAIMER.md)请核实机身上的硬件标记，尤其是 AD200 Pro 和 X2T。手动选版可以忽略型号警告。离线校验无法确认实机兼容性。

## 无需设备即可试用 Studio

在项目根目录用 Python 3.12 运行以下命令，然后在浏览器中打开 `http://127.0.0.1:18780/?mock=1`。演示模式无需 USB 设备或固件文件。

```sh
python studio/server.py --port 18780
```

## 从源码构建

按[构建指南](docs/FIRMWARE.md)准备工具链和有权使用的输入文件。整包收录基于第三方固件生成的修改版镜像，不附带未经修改的底包。通用版使用公开配对值 `6B21`。自定义配对值请使用[命令行](keypatch/README.md)。

- [开发指南](docs/DEVELOPMENT.zh-CN.md) · [功能与预设](docs/FEATURES.md) · [触发与曝光](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

源码许可 [GPL-3.0-or-later](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
