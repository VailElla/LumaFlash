# 手动分组预设

## G1 的 TT685、V860 II、AD360 II

适用于登记的 12 款 G1 版本。每台有三套独立的机内预设，记录远端组的手动功率和开关。频道、无线 ID、相机焦距、TTL、造型灯、灯光步骤和本灯设置保持独立。

1. 选择无线主控和手动模式。C 口使用独立分组 A–E 并关闭本灯，其他接口使用 A–C。至少启用一个手动组。TTL、频闪和超频状态不能保存或套用。
2. 进入 C.Fn，在新增页面尾部按 SET 编辑 BANK，用拨轮选 1、2 或 3。
3. 在 KEEP 编辑状态顺时针转一格保存当前组别和功率。这会覆盖当前槽位。要恢复时选好 BANK，在 LOAD 编辑状态顺时针转一格。OK 表示操作完成，CHK 表示没有可用记录或当前模式、功率范围不适用。
4. 读写预设本身不会发出快门。确认分组后，按正常流程进行拍摄。使用 ALL 刷新整组设置。低功率记录超出当前允许范围时，LOAD 拒绝整组更新，保留现值。

预设在关机后保留。恢复出厂设置清除预设。旧版保存的当前设置不自动生成预设。常亮灯步骤只保留在运行内存中，操作见[独立常亮灯管理与闪光灯造型灯](LIGHTING.md)。

## V1、V1 Pro、V860 III、V860II-N G3

16 款点阵屏灯具在 C.Fn 的 CENTER 和 HEAD 后面使用同样的 BANK、KEEP、LOAD 三行。构建时启用独立常亮灯管理，预设页位于 RUN 之后。选择无线手动主控，C 口记录 A–D，其余接口记录 A–C。本灯和频闪设置不随预设切换。KEEP 显示 WAIT 时请等待前台写入。出现 CHK 时请检查角色、当前手动组、可用功率范围和记录。LOAD 不触发快门，按需选 ALL 刷新远端。双键 CLEAR 清空全部三套预设。

V860II-N G3 在 PIN、HEAD 和可选的 LED 页后使用 BANK、KEEP、LOAD。BUSY 表示待写入。各槽记录 A–C 的开关和手动档，LOW 关闭时不套用低于 1/128 的记录。恢复后继续使用设备的整档与微调显示。

本版在应用尾部追加控制页，仍在设置区 `0x0801F000` 之前。沿用每页 20 条、每条间隔 100 字节的设置记录。已有的 72 字节保持布局，偏移 72–91 存放三套手动组、校验值和反码，最后写入版本与机型标记。旧记录、末尾不全或校验不符时保留可用的当前设置，忽略预设。设置页沿用设备原有的擦写过程，擦除后掉电仍可能丢失当前设置和全部预设。

## 覆盖范围

Studio 模拟操作为 `save_scene` 和 `load_scene`，两者都只接收整数参数 `slot`（1–3）。模拟器验证远端 M 和 OFF 组以及发包，不包含本灯机械开关。重启虚拟设备保留预设，重置清除。当前会话结束后不写入电脑或实际设备。

G1 固件将三套记录存放在 EEPROM 第 1 页的偏移 8–61。每套使用两条 9 字节记录，包括型号与槽位标记、代次、组数据、校验值与反码。先写另一条记录并回读，最后提交标记。相同数据不重复写入。

本地测试执行按键、SET、双向拨轮、前台存储任务、不同编程选项下冷启动、快门和接收端门控。G1 按单字节模拟断写，点阵屏灯具按四字节写入边界模拟截断。

```sh
python devices/tt685c/controls/rebuild.py
python keypatch/verify_dial_paths.py
python keypatch/verify_dial_banks.py
python devices/shared/m0_dial/rebuild.py
python keypatch/verify_speedlite_pages.py
python keypatch/verify_g3_pages.py
python tests/test_manual_banks.py
python keypatch/verify_manual_banks.py
```
