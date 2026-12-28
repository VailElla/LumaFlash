<h1 align="center">LumaFlash</h1>

LumaFlash 是独立维护的非官方工具。带离线固件库的安装包内含基于厂商固件修改的增强固件。[源码许可与固件权利](LEGAL.md) · [刷写风险](DISCLAIMER.md)

<p align="center">
<strong>简体中文</strong> · <a href="docs/readme/README.zh-TW.md">繁體中文</a> · <a href="docs/readme/README.en.md">English</a> · <a href="docs/readme/README.ja.md">日本語</a> · <a href="docs/readme/README.ko.md">한국어</a><br>
<a href="docs/readme/README.es.md">Español</a> · <a href="docs/readme/README.fr.md">Français</a> · <a href="docs/readme/README.de.md">Deutsch</a> · <a href="docs/readme/README.ru.md">Русский</a> · <a href="docs/readme/README.pt-BR.md">Português</a>
</p>

用 LumaFlash 在电脑或 Android 手机上练习控制多盏闪光灯，也可以给自己的闪光灯、引闪器和接收器更新固件。**第一次用，先不接 USB，打开「模拟引闪」试一试。**

[**下载安装与分步指南**](docs/USAGE.zh-CN.md) · [应用 2026.12.28.5](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.5) · [中文文档目录](docs/README.md)

| 你的设备 | 下载后怎么打开 |
| --- | --- |
| [Mac（Apple 芯片）](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.5/LumaFlash-2026.12.28.5-macOS-arm64.dmg) | 打开 DMG，把 LumaFlash 拖到「应用程序」，从那里启动 |
| [Windows 64 位（x64）](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.5/LumaFlash-2026.12.28.5-Windows-x64.exe) | 保存并运行 EXE |
| [Android 8.0 及以上](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.5/LumaFlash-2026.12.28.5-Android.apk) | 打开 APK，按系统提示安装。连接真机还需要手机支持 USB OTG |

打开前请按文件名核对 [SHA-256 校验值](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.5/SHA256SUMS)。Mac 版未经 Apple 公证，Windows 版无发布者签名。系统拦截时请先核实来源和安装权限。

## 想做什么？

- **练习引闪**　引闪器负责通知灯具闪光。电脑上点 **模拟引闪 → 模拟试闪**，再把 B 组关掉试一次。手机上点 **模拟引闪 → 全部跟随主控**，按主控的闪电键。两种练习都不会操作真机。
- **更新设备**　固件是设备内部运行的程序。先保留可恢复的原版文件，再按[刷写步骤](docs/USAGE.zh-CN.md#flash)核对机身、卡口和硬件标记。电脑上点 **获取并校验**，手机上点 **离线选择设备**。准备和演练都不会写入，最后确认才会更换设备里的程序。
- **找指定版本**　[完整固件目录](https://github.com/VailElla/LumaFlash/tree/firmware)按类别、型号和硬件版本排列，覆盖 40 个型号、125 个硬件版本。也可以下载[整包或分类 ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1)。[兼容差分包](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1)只包含改动，需要另备指定的原始文件。

> [!WARNING]
> 选错版本或写入时断电可能导致设备无法启动。AD200 Pro 请看 Version A 贴纸，X2T 请核对卡口和 Z01、Z02 等标记。**无法确定就停止。** [写入风险](DISCLAIMER.md) · [逐型号操作与验证范围](docs/MODEL-WORKFLOWS.md)

三个安装包都内置了 [26.12.28.1 离线固件库](docs/OFFLINE_LIBRARY.md)和对应的项目源码。第一次打开就能断网选机、设置 KEY 和演练，无需另下固件、增量包或准备底包。

**配对 KEY** 是引闪器和灯配合使用的四位代码。离线库和联网下载的完整固件默认用 `D798`，本机制作和当前随附差分包用 `6B21`。启用配对的设备要用相同的值。已有设备请先看[如何选 KEY](docs/USAGE.zh-CN.md#key)。

**X3 Pro N** 的普通版和 LumaSync 联动试用版都包含热靴改动。下载、校验和演练不会改动设备，**只有实际刷入其中一版，才会改写热靴固件**。想保留原来的热靴固件，请在电脑上选 **制作增强固件 → 本机制作**，保持 **双芯片 TTL 试用** 关闭。普通版不发送联动操作，联动版的蓝牙转发和实灯响应仍待验证。[查看五种卡口的联动说明](docs/X3PRO-LUMASYNC.md)

## 需要更多帮助？

**维护者受理 Bug 报告和权利通知，不提供使用答疑**。可查阅[常见问题](docs/USAGE.zh-CN.md#help)，或把 [AI 操作指南](AI-HELP.md)交给助手。更新应用请看[应用更新与回退](docs/APP_UPDATES.md)。

- [从源码启动](docs/USAGE.zh-CN.md#source) · [开发指南](docs/DEVELOPMENT.zh-CN.md) · [构建固件](docs/FIRMWARE.md) · [发布方式](docs/PUBLIC_RELEASE.md)
- [功能与预设](docs/FEATURES.md) · [触发与曝光](docs/SHOOT.md) · [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

源码许可 [GPL-3.0-or-later](LICENSE) · [贡献者](NOTICE) · [权利与联系](LEGAL.md)
