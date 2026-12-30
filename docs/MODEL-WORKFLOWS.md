# 全型号操作与输出回归

[逐版记录](model-workflows.csv)按目标 ID、底包版本、卡口和板型列出 129 个目标。[第二轮明细](workflow-followup.csv)逐项记录首轮转入的 1,328 个组合。用目标 ID 和功能码关联 `scripts/feature_matrix.py` 的 42 项功能。发射端列出的 AD200 Pro II、iT30 Pro 和 WZ 门控描述对端的数字输出。

- **协议模型流程**在 Studio 虚拟总线上执行用户操作，检查发包、投递、状态和拒绝路径。客户端预览与机内预设的存取分开验证。
- **本地固件回放**需要相应输入，在 ARM 或 AVR 模拟器上运行目标代码。同步字、热靴、接收入口、功率槽和输出驱动各有独立的检查点。

## 第四轮逐项核对

[当前操作清单](control-paths.csv)覆盖第三轮中 325 项部分或相邻路径、157 项当时未接入和 24 项未响应，共 116 个目标、11 个功能码、506 个组合。前几轮表格记录当时的观察，按目标 ID 和功能码连接后以本轮结论为准。`scripts/feature_matrix.py` 的「迁移判定」保留初评，「默认构建」「构建依赖」和「补充说明」列出当前选择及其边界。

| 本轮结论 | 项数 | 操作范围 |
| --- | ---: | --- |
| 内置操作 | 244 | B06 机内分组预设 62，B09 设置页单组变焦 41，C02 造型灯亮度和 C03 色温各 54，C11 电量格数 22，C12 扫描 11。 |
| 默认构建可选 | 32 | C01 构建包含本机造型灯闪光开关，运行时默认关闭，重启须重新选择。 |
| 需选用构建项 | 177 | C06 独立灯具管理 70 和 C08 四步编程 91 使用 `led_mgr`，C09 运行期 USB 引闪 16 使用 `usb_trigger`。两项默认关闭。 |
| 电池采样页 | 5 | X1T 从 Fn 最后一页按 SET 查看实际低电判断值，保留低电闪烁。没有格数、电压或百分比读数。 |
| 仅存灯控请求 | 7 | iT30 Pro 六款和 Lux Master 可写入、保存及恢复请求。改变请求时未找到对应的本机灯光驱动。 |
| 所测灯控无响应 | 24 | TT350、V350、TT685、V860 II 与 AD360 II。手动功率可达，所测本组、异组和广播灯控包未使本机灯光状态改变。 |
| 未见模块直连 | 17 | X1T、XPro 一代、X3。已查串口中断和已知模块帧。热靴通信、USB 引闪和模块收发单独核对。 |

前 453 项能回放所列操作，另 5 项提供本机诊断，48 项保留具体限制。检查点可能是屏显、存储、无线字节、定时器或驱动引脚。没有把诊断码当作电量估算，也没有把串口存在、请求写入或主闪正常当作蓝牙直连或造型灯输出的证据。

### 预设与焦距

- 40 款拨轮灯在无线手动主控模式下保存三个手动槽，记录各组功率或关组。V480、V1mid C/N/S/F/O、iT32 WZ、X1T 和一代 XPro 共 22 款保存四个混合槽，另含 TTL 补偿。WZ 须与当前热靴部件的组宽相符，一代 XPro 读取时须匹配五组或十六组布局。载入前检查组宽和当前功率范围。单页日志写满后的整体擦除存在断电窗口。
- 设置页变焦通过 B2 指定一组。普通页只发送一次，WZ 复用快门原有的焦距位置，在各组间轮换，清空设置后恢复自动。机内预设不覆盖相机焦距。Studio 可在 `save_scene`、`load_scene` 之间重启，再用 `set_zoom` 和快门核对两台接收端的目标值与功率。
- 在 Studio 中，X1T 和一代 XPro 的宽预设页默认关闭 F 与数字组。读取混合预设时，Studio 会先核对单触点模式、TTL 组数和当前卡口。不兼容时整套拒绝并保留现值。读取成功后，外灯组需重新测光才能执行 TCM。
- 三款 iT32 灯体更换卡口时会丢弃待确认的灯光编辑、灯光程序与 WZ 的变焦轮换。分离的 X5 不继承灯体设置页，独立拍摄也不会推进灯体的轮换位置。iT32 与 iT32R 的灯体仍可单独使用十六组变焦。
- 造型灯和独立常亮灯分别使用 HEAD 与 LED 入口。X1T 与一代 XPro 的 HEAD 页可选 A–F，LED 页和四步程序可选 A–F、0–9。详见[灯光设置、播放和本机闪光](LIGHTING.md)。

