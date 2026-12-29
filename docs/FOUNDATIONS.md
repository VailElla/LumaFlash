# 公共基础维护说明

[逐系列全量排查与向上统一结果清单](FIRMWARE-CONSISTENCY.md) · [机型与配置](FEATURES.md) · [离线构建](FIRMWARE.md) · [分组限制](TTL-GROUPS.md) · [全型号拍摄流程回归](MODEL-WORKFLOWS.md)

## 新增版本

1. 在 `keypatch/devices` 保留现有的注册、`DEVICE`、`apply` 和 `verify` 接口。在 `target_identity.py` 登记完整输入摘要、底包版本、板型、卡口与升级协议。分体设备还要逐槽登记部件摘要。相同卡口不能代替槽位，部件摘要只在已核实的主机范围内解析。
2. 在 `feature_catalog.py` 组合硬件、角色、设置入口、存储与复用资源。检查 `DEVICE.usage`、实际按键处理和存取例程。触控硬件、增强开关和当前可用操作分别记录。仅增加上游已支持的目标。
3. 在 `feature_evidence.py` 逐项复核已有判定。导出 `python scripts/feature_matrix.py > .local/features.csv`。表内 42 个功能码与原任务对应。每行保留迁移判定，另列当前控制项或独立能力字段。分别记录待核项、当前构建是否启用和离线回放证据。只有执行相应回放后才能记录通过。
4. 运行无底包测试和全系构建。构建器逐个校验主机与部件，缺少身份声明或摘要错误会阻止归档。对照上一版的目标、来源、参数、成品字节和模块余量。单纯提取共用实现时先证明生成字节不变，行为修复与复现案例单独提交。

## 配置的边界

| 数据 | 维护入口 | 保存与恢复 |
| --- | --- | --- |
| 构建选项 | `common.resolve_options`、`feature_config.preview_request` | 只保存显式字段。恢复时重新解析默认值和依赖，不把临时生效值写成选择 |
| 机内设置 | `radio_settings.Preferences`、各硬件适配器 | 模拟器用绑定身份的 `radio_record` 做回放。真实设备继续用各版参数页、EEPROM 与 Flash 格式 |
| 场景 | 各版预设与选组实现 | 构建配置不写入场景。预设槽数不代表可测光组数 |
| 单次拍摄 | `exposure.Meter` 和拍摄回放 | 预闪、待提交测光和最近主闪均不随构建或设备设置导入 |

`identity.registered` 表示登记状态。`identity.matched` 表示已核实的版本声明符合完整输入摘要及已知版本字段。若有本地文件，还要单独核对实际字节。未核实的版本仍能显示构建字段，但不沿用相似机型的容量、菜单和组件。模拟器可使用通用外观。

Studio 在 `/api/options/preview` 接收 `device`、`current` 和可选的 `edits`、`reset` 或 `profile`。Android 通过 `preview_options_json` 调用同一解析器。导入与局部编辑分开预览。构建快照含 `schema`、`target_id`、`input_sha256` 和 `options`，设备设置记录使用 `values`。两种记录不可互用。机内偏好预览和回放不含配对材料或运行中的计数器。

`option_states` 区分默认、明确选择、自动联动、被其他功能接管、暂不可用、兼容字段及分层处理。显示层使用 `effective` 和 `reason`。双层适配器另有 `base`，表示底层模块需要的值。不要把整个规范化字典当作下一次的用户选择。

## 无线、面板与资源

