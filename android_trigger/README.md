# LumaFlash 全能工作站（Android）

在 **制作与刷写增强固件** 中选择闪光灯、引闪器或接收器，设置配对与增强功能，生成固件后导出或通过 USB OTG 刷写。已有完整固件时，进入 **刷写与导出**，点 **导入待刷固件**。多机型 ZIP 请先解压，再按型号、卡口和版本选择单个固件。模拟演练可预览刷写进度。

首页右上角的 **外观** 默认跟随系统，也可以固定为浅色或深色。切换外观会保留当前的设备选择和输入。

这是带拍摄和灯光控制的 LumaFlash 客户端。只需要在 Android 上刷写固件时，参见 [LumaFlash 刷写器](../android_flasher/README.md)。

- **手机端离线固件生成 + USB-C OTG 一键直刷（`FlashStudioActivity`）**：
  - 内置设备补丁蓝图（零原版版权字节），自动从Godox官网拉取对应原版固件并 SHA-256 校验本地缓存（也支持手动导入本地原版固件）；
  - 支持 16-bit 私有密钥（冲突校验 / 随机生成 / 口令派生）、128-bit AR 独立加密密钥（SPECK-64/128 滚动码 + CC2500 频偏）、多组密钥预设持久化；
  - 毫秒级生成与 PC 端 `LumaFlash.exe` 100% 逐字节一致的定制固件，支持直接导出保存或内存中一键直刷；
  - 完整原生 USB-C OTG 刷机台，覆盖 **G1 (`.fri` Atmel XMEGA DFU)**、**G2 (`.dfu` STM32 ST DfuSe + Bootloader 保护)**、**G3 V2.0 & Legacy (`.bin`/`.zip` USB HID IAP + 实时 `0xA0->0xA1` 握手防降级与严格主干防碰撞)**。
- **USB OTG 引闪**。X3、X2T 和 XPro II 共 22 款默认启用，X1T、XPro 和 X3 Pro 共 16 款可在制作固件时选配。X3 Pro 的 BLE 连接独立于 USB。
- **五品牌原生 BLE 常亮灯中控**：Godox BLE Mesh、智云 Zhiyun ZYBL、斯丹德 Sidande SIS / Nor_Photo、爱图仕 Amaran Telink BLE SIG Mesh、**影器 INKEE 金乌无连接 BLE 广播 (`0x004E`)**，支持 Group A–F 绑定、HYBRID 快门爆闪同步与 16 步时间轴编程。

---

## 1. 为 X3 制作 USB HID 引闪固件

普通 X3 的 6 款固件支持手机下发试闪、属性、短命令和频道及 ID 设置（`0x01`–`0x04`）。它们忽略镜像请求（`0x05`），无应答时仍可下发命令。其余 32 款启用 USB 引闪后可回复 `0x85 PONG`。回复中的开关、协议版本和序号用于确认握手。只有实际收到机身事件，才能确认属性或快门回传。

在 **LumaFlash Studio** 选择与机身、卡口和基版相符的 X3 型号，保留 `usb_trigger`，按需配置配对、抗重放和分组。使用对应的 G3 升级流程写入前，先核对完整镜像并保留回退文件。

只添加 USB 引闪时，可在 Studio 的「X3 USB 引闪固件」区域生成并下载对应的 `*_usb_trigger.bin`。开发者备好原版输入后也可在仓库根目录执行以下命令。

```powershell
python keypatch/x3_usb_trigger.py --model all
python -m keypatch.verify_x3_usb_trigger
```

---

## 2. 离线编译 APK 与跑通单元测试

需要 **JDK 21** 与 **Android SDK 34**（`compileSdk = 34`）：

```powershell
# Windows 仓库位于中文路径下时，复制到纯英文临时目录再跑 Gradle：
./gradlew testDebugUnitTest assembleDebug
```
