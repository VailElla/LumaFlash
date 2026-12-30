# 机型目录与设置

每个固件版本使用登记 ID 和输入文件 SHA-256。外观名称用于检索，同款不同板型各自生成。Studio、Android 和命令行读取相同的类别、选项说明、功率映射和菜单条件。机内能力与构建开关分别登记。

参见[热靴、群拍与曝光](SHOOT.md)。`center_input` 给出单触点入口，`shoot_modes` 列出可用拍摄模式。`tcm.local` 和 `tcm.groups` 分别记录灯头转换与分组操作。后者用 `individual` 表示逐组选择，用 `bank` 表示逐组记录后整组转换。`fec_echo` 只登记确认过的 E6 回显。在 Studio 的设备详情、练习页或命令行 `info` 中查看本版的 `tcm_path`。

## 机内 TCM

让相机完成一次 TTL 主闪。保留当前频道、无线 ID 和补偿，再按下表操作。每组读数只用一次，已计入的补偿不会再次叠加。整套转换只处理当前仍在 TTL 且有适用读数的组，原有手动组和关闭组保持原样。

| 主控 | 操作 |
| --- | --- |
| X2T 的 10 个版本 | 选中 TTL 组，按 MODE 切到 M。 |
| X1T C/N/S | 进入 Fn，越过电量监视和模式联动，下一项显示 1 时顺时针转一格。 |
| X1T F/O、TT350、V350 | 在 C.Fn 的 Ln 后选 tC，进入编辑并顺时针转一格。 |
| V1、V1 Pro、V860 III、V860 II（含 N 的 G3 版）、TT685、AD360 II | 切到无线主控，进入 C.Fn，在 LINK 后选 TCM，顺时针转一格。 |
| XPro | 长按 TCM，按各组读数整套转换。 |
| X3、X3 Pro、XPro II | 启用 TCM，选中 TTL 组切到 M。 |
| V100、iT30 Pro | 本灯从 TTL 切到 M。外灯开启 TCM 后在 Gr 切到 M，原生列表长按组名选 SET M。 |
| V480、V1 mid、合体 iT32 | 完成本灯 TTL 主闪后切到 M。 |

## 输入身份和菜单

在 Studio 设备详情中分别查看底包和增强版，例如 X3 Pro S 的 V1.11 与 V9.1.2。X2T-C 的早期无标版与 Z01 均有 V1.4，同名文件不能互用。匹配以登记 ID 和完整输入摘要为准。版本、板型、卡口、容器代际及分体组件摘要随 `identity` 输出。底包未匹配时不套用该版的入口或容量。

默认构建中，100 个主控有发射选择，85 个接收目标有接收选择，包括 77 个灯和 8 个外接接收器。双向灯分别保存两种偏好。外接接收器的模拟验证止于转发端，末端灯响应另测。

| 设备 | 发射选择 | 接收选择 |
| --- | --- | --- |
| iT32、iT32R | 内置双列 | 内置双列 |
| iT32 WZ | “TTL 收发”开启后进入 TTL / POWER | 与发射共用构建项，偏好独立，关闭构建项时两项置灰 |
| V100 | 内置，不依赖 Gr | 内置，不依赖 Gr |
| V480、V1 mid N/S/F、V1、V1 Pro、V860 III | 需开启“TTL 发射” | 内置 |
| [TT350、V350（11 个目标）](../devices/tt350s/controls/README.md) | 开启“TTL 收发”后，在 C.Fn → tL 选 St（初值）/ L1 | 同一构建项下，在 C.Fn → rL 选 A0（初值）/ St |
| iT30 Pro | 编入「TTL 发射」后在 MENU 切换，不依赖 Gr | MENU 内置，不依赖 Gr |
| [第一代 XPro（六种卡口）](../devices/xproc/controls/README.md)、X2T | 开启“TTL 发射”后，在机身 `C.Fn → TTL TX`（TTL 发射）选 STD（初值）/ LIN | 不提供 |
| [XPro II](../devices/xpro2c/controls/README.md) | 开启“TTL 发射”后，按 MENU，在 C.Fn 中转过 `KEY → TTL TX`（TTL 发射），按 SET 编辑，选 STD（初值）/ LIN | 不提供 |
| X3 | 需开启“TTL 发射”（`native_ttl`；旧 X3 C 配置仍可读 `canon_ttl`） | 不提供 |
| X3 Pro | 默认编入「TTL 发射」。增强触屏版从设置页切换，简洁版在 STEP 页点按 TTL。S 版两种模式的入口相同 | 不提供 |
| X1T | 内置 | 不提供 |
| V860 II、TT685、AD360 II | 内置 | 内置 |
| 仅接收的 AD 系列 TTL 灯（如 AD100 Pro、AD200 Pro、AD600 Pro） | 不提供 | 内置 |
| X1R G1 | 不提供 | 同时按 GR + TEST，切到标准时点亮背光 |
| X1R G3 | 不提供 | 按住 GR + TEST 开机，切到标准时全屏点亮 |
| XR、XRS | 不提供 | 在 KEY 后的 TTL 接收（机身显示 TTL RX）页按 SET 切换 AUTO（增强）/ STD（标准） |
| AD600M、AD600BM、AD600BM II、P2400 手动目标 | 不提供 | 不提供 |
| Lux Master | 不提供 | 第 3 页 AUT / STD |

