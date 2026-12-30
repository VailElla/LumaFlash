# LumaFlash 开发入口

LumaFlash 与 LumaSync 共用同一套视觉体系。不考虑实机。

所有跨机型功能与缺陷修复必须统一功能代码。按功能入口追查全系同源实现，一次修齐所有受影响机型，并逐版回放验证。设备差异只在适配层登记地址、布局和能力，禁止零散单机型特判。

固件定制与刷写按 [AI 操作指南](AI-HELP.md) 使用 `scripts/ai_studio.py`，另见[刷写与恢复](DISCLAIMER.md)。开发和测试用本地输入与模拟设备。

| 要改的部分 | 入口 |
| --- | --- |
| 设备与固件 | `keypatch/devices/` 登记目标，`keypatch/families/` 共享系列逻辑，`devices/` 存放嵌入源码和重建脚本。见[接入设备](docs/新增设备指南.md)与[公共模块](docs/DEVELOPMENT.zh-CN.md#跨系列功能模块横向复用审计) |
| Studio 与 CLI | `studio/server.py`、`studio/static/`、`studio/sim/`、`studio/guide.py`、`keypatch/keypatch.py` |
| 下载、刷写与更新 | `flasher/online.py`、`local_patch.py`、`engine.py` 和 `proto_g*.py`。桌面更新见[签名与回退](docs/APP_UPDATES.md) |
| Android | `android_flasher/` 是 OTG 刷写器，`android_trigger/` 另含引闪、拍摄和灯光控制 |

发现单机型问题时，先从全量登记和实际调用关系排查共用路径、复制实现和等价逻辑。共性修复统一放在公共层，机型层只保留必要差异，禁止逐型号复制。按各自协议跨型号回归，覆盖受影响设备、正常取消和未受影响的对照设备。

在根目录用 CPython 3.12 运行：

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

各端测试见 [CI](.github/workflows/ci.yml) 和[本机验证](docs/DEVELOPMENT.zh-CN.md#按变更范围验证)。[全系重建](docs/FIRMWARE.md)从干净提交读取源码，输入清单由 `python scripts/firmware_release.py inputs --list` 给出。用 `python scripts/check_compliance.py` 核对暂存区，附加 `--ref HEAD --history` 核对完整历史。

## 固件版本与发布

- 全端与发布版本统一使用两位年份 `YY.MM.DD[.N]`，去掉年份前两位，例如 `26.12.31`。同日首版省略修订号，后续依次加 `.1` 至 `.999`。客户端、更新提示、发布标题与标签、包名及清单都用同一版本。设备协议中的 `V1.14` 等硬件字段保持原值。
- 按[统一发布流程](docs/UNIFIED_RELEASE.md)，以 `scripts/firmware/release.json` 为准。客户端、完整固件包、差分包、库增量和清单共用 `release-<版本>` 主发布页。历史四位年份只用于读取旧包，比较时按同一天处理，下载和验签保留原文。切换首版用 `--compat-apps` 为旧客户端提供同版本签名更新。历史 `firmware` 分支和独立 `fw-26.x.x` 仅供回查。
- 同步本轮涉及的固件、构建记录、固件清单、客户端和发布渠道。离线验收版本、清单指向、文件摘要与客户端流程，固件 CI 全部通过后再发布。发布后核对公开的 `LumaFlash-firmware.json`、下载包与构建记录一致。

## 每轮源码更新的交付

除非用户当次另定范围，每轮源码更新都要完成以下步骤。仅合并、同步源码或本地构建均不算交付。缺项要说明原因并继续跟进。

1. 升级版本号和构建号，独立审查和验证通过后正式发布。实际下载并核验公开包，确认用户升级渠道能发现并取得新版。
2. macOS 仅在本机构建和验证。在用户 Mac 的系统“应用程序”目录更新现用应用，保留数据和设置。从该目录启动，核实并回报进程路径、版本号、构建号、本轮功能验收证据、发布链接和下载与升级验证结果。
3. 新版验收后清理本项目本次及遗留的旧版应用、回滚备份、过期更新载荷、安装包、无用压缩包和临时构建产物。不另做或保留备份，不动当前运行文件、用户数据、设置、无关内容或 GitHub 历史发布。
4. 旧源码由 GitHub 保存和恢复。确认已推送且可从远端主线、保留分支或标签恢复后，清理旧源码目录、归档、备份和重复克隆。交付后按同一条件清理已结束且无独有内容的临时工作树。保留当前工作副本、Git 元数据及未提交、未推送或仍在用的工作。
