<h1 align="center">LumaFlash</h1>

LumaFlash 是独立维护的非官方工具，可在电脑或手机上模拟多灯引闪，也可为闪光灯、引闪器和接收器制作或刷写增强固件。

<p align="center">
<strong>简体中文</strong> · <a href="docs/readme/README.zh-TW.md">繁體中文</a> · <a href="docs/readme/README.en.md">English</a> · <a href="docs/readme/README.ja.md">日本語</a> · <a href="docs/readme/README.ko.md">한국어</a><br>
<a href="docs/readme/README.es.md">Español</a> · <a href="docs/readme/README.fr.md">Français</a> · <a href="docs/readme/README.de.md">Deutsch</a> · <a href="docs/readme/README.ru.md">Русский</a> · <a href="docs/readme/README.pt-BR.md">Português</a>
</p>

> **需要帮助？** 可以查阅[常见问题](docs/USAGE.zh-CN.md#help)，或把 [AI 操作指南](AI-HELP.md)交给助手。更新应用请看[更新与回退](docs/APP_UPDATES.md)。
>
> 维护者仅受理 [Bug 报告](https://github.com/VailElla/LumaFlash/issues/new)和[权利通知](LEGAL.md#权利人联系)，不提供使用答疑。

## 下载应用

**第一次用，只需下载下面一个文件。** 安装包内置基于厂商固件修改的完整增强镜像。只想练习引闪时，无需连接设备。

[源码许可与固件说明](LEGAL.md) · [刷写风险](DISCLAIMER.md)

| 选择系统下载 | 安装方法 |
| --- | --- |
| [**Windows x64 · EXE**](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Windows-x64.exe) | 保存后双击运行 |
| [**macOS（Apple 芯片）· DMG**](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-macOS-arm64.dmg) | 打开后将 LumaFlash 拖到「应用程序」，从那里启动 |
| [**Android 8.0 及以上 · APK**](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Android.apk) | 打开后按系统提示安装。连接真机还需要 USB OTG |

[应用 2026.12.28.6](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.6) · [SHA-256 校验值](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/SHA256SUMS) · [分步安装指南](docs/USAGE.zh-CN.md#install) · [中文文档目录](docs/README.md)

打开前请核对文件名和校验值。Windows 版无发布者签名，Mac 版未经 Apple 公证。系统拦截时请先核实来源和安装权限。

## 想做什么？

- **练习引闪**　引闪器负责通知灯具闪光。电脑上点 **模拟引闪 → 模拟试闪**，再把 B 组关掉试一次。手机上点 **模拟引闪 → 全部跟随主控**，按主控的闪电键。两种练习都不会操作真机。
- **更新设备**　固件是设备内部运行的程序。先保留可恢复的原版文件，再按[刷写步骤](docs/USAGE.zh-CN.md#flash)核对机身、卡口和硬件标记。电脑上点 **获取并校验**，手机上点 **离线选择设备**。准备和演练都不会写入，最后确认才会更换设备里的程序。

## 在 Releases 里怎么选？

[发行列表](https://github.com/VailElla/LumaFlash/releases)混排多种下载。应用和固件分别编号，更新应用不会改变设备里的固件。

| 标签 | 什么时候用 |
| --- | --- |
| `apps-` 应用 | 在电脑或手机上安装、更新 LumaFlash，用[上方安装包](#下载应用) |
| `library-` 离线库更新 | 在应用里打开 **离线固件库 → 检查更新**，按提示[启用新固件库](docs/OFFLINE_LIBRARY.md#更新和恢复)，不用手动下载 |
| `fw-` 完整固件 | [按型号找单个文件](https://github.com/VailElla/LumaFlash/tree/firmware)，或解压[整包或分类 ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.5)后选择匹配的文件 |
| `v` 兼容差分包 | 仅在[用匹配的底包制作固件](docs/USAGE.zh-CN.md#files)时下载[差分 ZIP](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.5)。它只含改动，不能直接刷写 |

> [!WARNING]
> 不要直接写入 ZIP、清单或 `.lfp`。选错版本或写入时断电可能导致设备无法启动。AD200 Pro 请看 Version A 贴纸，X2T 请核对卡口和 Z01、Z02 等标记。**无法确定就停止。** [写入风险](DISCLAIMER.md) · [逐型号操作与验证范围](docs/MODEL-WORKFLOWS.md)

三个安装包都内置了 [26.12.28.5 离线固件库](docs/OFFLINE_LIBRARY.md)和对应的项目源码。第一次打开就能断网选机、设置 KEY 和演练，无需另下固件、增量包或准备底包。

**配对 KEY** 是引闪器和灯配合使用的四位代码。离线库和联网下载的完整固件默认用 `D798`，本机制作和当前随附差分包用 `6B21`。启用配对的设备要用相同的值。已有设备请先看[如何选 KEY](docs/USAGE.zh-CN.md#key)。

**X3 Pro N** 的普通版和 LumaSync 联动试用版都包含热靴改动。下载、校验和演练不会改动设备，**只有实际刷入其中一版，才会改写热靴固件**。想保留原来的热靴固件，请在电脑上选 **制作增强固件 → 本机制作**，保持 **双芯片 TTL 试用** 关闭。普通版不发送 LumaSync 面板操作，联动版的蓝牙转发和实灯响应仍待验证。[查看五种卡口的联动说明](docs/X3PRO-LUMASYNC.md)

## 更多资料

[功能与开发文档](docs/README.md) · [从源码启动](docs/USAGE.zh-CN.md#source) · [发布说明](docs/PUBLIC_RELEASE.md)

源码许可 [GPL-3.0-or-later](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