Studio 的「模拟引闪」按当前角色和构建显示「TTL 发射」或「TTL 接收」。iT30 Pro 的 TTL 选择不依赖 Gr：关闭 Gr 后仍可在原 MENU 选择，发射入口取决于发射协议是否编入。模拟器的「型号能力与限制」可分别核对协议与菜单状态。

| 设置 | 中文选项 | 英文或段码示例 | 作用 |
| --- | --- | --- | --- |
| TTL 发射 | 原版协议（默认） | Standard、STD、St | 发射原版兼容指令 |
| TTL 发射 | 增强协议 | Linear、Direct EV、LIN、L1 | 发射线性测光指令 |
| TTL 接收 | 标准 | Standard only、Stock only、STD、St | 只使用标准指令，忽略线性扩展 |
| TTL 接收 | 增强（默认） | Auto、AUT、AU、A0 | 兼容两种协议，同组同轮优先使用有效线性值 |

普通无线模式、机位和 TTL 选择分开处理。主控选「增强协议」时部分版本只发线性值。与未修改的灯混用，主控选「原版协议」，接收选「增强」的灯无需切换。核对频道、无线 ID、组别、KEY OFF 与抗重放关闭。选择入口和相机独立测光能力分别记录，见 [TTL 分组](TTL-GROUPS.md)。

## 保存与导入构建配置

在 Studio 选中设备进入选项页，或打开 Android 的设备选项。选择“预览与保存”查看本机型各项的选择、生效结果和覆盖原因，再用“保存 JSON”另存。选择“导入配置”或“恢复默认”时，先检查预览，再决定应用或取消。Studio 的独立常亮灯总开关会影响所选机型和刷写队列中支持这项功能的设备，变化时会单独提示。

文件绑定登记 ID 与完整底包 SHA-256，只保存显式构建选择。导入同一版本的完整快照会移除快照里省略的旧覆盖。主动导入旧版的扁平选项对象时只更新列出的字段。两种方式都不会导入配对密钥、设备当前设置、场景或拍摄数据。不要把其他类型的 JSON 当成构建配置。

```sh
python keypatch/keypatch.py preview --device x3pros --opt led_mgr=false --opt tx_id=2 --save-profile .local/x3pros.json
python keypatch/keypatch.py preview --device x3pros --profile .local/x3pros.json --opt mode=id99
python keypatch/keypatch.py preview --device x3pros --profile .local/x3pros.json --minimum 2048
```

`--save-profile` 仅新建文件。单机 `patch` 与 `verify` 也接受 `--profile`，后加的 `--opt` 优先。已有配置中的明确关闭值在其他开关临时接管时仍会保留。例如关闭 1/1024 后开启 1/8192，范围会包含 1/1024，再关闭实验低档时会恢复原选择。AD100 和早期 AD200 的低档实现还会启用底层共用代码，预览另列面板和底层取值。

<a id="key-isolation"></a>
## KEY 配对与误闪

当前构建的所有主控开启独立 KEY 后，引闪及适用的灯光指令只发配对帧，禁止兼发普通帧。抗重放可单独选择。关闭独立 KEY 时，普通 X3 沿用已有行为，包括 ID=99 的历史兼容模式。X3 Pro S 的旧 ID=99 是显式构建选项，与普通 X3 的入口不同。

旧固件可能仍让原版灯响应，Studio 更新本身不改写设备固件。多组同场拍摄时，仍可用不同频道或无线 ID 分开，或关闭未参与设备的无线接收。

## 无线偏好和升级

新建或复位使用发射「原版协议」、接收「增强」。修改接收偏好不改变发射协议。KEY、频道、无线 ID、机位编号和协议独立保存。X3 Pro S 兼容构建中的独立 KEY 不会改写无线 ID。G1 的三款 X1R 支持 12 字节 AR 接收。EEPROM 保存模式，四个机位的计数窗口在断电后重置。AD100 Pro II 的两路接收在 AR 档校验完整帧。旧固件中与 KEY 等效的 AR 在升级后显示 KEY，需手动重选 AR。禁用第 14 项菜单的构建只支持普通无线。

