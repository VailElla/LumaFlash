# Studio 模拟一致性核对

本页记录可复跑的模拟覆盖。登记的机型和功能以 `keypatch/verify_feature_contract.py` 的能力契约为准；登记容量、模型动作和原生面板证据分开记录。

## 分组预设

在仓库根目录运行 `python -m unittest discover -s tests -p test_sim_preset_coverage.py -v`。矩阵遍历 129 个登记目标、386 组无线角色和原版/增强版组合。预设相关结果分为：

| 结果 | 组合 | 核对内容 |
| --- | ---: | --- |
| 模拟已验证 | 62 | 在最后一个合法槽保存、改功率、调用并恢复；超出槽位被拒绝，保存和调用均为本地操作 |
| 仅登记机身菜单 | 40 | 显示已登记的容量，模拟器未提供直接保存和调用动作 |
| 当前模式不适用 | 284 | 原版构建或接收角色未开放增强版的保存和调用动作 |

另核对了 17 个可关闭预设依赖的构建：关闭后仍显示登记容量，当前可用槽位为空。浏览器的 `practice-controls` 回归还覆盖从四槽主控切换到三槽主控后选择 P1，并完成保存和调用。

已有的 `tests/test_manual_banks.py` 验证分组状态、模拟重启恢复和复位。`tests/check_preset_x3.py` 用已提交的原生读取模块验证预设记录与显示；`keypatch/verify_x3_controls.py Layout.test_preset_writes -v` 使用已登记的底包验证六款 X3 的原生菜单写入。
