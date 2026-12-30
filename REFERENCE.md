# 技术来源与贡献者

LumaFlash 从 Godox Firmware Lab 的受测快照 [54b1a7d](https://github.com/VailElla/godox-firmware-lab/tree/54b1a7d47bdd1db2fb595dab5e77d3a7f829d518) 独立维护。早期固件的菜单、版本号和更新服务仅适用于当时的构建。当前支持范围见[逐型号操作](docs/MODEL-WORKFLOWS.md)，输入和基线见[固件构建](docs/FIRMWARE.md)。

## 技术沿革

早期项目从 [X3-C 的固件与模拟器](docs/逆向总览.md)起步，随后加入闪光灯和接收器适配。V9.1 系列逐步引入独立配对、机内设置、分组控制与跨端生成。当前的[公共层](docs/FOUNDATIONS.md)按系列共享逻辑，保留板型、卡口和热靴组件的差异。

- [Canon 热靴协议](docs/CANON_NATIVE_TTL_PROTOCOL.md)记录帧序与测光条件。
- [X3 Pro S 与 GC150 实验](research/x3pro_gc150/README.md)记录两轮未观察到实灯响应的测试及复现材料。
- [发射、接收与曝光验证](docs/SHOOT.md)区分模拟回放与实物表现。

<a id="credits"></a>

## 许可与致谢

- 本项目原创代码与文档：**[GPL-3.0-or-later](LICENSE)**。厂商固件与第三方组件不在许可范围内，各自的许可与当前发布范围见[权利说明](LEGAL.md)。
- **社区贡献署名**：
  - **Godox AD200 Pro II（`ad200proii_mask`，V1.05 底层同步字代码洞架构）**：由 **Priestess（[@PriestessVFTS](https://github.com/PriestessVFTS)）** 独立逆向、编写补丁模块并完成实机验证（许可：GPL-3.0-or-later，详见 [适配模块](keypatch/devices/ad200proii_mask.py)）。
  - **Godox iT32 V1.18（`it32-v1.18-x5-gr-test3`）、圆头版 iT32R V1.02（`it32r-v1.02-test5`）& Godox V100 全五卡口 C/N/S/F/O（`v100-rc9-rtc-standby-test1`）**：由 **T.hiery（[@ggssghatsys-beep](https://github.com/ggssghatsys-beep)）**（[`godox-low-power-firmware`](https://github.com/ggssghatsys-beep/godox-low-power-firmware)）开发并融合进 Studio，工坊界面已为 `iT32`、`iT32R` 与 `V100 C/N/S/F/O` 全 7 款机型特化标注 **`T.hiery 开发`** 专属徽章。
  - **Godox AD100 Pro II 完整支持（V1.07 独立 KEY 菜单项 #14、1/1024、1.1/1 满放与主屏徽章）& macOS 原生启动层 / HID 刷写器（`.command` 启动器 / `scripts/*.sh` / `tools/macflash` / `docs/MACOS.md`）**：由 **[@Eiranya](https://github.com/Eiranya)**（PR #5 / PR #6）开发并合并进主线。
  - **Godox AD100 Pro II 样本与实机二分反馈**：感谢 Issue #2 社区贡献者提供的原版固件样本与真机排查报告。
  - **全卡口主控单组调节、All-Shoot 群拍、HSS / 低功率与 Direct EV 扩展、X3 Pro 显示及 iT32 设置页修复（PR #47 / #52 / #56）**：由 **[@VailElla](https://github.com/VailElla)** 开发并合并进主线；新增 `docs/SHOOT.md` 与 `verify_hss.py` / `verify_direct_ev.py` / `verify_shoot*.py` / `verify_x3pro_display.py` 等离线回放。
- YuchanHu 的独立项目 [**Godox-S3-Trigger**](https://github.com/gqetugts-boop/Godox-S3-Trigger/tree/5882cb53b9ab104f8858cdeee462a3f44dc8548d) —— ESP32-S3 引闪器固件（GPL-3.0-or-later），本项目的协议结论与抗重放物理层实测与其净室实现互为交叉验证。
- 技术栈：[Unicorn](https://www.unicorn-engine.org/) · [Capstone](https://www.capstone-engine.org/) · [Ghidra](https://ghidra-sre.org/)

> 本项目独立维护，提及 Godox 不表示获得其授权或背书。所有商标归其各自所有者。
