# LumaFlash 刷写器

这是独立的 Android USB OTG 刷写应用，支持在手机上下载、校验固件和刷写 G1、G2、G3 设备。最低系统为 Android 8.0（API 26）。没有 USB Host 的设备仍可导入固件和演练进度。

应用标识为 `io.github.vailella.lumaflash.flasher`，可与旧版 OpenFlash 分开安装。应用有独立的数据目录和 USB 授权，不自动读取旧版配置，不使用旧版更新服务，使用网络权限读取发布清单和固件，不申请共享存储权限。若系统已将其他应用设为 USB 默认处理程序，请先关闭占用接口的应用，再打开 LumaFlash 重新扫描。

## 在线选版

启动时自动获取 HTTPS 清单。点 **在线选版**，搜索型号、卡口或版本，点选具体版本下载并校验，再按 **开始刷入固件**。同系硬件不易区分时，可勾选手动选版，按所选版本写入。更换版本时重新选择，应用不会自动刷写。可在 **刷新或更换固件源** 填入可信镜像的清单地址，留空恢复默认。

默认地址为 `https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json`。发布方需提供可公开读取的 schema 1 清单和同目录的 `LumaFlash-<version>.zip`，包内路径为 `firmware/<filename>`。目标行可另填 `url` 指向单件固件（相对路径或 HTTPS 绝对地址）。清单按源、已校验的单件按 SHA-256 保存在应用缓存。离线可复用上次清单和已下载版本，系统清理缓存后仍可本地导入。摘要验证内容完整性，请使用可信固件源。

## 导入与核对

1. 点击 **选择本地固件或 ZIP 包**，从系统文件选择器选取本地文件。支持 `.fri`、`.dfu`、`.bin` 和 `.zip`。选择新文件后立即撤销旧固件及确认，读取、解包或校验失败时不能刷写旧文件。
2. ZIP 中有多个固件时，可以按型号、卡口、版本或目标 ID 搜索，再点选具体文件。应用只读取所选固件，不按体积或顺序自动挑选。普通 ZIP 请核对完整成员路径。
3. 核对文件名、机身型号、卡口、硬件版本和完整 SHA-256。LumaFlash 整包另显示构建版本和清单里的底包版本。历史清单缺少版本时会显示“版本未登记”，须人工核实。裸镜像没有内置摘要，请与可信来源提供的 SHA-256 比对。

单份固件上限 16 MiB，FRI 上限 2 MiB。ZIP 原包上限 32 MiB，最多 256 个成员，声明的解压总量上限 64 MiB。应用限量读取流，在私有缓存中暂存选中的 ZIP，选择结束后清理。拒绝危险路径、同名成员和异常长度。ZIP 读取时校验所选成员的 CRC32。LumaFlash 整包还要核对 `manifest.json`、`SHA256SUMS`、目标 ID、协议、大小和所选文件的 SHA-256。包内摘要用于识别损坏或错包，无法证明发布者身份。

清单型号、卡口、文件名和嵌入型号用于提示。即使它们与设备上报的型号有差异，也可以手动选版。协议或芯片不兼容、格式或摘要错误、刷写前设备发生变化仍会停止。

## 连接与刷写

按设备说明进入升级模式，通过支持数据传输的 OTG 线接入手机。部分手机需要手动开启 OTG 供电。只连接一台升级设备，允许 USB 访问。拒绝授权后可点击 **重新扫描 USB 设备** 重试。多台升级设备同时在线时禁止开始刷写。

| 协议 | USB VID/PID | 开刷前与传输中检查 |
| --- | --- | --- |
| G1 · Atmel XMEGA | `03EB:2FEA`、`03EB:2FED` | 校验 FRI 型号与架构、MD5、Intel HEX 校验和及芯片 PID。全片擦除前要求应用从地址 0 连续覆盖，长度至少 512 字节且为偶数，复位跳转须指向镜像内有效程序。按 64 KiB 页分块。 |
| G2 · STM32 DfuSe | `0483:DF11` | 校验 DfuSe 版本、CRC32、内部 Flash 目标与所有元素。只用当前接口 alt 0 的 iInterface 指定的扇区表检查可擦、可写和回读权限。缺失、越界、存在空洞或触及只读区时停止。 |
| G3 · USB HID | `0483:572B`、`10C4:82CD` | 核对 ARM 向量表。V2.0 容器另查 MD5 和内嵌文件名。拒绝残留容器尾部、尾标错位及降级到 Legacy。开刷前重新执行 A0/A1 握手，确认连接未变，擦除、开始传输和写块分别核实应答码。 |

G1、G2 和 G3 Legacy 无法确认具体机身型号，由用户手动选版。G1/G2 默认开启回读校验。**模拟演练** 只展示进度，不执行擦写或回读，不能证明设备兼容。真实刷写期间请保持供电与连接。G1/G2 等待写入同步及忙状态结束，丢失确认时只查询状态，不重发擦除命令。传输完成后按设备说明重启并检查版本。

## 中断恢复

- 拔掉目标设备、中止、超时或传输异常都会停止当前任务。应用会撤销设备选择和人工确认，忽略迟到的授权与探测结果。其他 USB 设备拔出不会取消已锁定的目标。
- 重新进入升级模式，接回原设备，授权并重新核对。应用保留当前会话的固件。重连只重新识别设备，**不会自动写入或从中间块续写**。核对无误后由用户重新发起完整刷写。
- 首次擦除前，应用在本机私有数据中同步保存固件摘要、协议、USB 标识及 G3 型号信息。打开设备或预检失败时保留旧记录，保存失败时停止擦写，确认完成后清除。若应用重启，需主动重新导入，之前的文件、USB 权限和勾选状态不会代为恢复。G1/G2 和 Legacy 不能仅凭 VID/PID 判断是否为原机。
- G2 退出 DFU 后必须收到 `bStatus=0` 且 `bState=7`（dfuMANIFEST，见 [ST AN3156 §5.5](https://www.st.com/resource/en/application_note/an3156-usb-dfu-protocol-used-in-the-stm32-bootloader-stmicroelectronics.pdf#page=19)）。之后复位断开属正常现象。仅收到下载空闲状态或在确认前断开时，应用保留恢复记录并提示核对版本。若无法重新识别，或重启后版本不符，请停止重复尝试，按设备厂商的恢复流程处理。

## 离线验证

使用 JDK 17 或 21、Android SDK 和 Build Tools 34、Gradle 8.7。需预先备好项目依赖缓存。镜像仓库缓存应使用与填充缓存时相同的仓库配置，可通过本机 Gradle 初始化脚本指定。在 `android_flasher/` 执行以下命令。

```sh
gradle --offline :app:testDebugUnitTest :app:testReleaseUnitTest :app:assembleDebug :app:assembleRelease
```

单测使用合成固件和模拟 USB 传输。可选的整包回归会逐个读取本地归档成员，未指定归档时仅跳过这一项。以下为 macOS 和 Linux 示例，将变量指向已有的本地 LumaFlash ZIP 文件。

```sh
LUMAFLASH_TEST_ARCHIVE="/path/to/LumaFlash-version.zip" gradle --offline :app:testDebugUnitTest
```

调试 APK 位于 `app/build/outputs/apk/debug/app-debug.apk`，未签名的 Release APK 位于 `app/build/outputs/apk/release/app-release-unsigned.apk`。两套单测报告在 `app/build/reports/tests/` 下。调试签名仅供开发验证。新旧版并存、授权弹窗、手机供电、真实设备复位及中断恢复仍需实机验收。
