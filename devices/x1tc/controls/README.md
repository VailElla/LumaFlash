# X1T C、N、S 的发射设置

在 GR 后继续滚动。三项独立保存，出厂复位均为 `--`。切换到 `On` 才开启相应功能。旧的蜂鸣器、拍摄模式、频道、ID、KEY 和 GR 保留。

| 版本 | 增强协议发射 | 低档扩展 | OD | 默认载荷末端（不含） |
| --- | --- | --- | --- | --- |
| [C V27](https://www.kamda.se/upload/blixtutlosare/Godox_X1C_user-manual-eng.pdf#page=9) | Fn 13 | Fn 14 | Fn 15 | 0x10AF8 |
| [N V25](https://godoxdl.oss-cn-shenzhen.aliyuncs.com/download/Godox_X1N_20171010.pdf#page=20) | Fn 14 | Fn 15 | Fn 16 | 0x10834 |
| [S V19](https://www.godox.com/static/upload/file/20230226/1677396310295247.pdf#page=19) | Fn 14 | Fn 15 | Fn 16 | 0xC272 |

手册用于核对 C.Fn-01 单触点。版本以仓库固定镜像为准。新增项号与行为来自构建和模拟，尚未经过实机确认。

- 原版协议保留 B9。增强协议在 B9 前后增加 E0、E5。单触点不沿用之前的数字测光。五个发送位置保留原 GR 偏移，ALL 仍为 0x50。16 种偏移不增加相机测光路数，也不保证每种接收设备都支持偏移后的 TTL 地址。N 的五处补偿与 A–C 三处已追踪输入分别见 #77。
- 低档关闭时按 C.Fn-05 保留 1/128 或 1/256，开启后可到 1/1024。开启 OD 仍可选普通 1/1，继续向上才请求 OD。保留频闪上限。单组、全组及实际发射均检查范围。关闭时仅把越界的手动组（含暂时隐藏的位置）调回当前最低档或普通 1/1，组开关和其他模式不变，切换本身不触发。无效输入不会自动变为 1/128。
- GR 改变起始组号，模式、曝光补偿、手动功率和显示值按无线组号保存。五组时从 A–E 前进一格到 B–F，B–E 延用各自的值；退回时恢复 A。继续滚动可经过全部 16 个地址。三组时保留另外两个位置的模式。未设置的隐藏组默认关闭。S 在空白存储首次启动时使用三组，并立即关闭另外两个位置。S 每次改变偏移都会刷新五个位置的模式缓存，即使功率相同也会向新地址发送。
- N V25 的第四、第五位置在启动时会把 TTL 转为手动。换页时将移入这两个位置的 TTL 暂存并关闭，回到前三个位置时恢复。使用 MODE 改为 M 或再切到关闭时，清除该位置的 TTL 暂存。机顶位置独立。参见 [N 手册](https://godoxdl.oss-cn-shenzhen.aliyuncs.com/download/Godox_X1N_20171010.pdf#page=24) 和 [C 手册](https://www.kamda.se/upload/blixtutlosare/Godox_X1C_user-manual-eng.pdf#page=13) 的组数说明。
- Page 1 的前两字节仍由原有设置使用。新增两字节位于 [2] 和 [3]，保存带标记的选择和反码。写前比较，空白、损坏和撕裂记录按默认值处理。[4..5] 保存两个暂存模式，[6..49] 保存 11 个隐藏组的四项值，[50] 为含偏移的异或校验。校验失败时隐藏组关闭。分批写入不保证断电原子性。回到旧版本后新偏好不再生效。建议降级前回到常规范围并保存，保留输入镜像。
- C、N 默认版按 B1 地址窗口在 64 KiB 处拆分记录。S 仍位于首个窗口内。检查起始地址、EOF、记录校验、菜单区域、还原信息和重建后的基础镜像。增长部分不能参与启动数据复制。
- 运行 `python keypatch/verify_x1t_groups.py -v` 验证双向切换、逐页重启、复位与损坏记录，另运行 `python keypatch/verify_x1t_avr.py -v`。需要设备镜像的测试只使用本地固定摘要的输入。离线验证不覆盖设备端长度策略、硬件复位、EEPROM 寿命与断电时序、实际 LCD、热靴、射频、灯端响应及回刷。

## 灯头、预设和扫频

从 C 的 Fn 16 或 N、S 的 Fn 17 开始依次选组、属性、数值并发送。独立灯具管理另增八行，编号和操作见[灯具页说明](../../../docs/LIGHTING.md)。其后五行依次选预设、保存、读取、扫描和查看频道。编辑保存、读取和扫描行时顺时针执行。四个预设包含 A–F、0–9 各自的手动、TTL 补偿或关闭状态。EEPROM 第 3–6 页用于保存，带有校验和两份交替记录。扫描完成后可翻看八个频道，当前频道不变。运行 `python keypatch/verify_x1t_numeric.py -v` 回放两种屏幕布局、按键、分组发包与断写处理。

## 模式联动

bA 后一项为模式联动。C 是 Fn 26，N、S 是 Fn 27。编入独立灯具后分别为 Fn 34 和 Fn 35。首次和复位时为 `--`。切换到 `On` 后按当前 KEY 档同步一次，正常修改 KEY 时也会同步。关闭只停止后续联动。发送设置沿用 Page 1 的 [2] 和 [3]，不影响 GR 和预设编号。运行 `python keypatch/verify_avr_mode.py -v` 可离线回放收发和重启。

## 电池采样

在 bA 页按 SET，编号与数值两栏合起来显示四位诊断值。再按 SET 退出。C 为 Fn 25，N、S 为 Fn 26，启用独立灯具后分别为 Fn 33 和 Fn 34。四次采样各减去 165，负值按零计算。排序后将中间两项相加，低于 3520 连续 201 个周期时低电图标闪烁，回升到 3520 后清除。显示沿用本机的判断值，不估算电池百分比、电压或剩余使用时间。

## 可选 USB 引闪

在高级构建中启用「USB 引闪（实验）」，开机进入发射模式后由主循环轮询。使用 64 字节 HID 报告，命令 1 试闪、2 分组、3 短命令、4 频道与 ID、5 握手。组号使用无线地址 0–15 或 80（ALL），不叠加当前 GR。频道索引 0–31 对应 CH1–32。拍摄忙碌、触点有效或退出发射模式时不执行无线指令。休眠先断开，唤醒需要重新枚举。

- [B1 数据手册](https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8330-8-and-16-bit-AVR-Microcontroller-XMEGA-B-ATxmega64B1-ATxmega128B1_Datasheet.pdf#page=2)给出存储容量，[系列手册](https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/Atmel-8291-8-and-16-bit-AVR-Microcontrollers-XMEGA-B_Manual.pdf)说明时钟和 USB 控制器。三个启动入口都把栈顶设在 0x3FFF，与登记的 ATxmega128B1 一致。USB 端点占用 SRAM 0x2B00–0x2C3F，CPU 沿用外部时钟，USB 使用带工厂校准及 SOF 校正的 RC 时钟。
- 启用后载荷增加 2,304 字节，C、N、S 末端分别为 0x113F8、0x11134、0xCB72。C、N 在 64 KiB 边界拆开数据行，写入段选择记录。保留 G1 目标、启动数据长度、向量表和引导区。关闭选项不附加这些数据。
- 运行 `python keypatch/verify_x1t_usb.py -v` 和 `python -m unittest flasher.tests.test_catalog_flash`。验证覆盖程序入口、端点表、无线写入、接收灯及虚拟更新器回读。实际插口布线、时钟精度、主机枚举、升级时序和射频仍需真机验证。
