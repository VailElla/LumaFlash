# 轨道 B：Godox X3 Pro ESP32-C3 / ESP32-S3 蓝牙协处理器工程

本工程使用 ESP-IDF v5.x 和 NimBLE 双角色协议栈，在 X3 Pro USART2 与灯具之间转发事件。16 步编程、等待、暂停和脉冲计时由安装了常亮灯管理的 STM32U5 引擎执行。离线测试覆盖报文与任务入口，实际连接数量、转发时延及同步效果需要上板验证。

## 一、模块和通道

| 文件 | 职责 |
|---|---|
| `main/x3pro_bridge_proto.h/.c` | C99 帧解析、CRC、收发方向、字段范围和重复上报过滤。扩展载荷最多 16 字节 |
| `main/brand_ble_encoders.h/.c` | Godox 与 Amaran Mesh、智云 ZYBL、斯丹德 SIS / Nor_Photo 和 INKEE 的编码器 |
| `main/bridge_dispatch.h/.c` | UART 事件转五品牌报文，支持同一现场混用 SIS 普通版与 FS/LCP。宿主 C99 测试与固件调用同一个 `x3p_bridge_route` |
| `main/app_main.c` | Peripheral 提供 `FFF0` 和 `FEC0`。Central 管理至多 4 个灯具 GATT 连接。广播任务发送 Mesh AD `2A` 和 INKEE AD `FF` |
| `sdkconfig.defaults` | NimBLE 双角色、广播与观察者选项，以及连接数和 FreeRTOS 节拍 |

`FEC7` 每次只接受一条完整下行帧。`FEC8` 转发 ACK 和通过校验、去重的上行数据。上行 B8/BA 触发控灯，B9/BB/BC 不生成灯具报文。桥接器不实现 CORE 的本地绑定表。详见[命令表与离线验证](../README.md)及[独立色温 BD](../examples/split_cct.md)。

连接中断或模块重新握手后，先前的队列项不能写入新建连接。灯具连接后先协商 MTU，找不到服务或写特征时释放连接并继续扫描。Mesh 优先走 Proxy，无法容纳完整写入时尝试广播。广播任务为每个品牌保留最近一批待发报文，慢速广播可能合并过时的步骤，无法保证完整重放短脉冲。

串口按帧首记录已就绪的连接。每次 `x3p_uart_parser_feed_byte` 返回一帧后，继续调用 `x3p_uart_parser_drain` 直到返回 false。坏 CRC 后一次可能恢复多帧，最后的回暗 B8 无需后续字节即可发出。

## 二、X3 Pro 4 线硬件接线图（实证源自 STM32U5 反汇编）

> **电压提醒**：X3 Pro STM32U5 I/O 与 ESP32-C3/S3 均为 **3.3V CMOS 电平**，严禁接入 5V 串口！

```text
  X3 Pro 主板 (STM32U599/5A9)                ESP32-C3 (SuperMini)      ESP32-S3 (DevKit)
  =============================              =====================     =====================
  PA2 (USART2_TX, 115200 8N1)  ----------->  GPIO5 (UART1_RX)          GPIO18 (UART1_RX)
  PA3 (USART2_RX, 115200 8N1)  <-----------  GPIO4 (UART1_TX)          GPIO17 (UART1_TX)
  PC3 (BLE_PWR_EN, 高有效)     ----------->  LDO EN / GPIO7 (监测)     LDO EN / GPIO20 (监测)
  PA1 (EXTI1 上升沿硬件引闪)    <-----------  GPIO6 (TRIG_OUT, 2ms脉冲) GPIO19 (TRIG_OUT, 2ms脉冲)
  GND                          <==========>  GND                       GND
  3.3V (独立低噪 LDO >=500mA)  <==========>  3V3                       3V3
```

### 供电特别注意事项
- 原版 `PC3` 引脚驱动能力仅适配微安/十几毫安级原版 BLE 子模组，而 **ESP32-C3/S3 在蓝牙发射瞬间峰值电流可达 250–350 mA**！
- **绝对禁止直接用 `PC3` GPIO 脚给 ESP32 供电！** 请将 `PC3` 接入一颗外部 3.3V/500mA 低压差 LDO（如 AP2112K-3.3 / ME6211-3.3）的 `EN` 使能脚，并由 X3 Pro 锂电池母线（VBAT）为该 LDO 输入供电，并在 ESP32 `3V3` 端并联 `22uF + 100nF` 退耦电容。

---

## 三、编译与烧录步骤（ESP-IDF v5.x）

在已激活 ESP-IDF v5.x 环境的终端中执行：

```powershell
cd ble_bridge\esp32_coprocessor

# 方式 A：面向 ESP32-C3（超小体积推荐，适合塞入 X3 Pro 机身）
idf.py set-target esp32c3
idf.py build
idf.py -p COMx flash monitor

# 方式 B：面向 ESP32-S3（适合桌面开发板原型验证）
idf.py set-target esp32s3
idf.py build
idf.py -p COMx flash monitor
```

### Mesh 网络配置

`main/bridge_dispatch.c` 中的 `x3p_bridge_init` 装入两套仅供回归的示例网络。实机部署时，在创建任务前分别配置 `s_bridge.godox` 和 `s_bridge.amaran` 的已授权网络参数、源地址、目标地址、IV Index 及相应序号。断连保留序号，达到上限后该网络停止发包。工程没有提供重启后的持久化恢复或自动配网，部署前需处理这些状态。

## 四、安全免责与实机排错指南

1. **安全与免责声明**：拆机焊接存在损坏主板、丧失官方保修与锂电池短路风险。拆机前务必先拔下机身电池排线，使用防静电烙铁，并优先使用轨道 A（免拆机 `ble_bridge/gateway.py`）完成协议与灯具联调后再进行硬件改装。
2. **开机无法显示 `"GDBH-XXXX"` 蓝牙名**：
   - 检查 `PA2 ↔ UART1_RX` 与 `PA3 ↔ UART1_TX` 是否反接；
   - X3 Pro 开机每 25ms 发送 `F0 E1 01 06 04`，查看 `idf.py monitor` 是否收到并回复了 `0xC1` 帧。
3. **手机 Godox Flash App 测试引闪无反应**：
   - 测量 `TRIG_OUT`（`GPIO6` / `GPIO19`）在点击 App 测试按钮时是否产生 2ms 的 3.3V 高电平脉冲；
   - 确认 X3 Pro 的 `BLE_Connected` 已置位（需先至少收发过 1 条合法 `0xF0` 帧，如开机 `0xC1` 名称帧，原版 `EXTI1_IRQHandler` 会检查 `BLE_Connected != 0`！）。
4. **Mesh 灯具未响应**
   - 检查网络和目标地址，确认对应的 `godox_seq` 或 `amaran_seq` 有效，确认现场有可用的 Proxy 或广播能力。
5. **智云灯具 G60 响应变慢**：
   - 智云路径使用带响应写入。首次连接、切换色彩模式或目标色温变化时，需要先下发色温，再写亮度。请按实机响应时延核对脉宽。
