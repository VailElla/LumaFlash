# 逐系列全量排查与向上统一结果清单

对照 #79，从 `5ba1c85c` 开始审查，同步至 `5369d8a7`。以完整输入摘要和板型区分 40 个型号系列的 127 个固件目标。135 个输入包括分体组件。[逐目标表](firmware-consistency.csv)逐版列出默认构建、按键或菜单、手动接收范围、TCM、预设、光控和灯具。表中“内置”表示无需单独编译，“开启/未选”是默认构建值，“—”表示没有登记该路径。KEY、AR 编入固件后仍由用户在机内选择。光控栏分开记录 S1/S2 光敏引闪、可选跳过光控收发角色和固定跳过光控角色。

初审提交 `1319c867` 的 86 个默认镜像发生变化。复审增加 AD600BM G3，合计 87 个变化，40 个未变。另有普通 X3 和 iT30 Pro 共 12 个目标改动只在选用独立灯具时出现。默认摘要不变也要回放选配镜像。基线与新记录的输入摘要、配对值及版本不变。

## 找到并修复的分叉

| 路径 | 旧行为与修复 | 源码及离线观察点 |
| --- | --- | --- |
| 拨轮、段码与 iT32 | 54 个目标的独立灯具错误地继承 A–F。LED 单项与四步序列可选 A–F、0–9。X2T、XPro II 原有十六组保持不变。HEAD 的闪光分组仍按各版单独校验。 | [dial_menu.h](../devices/shared/dial_menu.h)、[lamp_sequence.h](../devices/shared/lamp_sequence.h)、[button_lights.h](../devices/shared/button_lights.h)。回放显示、切组、确认、保存、停止、清空和跨网取消。 |
| 触屏四步程序 | 19 个目标的 G 页跟随闪光组表，无法指定所有数字灯组。G 页现独立循环十六个地址，允许只存一步。闪光色温 C3 和常亮色温 D8 分开。 | [touch_steps.h](../devices/shared/touch_steps.h)、[V480/V1mid](../devices/v480s/controls/panel.c)、[V100](../devices/v100s/gr_controls/groups.c)、[iT30 Pro](../devices/it30pros/gr_scroll/lamps.c)。逐地址检查发出的 A9，另查原生列表和 Gr 两种布局。 |
| 色温与显示 | 部分拨轮仅 2800–6500 K，部分触屏仅 2800–6000 K。D8 统一为 1800–10000 K，每步 100 K。四字符和段码页在上端用 FL，避免把 10000 截成 1000。 | 共享头文件及 [Studio 预览](../studio/sim/modeling.py)。[M0 布局](../devices/shared/m0_dial/c_layout.py)和 [XPro 构建器](../devices/xproc/pages/rebuild.py)同步符号，保留各段边界检查。接收灯独立限幅。 |
| 普通 X3 六卡口 | 菜单与 SEQ 组选项、5%/10% 亮度步进和色温跳档不同。两处均可选十六个单组或显式 ALL，亮度每次 1%，保留 0 关灯、HYBRID、等待快门、循环和停止。 | [菜单](../keypatch/families/x3_family.py)、[时间轴](../devices/x3s/program/program.c)、[装配](../keypatch/families/x3_program.py)。检查模块边界、原生触控及实际属性包，关闭选项时不装入额外模块。 |
| X1R G1 C/N/S | BC 在 1/256 提前饱和。原位重写三分之一档转换，1/512、1/1024 及中间档可达，保留关组、异组隔离和 FE 回退。N、S 的第二级查表原来只到 80，补齐 83、87、90、93、97、100。N 在负补偿下限防止回绕。 | [AVR 转换](../keypatch/families/avr_manual.py)、[装配](../keypatch/families/g1_fri.py)、[G1/G3 热靴表](../keypatch/families/relay_power.py)、[接收端投影](../keypatch/feature_catalog.py)。C/N/S 入口分别为 0x24A8、0x2848、0x2332。N/S 在 0x2424、0x1CE2 分派。对照原版两种模式下除新增六档外的全部输入，另测新档位和补偿端点。 |
| V860II-N G3 的光控轮换 | 模式键原来必须经过两个光控角色。第 4 页 PIN 后新增独立 OPT，开启后跳过光控，关闭恢复原顺序。保留 KEY、SHT 及既有四个选项。 | [panel.S](../devices/v860iin_g3/controls/panel.S) 与 [G3 挂接](../keypatch/families/g3_panel.py) 在 0x0801242E 处理轮换。复用 64 字节记录的 56–58 字节，旧标记默认关闭。检查 32 种组合、反码、两处复位、像素、正反向菜单、原生角色写入和 87 块封装。 |
| TT685 与 V860II 的 F/O 四版 | Studio 的按键循环包含光控，原生按键从机顶直接进入无线发射、接收，再回机顶。模拟按键按原生顺序运行，仍支持主动注入光控状态。 | [原生按键回放](../keypatch/verify_avr_controls.py)逐一执行 0xC3AE、0xA1E0、0xC824、0xA64C，覆盖原版和两种构建。核对 [Studio 动作](../studio/sim/tier3_model.py)及[状态恢复](../keypatch/verify_radio_settings.py)。 |
| iT30 Pro 非 Gr 菜单 | 旧回放按第 5 个扩展项寻找 Mode Link，实际新增了独立 TTL 发射和接收。 | [菜单回放](../devices/it30pros/gr_scroll/mode_replay.py)逐一校验两个标题和默认值，再操作联动项、复位与发送。 |
| 旧断言与说明 | AD100 Pro II 的测试以中文启动却只接受英文。X3 USB 回放仍期望开启独立 KEY 后双发。X3 Pro 设备说明误写灯具默认关，旧流程文档误写转接器无接收偏好。 | [双语标题和字体](../keypatch/verify_ad100proii_rx.py)、[USB 同步寄存器与 FIFO](../keypatch/verify_usb_dispatch.py)。分别验证有无 KEY 菜单、独立 KEY 开启时 ID 45/99，以及关闭时的 99 兼容路径。[灯具说明](LIGHTING.md)与[操作流程](MODEL-WORKFLOWS.md)同步修订。 |

