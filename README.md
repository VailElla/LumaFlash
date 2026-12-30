<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="studio/static/favicon-dark.svg"><img src="studio/static/favicon.svg" width="88" height="88" alt=""></picture></p>
<h1 align="center">LumaFlash</h1>

<p align="center">
<strong>简体中文</strong> · <a href="docs/readme/README.zh-TW.md">繁體中文</a> · <a href="docs/readme/README.en.md">English</a> · <a href="docs/readme/README.ja.md">日本語</a> · <a href="docs/readme/README.ko.md">한국어</a><br>
<a href="docs/readme/README.es.md">Español</a> · <a href="docs/readme/README.fr.md">Français</a> · <a href="docs/readme/README.de.md">Deutsch</a> · <a href="docs/readme/README.ru.md">Русский</a> · <a href="docs/readme/README.pt-BR.md">Português</a>
</p>

**LumaFlash 用于制作和刷写闪光灯、引闪器和接收器的增强固件。** 根据机型，可使用独立无线配对、线性 TTL、扩展功率档位和更多分组。

## 下载安装

- [Windows x64 · EXE](https://github.com/VailElla/LumaFlash/releases/download/release-2026.12.30.1/LumaFlash-2026.12.30.1-Windows-x64.exe)
- [macOS（Apple 芯片）· DMG](https://github.com/VailElla/LumaFlash/releases/download/release-2026.12.30.1/LumaFlash-2026.12.30.1-macOS-arm64.dmg)
- [Android 8.0 及以上 · APK](https://github.com/VailElla/LumaFlash/releases/download/release-2026.12.30.1/LumaFlash-2026.12.30.1-Android.apk)

[应用发布页 · SHA-256 校验值](https://github.com/VailElla/LumaFlash/releases/download/release-2026.12.30.1/SHA256SUMS) · [安装指南](docs/USAGE.zh-CN.md#install) · [应用更新](docs/APP_UPDATES.md)

## 刷写增强固件

1. 打开 **刷写固件**，从应用内置的离线固件库[选机型和对应版本](docs/USAGE.zh-CN.md#variants)；已有匹配的完整固件也可以导入。
2. 在电脑上点 **获取并校验**；在 Android 上选好固件后查看 **文件详情**。想自选增强功能，可在桌面端打开 **制作增强固件**。
3. 按[刷写指南](docs/USAGE.zh-CN.md#flash)连接设备，检查连接后确认写入。

**模拟引闪**可在刷写前辅助验证分组、灯具设置和操作流程。

当前源码另提供 [V100 单触点审查版](docs/V100-SINGLE.md)。C、N、S、F、O 用同一文件，保留各自的品牌版。已做离线回放，尚未实机验证。

## 固件下载与帮助

[完整固件 ZIP · 兼容差分包](https://github.com/VailElla/LumaFlash/releases/tag/release-2026.12.30.1)

[逐型号指南](docs/MODEL-WORKFLOWS.md) · [功能与文档](docs/README.md) · [常见问题](docs/USAGE.zh-CN.md#help) · [AI 操作指南](AI-HELP.md) · [报告 Bug](https://github.com/VailElla/LumaFlash/issues/new)

[源码许可](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
