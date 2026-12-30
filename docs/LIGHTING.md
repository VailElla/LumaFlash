# 独立常亮灯管理与闪光灯造型灯

Studio 在支持的机型上显示一个「独立常亮灯管理」总开关，X3 Pro 默认开启，其他机型默认关闭。选择多台设备后只需勾选一次。不具备这项能力的机型保持各自设置。刷写队列中没有适用机型时隐藏此项。

| 控制对象 | 默认构建 | 勾选独立常亮灯管理 |
| --- | --- | --- |
| 闪光灯自带的造型灯 | 保留机型支持的开关、亮度、跟随、联动及调色 | 不变 |
| X2T、XPro II | C.Fn 的 HEAD 页和独立的 [LUMASYNC 绑定与调光页](BUTTON-LUMASYNC.md) | 单机选项「射频常亮灯与四步编程」增加射频 LED 页和四步播放，不影响 L1–L4 |
| X1T、XPro 一代 | C.Fn 的分组灯头设置 | 在灯头页与预设页之间加入独立灯具和四步播放 |
| TT685、V860 II 的 G1 版与 AD360 II | C.Fn 的 HEAD 页含单组变焦 | 增加 LED 页和四步播放 |
| TT350、V350 | 在无线手动主控的段码页设置灯头和单组变焦 | 增加 LE 页和四步播放 |
| V1、V1 Pro、V860 III 和 V860II-N G3 | 无线手动主控下使用 HEAD 页和单组变焦 | 增加 LED 页和四步播放 |
| iT32、iT32R、iT32 WZ | 在主控的 TTL 设置页点 LED，进入 Head | 增加 LED、Steps 两页 |
| V480、V1mid C/N/S/F/O、V100、iT30 Pro | 保留原有分组操作 | 增加单项灯具调节与四步播放 |
| 普通 X3 的独立灯具页 | 不安装额外页面及联动 | 开放分组控制、亮度、色温和联动。带有编程模块的版本同时安装时间轴 |
| X3 Pro 的独立灯具 | 包含独立灯具增强引擎和 LumaSync 联动 | 在「增减灯组」选择 L1–L6，与闪光组同列调光，支持调色和机内编程 |

## 选组与调色

独立灯具可用 A–F、0–9 十六个单组地址。按键机型使用 LED 页，触屏机型可在四步程序里只存一步。常亮色温 D8 以 100 K 为一步，可设 1800–10000 K。页面显示的是请求值，接收灯会按自身范围取整或限幅。组号 0 是独立地址，ALL 才是广播。闪光分组、测光和造型灯 HEAD 仍按各自的组表操作。

普通 X3 的 LED 菜单和 SEQ 时间轴均支持十六组和 ALL。亮度每次改变 1%，设为 0 关灯。时间轴最多十六步，保留等待快门、循环及停止。HYBRID 与时间轴不能同时运行。SEQ 色温为 1800–10000 K，步长 100 K。WAIT 等本步发送完成后的下一次相机主闪。离开页面会停止播放，已发送的状态保留在灯上，关机后步骤清空。X3 Pro 的手机绑定范围与机内无线地址分开，见[联动说明](X3PRO-LUMASYNC.md)。

## 灯具控制与构建选项

X3 Pro 的[标准固件面板联动](X3PRO-LUMASYNC.md)由 LumaFlash 制作、校验和刷写。联动目标是由 LumaSync 接收面板操作，控制绑定的真实常亮灯。五个触屏目标与十六个按键目标的[离线回放](X3PRO-LUMASYNC.md)从菜单采集串口帧，用模拟蓝牙通知驱动虚拟灯具。