[工作台配置回放](../tests/check_profiles_ui.py)改用现行单机选项与文件选择器。在 1280 和 375 像素下核对 ID 99 双发条件、开启 KEY 后的隔离说明、保存、跨板拒绝、取消、复位及旧灯具配置。X3 Pro 五卡口在单组同屏开关两种构建下先还原常亮页面，再逐层重装并比对完整字节。X3 Pro S 的 ID 99 兼容构建按两个 TTL 开关的组合核对镜像、协议菜单和三端输出。光控说明按 [B08 登记](../keypatch/feature_catalog.py)逐版本区分。原生依据见[点阵屏按键、显示与触发](../keypatch/families/cm0_speedlite.py)、[触屏设置记录](../keypatch/verify_optical_settings.py)、[iT 磁贴](../keypatch/verify_it32_ui.py)和[模式轮换](../keypatch/verify_avr_controls.py)。

## 逐系列结果

“未见分叉”限于该行列出的路径和下表回放。未取得原生证据的入口另列。RX 指接收，TX 指发射。具体卡口、板型、版本、按键和控制项见[逐目标表](firmware-consistency.csv)。

| 系列 | 目标 | 本轮结果 |
| --- | ---: | --- |
| X1T | 5 | 修复 LED 与 D8，数字页和段码页分别回放。TTL、单触点、扫描、电量采样与预设未见分叉。 |
| X2T | 10 | 修复 D8，V1、Z01 及其余板型复核十六组、KEY、USB 和 C.Fn 保存。 |
| XPro | 6 | 修复 LED 与 D8。TCM 逐组存读数，长按整套转换。 |
| XProII | 6 | 修复 D8，十六组、逐组 TCM、五套预设、协议偏好和复位未见分叉。 |
| X3 | 6 | 修复 LED 与 SEQ、加强 USB 断言。闪光列表 A–F、1–3 与独立灯具地址分开。 |
| X3 Pro | 5 | 修复默认值说明。默认灯具、造型灯滑条、机内程序和 S 版兼容入口未见同类分叉。 |
| X1R | 6 | G1 三卡口补齐低档。G3 三卡口共用档位映射或原有 C 口换算，默认成品未变。 |
| XR、XRS | 2 | 复核接收偏好、16 组、低档、关组静音和复位，未见同类分叉。 |
| TT685、AD360II | 5 + 2 | G1 拨轮修复 LED 与 D8，分开核对本灯、外灯、EEPROM 和角色切换。 |
| V860II | 6 | G1 五版及 N 口 G3 修复 LED 与 D8，G3 另补 OPT。G3 无线接收扩至十六组，主控 A–C 与光控保留。 |
| TT350、V350 | 6 + 5 | 段码 LE 与色温修复，复核 tL/rL、预设、变焦、掉电恢复。 |
| V1、V1Pro、V860III | 6 + 5 + 5 | 修复 LED 与 D8，逐组变焦、拍摄、造型灯联动与关灯退出未见同类分叉。 |
| V480、V1mid | 5 + 3 | 修复 G 页与 D8。保留 C 口与其他卡口各自的闪光分组、机顶 TCM 和预设。 |
| V100 | 5 | 修复 G 页与 D8，复核 Gr 与原生列表、E 组记忆、触控滑条和逐组 TCM。 |
| iT30Pro | 6 | 两种布局修复 G 页。独立复核关闭 Gr 后的 TTL、旧组选取、掉电及出厂设置。 |
| iT32、iT32R | 2 + 1 | 含 WZ，修复 LED 与 D8。复核 21 个 X5 部件组合、合体回执、分离拍摄和休眠。 |
| AD100 Pro、AD100 Pro II | 1 + 1 | 修正二代双语回放。另查一代灯键、二代接收偏好、双路接收和低档，默认成品未变。 |
| AD200、AD200 Pro、AD200 Pro II | 1 + 2 + 1 | 两版 Pro 分开识别。接收槽、组门控、普通与高速切换、灯头类型和二代调色未见同类分叉。 |
| AD300 Pro、AD300Pro II | 1 + 1 | 造型灯各自按 500 K 档或双色温端点限幅，复核关灯调色和再开灯。 |
| AD400 Pro、AD400Pro II | 1 + 1 | 复核本机灯键、调光、接收偏好及二代双路设置，未见同类分叉。 |
| AD600/AD600B、AD600M / AD600BM | 1 + 2 | G1 和 G3 分开回放。G3 手动板型支持十六个接收地址，25 个校准档位见下文。 |
| AD600BM II、AD600Pro、AD600Pro II | 1 + 1 + 1 | 手动版与测光版分开检查。接收、亮度、低档、二代调色与关灯状态未见同类分叉。 |
| AD1200 Pro、Lux Master、P2400 | 1 + 1 + 1 | 分别查灯键及保护、机顶与接收切换、ChA/ChB 的组隔离和共享 2400 Ws 预算。 |