### 引闪器接口与频道

- 16 款可选 USB 引闪的目标是 X1T 五款、XPro 一代六款和 X3 Pro 五款。原有 X2T、XPro II 和 X3 共 22 款继续默认启用。运行期 HID 测试经过枚举、报文校验、频道、组属性、试闪与接收门控。频道字段 0–31 对应屏上 CH1–32。升级模式另测。
- Studio 批量直刷中的 USB 引闪初始为「按机型默认」。选「启用」或「关闭」会覆盖队列中支持该选项的机型，设备增强面板的单机显式选择优先。旧版缓存的默认勾选不会自动打开新增的 16 款。要逐台导出，请在设备增强面板确认各自的 USB 开关。命令行使用 `--opt usb_trigger=true` 或 `--opt usb_trigger=false`。
- 17 款没有确认模块入口的目标逐个检查接收向量，X3 主程序与热靴子程序分别检查。X1T-O、XPro-O、XPro-P 和 X3-O 热靴共四处有效中断分别送入 83 字节已知模块数据和等长空数据，比较执行位置和写入，再用热靴指令验证状态改变。另在已支持的 16 款按键机型和五款 X3 Pro 回放同类有效会话，核对应答与灯控包。向量编号参见 [B1](https://github.com/avrdudes/avr-libc/blob/main/include/avr/iox128b1.h)、[L0](https://github.com/STMicroelectronics/cmsis-device-l0/blob/master/Include/stm32l052xx.h)、[F0](https://github.com/STMicroelectronics/cmsis-device-f0/blob/master/Include/stm32f072xb.h) 和 [AT32](https://github.com/ArteryTek/AT32F435_437_Firmware_Library/blob/master/libraries/cmsis/cm4/device_support/at32f435_437.h) 的设备定义。
- X1T 与一代 XPro 的扫描入口依次采集 32 个频道各四轮，推荐八个频道。结束、取消、无线忙碌或状态异常均不自动更改手选频道。模拟输入由 SPI 提供。

## 按键机型的设置页电量

X2T、XPro、XPro II 的扩展设置页显示 BAT 和当前 0–4 格，沿用机身采样和滤波。X1T 的 Fn 最后一页显示 bA 或 bt，按一次 SET 查看四位诊断值，再按退出。各页保留原有的低电闪烁段。不同版本有不同的采样尺度，读数不能跨机型比较。以上机型不提供剩余电量百分比。

Studio 的 `battery_sample` 接受稳定的 `adc` 输入（0–4095）和可选的连续采样周期数 `periods`。返回 `bars`（X1T 为 null）、`low_blink` 和 `pending_periods`。X1T 还可以用含四个数的 `samples` 代替 `adc`，通过 `monitor_display` 对照屏幕。X1T 连续低读数 201 个周期才报警。C、N、S 低于 3520 告警，回升至 3520 清除。F、O 低于 0148 告警，回升至 0158 也需连续 201 个周期。运行 `python keypatch/verify_button_battery.py` 可检查采样、边界、字符和屏幕缓冲。

## 第三轮逐项核对

[操作与输出清单](device-controls.csv)逐行对应第二轮标为“入口待核”的 557 个组合，涉及 121 个目标和 12 项功能。按目标 ID 与功能码连接两表。每行列出实际操作、观察点、离线专项和操作说明。旧表保留当时的判断，便于追溯。

32 项从具体的设备入口跑到回执、显示或灯具驱动。325 项核实了部分步骤或相邻功能。19 项不适用于当前角色，157 项在所测版本和构建中没有相应入口，24 项在指定接收路径上没有响应。后两类都做了正向对照。单凭这些结果无法判断硬件配置，或排除其他固件、协议和附件提供不同的功能。

| 核对结论 | 组合数 | 操作与边界 |
| --- | ---: | --- |
| 固件操作 | 32 | X2T 和 XPro II 的 16 个版本各查两项。C10 从模块串口接收到应答和灯具输出，C12 从按键确认、采样和排序到屏显与取消。 |
| 仅当前设置 | 62 | B06 调整当前分组，保存并重新启动，检查发包、接收和实际门控指令。P1、P3、P8 仅作客户端预览，未确认机内多场景切换。 |
| 角色不适用 | 19 | B08 逐版核对角色和设置恢复，拒绝跨角色写入。这 19 个目标不模拟双角色轮换。双角色灯 B08 的原生作用分为屏蔽 S1/S2 和跳过光控收发角色，见[逐目标表](firmware-consistency.csv)。 |
| 仅全组变焦 | 1 | B09 的 iT32 WZ 从七种数字快门回放到 B2，ALL 广播，ONE 不广播。焦距为输入。 |
| 仅接收与组帧 | 38 | B09 手动提供地址和焦距，核对本版组帧、本组与广播更新、异组保持。未确认发射端逐组编辑页。 |
| 仅发送组帧 | 104 | B09 的两款外接灯头、C02 的 48 款和 C03 的 54 款，分别从发送函数到对端焦距目标、调光或调色。数值由测试给定。 |
| 仅分组开关与组帧 | 6 | C02 一代 XPro 的面板总开关和分组开关可达，亮度值从发送函数输入。 |
| 仅常亮与避光 | 26 | C01 检查灯光任务、闪光期间的熄灭和恢复。 |
| 仅连续照明 | 6 | C01 查到连续灯光驱动，独立同步脉冲未确认。 |
| 仅命令状态 | 7 | C01 有灯控状态写入，未定位独立造型灯输出。 |
| 未响应灯控 | 24 | C01 先验证手动功率可达，再送总开关及 D1、D3、D6，所查应用状态无对应变化。 |
| 仅模块调光 | 16 | C06 模块能控制闪光灯的造型灯，缺少独立灯具管理页。 |
| 仅单次编辑 | 21 | C08 分次编辑、取消和确认，观察输出及空闲。下一次编辑由测试发起，未确认机内时间轴执行。 |
| 仅电量指示 | 27 | C11 以模拟采样验证电池图标或低电量段码、闪烁和恢复，未确认百分比页。 |
| 仅手动选频 | 11 | C12 在 X1T 和一代 XPro 双向遍历 32 个频道，核对频率寄存器，未确认自动推荐。 |
| 本版未接入 | 157 | C06 独立灯具 54 项、C08 编程 70 项、C09 运行期 USB 引闪 16 项、C10 模块收包 17 项。查拒绝和现有可用路径，逐版范围见清单。 |

### 从操作复查结果

- **闪光与常亮**。V1、V1 Pro、V860 III 和 iT32 系列共 19 款，开启避光后在主闪准备时立即关断常亮输出。以七种 WZ 接口及 V1-P 的数字快门分别送出普通、高速序列，准备和释放之间不运行灯光任务。检查首个非零亮度、错误分组、预闪、试闪、恢复，以及开关避光前后的高速定时器写入。V1-P 对协议 7 使用短释放帧，自己的协议 6 继续使用长帧。另见[灯光回放](LIGHTING.md)。
- **当前设置**。TT350-P 检查首次存储、变焦恢复和四行参数边界。AD360II-N、TT685-N、V860II-N 的 G1 版本分别检查本灯与远端组的恢复。iT32 WZ 逐字模拟写入失败、回读不符、同值重试、冷启动和写满换页。擦页时断电可能丢失旧记录。
- **频道与电量**。Studio 以发射角色执行 `channel_scan`，`rssi_hex` 按频道、轮、样本顺序提供完整十六进制采样。X2T 和 XPro II 每频道 50 轮、每轮 64 字节，X3 为 81 轮、64 字节，X3 Pro 为 100 轮、32 字节。用可选的 `cancel_after` 在指定轮数后放弃结果。扫描保留手设频道。按键机型每轮排序后清零累加值，再对中间 48 个样本求平均。X2T-N Z01 另查低采样不会回绕成满格。

机内菜单、外部命令和直接调用发送函数分别记录。

## 如何读第二轮明细

5,418 个型号与功能组合中，首轮已有 1,923 个组合的部分操作证据，2,167 个不适用。其余 1,328 个涉及 121 个目标、23 项功能，按主要观察点逐行计数。同一目标可有多个功能，合计不能当作设备数或支持数。“原评估”保留最初的核查结果。

| 回放范围 | 组合数 | 检查点 |
| --- | ---: | --- |
| 固件档位 | 90 | 接收槽、低档高速查表、造型灯 DAC 或 PWM 调用，详见每行的专项 |
| 固件发包 | 53 | 设备的拨轮或页面到发送缓冲区、序列化参数或 FIFO |
| USB 转发 | 32 | X2T、XPro II 经 EP1 的亮度或色温控制，机内编辑入口仍待核 |
| 协议操作 | 260 | 在虚拟总线操作、接收并核对状态。仅有专项列出的步骤执行原生程序 |
| 限制回放 | 330 | 超界、禁用、错组或无对应接收变化。结果限于指定版本、灯头和上下文 |
| 构建选项 | 6 | X3 信息页电量开关与显示路径 |
| 入口待核 | 557 | 第二轮检查拒绝、回滚或可用的相反角色。后续逐项结论见[第三轮清单](device-controls.csv) |

第二轮的 B09 中 41 个主控没有已核实的逐组变焦入口，其中 39 个切回接收角色后可以改变本组 B2 目标。第三轮另查到其中一款可从数字快门广播焦距。B06 的 62 个目标继续保留客户端预览，同时另测当前设置的持久化。C02、C03 可通过 USB 发送的操作单列，不能据此推断机内有调光页。C08 不将外部实时指令当作机内编程。

## 怎样复核

只检查源码与虚拟总线时运行以下命令。

```sh
python scripts/feature_matrix.py > features.csv
python tests/test_model_workflows.py -v
python tests/test_workflow_followup.py -v
python tests/test_device_controls.py -v
python tests/test_control_paths.py -v
python tests/test_preset_preview.py -v
python -m unittest discover -s tests -v
```

将 `GODOX_DATA_DIR` 指向本地输入根目录，可单独核对以下固件流程。留意缺少本地输入导致的跳过。完整回归使用[开发说明](DEVELOPMENT.zh-CN.md)中的离线构建与校验流程，在已提交的源码快照上运行全部专项。完整回归不接受跳过的测试。

```sh
python keypatch/verify_all_model_workflows.py -v
python keypatch/verify_followup_workflows.py -v
python keypatch/verify_device_controls.py -v
python keypatch/verify_control_paths.py -v
python keypatch/verify_manual_banks.py -v
python keypatch/verify_lamp_steps.py -v
python keypatch/verify_trigger_serial.py -v
python keypatch/verify_dial_usb.py -v
python keypatch/verify_x1t_usb.py -v
python keypatch/verify_x3pro_usb.py -v
python keypatch/verify_usb_dispatch.py -v
python keypatch/verify_button_scan.py -v
python keypatch/verify_button_battery.py -v
python keypatch/verify_button_channel.py -v
python keypatch/verify_saved_triggers.py -v
python keypatch/verify_saved_segments.py -v
python keypatch/verify_saved_avr.py -v
python keypatch/verify_saved_panels.py -v
python keypatch/verify_saved_wz.py -v
python keypatch/verify_transmitter_controls.py -v
python keypatch/verify_model_operations.py -v
python keypatch/verify_external_limits.py -v
python keypatch/verify_low_hss.py -v
python keypatch/verify_lamp_properties.py -v
python keypatch/verify_lamp_pulse.py -v
python keypatch/verify_trigger_ports.py -v
python keypatch/verify_it32_standby.py -v
python keypatch/verify_manual_gate.py -v
python keypatch/verify_manual_release.py -v
python keypatch/verify_studio_cct.py -v
python keypatch/verify_ad200proii_cct.py -v
```

变更机型或场景后，先核对 `tests/test_model_workflows.py` 的 `workflow_evidence()`，再依次运行 `python tests/test_model_workflows.py --write`、`python tests/test_workflow_followup.py --write`、`python tests/test_device_controls.py --write`、`python tests/test_control_paths.py --write`。第二至四轮只在场景断言和组合核对通过后写表。表格记录范围，本地固件专项需另行运行。

## 从操作到接收

| 用户操作 | 覆盖与断言 |
| --- | --- |
| [无线模式联动](MODE-LINK.md) | 102 个主控与 91 个接收目标按 3 个初态、3 个目标档分别执行模型和镜像回放。接收端默认跨组跟随，原生显示状态、虚拟快门与旧固件共存另测。 |
| 设置和配对 | 129 个型号核对设置保存、错误编辑回滚和 KEY 切换。逐角色固定对端共 192 对，检查错频道、错 ID、静音、保护、未就绪和恢复。机位 3 重启后仍能投递，切回普通模式保留机位。AD100 Pro II 两个接收入口均校验 AR，旧版同义值 2 按 KEY 迁移。 |
| 手动群拍和单拍 | 102 个主控与 91 个接收目标组成 9,282 对。保持灯端在线，交替开关 A、B 两组并改档。另逐主控检查关闭后重新开启 M 或 TTL、整体步进和 ONE 单次更新。双角色机型的主控编辑不应改写本机灯头功率。 |
| 测光、频闪和转换 | 102 个主控与 87 个测光接收目标组成 8,874 对。普通同步、高速同步、回到普通同步、TCM 转换和 ONE 拍摄连续进行。逐角色固定对端另查 3 次 4 Hz 频闪、重复转换、过期读数和「标准」接收。8 个转接器均有独立接收偏好，入口见[无线偏好](FEATURES.md)。 |
| 机顶与单触点 | 83 个本机灯头检查调档、试闪、状态屏和保护。64 个双角色目标切换无线与光控角色，Lux Master 另查机顶状态。102 个主控检查按下、保持、释放、再按。3 个 X5 主机共 21 个组件组合另查确认丢失、拆分、重启与独立拍摄。 |
| 选组、变焦和预设 | 使用 X3 Pro，让接收端轮流切换 A–F、0–9，先发相邻组，再发本组。11 个 Gr 主控检查旧组、取消、确认和重启，V100 另查 E 组。61 个主控和 41 个单组变焦主控向 91 个接收目标发送变焦请求，只核对目标字节。40 个型号逐个预览 184 个预设槽，检查占用提示、部分应用和快门发包。预览不写实体存储。 |
| 灯光控制 | 32 个主控分别关闭、开启和再次关闭独立灯具构建项，重启后造型灯仍可控制。两种选组顺序下，统一调亮应立即更新常亮组，闪光组等到快门再恢复亮度。退出闪光模式时逐组恢复各自保存值。另查异组隔离、关灯和复合编辑回滚。AD300 与四款 Pro II 另查本机调温、关灯调温、接收档位和亮度更新后保持关灯。 |

## 从固件入口到数字输出

| 检查点 | 实际运行的代码与边界 |
| --- | --- |
| 带固件的 Studio 操作 | `verify_all_model_workflows.py` 使用实际固件适配器复跑同一套操作，创建节点时拒绝退回纯协议模型。仍由协议模型处理的动作不算原生回放。6 款 X3 面板只能选 A–F、1–3，向隐藏组直接请求手动功率会在 FIFO 变为关闭。5 款 X3 Pro 支持全部 16 个手动地址。Studio 在编辑前拒绝隐藏组，单独注入的原始报文保留指定地址。 |
| 同步与手动接收 | `verify_model_operations.py` 要求 129 个型号实际执行同步逻辑，不接受协议模型回退。102 个主控的 Studio 手动编辑送入全部 91 个接收目标，检查档位、关闭、恢复和转接静音位。11 个 X3 系列主控进一步读取发送 FIFO，核对 1/512、默认 1/1024、扩展 1/8192 与上限开关。其余手动发包来自协议模型。 |
| 热靴到测光槽 | `native_shots.py` 调用各板的相机、触点和射频回放，取每台主控 A 组普通与高速各一轮。比较 Studio 的 B3、E0、E1、B9、E5 有效子序列，把原生测光记录按顺序送入 87 个接收目标，再用一次普通模拟拍摄核对恢复。此矩阵在 B4 释放前停止。X3 系列线性模式只送 E5，V100 F/O 的前帘及高速同步头在 B3 前，点阵机顶灯的 E0 在 B9 后。 |
| 热靴到灯头门控 | 同一批 204 轮原生快门包完整交给 AD200 Pro II，保留短 D5、重复包、尾帧及实际抓取的设置包。「增强」和「标准」两种偏好共 408 轮，检查只触发一次、普通闪光开关沿和正脉宽、高速定时器启停与比较值。X3 只有 E5 时，「标准」接收须保持静默。 |
| 混合选组到灯头门控 | 102 个 Studio 主控分别发出 A、B 两组不同读数和 C 组关闭的普通、高速快门包。三组和两种接收偏好交给 AD200 Pro II 原生接收中断，共 1,224 轮。检查 A、B 各自的测光值、「标准」接收时的回退或静默，以及 C 组不触发。 |
| 测光到灯头门控 | 六款 iT30 Pro 和 iT32 WZ 分别接收上述 204 轮的全部 A9 报文，直到主闪准备 B4。随后直接调用释放例程，未模拟这七款的 D5 中断。共 1,428 轮，另对全部 256 个 E5 值逐机测试普通和高速同步。用原版测光表核对选中索引、普通脉宽、高速周期与比较值，检查 GPIO 和定时器写入顺序、准备阶段静默及重复释放。 |
| 手动输出 | `verify_manual_gate.py` 在六款 iT30 Pro 和 iT32 WZ 上运行普通、高速、普通三段。切换两种低档构建和七种相机配置，核对限幅、关组、未就绪、重复触发、GPIO 和定时器。用模拟电压、时钟及 DMA 边界。AD200 Pro II 的五种灯头组合及保持状态见 `verify_manual_release.py`。P2400 的双通道独立档位及共享预算见 `verify_dual_manual.py`。 |
| 灯光命令到档位 | `verify_studio_cct.py` 从五款 X3 Pro 的蓝牙模块串口接收入口开始，包含损坏命令、回执、状态、A/B 组、调光、调色和关闭。发出的 A9 交给五款灯共九个入口。AD300 的亮度为 0–9 档，色温为 3000–6000 K、500 K 一档。四款 Pro II 的色温限制为 2800–6000 K。AD300/400/600 Pro II 在关灯时收到有效 D1，RF1 会开灯，RF2 保留开关。Studio 此处采用 RF2。 |

## 其他专项与验证范围

- 16 个 X2T、XPro II 版本从拨轮调节到 LOW、OD 端点，再把读取的实际发送值交给 AD200 Pro II，在虚拟快门下检查普通、高速、普通三轮。A09 的 75 个补查目标中，68 个把接收结果继续送入高速查表，7 个只到协议和接收槽。V100 C/F/N/O/S 五版直接从本组接收槽读取 101 档，核对索引、周期和比较值，另查异组隔离、超限钳位和关组后恢复。关组值不送入查表。AD100 Pro II 两个接收入口另核三种构建下的周期和比较值。
- 83 款灯体先用可变的手动功率确认接收入口，再检查造型灯属性和补偿。D1 观察到 57 个亮度档位目标，其中 53 个有 D3 开关，9 个可用 D6 选择模式。P2400 另核对双口，细节见[灯光回放](LIGHTING.md)。无变化的结论仅限测试所比较的内存窗口。
- 22 款默认启用和 16 款选配的引闪器在虚拟 USB 端点接收命令。分机型核对握手、短包拒绝、频道和组地址、无线发送与试闪。用 AD200 Pro II 接收中断检查试闪补发、未就绪和输出门控，具体构建和观察点见上方引闪器接口专项。iT32 和 WZ 另运行至 WFI，模拟唤醒输入，检查恢复后的首条 A 组报文及接收档位。

- V860II-N G3 的单触点检查见 `verify_g3_shoe.py`。两种低档构建、本机发光、仅远端和两者同时启用共 1,536 组状态，测光阶段不得触发。含拨轮页和模式联动的 G3 负载均为 88,128 字节，按 1,024 字节分为 87 块。`verify_g3_panel.py` 在本地检查内容、填充和设置区边界，`verify_g3_pages.py` 检查预设恢复和接收端门控。
- 机位、光控和测光分组分别见 `verify_transmitter_number.py`、`verify_radio_settings.py`、`verify_settings.py` 及[分组限制](TTL-GROUPS.md)。地址能收到报文与面板上可以选择该地址是两项检查。
- 本机测光计算见 `verify_local_shutter.py`，触控与 Gr 选组见 `verify_touch_power.py`、`verify_v100_slider.py` 和两个 `tests/check_*gr_pages.py`。X5 对接、补偿回显和 iT32R 唤醒见 `verify_x5_chain.py`、`verify_fec.py`、`verify_it32r_radio.py`。
- X3 和 X3 Pro 的面板、扫描、信息页、灯光编程和预设存储按各自的 `verify_x3*.py` 专项核对。独立灯具与造型灯的区别见[灯光说明](LIGHTING.md)。
