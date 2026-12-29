# OpenFlash 全能工作站（Android）

在 **制作与刷写增强固件** 中选择闪光灯、引闪器或接收器，设置配对与增强功能，生成固件后导出或通过 USB OTG 刷写。已有完整固件时，进入 **刷写与导出**，点 **导入待刷固件**。模拟演练可预览刷写进度。

首页右上角的 **外观** 默认跟随系统，也可以固定为浅色或深色。切换外观会保留当前的设备选择和输入。

这是带拍摄和灯光控制的 OpenFlash 客户端。只需要在 Android 上刷写固件时，参见 [LumaFlash 刷写器](../android_flasher/README.md)。

- **手机端离线固件生成 + USB-C OTG 一键直刷（`FlashStudioActivity`）**：
  - 内置设备补丁蓝图（零原版版权字节），自动从Godox官网拉取对应原版固件并 SHA-256 校验本地缓存（也支持手动导入本地原版固件）；
  - 支持 16-bit 私有密钥（冲突校验 / 随机生成 / 口令派生）、128-bit AR 独立加密密钥（SPECK-64/128 滚动码 + CC2500 频偏）、多组密钥预设持久化；
  - 毫秒级生成与 PC 端 `OpenFlashStudio.exe` 100% 逐字节一致的定制固件，支持直接导出保存或内存中一键直刷；
  - 完整原生 USB-C OTG 刷机台，覆盖 **G1 (`.fri` Atmel XMEGA DFU)**、**G2 (`.dfu` STM32 ST DfuSe + Bootloader 保护)**、**G3 V2.0 & Legacy (`.bin`/`.zip` USB HID IAP + 实时 `0xA0->0xA1` 握手防降级与严格主干防碰撞)**。
- **X3 / X2T / XProII 全系（共 22 款，Type-C USB OTG 直连引闪）** 与 **X3 Pro 全系 BLE 双向直连**。
- **五品牌原生 BLE 常亮灯中控**：Godox BLE Mesh、智云 Zhiyun ZYBL、斯丹德 Sidande SIS / Nor_Photo、爱图仕 Amaran Telink BLE SIG Mesh、**影器 INKEE 金乌无连接 BLE 广播 (`0x004E`)**，支持 Group A–F 绑定、HYBRID 快门爆闪同步与 16 步时间轴编程。

---

## 1. 为 X3 生成并刷入双向 USB HID 协同固件

方式一（推荐）：在 **LumaFlash Studio（`studio`）** 勾选你的 X3 型号（`usb_trigger` 默认启用），直接生成「私有密钥 + 抗重放 + 16 组 + Type-C 双向 USB 协同」合体固件，用Godox官方 **G3** 刷入。

方式二（纯原版加双向 USB 协同）：在 `studio` 顶栏弹窗直接下载对应型号 `*_usb_trigger.bin`，或命令行执行：

```powershell
tools\python\python.exe keypatch\x3_usb_trigger.py --model all
tools\python\python.exe keypatch\verify_x3_usb_trigger.py
```

---

## 2. 离线编译 APK 与跑通单元测试

需要 **JDK 21** 与 **Android SDK 34**（`compileSdk = 34`）：

```powershell
# Windows 仓库位于中文路径下时，复制到纯英文临时目录再跑 Gradle：
./gradlew testDebugUnitTest assembleDebug
```