## 横向核对与证据范围

- **A01–A05、A12–A14 与 B13–B14**。127 个默认构建的公共配对值为 D789，KEY 有独立入口。100 个主控可选发射，85 个测光接收目标可选接收，含 8 个转接器。默认发射原版、接收增强。核对 `verify_feature_contract`、`verify_radio_settings`、`verify_preference_upgrade`、`verify_receive_choice`、`verify_key_sync`、`verify_controller_handoff`。分组、补偿和并发见 [TTL 逐版本表](ttl-groups.csv)。
- **A06–A11**。89 个接收目标中 88 个默认接收下限为 1/1024。可选 1/8192、实验上限、频闪、高速、关组、FE 和跨组隔离分别按机型验证。观察点为设置槽、热靴编码、门控或计时器。见 `verify_manual_receive`、`verify_manual_gate`、`verify_low_hss`、`verify_external_limits`、`verify_manual_release`。
- **B01–B12**。100 个主控均保留拍摄、机位、预设和单触点入口。逐版核对组地址、预设、光控、变焦、旧记录、E 组和 X5。见 `verify_shoot`、`verify_receiver_groups`、`verify_saved_*`、`verify_optical_settings`、`verify_zoom`、`verify_x5_chain` 和[操作回放](MODEL-WORKFLOWS.md)。
- **C01–C14**。100 个主控均可选独立灯具和编程，5 个 X3 Pro 默认开启。89 个四步程序、6 个 X3 时间轴和 5 个 X3 Pro 程序分开回放。24 个目标具备 C3 控制项，已验证 D8 接收端为 AD300 和四款 Pro II。另查 USB、蓝牙、扫描、电量、触控及休眠。见 `verify_button_lights`、`verify_dial_paths`、`verify_touch_steps`、`verify_x3_program`、`verify_x3pro_led_prog`、`verify_studio_cct`、`verify_trigger_ports`、`verify_it32_standby` 和[操作路径](control-paths.csv)。