- 按操作对象区分。同一个 D8 命令可以来自闪光分组的造型灯，也可以来自独立灯具程序。造型灯使用的路径始终可用。组地址相同时，实际接收端可能同时响应，界面开关不提供无线隔离。
- X3 Pro 的组字段 8 控制造型灯色温。默认构建单独包含原生详情页与分组页的滑条校正、触摸和拨轮限幅。可选同屏页保留造型灯控制。字段 9 对应独立 LED 的闪光色温，独立灯具增强开启后才提供这一行。设置范围不等同于接收端可实现的色温。
- 老版配置中明确设置的 `led_mgr` 优先于编程字段。旧版自动缓存的合并勾选状态不作为启用凭据。命令行对支持的机型使用 `--opt led_mgr=true`。批量刷写使用 `led_suite`，仅映射到已声明的 `led_mgr`。机型原有的造型灯选项保留默认值。
- 新机型如支持独立灯具，使用 `families.lighting.option` 声明支持的功能，只暴露一个开关。没有独立灯具控制时不声明它。固件验证同时覆盖关闭与开启。添加接收端时还需验证同组与异组、关灯调色、灯头边界和重启。

## X2T 和 XPro II 的拨轮

C.Fn 的 HEAD 页使用 GROUP 选择本页组，FIELD 在开关、亮度和色温间切换，VALUE 设值。按 SET 进入或退出一行，显示 E 时拨轮改变数值。只有编辑 SEND 时顺时针转动才发送。亮度范围 10–100，先发手动模式，再发亮度。色温范围 1800–10000 K，步长 100 K。接收灯会按自身能力取整或限幅。单次发送不改模块保存的灯组和总开关。

构建时打开独立常亮灯管理后，LED 页可选 0–9、A–F，亮度范围 1–100。它与 HEAD 页各有草稿，同组灯具可能同时响应。可直接 SEND，也可以编排一次播放。

1. 在 STEP 选 1–4，已有步骤会读回 LED 草稿。回到 LED 页编辑当前组、属性和值。
2. GAP 设本步发出后等待的间隔，范围 1–99，每单位为前台定时任务运行 100 次。未校准为实际秒数。
3. 在 STORE 编辑状态顺时针保存当前步骤，逆时针清除。从第 1 步起连续填写，断档显示 CHECK。
4. 在 RUN 编辑状态顺时针开始。逆时针、再转一次、退出编辑或离开菜单会停止后续发送。停止保留最后发出的灯光状态。步骤仅存于运行内存，重启清空，不循环播放。

Studio 用 `preview_head`、`confirm_head`、`cancel_head` 回放 HEAD 页。使用下方的 `preview_light` 后可用 `store_light_step` 保存，参数为 `slot` 与 `gap`。用 `clear_light_step` 清除指定 `slot`，`run_lights` 启动，`step_lights` 的 `periods` 指定经过的任务周期数，`stop_lights` 停止。

## X1T 和一代 XPro 的拨轮

进入发射模式，打开 C.Fn。按 SET 编辑，先选组、属性和值，再在发送行顺时针转动。灯头和独立灯具分别保留上次的草稿。HEAD 选 A–F，LED 与四步播放选 A–F、0–9，亮度上限 100，灯头下限 10，独立灯具下限 1。色温每步 100 K，范围 1800–10000 K。这里的组号是实际无线地址，预设能保存的组数不影响这两个页面。

| 机型 | 分组灯头 | 启用独立灯具后增加的八行 | 随后的五行 |
| --- | --- | --- | --- |
| X1T-C | Fn 16–19 | Fn 20–27 | Fn 20–24，启用后为 28–32 |
| X1T-N、S | Fn 17–20 | Fn 21–28 | Fn 21–25，启用后为 29–33 |
| X1T-F、O | Hd、tY、Ad、Sd | LE、tY、Ad、Sd、St、dt、SA、rn | bA、bS、bL、SC、C1–C8 |
| XPro 一代 | HEAD、MODE、VAL、SEND | LED、MODE、VAL、SEND、STEP、GAP、SAVE、RUN | BANK、KEEP、LOAD、SCAN、BEST |

