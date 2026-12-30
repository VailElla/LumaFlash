# macOS 的 G3 命令行工具

[桌面应用安装与刷写](USAGE.zh-CN.md) · [本机打包验证](DEVELOPMENT.zh-CN.md#macos-本机验证)

[`tools/macflash/cli.py`](../tools/macflash/cli.py) 通过 hidapi 使用 G3 的 HID IAP 接口（`0483:572B`）。在根目录安装 [Python 依赖](../requirements.txt) 后，`python tools/macflash/cli.py --dry-run 文件路径` 可离线检查分块、块头和校验和。

## 连接与镜像

`--list` 枚举设备，`--probe` 发送握手并读取设备 ID。收到 A1 回包时，V2.0 容器的内嵌文件名须包含区分大小写的设备 ID。Legacy 使用裸镜像。若握手超时，先检查升级模式、数据线和接口占用，不能仅凭超时判断板型。

写入前核对[刷写注意事项](../DISCLAIMER.md)，备好匹配的原版。使用 `--flash 文件路径` 时还需显式确认 `--yes-i-understand`。擦除启动后保持供电，避免合盖或拔线。

## 回包与恢复

默认 `tolerant` 检查回包校验和，`strict` 还核对命令，`any` 仅用于诊断。三者都跳过 A1 握手回包。启动、擦除或整块超时最多重发两次。用 `--trace` 查看收发记录。

退出码 0 表示成功，1 表示参数或文件错误，2 表示未确认写入，3 表示接口不可用或找不到设备，4 表示写入失败。

若启动异常，先按机型说明重新进入升级模式，用匹配的原版文件恢复。官方 G3 工具报错 10 时，重新检查容器与设备 ID。换线、换接口后仍无法识别时，停止尝试并联系维修人员。详见[故障排查](USAGE.zh-CN.md#help)。
