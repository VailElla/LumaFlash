# LumaFlash 开发代理指南

帮用户刷机或定制固件时，请读 [AI-HELP.md](AI-HELP.md)，按 `scripts/ai_studio.py` 的向导操作。修改代码、测试或文档时，请按本文件工作。

## 从改动入口找代码

| 任务 | 先看这里 |
| --- | --- |
| 桌面 Studio | `studio/server.py` 提供本地 API，`studio/static/` 是前端，`studio/sim/` 负责模拟。向导和会话逻辑见 `guide.py`、`guide_session.py`。 |
| 应用更新 | 先读[发布与回退说明](docs/APP_UPDATES.md)。`flasher/app_updates.py` 管理桌面更新，`scripts/package_app_updates.py` 生成和校验签名清单。正式签名只在已授权的发版流程中执行。 |
| 型号、功能与固件 | `keypatch/keypatch.py` 是命令行入口，`keypatch/devices/` 定义目标，`keypatch/families/` 共享系列逻辑。改嵌入代码先查 `devices/` 下的源码与重建脚本，同步检查生成模块。 |
| 下载与 USB 刷写 | `flasher/online.py` 处理在线目录，`local_patch.py` 处理本地合成，`engine.py` 协调刷写，`proto_g1.py`、`proto_g2.py`、`proto_g3.py` 实现各协议。 |
| Android | `android_flasher/` 是独立的 LumaFlash OTG 刷写与模拟应用。`android_trigger/` 是含引闪、拍摄和灯光控制的综合应用。先确认需求对应哪个客户端。 |
| 工具与回归 | `scripts/` 放向导、构建和审查入口，`scripts/firmware/` 实现重建、回归和归档。`tests/` 覆盖设备操作、发布和跨模块行为。客户端用例另见 `studio/tests/`、`flasher/tests/` 和 `keypatch/verify_*.py`。 |

## 跨系列功能模块横向复用审计

改共用功能先按[开发指南](docs/DEVELOPMENT.zh-CN.md#跨系列功能模块横向复用审计)横查全系文件、导入树、原生头文件和客户端。禁止复制公共协议或换算逻辑。更新公共层归属、板型差异和独立回放，执行 `python scripts/check_feature_reuse.py`。PR 列明适配边界、逐字节比对与未测项。

## 本地验证

所有器材型号均以模拟和离线验证验收。根据改动回放固件、协议、界面和模拟写入流程，显示改动要检查渲染效果。测试、合并及发布均不依赖实体器材。报告只列实际执行的检查、结果、覆盖范围与跳过项。保留用户正常连接、操作、确认写入和恢复设备的功能与安全提示。

在仓库根目录使用 CPython 3.12。以下命令适用于 macOS 和 Linux，无需设备或原版固件。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

按改动补跑对应检查。根目录测试不覆盖全部 [CI 步骤](.github/workflows/ci.yml)。

- 改跨端功能声明，运行 `python keypatch/verify_feature_contract.py -v`。
- 改终端向导或升级流程，运行 `python studio/tests/test_ai_studio.py -v` 和 `python studio/tests/test_ai_update.py -v`。
- 改刷写流程，运行 `python flasher/tests/test_flasher.py -v`。注明模拟范围并报告跳过项。
- 改首页，安装 Node.js 后运行 `node --check studio/static/home.js`，再按 CI 选择相关的前端探针。

应用、共享运行代码、打包或更新流程有变更时，在本机 Mac 验证 macOS。使用上述虚拟环境、Node.js、JDK 17 或更高版本和含固件标签的完整 Git 历史。PR 中记录提交号、架构、结果和跳过项。GitHub Actions 不运行或等待 macOS 检查。

```sh
python -m pip install "pyinstaller>=6.10,<7"
sh scripts/check_macos.sh
```

发布后按[发布后回放](docs/UNIFIED_RELEASE.md#发布后与历史回放)指定标签和提交，在本机生成的回放目录运行 `python tests/check_packaged_updates.py --published "$PREVIOUS_VERSION"`，版本和增量库参数见[开发指南](docs/DEVELOPMENT.zh-CN.md#macos-本机验证)。

## 构建与发布物

- 单模块重建示例：将 Arm GCC 工具链加入 PATH，运行 `python devices/ad100/controls/rebuild.py`。它在临时目录编译 AD100 菜单并比对已提交模块，默认不改源码。
- 全系重建先运行 `python scripts/firmware_release.py inputs --list`，按相对路径和 SHA-256 准备有权使用的输入。另建环境，按[构建指南](docs/FIRMWARE.md)配置 `requirements-firmware.txt` 和交叉工具链。用 `python scripts/firmware_release.py build --help` 核对版本和目录参数。构建读取干净的 Git 提交，产物留在本机。
- `main` 维护源码。[统一发布页](https://github.com/VailElla/LumaFlash/releases/latest)提供应用与 40 个型号的 127 份标准镜像。按型号、协议、卡口和基版核对包内 `manifest.json`、`SHA256SUMS` 和 `info.json`。历史库只用于显式导入。
- [兼容差分包](docs/PUBLIC_RELEASE.md)中的 `.lfp` 仅含变更，须匹配底包长度和摘要，在本机合成并校验完整镜像。禁止直接写入 ZIP、清单或 `.lfp`。修改源码不代表获准发布固件或更新发布分支。

## 安全与提交

未经用户明确授权，不连接或操作实体设备。写入前核实目标、协议、镜像和本次授权，保留回退文件。离线回放、USB 模拟和设备逐块确认均不能证明实机功能正常。详见[风险说明](DISCLAIMER.md)。

从最新 `main` 建独立分支，保留已有改动。只暂存相关文件，排除底包、外部基线、个人密钥、缓存与构建产物。运行 `git diff --cached --check` 和 `python scripts/check_compliance.py` 检查暂存区。提交后用完整历史运行 `python scripts/check_compliance.py --ref HEAD --history`。在 PR 中列出影响范围、验证结果与未测项，合并前确认 CI 和 Source audit 通过。
