# 合宙 CORE-ESP32-C3 (A12) Type-C 外挂三品牌蓝牙模块固件
本工程直接编译相邻 `esp32_coprocessor/main/` 下的公共串口协议源文件。复制工程时请保留这两个目录的相对位置。


面向 **合宙 `CORE-ESP32-C3`（A12 简约版，ESP32-C3 QFN32 rev v0.4，4MB 复旦微 Flash，原生 USB-Serial/JTAG）** 打造的完整真机可烧录 ESP-IDF v5.5 固件。

## 硬件与引脚映射（严格锁定 DIO + 4MB）
- **Flash 强约束**：`CONFIG_ESPTOOLPY_FLASHMODE_DIO=y`、`CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y`（保护 GPIO12/13 接 D4/D5 LED，严禁 QIO）。
- **自定义分区表 (`partitions.csv`)**：`nvs` 24KB (`0x9000`) + `phy_init` 4KB (`0xF000`) + `factory` 3MB (`0x10000`)。
- **GPIO 定义**：
  - `GPIO12` (板载 D4)：BLE 状态灯（慢闪=扫描/待机，常亮=已连常亮灯，快闪=发包）
  - `GPIO13` (板载 D5)：模式/闪光灯（灭=PC USB 模式，常亮=Type-C X3 UART1 模式，爆闪=触发闪光脉冲）
  - `GPIO9` (板载 BOOT)：低有效上拉，短按=触发常亮灯闪光测试，长按 1.5s=安全切换 USB/X3 模式
  - `GPIO4` (`EXT_SYNC`)：外部热靴/PC 同步/光敏下降沿触发输入（内部上拉 + 20ms 消抖）
  - `GPIO6` / `GPIO7`：备用排针 `UART1 TX/RX`（在 PC USB 模式下同时监听排针飞线）
  - `GPIO18` (D-) / `GPIO19` (D+)：原生 USB-Serial/JTAG <-> X3 模式硬件 `UART1_RX` / `UART1_TX` (115200 8N1)

## 与 X3 的命令分工

Type-C 直连或近期收到 X3 串口帧时，USB 二进制和 BLE FEC7 将有效的 B0..B6 / BD 下行帧交给 X3，由返回的 B8/BA 驱动灯具，避免一次操作执行两次。无 X3 时本地处理 B0..B6，独立色温 BD 需要 X3 引擎。FEC7 一次写入一条完整帧，坏 CRC、截断和多帧拼接都会被拒绝。

组镜像 BB 和绑定同步 BC 在本地处理。绑定组分别保存 D8 常亮色温和 C3 闪光色温，单独修改 C3 不改变常亮输出。BC 查询回复带扩展字段，不再次触发查询。本工程侧重逐灯绑定，五品牌统一事件编码和离线对拍见[桥接说明](../README.md)。

脱机使用时，B5 的第 8 字节设定同步组，省略时保留原值。首次配置前和旧版 NVS 记录默认使用 ALL。B2 试闪和本地快门按该组触发，锁定这次脉冲的目标、绑定、时长和回暗参数，回暗完成前忽略重复触发。E1 重新握手会丢弃旧会话排队的 B8 和 BA，本地回暗继续执行。

脱机 B3 的品牌掩码为 0 时不向灯具输出。WAIT 步先应用一次，再等待快门或 B2 试闪，即使关闭同步也能推进。B4 支持指定步数、1..254 轮、255 无限循环、暂停及原位继续。WAIT 优先于 FADE。单独 FADE、超过 5 秒的 B5 和 BD 需要连接 X3，脱机时 USB 不回 ACK，FEC7 拒绝该命令。

## 核心功能
1. **双模 Type-C 防变砖机制**：上电前 3 秒强制保持 USB-Serial/JTAG；3 秒后自动检测 `usb_serial_jtag_is_connected()`，连电脑停留在 PC USB CLI，插Godox X3/充电宝自动切换 GPIO18/19 为 `UART1 (115200 8N1)` 对接 `0xF0 0xB0..0xBA` 与 `0xF0 0xC1 "GDBH-C301"`。
2. **三品牌 BLE 5.0 双角色引擎**：100% 复用已验证的 `x3pro_bridge_proto.c` 与 `brand_ble_encoders.c`，支持扫描展示最多 16 台 BLE 设备（含未知新灯）、并发连接最多 4 台常亮灯（Godox Mesh Proxy `0x1828/0x2ADD` + `AD Type 0x2A` 无连接广播直发 + V3 `0xF7` 硬件单次闪光、智云 `0xFEE9`、斯丹德 SIS `0xA002/0xC304` & Nor_Photo `6E400001/02`），同时暴露 `0xFFF0`/`0xFEC0` Peripheral 服务 (`GDBH-C301`)。
3. **Wi-Fi SoftAP + 内置中文单页 Web 控制台**：SSID `OpenFlash-BLE-Bridge`、密码 `12345678`、地址 `http://192.168.4.1`，与 BLE 软件共存 (`CONFIG_ESP_COEX_SW_COEXIST_ENABLE=y`)。
4. **USB-C 交互 CLI & 二进制 `0xF0` 透传**：支持 `help`、`status`、`scan`、`list`、`conn <idx>`、`disc <idx>`、`cct <K> <bri>`、`hsi <hue> <sat> <bri>`、`fx <grp> <sub1> <bri>`、`off`、`flash [ms]`、`prog <play|stop|preset N>`、`mesh <netkey32hex> <appkey32hex> <unicast_hex>`、`mode <x3|usb>`。

## 编译产物
已编译产出的真实可烧录镜像全部存放在 `build_out/` 目录，烧录命令见 `build_out/flash_cmd.txt`。