无线主控可打开[模式联动](MODE-LINK.md)，让同频道、同无线 ID、相同配对资料的无线接收端跟随 OFF、KEY 和 AR。主控开关默认关闭，接收端无需设置。选组和试闪另行处理。

普通 X3 在 KEY 页底部切换 Mode Link。移除 KEY 页的构建在分组设置的 LOW 和 OD 旁提供 Link。X3 Pro 的 STEP 设置页中间是 LINK，保留左右两边的 LOW 和 OD。S 的 ID=99 兼容构建也保留独立联动开关。

iT32R 在生成时选择机位 0–3。灯体开启 KEY 后，进入 TTL 页点击 AR 或用拨轮和 SET 切换。AR 后的数字为机位，短横线表示关闭。关掉 KEY 会暂停 AR 并保留偏好。三款 iT32 的配套 X5 都在合体时接收有效档，分离后保留该档与生成时的机位。更新灯体后还需确认模块版本。详见[面板与唤醒](../devices/it32/controls/README.md)。

X2T 与 XPro II 在未编入线性协议时保留已校验的发射偏好。恢复支持的构建后可继续使用，复位仍会清除。iT30 Pro 在 Gr 与无 Gr 构建之间共用原有 80 字节记录，保留已选组、存档位与独立收发偏好。关闭 Gr 后可在原 MENU 编辑已支持的 TTL 偏好，Gr 分组记录继续保留。首次、损坏或复位后不会仅因编入线性协议就选用它。旧记录没有相应字段时按该版默认值处理。跨版本回放限于同一目标的不同构建，不能据此把相似型号的底包互换。

X3 Pro S 的 ID=99 兼容构建保留独立 KEY、抗重放与 TTL 发射。独立 KEY 开启时只发配对帧。关闭后，无线 ID 为 99 时兼容双发，其他 ID 使用普通无线。增强触屏版通过设置页切换协议，简洁版从 STEP 页点按 TTL。首次和复位后均为原版协议。两种模式共用「TTL 发射」。导入旧配置时，将 `id99_ttl` 合并到 `native_ttl`，任一显式关闭时保留原版热靴。可重新开启，导出仅保存合并后的选择。

## 局部设置与旧分组

`feature_config.edit_options(info, current, edits)` 在副本上校验局部编辑。`requested` 包含用户选择或默认值，`after` 是交给构建器的规范化参数，`changed` 给出参数变化，`dependencies` 单列联动变化，`states` 给出各项生效结果与原因。`saved` 只保留显式选择。放弃预览不写入，校验失败时保留原配置。

增强 Gr 页提供 A–F、1–3 九个常用组。地址顺序沿用无线编号，翻页不移除组。

| 系列 | 旧清单中的 0、4–9 | 取消或保存 |
| --- | --- | --- |
| iT30 Pro | 保留在 80 字节记录中，启动时从发射列表过滤 | 取消不改清单。编辑九宫格后再保存时仍写回存档位。只有旧位的记录允许显示空清单 |
| V100 | 工作中的旧组在本次会话保留。常规设置记录只保存九宫格范围 | 在 OLD 选中需要移除的行，再确认。翻页、取消或新增其他行均保留旧组。重新选入已移除的组时保持关闭 |

Studio 模拟器用 `selected_groups` 载入完整地址清单。快照分列当前选择、`archived_groups` 以及含存档位的 `saved_groups`。保存清单是回放数据，V100 的活动旧组在真实重启后能否恢复要另测。用 `preview_groups` 预览常用组，V100 可在 `remove_hidden` 中给出待移除地址。用 `cancel_groups` 退出或用 `confirm_groups` 应用。切换角色或重启会丢弃未提交预览。

## 机内预设

| 容量 | 适用版本 | 生效条件 |
| --- | --- | --- |
| P1–P3 | X2T | 内置 |
| P1–P4 | 普通 X3 | 开启布光预设 |
| P1–P4 | V100、iT30 Pro | 两种主控布局均可用 |
| P1–P5 | XPro II | 内置 |
| P1–P8 | X3 Pro、iT32、iT32R | 内置，不含 WZ |

`capabilities.preset_capacity` 是已核实的容量。`presets` 和 `preset_slots` 描述当前构建可用的数量和编号。关闭依赖时数量为空，编号列表为空。容量未知的主控在 `unverified` 单列，不能据此写入任何槽位。预设编号与可选组数独立。

