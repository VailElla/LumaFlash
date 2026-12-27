<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.en.md">English</a> · <strong>简体中文</strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash 用于构建和校验闪光灯、引闪器与接收器固件。三种升级协议共覆盖 **125 个硬件目标**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下载刷写器**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.1) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.1/LumaFlash-2026.12.28.1-Android.apk) · [固件更新包](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## 打开后怎么用

[刷写和模拟引闪指南](docs/USAGE.zh-CN.md) · [各型号操作与测试范围](docs/MODEL-WORKFLOWS.md) · [X3 Pro 与 LumaSync 联动试用](docs/X3PRO-LUMASYNC.md)

使用 X3 Pro 时，请先核对机身上的 C、S、N、F 或 O 标记。要试用常亮灯联动，在选定机身后点 **LumaSync 联动试用版**，再按提示提供匹配的本机文件。N 卡口用桌面向导一键准备或本机制作，默认保留热靴。安卓的 N 卡口更新包会同时修改热靴。普通版不发送联动操作。使用联动版时，请用 LumaSync 连接引闪器和灯具。实际连接和灯光响应仍待实测。

在桌面首页或 Android 应用选择 **模拟引闪**，无需连接设备即可练习分组、功率和频道。要更换设备固件，选择 **刷写固件**，按机身标记选版，准备文件后再连接设备。真机写入前会另行确认。

## 选择固件

桌面版先选型号，再选卡口和板型，点 **一键准备固件**。125 个硬件版本均有下载来源。程序先查本机，缺少时只下载所选版本，核对长度和 SHA-256 后再使用。AD100 Pro II RF433 V1.07、AD600BM G3 新板 V1.3 和 V860II-N G3 新板 V2.0 从 OneDrive 公开分享获取，无需登录。其他版本使用设备官网或指定基线作者的发布页。请勿用相近版本代替。以下为手动方式。

1. 在清单中核对型号、卡口、板型和底包版本。同一型号可能对应多种硬件。
2. 在[桌面刷写器](flasher/ONLINE.md)或 [Android 应用](android_flasher/README.md)下载变更文件。按提示选择您有权使用的匹配底包或基线。客户端在本机合成固件，核对 SHA-256 后缓存结果。
3. 离线使用请下载 `LumaFlash-<version>.zip` 和同名的 `.zip.sha256` 文件。核对整包摘要后再解压。包内的 `SHA256SUMS` 覆盖清单和 125 份变更文件。按[离线说明](docs/PUBLIC_RELEASE.md)可单独生成指定目标的固件。

> [写入前](DISCLAIMER.md)请核实机身上的硬件标记，尤其是 AD200 Pro 和 X2T。手动选版可以忽略型号警告。离线校验无法确认实机兼容性。

## 无需设备即可试用 Studio

想让 AI 帮你刷机或定制固件？请把 [AI 操作指南](AI-HELP.md) 发给助手。

在项目根目录用 Python 3.12 运行以下命令，然后在浏览器中打开 `http://127.0.0.1:18780/?view=practice`。演示模式无需 USB 设备或固件文件。原有定制工具可从首页右上角的 **高级工具** 打开。

```sh
python -m pip install -r requirements.txt
python studio/server.py --port 18780
```

## 从源码构建

发布包不含底包或可直接写入的完整镜像。V100 系列的 5 个目标和普通版 iT32 需要另备指定基线。全量重建请按[构建指南](docs/FIRMWARE.md)准备工具链和输入文件。通用配置使用公开配对值 `6B21`，自定义配对值请用[命令行](keypatch/README.md)。

- [开发指南](docs/DEVELOPMENT.zh-CN.md) · [功能与预设](docs/FEATURES.md) · [触发与曝光](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

源码许可 [GPL-3.0-or-later](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