- `A03` 与 `A04` 的入口由版本声明选择。协议是否编入、入口当前能否操作、选择值和运行结果要分别核对。机内默认是发射「原版协议」、接收「增强」。后帘沿用前帘的分组限制，时序需独立验证。
- `A12` 和 `A13` 分别表示配对入口和抗重放选择。KEY 关闭时保留独立偏好，普通 ID 与机位编号分别管理。硬件只有三态存储时遵循该版的编码。G1 X1R、AD100 Pro II 与 iT32R 的限制见[无线偏好](FEATURES.md#无线偏好和升级)。
- `C13` 是增强触控构建项。关闭后按 `capabilities.radio` 查可用入口。检查 `resources` 中被复用的标志位、长按和图标，以及仍须保留的蜂鸣、背光、引闪距离和稳定色温。区域与标定字段由原有布局维护，不跨板复制。
- X2T 与 XPro II 复用 `devices/shared/trigger_preferences.h`。读写保留有效协议位，运行时再与构建掩码相交。两个版本族各自提供存储偏移、校验初值和复位入口。
- iT30 Pro 两种布局复用 `choices.h`。组号、旧位和选项按现有校验规则恢复，未标记的复位记录终止回查。关闭 Gr 时，`retained.c` 使用扩展区最后 4 字节和原有保存路径，不触碰低位组开关。模块从 `0x080A7000` 开始，必须止于 `0x080A7FC0` 之前。新旧布局使用各自的 RAM 地址。

## 组地址与功率

`keypatch/radio_values.py` 提供 Python 端统一定义。Kotlin 的 `RadioValues.kt` 和 ESP 的 `x3pro_bridge_proto.c` 用 [256 条共享样例](../tests/vectors/radio.csv) 验证相同行为。两个 ESP 工程编译同一份协议源码。

| 含义 | 组字段 | 功率字段 |
| --- | --- | --- |
| 普通值 | A–F 为 0x0A–0x0F，0–9 为 0x00–0x09 | 0–130 为相对满功率的衰减，每单位 0.1 EV |
| 0x50 | 明确选择全部已绑定组 | 1/256 |
| 0xFE | 无效地址 | 1.1/1 独立档 |
| 0xFF | 未绑定，不可作为指令目标 | 关组 |
| 其他保留值 | 不分派 | 不写成有效数值或关组 |

X1R G1 和 G3、XR、XRS 的手动接收下限均为 1/1024。G1 的 C 口使用每档八个内部单位，N、S 使用十分之一档，三者均按三分之一档取值。G1 的 N、S 与 G3 共用热靴档位表，N 口另保留模式和补偿修正，低端到零即止。接收端保存的档位和热靴编码都不能保证外接闪光灯能按该值发光。

A–F 是手机联动的可绑定范围，协议单组地址共有 16 个。旧绑定记录的 −1 表示未绑定，操作索引的 −1 表示 ALL，解析时要先识别字段。USB 使用原始码，蓝牙 A1 是单组帧，关组时使用模式字段。滑块值和常亮灯亮度只用于各自的显示或操作。功率请求、已知端点的限幅结果、已提交和回读值分别记录。设备回报也不能代替测光。

## 复核入口

```sh
python -m unittest discover -s tests
python keypatch/verify_feature_contract.py
python keypatch/verify_profiles.py
python keypatch/verify_radio_settings.py
python keypatch/verify_exposure.py
python keypatch/verify_settings.py
python scripts/check_feature_builds.py .local/inputs --json
```

完整镜像与原生记录回放由 `scripts/firmware_release.py build` 在临时副本内运行，包括 `verify_preference_upgrade.py`。在没有镜像的源码树中，依赖实际镜像的检查可能跳过，正式离线构建不允许跳过。

可选界面与移动端测试需要 Chrome、Playwright、Android SDK、Gradle 和 JDK。先按[手机端说明](FEATURES.md#验证与回退)构建调试类，再运行下列四项。

```sh
python tests/check_profiles_ui.py
python tests/check_catalog_ui.py
python tests/check_android_mirror.py
python scripts/check_compliance.py --ref HEAD --history
```

JVM 回放默认为 Gradle 缓存中的项目版本，也可用 `--stdlib` 指定对应 Kotlin 标准库。调度和蓝牙输出使用测试替身。调试构建只用于离线验证，不安装、不连接设备。