模拟面板的预设区只显示当前增强版主控的槽位和状态；机型目录另列该型号的容量。标为「手动分组预设」的记录适用手动与关闭组，具体组范围与使用条件见[手动分组预设](MANUAL-BANKS.md)。

### 关闭 Gr 时的主控操作

iT30 Pro 在 MENU 顶部，V100 在原生分组列表底部。轻点组名选择 A–F 或 1–3，轻点第二格切换 LED、DIM 和 CCT。用减号和加号调节，点数值才发送。独立常亮灯选件另加 FLASH 和长按第二格进入的 STEP。

长按组名进入 TCM。选择有有效 TTL 主闪记录的原生组，点 SET M 转为手动。iT30 Pro 还需开启机内 TCM，并让目标组处在当前分组页。轻点第二格依次进入 P1–P4，再点返回灯控。用减号和加号选择 LOAD、SAVE 或 DEL，点操作名后确认 OK? 才执行。长按组名可以退出。

四个槽与 Gr 使用同一存储区。iT30 Pro 只保存当前页在上述九组内的行，V100 使用这九组的原生行。换回相应页再载入。不能由原生行表示的组、功率或 TTL 组合会显示 N/A，原设置保留。原生界面不还原 Gr 的扩展功率或变焦。覆盖或删除前请核对槽号。

两种布局都能保存 1800–10000 K 色温。原生灯具条能保存 1%–100% 亮度，Gr 的亮度下限为 10%。含 1%–9% 亮度的预设只能在原生布局载入。需要跨布局使用时，请先把亮度调到 10% 或以上再保存。

## 灯具控制

闪光灯自带的造型灯增强默认开启。遥控亮度、造型灯色温和闪光联动按机型支持的范围执行。批量设置不改写造型灯选项。

X3 Pro 的「独立常亮灯管理」默认开启，其他机型的可选灯光功能默认关闭。XPro II 和 X2T 的[独立常亮灯 L1–L4](BUTTON-LUMASYNC.md)内置于标准固件，机内另行开启和绑定。单机选项「射频常亮灯与四步编程」只控制射频灯光页和编程，关闭后仍可使用 LumaSync。Studio 批量设置按机型应用，导出与刷写使用同一选择。

命令行用 `--opt led_mgr=true` 开启。旧配置的编程字段仅用于导入，明确的总开关值优先。设备选项和模拟器的运行时状态分别保存。组地址与控制命令可能共用，同组设备的实际响应须在现场核对。

## 逐台预览

在 Studio 或 Android 选择设备，调整最低或最高功率。预览列出每台设备的结果。取消即保持所有设置。只改下限时，机位编号、上限、配对、灯光、协议和界面均保持原值。

| 预览 | 例子 | 结果 |
| --- | --- | --- |
| 精确匹配 | X2T-S 选择 1/256 | 使用对应枚举值 |
| 范围包含 | 只有 1/1024 扩展的设备选择 1/512 | 说明开放到 1/1024，范围内含请求档 |
| 无对应项 | X3 Pro 选择 1/256 作为下限 | 保持当前下限 |
| 原生范围 | 普通 X3 与 X2T 同时选择原生下限 | 分别映射到 1/512 和 1/256 |

命令行只读预览无需镜像或配对文件。用可重复的 `--opt` 指定已有设置。输出包含修改前后值、实际改变的字段以及机内入口的构建条件。

```sh
python keypatch/keypatch.py preview --device x2ts --opt tx_id=2 --minimum 256
python keypatch/keypatch.py preview --device x3pros --maximum stock
```

## 验证与回退

先运行 `python keypatch/verify_feature_contract.py -v`，再用 `python scripts/check_feature_builds.py <镜像根目录>` 比较 Studio、命令行和独立打包后的 Android Python 引擎。按[本地输入说明](FIRMWARE.md)准备 `devices/` 和 `baselines/`。脚本在临时目录使用公开测试样例，核对登记摘要、解析后的选项、输出名称、长度和字节，不访问 USB。

手机端先运行 `python scripts/sync_android_python.py`。在 `android_trigger/` 下运行 `gradle testDebugUnitTest assembleDebug`，可用 `-PbuildPython=/path/to/python3.12` 指定解释器。界面改动随应用交付，仅更新机型内容包无法替换现有客户端的操作逻辑。回退时使用匹配版本的应用和内容包。

`capabilities.controls` 按功能码列出本版入口的 `requires`、`missing` 和构建状态。内置为 `built_in`，选配已编入为 `enabled`，未满足依赖为 `disabled`，模式互斥为 `unavailable`。这些字段不读取或改写设备上次保存的选择。未核实的转接偏好和容量单列，机内实测结果另记。模拟器的 `simulator_controls` 只表示演示能力。
