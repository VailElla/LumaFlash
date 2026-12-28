<h1 align="center">LumaFlash</h1>

<p align="center">
<strong>简体中文</strong> · <a href="docs/readme/README.zh-TW.md">繁體中文</a> · <a href="docs/readme/README.en.md">English</a> · <a href="docs/readme/README.ja.md">日本語</a> · <a href="docs/readme/README.ko.md">한국어</a><br>
<a href="docs/readme/README.es.md">Español</a> · <a href="docs/readme/README.fr.md">Français</a> · <a href="docs/readme/README.de.md">Deutsch</a> · <a href="docs/readme/README.ru.md">Русский</a> · <a href="docs/readme/README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> 维护者时间和精力有限，**只处理 Bug 报告，不提供使用答疑**。如有使用问题，请自行查阅[使用指南](docs/USAGE.zh-CN.md)等资料，或咨询 AI。感谢理解！

LumaFlash 用于构建和校验闪光灯、引闪器与接收器固件。三种升级协议共覆盖 **125 个硬件目标**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下载刷写器**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.3) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.3/LumaFlash-2026.12.28.3-Android.apk) · [固件更新包](https://github.com/VailElla/LumaFlash/tree/firmware) · [manifest.json](https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/manifest.json) · [SHA256SUMS](https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/SHA256SUMS)

## 打开后怎么用

[**中文文档目录**](docs/README.md) · [刷写和模拟引闪指南](docs/USAGE.zh-CN.md) · [各型号操作与测试范围](docs/MODEL-WORKFLOWS.md) · [X3 Pro 与 LumaSync 联动试用](docs/X3PRO-LUMASYNC.md)

X3 Pro 的五个卡口各有一个 **LumaSync 联动试用版**，可在对应版本的 `LumaSync联动` 子目录下载。普通版不发送联动操作。**X3 Pro N 两种下载版都会修改热靴**。如需保留热靴，请在桌面选择本机制作，关闭双芯片 TTL。蓝牙转发与灯具响应仍待实测。

在桌面首页或 Android 应用选择 **模拟引闪**，无需连接设备即可练习分组、功率和频道。要更换设备固件，选择 **刷写固件**，按机身标记选版，准备文件后再连接设备。真机写入前会另行确认。

## 选择固件

带有[完整离线固件库](docs/OFFLINE_LIBRARY.md)的安装包可直接选机、自定义配对 KEY、模拟刷写和导出内置版源码。联网后可下载变化的固件与配对数据，待设备操作结束再切换。

[完整固件目录](https://github.com/VailElla/LumaFlash/tree/firmware)按分类、型号、版本排列，共 40 个型号、125 个版本。每份成品对应的 `info.json` 记录硬件版本、文件大小、SHA-256 和源码提交。

1. 新版桌面和 Android 客户端可直接下载完整增强固件。**默认配置**和手动下载均使用公开配对 KEY `D798`。选 **自定义 KEY** 时，输入四位十六进制值，客户端只在本机改写并重算校验。同组设备请保持一致。
2. 手动下载可在网页点 **Download raw file**，或先解压[整包或分类 ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1)。核对卡口、板型与 SHA-256，再选择对应的 `.bin`、`.dfu` 或 `.fri`。不能直接写入 ZIP。
3. 已安装的旧版应用继续使用[兼容差分包](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1)，仍需匹配的输入，配对值为 `6B21`。详见[发布说明](docs/PUBLIC_RELEASE.md)。

> [写入前](DISCLAIMER.md)请核实机身上的硬件标记，尤其是 AD200 Pro 和 X2T。手动选版可以忽略型号警告。离线校验无法确认实机兼容性。

## 无需设备即可试用 Studio

想让 AI 帮你刷机或定制固件？请把 [AI 操作指南](AI-HELP.md) 发给助手。

在项目根目录用 Python 3.12 运行以下命令，然后在浏览器中打开 `http://127.0.0.1:18780/?view=practice`。演示模式无需 USB 设备或固件文件。原有定制工具可从首页右上角的 **高级工具** 打开。

```sh
python -m pip install -r requirements.txt
python studio/server.py --port 18780
```

## 从源码构建

公开仓库与附件不单独分发未修改的设备底包或外部基线。源码重建请按[构建指南](docs/FIRMWARE.md)准备工具链和输入文件。普通回归构建沿用 `6B21`，完整成品构建使用 `D798`。

- [开发指南](docs/DEVELOPMENT.zh-CN.md) · [功能与预设](docs/FEATURES.md) · [触发与曝光](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

源码许可 [GPL-3.0-or-later](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
