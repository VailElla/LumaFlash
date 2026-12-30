# LumaFlash 开发入口

用户要定制或刷写固件时，按 [AI 操作指南](AI-HELP.md) 使用 `scripts/ai_studio.py`。开发和测试用本地输入与模拟设备。真机写入需用户确认目标和镜像，并备好原版文件，见[刷写与恢复](DISCLAIMER.md)。

| 要改的部分 | 入口 |
| --- | --- |
| 设备与固件 | `keypatch/devices/` 登记目标，`keypatch/families/` 共享系列逻辑，`devices/` 存放嵌入源码和重建脚本。见[接入设备](docs/新增设备指南.md)与[公共模块](docs/DEVELOPMENT.zh-CN.md#跨系列功能模块横向复用审计) |
| Studio 与 CLI | `studio/server.py`、`studio/static/`、`studio/sim/`、`studio/guide.py`、`keypatch/keypatch.py` |
| 下载、刷写与更新 | `flasher/online.py`、`local_patch.py`、`engine.py` 和 `proto_g*.py`。桌面更新见[签名与回退](docs/APP_UPDATES.md) |
| Android | `android_flasher/` 是 OTG 刷写器，`android_trigger/` 另含引闪、拍摄和灯光控制 |

在根目录用 CPython 3.12 运行：

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

各端测试见 [CI](.github/workflows/ci.yml) 和[本机验证](docs/DEVELOPMENT.zh-CN.md#按变更范围验证)。[全系重建](docs/FIRMWARE.md)从干净提交读取源码，输入清单由 `python scripts/firmware_release.py inputs --list` 给出。用 `python scripts/check_compliance.py` 核对暂存区，附加 `--ref HEAD --history` 核对完整历史。
