<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <strong>English</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Use LumaFlash to practise firing groups of flashes on screen or update the software inside a flash, trigger or receiver. Start with USB disconnected. The Chinese text in bold matches the buttons in the app.

## 1. Install the app

Download one file. Compare its SHA-256 file fingerprint with the entry for the same filename in `SHA256SUMS` on the [app release page](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4). Stop if they differ. The source code and firmware archives are separate downloads you can skip.

- [Mac with Apple silicon](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg) — Open the DMG, drag LumaFlash to Applications and open it there. The app is signed locally and has no Apple notarization.
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe) — Save and run the EXE. It has no publisher signature. If your system blocks the file, check the source and your installation policy.
- [Android 8 or later](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) — Open the signed APK and follow the installation prompts. Connecting real equipment requires USB host support (OTG).

Install 2026.12.28.4 manually once. After that, check **应用更新** for app updates. Finish any device operation before restarting the app or approving an Android update.

## 2. Try a shot without equipment

Open **模拟引闪**. The controller sends power settings to groups of lights. A channel lets several devices listen to the same controller.

- On desktop, click **模拟试闪**. Group A starts at 1/16 power and B at 1/32. Set B to **关闭** (off) and fire again. Only A should respond. Restore B and change its channel to 2 under **型号与无线设置**. Click **对齐频道和 ID** to match the controller again.
- On Android, select group A, tap **全部跟随主控** to match the channel and group, then press the controller’s lightning bolt. Tap a light, switch it to group B and tap **应用**. It should sit out the next shot. The bolt on a light tests only that light.

You can stop here. A missing device screen still allows radio simulation. Neither a simulated response nor the displayed brightness proves real output or compatibility.

## 3. Match the hardware and pairing code

Firmware runs inside the device. Replacing it with the wrong version can prevent startup. Read the [risks](../../DISCLAIMER.md) and keep a matching original file and recovery instructions before continuing.

1. Read the body and battery compartment labels. Match the full model, camera mount letter and board revision. Check for a Version A sticker on AD200 Pro and marks such as Z01 or Z02 on X2T. A suggested version or matching filename is insufficient.
2. The pairing KEY is a four-character code shared by the controller and lights when pairing is on. For a new set using online downloads, keep the public default `D798`. For an existing set, match its code. Use four characters from 0–9 and A–F. The app applies custom codes locally to supported full downloads. Channel and wireless ID are separate settings.
3. **X3 Pro N** owners should check the hot shoe (the camera connection). Downloading or rehearsing leaves the device unchanged. Writing either the standard or [LumaSync trial](../X3PRO-LUMASYNC.md) image to the device changes the hot shoe firmware. To preserve it, use **制作增强固件 → 本机制作** on desktop with a supported V1.14 input and **双芯片 TTL 试用** off. LumaSync forwarding and physical light response remain unverified.

## 4. Prepare and rehearse

If you see [**离线固件库**](../OFFLINE_LIBRARY.md), you can prepare and rehearse without a network connection or a base file. The default KEY is `D798`. On desktop, choose the model, then click **获取并校验** under **使用离线固件**. On Android, set **默认 KEY · D798** or a custom code first, then tap **离线选择设备**. Without the library, use the online steps below.

- **Desktop** — Open **刷写固件**, search for the markings (for example, `X2T S Z01`), then select the model and exact variant. Under **下载完整固件** or **获取完整固件**, leave the default or pick **自定义 KEY**. Click **获取并校验** to download and verify. At **文件校验通过**, click **模拟刷写** to check the file and steps without writing.
- **Android** — Open **刷写固件**. To change the code, tap **联网 KEY · D798**, enter it and tap **使用自定义** before choosing **联网选择设备**. Select the model and revision, then **普通版** for normal use if offered. Check **文件详情** and tap **模拟演练**. This only demonstrates progress. After a KEY change, select the firmware again.

Already have a file? Extract a [full ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) and compare one matching `.bin`, `.dfu` or `.fri` with the SHA-256 in the [library](https://github.com/VailElla/LumaFlash/tree/firmware). Choose **已有完整固件 → 选择完整固件并校验** on desktop or **导入本机文件** on Android. Import preserves the existing KEY. Desktop local builds and the [bundled change package](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) use `6B21`. That package needs the exact base file, including a specific enhanced file for standard iT32 and all five V100 variants. Never write a ZIP, manifest or `.lfp` directly.

## 5. Connect and write only when ready

1. Ensure steady power, close other updaters and follow the device manual for firmware upgrade mode. X3 USB triggering mode will not work. Connect only one unit with a USB data cable. On Android, allow USB access.
2. Click **检查设备连接**. G1, G2 and older G3 devices may report only the update method. Recheck the physical labels. If anything differs or you’re unsure, stop here. Do not proceed to writing. Repeat after reconnecting, changing files or exceeding the desktop’s two-minute window.
3. **Android only.** G1, G2 and older G3 devices require a manual check. If the connection screen shows **已核实机身型号、卡口、硬件版本与当前固件一致**, tick it only after matching the model, camera mount and board revision to the firmware. This enables the next step.
4. Choose **核对并写入真机** to open the confirmation dialog. Check the file and device again. If anything differs or you’re unsure, select **取消**. If everything matches, tick the box in this dialog on desktop only. On either platform, choose **确认写入真机** to start. Keep power, cable and app connected until completion. If status is unknown, keep the connection intact.
5. Restart as instructed and check the version and functions. After an interruption, consult the recovery instructions before retrying. Never substitute another revision.

[Desktop](../../flasher/ONLINE.md) · [Android](../../android_flasher/README.md) · [App updates](../APP_UPDATES.md) · [Detailed guide in Chinese](../USAGE.zh-CN.md) · [Source builds](../FIRMWARE.md)

> [!IMPORTANT]
> With limited time for maintenance, **we only handle bug reports and can’t answer usage questions**. For help using LumaFlash, please consult the documentation or ask an AI assistant. Thanks for understanding.

- [Developer guide](../DEVELOPMENT.zh-CN.md) · [Features and presets](../FEATURES.md) · [Shooting and exposure](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Source license [GPL-3.0-or-later](../../LICENSE) · [Credits](../../NOTICE) · [Rights and contact](../../LEGAL.md)