### 复审与证据边界

1. **两款 G3 的无线接收**。[共用选择器](../devices/v860iin_g3/controls/groups.S)在 AD600BM 的 0x08006F78 和 V860II-N 的 0x0800C806 接管组键，后者还覆盖拨轮两向。A–F、0–9 映射到地址 10–15、0–9。原有五行和三行工作数组均不扩址，超出时只使用最后一行，分别在 0x20000CFC 和 0x200000F7 保存扩展选择。原生组号始终是有效索引，另用原版写零且不读取的偏移 42 和 15 存扩展序号，回退旧版仍能按原生行读取。扩展地址共用当前工作行，不增加独立参数库。[组键、屏幕及保存](../keypatch/verify_g3_cfn.py)、[手动收包](../keypatch/verify_manual_receive.py)与[测光收包](../keypatch/verify_receiver_groups.py)分别回放。
2. **AD600BM G3 手动档位**。0x0800BC10–0x0800BCD8 的 BC/BD 解码上限对应内部码 64。原版和增强版都从 0x0800635C、0x0800641C 走到 0x08006A98，向 0x20000164 写入 24–0 的驱动索引。0x0800F6EE 和 0x0800FA94 的定时表仅给出 25 个校准位置。[逐档驱动回放](../keypatch/verify_g3_cfn.py)固定 ADC 为 330，直接注入 64、66、69、72、74、77、80 时都得到索引 0，普通计时 100，高速两项为 18 和 50。0x08005C40 重绘整档时还把 72 回写为 64。故保留实际可区分的 1/256 下限，未把重复计时标作新档，也不据此推断硬件极限。
3. **TCM**。[机内登记](../keypatch/feature_catalog.py)有 22 个本灯、28 个逐组和 6 个整套转换目标，部分重叠。另外 55 个主控覆盖 X1T、X2T、点阵、段码、AVR 与 V860II-N G3。[跨端回放](../keypatch/verify_controller_handoff.py)从逐机原生快门提取 A 或 B 的 E5，在第一条 D5 前截取有效测光。Studio 在主闪前拒绝转换，主闪后只转换一次，保留已计入的补偿。将 B1、BC 代入原快门事务，由两台 AD200 Pro II 模拟 CPU 检查组选择和输出分支。两组各测普通和高速，共 220 例。转换由 Studio 执行，机内按钮与标准 B9 的逐卡口校准不在这 220 例的证据范围内。
4. **iT32R**。[图标行字典](../keypatch/families/it32_panel.py)为两幅宽图节省 695 字节。TTL → LED → RF 独立设置距离和 S1/S2 屏蔽，保留原 KEY 入口和原生 PA 选择。物理记录第 72 字节保存距离，第 46 字节保留光控模式，偏移 78 的标记和开关独立保存屏蔽、KEY、AR、OD 与原生选项。旧无标记记录保留原增强版 KEY，默认远距。[冷启动、复位、输入和 PA 回放](../keypatch/verify_it32r_radio.py)检查八种组合与寄存器 0x3E。58 个双角色目标有光控屏蔽入口，49 个控制 S1/S2，9 个跳过光控角色。另有 TT685、V860II 的 F/O 四版固定跳过光控。
5. 十六个独立灯具地址、无线接收组和同步测光组分别计数。未连接器材。数字回放不能证明实际发光、能量、无线距离、热靴兼容或断电中途的物理写入可靠性。

## 复核

在仓库根目录运行 `python scripts/feature_matrix.py` 可导出 127 × 42 条记录，其中“迁移判定”为历史评估。运行 `python tests/test_firmware_consistency.py -v` 核对当前清单、默认及灯具开关两种构建、配对、收发选择与记录恢复。复核原生回放后才用 `--write` 更新清单。固件重建、界面、客户端和差分验证按[构建指南](FIRMWARE.md)执行。各次构建的实际提交号及结果见 PR。