数字编号的行与表中同列的文字行顺序一致。两位色温读数乘 100。两位和四字符页的色温 FL 表示 10000 K，亮度 FL 表示 100%。四步程序用后四行依次选步、设间隔、保存或清除、运行或停止，保存和运行用顺时针。表中最后一列依次选预设、保存、读取、扫描和查看八个推荐频道。扫描完成后仍保留当前频道。退出编辑会中止未完成的播放或扫描。X1T 在推荐频道后还有一页[电池采样](MODEL-WORKFLOWS.md#按键机型的设置页电量)。

## 灯具的 C.Fn 拨轮

选择无线手动主控，进入 C.Fn，用 SET 编辑。G1 在 PIN 后进入 HEAD，C 口支持 A–E，其他接口支持 A–C。V1、V1 Pro 和 V860 III 在 CENTER 后进入 HEAD，C 口支持 A–D，其他接口支持 A–C。V860II-N G3 在 PIN 后用 OPT 设置是否跳过光控，再进入 HEAD，支持 A–C。

HEAD 选远端组，MODE 选 LAMP 开关、DIM 亮度、CCT 色温或 ZOOM 焦距。通过 VAL 设置数值，在 SEND 顺时针转动一次才发出请求。手动亮度 10–100，色温 1800–10000 K，变焦含 AUTO 和 24–200 mm 九个档位。AUTO 发送值 0。此页逐次指定组，保留相机焦距。组内接收设备是否有变焦机构或可调光源需单独核实。

启用独立灯具后，LED 选 A–F、0–9，亮度从 1 起。用 STEP 选步骤，MODE 和 VAL 设单项，GAP 设间隔，SAVE 顺时针保存、逆时针清空。RUN 顺时针从第一步播放一次，逆时针或退出编辑停止。最多四步，须从第一步连续填写。间隔单位为前台任务运行 100 次。重启清空步骤。切换频道、无线 ID 或角色以及拍摄忙时，取消余下的发送。

TT350 和 V350 的 Hd 选 A–C，tY 选 LP 开关、dL 亮度、Ct 色温或 2o 变焦，Ad 改值，Sd 顺时针发送。变焦 AU 代表自动，1–9 依次为 24、28、35、50、70、80、105、135、200 mm。独立灯具的八行与 X1T-F、O 同序。随后 bA 选三个手动预设之一，bS 保存，bL 读取。C 口的本灯与 A 共用一行，存取预设前须关闭本灯。

## iT32 系列的触屏

进入无线主控的 TTL 设置页，点 LED。用 Head 选组、属性、数值，点 Go 发送，Stop 取消。iT32、iT32R 可选 A–E，WZ 可选 A–C。WZ 手调焦距占用原有快门中的变焦位置，每次轮到一组，全部改回 AUTO 后恢复自动广播。启用独立灯具后，在 LED 页选 A–F、0–9，在 Steps 页依次保存最多四步，点 Go 播放一次。间隔可设 1–99，每单位为 100 次前台服务。离页或进入拍摄忙碌状态时停止播放，步骤只保存在内存中。WZ 切换网络、卡口或重启时清空临时变焦。

## 触屏机型的四步播放

V480、V1mid C/N/S/F/O 在远端分组详情长按色温值。V100 和 iT30 Pro 在滚动分组详情长按色温值，使用原生列表时长按独立灯光栏的属性名。

1. 短按数值逐页前进，用 − 或 + 改值。先在 S 选步骤 1–4，在 G 选灯组，再选 POWER、DIM 或 CCT，接着设置开关、亮度或常亮色温。闪光色温仅用于单项调节。
2. T 设发出后的间隔，范围 1–99，每单位为 100 次前台发送任务。到 SAVE 按 + 保存，按 − 清空。再短按数值到 RUN，继续短按即可回到 S。
3. 在 RUN 按 + 播放一次，缺步时显示 CHECK。按 −、离开编辑或更改无线地址会停止后续发送。停止时灯具保持上次发出的设置。步骤存于内存，重启后清空。

四步程序的 G 页独立选择 A–F、0–9。单项调节跟随闪光分组，V480 C 和 V1mid C 可选 A–E，其余 V480 和 V1mid 版本可选 A–D，V100 和 iT30 Pro 可选 A–F、1–3。拨轮页和触屏页均可用下方的 Studio 操作回放。

## Studio 操作回放

对已启用独立灯具管理的主控，向 `/api/sim/nodes/{id}/action` 依次提交下面的操作。第一步只生成草稿，第二步才发送。用 `cancel_light` 放弃草稿。切组、切换角色或变更无线地址会清除尚未确认的编辑。

```json
{"action":"preview_light","params":{"group":"A","field":"cct","value":4300}}
```

```json
{"action":"confirm_light"}
```

- `on` 使用布尔值，`dim` 使用 1–100 整数。常亮色温 `cct` 发 D8，独立灯具的闪光色温 `flash_cct` 发 C3，按本页范围以 100 K 为步长。仅支持双模式调色的构建接受 C3。状态里的 `light_requests` 记录已提交的请求。当前登记的闪光灯体没有已验证的 C3 调色目标。
- 具备 HEAD 页的主控使用 `preview_head` 和 `confirm_head`，参数与上例相同。可用 `cancel_head` 放弃编辑。原有分组控制使用 `led_control`。远端分组与本机设置分开保存。接收端的 `led_target_slot` 是 D1 的数字档位，三档、十档及百分比机型使用不同的换算。D8 只更新 AD300 与四款 Pro II 的已核实目标。例中的 4300 K 到 AD300 后取 4500 K。
- 9 款接收灯的 `led_mode_slot` 记录 D3 与 D6 的模式档。开灯时 D6 的 0 和 1 分别选档 1 和 2，关灯后显示 0，重新开灯恢复所选档。单独发送 D6 的 2 不会开启本机造型灯闪光。Studio 的同步脉冲是专门标记的回放事件，`led_live_dim` 和保持时间为模拟值。
- P2400 的两个通道只按各自地址接收 D1、D3、D6，广播不改变这些值。两个通道设为同组时 D1 和 D3 同时更新，D6 只更新第一路。双路行为在固件专项内核对，单个 Studio 节点只呈现一个地址。

### 面板按键与外部模块

一代 XPro、XPro II 和 X2T 可在 Studio 发射模式用 `toggle_modeling` 回放面板总开关。打开总开关后，XPro 两代还可指定单组。X2T 和 XPro II 另有 `module_lamp`，按已确认的模块串口字段执行，未模拟手机与模块配对。

模块命令成功后，后续按键按已连接状态回放。用 `toggle_modeling` 的布尔参数 `module_connected` 指定按键时的连接状态，重启后按断开处理。X2T 断开时按键只发总开关，连接时打开总开关还会重发各组状态，包括明确关闭的组。

下例先在总关时编辑 A 组，再打开总开关，最后切到比例模式。对应 A1、A0 和 A1。手动模式接受一个字节，亮度限于 10–100。指定 `OFF` 可单独关闭一组。总关时可以先修改 `bank`，X2T 提供 3、6 和 16 组，XPro 两代提供 5 和 16 组。

```json
{"action":"module_lamp","params":{"group":"A","mode":"FREE","dim":35}}
```

```json
{"action":"module_lamp","params":{"enabled":true}}
```

```json
{"action":"module_lamp","params":{"group":"A","mode":"PROP"}}
```

本轮检查总关后调暗、重开及重复编辑，核对启用组和关闭组各自的 D3、D6、D1。AD100 Pro II、AD300 Pro II、AD400 Pro II、AD600 Pro II 和 AD600BM II 收到关闭命令后会取消未到期的延后点亮，防止关灯后自行复亮。

## 造型灯闪光的输出检查

以下 32 款的默认构建保留 `led_flash_mode` 选项。运行时默认关闭，重启后须重新选择。有 INTER 避光设置的机型须先关闭 INTER。手动开关本机模式与发往远端的灯控命令分开处理。

| 机型 | 本机操作 |
| --- | --- |
| V1、V1 Pro、V860 III | 打开本机造型灯，在 C.Fn 选择 PULS。 |
| iT32、iT32R、iT32 WZ | 打开本机造型灯，在 TTL 设置页点 LED，再选 FL。 |
| AD100 Pro II | 在造型灯页关灯后立即再开。再次关灯退出。 |
| AD100 Pro、AD200、AD200 Pro 及 VerA、AD300 Pro、AD400 Pro、AD600/AD600B、AD600M/AD600BM、AD600 Pro、AD600BM G3、AD1200 Pro、P2400 | 用本机造型灯键按到关闭后立即再开。按到关闭退出。P2400 两路分别选择。 |

在 Studio 的灯体节点使用 `{"action":"toggle_led_flash_mode","params":{"enabled":true}}`。开灯后触发一次主闪，核对 `led_pulse_count`、`led_last_restore_slot` 和 `led_pulse_ticks`。计数单位是任务周期，不表示毫秒。`led_flash_mode=false` 的构建不提供此操作。iT30 Pro 和 Lux Master 仅验证了请求的写入与恢复。另有 24 款在功率调整有效时仍未响应所测灯控请求，详见[本轮清单](control-paths.csv)。

AD300 Pro II、AD400 Pro II、AD600 Pro II 和 AD600BM II 在本机 Flash 模式触发时立即运行灯光任务。任务按当前亮度、模式和禁止输出条件决定首帧，避免继续使用待机前的旧值。关灯或禁止输出时同时取消保持计数，恢复后不补亮。AD600BM II 读取实际触发标志，在 Flash 模式直接使用已限幅的目标，常亮和闪灭模式保留原有渐变。

回放从两路无线接收进入，核对待机、首帧、保持 50 个任务周期、结束及关灯。另有 11 款机顶灯检查 DAC 设置与使能，AD200 Pro II 检查双色温灯头的控制值。驱动调用、传感器输入和灯头通信在模拟边界停止。

V1、V1 Pro、V860 III 和 iT32 系列可选择主闪避光。收到有效的普通或高速主闪准备后，立即停止常亮输出，后续由灯光任务计时恢复。即使准备与释放帧紧邻，或刚开灯只升到第一个非零档，也应在主闪时熄灭。此项只验证数字关断、恢复和主闪驱动。各版的连续照明、避光、仅有命令状态及未响应路径分别列在[操作与输出清单](device-controls.csv)。

## Studio 模拟色温与亮度

模拟引闪按设备、当前角色和操作入口显示色温范围与步进。AD300 本机为 3,000–6,000 K、每档 500 K；AD200 Pro II 本机为 2,800–6,000 K、每档 100 K；X2T-S 单组造型灯预览为 2,800–6,500 K、每档 100 K。主控发出的色温请求与接收灯头实际可实现的色温分开核对。

亮度按操作分开：直接设置为 0–100%，单组造型灯预览为 10–100%，独立灯具预览为 1–100%。光源的开关和亮度分开控制。

## 离线复核

```sh
python keypatch/verify_lighting_options.py -v
node studio/tests/probe_preset_option.mjs
python keypatch/verify_lamp_properties.py -v
python keypatch/verify_module_control.py -v
python keypatch/verify_panel_lights.py -v
python keypatch/verify_xpro_lamp.py -v
python keypatch/verify_lamp_master.py -v
python keypatch/verify_lamp_radio.py -v
python keypatch/verify_legacy_lamp.py -v
python keypatch/verify_lamp_blanking.py -v
python keypatch/verify_touch_lights.py -v
python keypatch/verify_touch_steps.py -v
python keypatch/verify_button_lights.py -v
python keypatch/verify_dial_paths.py -v
python keypatch/verify_lamp_steps.py -v
python keypatch/verify_lamp_pulse.py -v
python keypatch/verify_speedlite_pulse.py -v
python keypatch/verify_it32_pulse.py -v
python keypatch/verify_studio_lamp.py -v
python keypatch/verify_pack_lamp.py -v
python keypatch/verify_ad600_lamp.py -v
python keypatch/verify_ad100ii_lamp.py -v
python keypatch/verify_lamp_state.py -v
python keypatch/verify_control_paths.py -v
python keypatch/verify_studio_cct.py -v
python keypatch/verify_x3pro_cct.py -v
python keypatch/verify_x3pro_link.py -v
python devices/x3pros/group_controls/verify.py --device x3pros --matrix
python keypatch/verify_x3pro_led_prog.py
```

前两项仅使用注册表、默认配置和界面脚本。其余项目需要对应版本的输入文件才能完成机内回放。
