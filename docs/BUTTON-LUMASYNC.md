# XPro II 与 X2T 的 LumaSync 常亮灯

## 操作

XPro II 在 MENU 的 KEY 之后继续转拨轮，X2T 在 C.Fn 的布光和发射设置之后继续转。找到 `LUMASYNC`。也可以从菜单第一项反拨，经过 `MODE LINK` 和两页灯光参数，回到绑定页。

每页上方显示独立槽号、蓝牙模块状态和模式。下方有三行，`>` 表示选中，`E` 表示编辑。按 SET 进入编辑，转动立即生效，再按 SET 退出。`BT` 仅表示主控看到模块连接状态，不能确认手机已收到指令。

1. **启用与绑定**。在 `LUMASYNC` 顺拨至 ON。在 `SLOT` 选择 L1–L4，进入 `BIND` 顺拨至 YES。还须在支持 BE v2 的接收端把同一引闪器的该槽绑定到实际灯具。仅启用或绑定不会点灯。逆拨至 NO 会清空该槽。
2. **亮度和开关**。在 `LEVEL PCT` 直接调 0%–100%，每格 1%。降到零关灯，升到正值开灯。`POWER` 逆拨关灯并保留亮度，顺拨开灯。原来为零时从 1% 开始。
3. **颜色**。`MODE` 逆拨选 CCT，顺拨选 RGB。`CCT K` 在 1800–10000 K 内每格调 100 K。RGB 用 `HUE` 调色相 0–359°，用 `SAT PCT` 调饱和度 0%–100%。当前模式不可调的项显示 NA。调色不会自动开灯，实际范围取决于灯具。
4. **退出**。离开菜单即可继续用原有闪光组。关闭 `LUMASYNC` 停止上报并保留本次开机的槽位，重启或恢复出厂设置后全部清空。退出、关闭功能和解绑均不另发关灯帧，需要熄灯时请先调到 0% 并检查灯具。

此菜单内置于两系列的标准构建。原有 `led_mgr` 只控制独立射频灯光页和四步编程。它与本菜单、造型灯、闪光组和 `MODE LINK` 分开。布光预设不保存 L1–L4。旧版镜像没有此菜单，模拟时请选择使用当前源码构建的固件。

## 主控串口边界

沿用 [X3 Pro 联动协议](X3PRO-LUMASYNC.md)的 BE v2 快照和 [共用解码器](../ble_bridge/protocols/x3pro_uart.py)。两系列通过 USART1 向内置模块上报。主控仅接受本机、已绑定槽位的编辑作为事件源。断连时可本地编辑，重新连接不补发离线操作。接收端须区分连接、型号和槽号。

| 型号编号 | 对应目标，按编号递增 |
| --- | --- |
| `11–16`（十六进制） | xpro2c、xpro2s、xpro2n、xpro2f、xpro2o、xpro2l |
| `21–26` | x2tc、x2ts、x2tn、x2tf、x2to、x2tp |
| `27–2A` | x2tc_v1、x2tc_z01、x2ts_v1、x2tn_z01 |

示例取自 XPro II C 的仿真串口。初始状态绑定 L1，拨到 1%，同时改变开关与亮度。

```text
F0 BE 0C 02 11 01 01 01 01 38 01 00 00 64 03 00
```

同槽连续编辑合并更改位，前台每轮最多发送一个槽，轮换处理待发槽。发送等待次数有上限，发生超时会丢弃本次操作。部分帧在串口恢复后补成校验错误的帧。接收端需先验证整帧再执行。串口无灯具送达回执。离线回放不覆盖实际蓝牙通知、连接切换与原生应答并发、快门时序、灯具响应或各板回刷。

## 离线回放

在本地提供各板登记摘要匹配的原版输入，使用 CPython 3.12 和 Arm GNU 14.2.1。检查跳过数。下列测试使用模拟串口和固件绘屏，不访问实体设备。

```sh
python devices/xpro2c/controls/rebuild.py
python devices/x2tc/controls/rebuild.py
python keypatch/verify_button_continuous.py -v
python keypatch/verify_continuous_consumer.py -v
python keypatch/verify_button_lights.py -v
python keypatch/verify_button_link.py -v
python keypatch/verify_module_control.py -v
python studio/tests/test_live_practice.py LiveImages.test_lumasync_menu_keeps_flash_rows -v
python keypatch/verify_feature_contract.py -v
```

[回放用例](../keypatch/verify_button_continuous.py)用普通配置及开启射频编程的配置合成并验证镜像，执行原生拨轮、SET 和前台任务，检查 LCD 字形边界、串口寄存器写入、断连取消、超时恢复和闪光组隔离。可用 BE v2 类型时还会逐帧核对共用编解码器。
