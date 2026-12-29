# LumaFlash

修改仓库先读 [开发代理指南](../AGENTS.md)。帮用户刷机或定制固件请按 [AI-HELP.md](../AI-HELP.md) 操作。

- 审查时按[跨系列功能模块横向复用审计](../docs/DEVELOPMENT.zh-CN.md#跨系列功能模块横向复用审计)核对文件、导入树和公共层归属。拒绝复制公共协议或换算逻辑，检查硬件差异依据、独立向量、生成物和逐字节回归结果。
- 先按目标 ID、卡口和板型定位 `keypatch/devices/`。改共享选项时核对 Studio、命令行和 Android 的行为。区分独立刷写器 `android_flasher/` 与综合应用 `android_trigger/`。
- 使用 Python 3.12 和 `requirements.txt`，从根目录运行 `python -m unittest discover -s tests -v`，再按 [CI](workflows/ci.yml) 补跑相关客户端和设备检查。
- 默认离线测试。未经明确授权不连接或刷写真机，不发布固件。保留目标匹配、长度和 SHA-256 校验。兼容包中的 `.lfp` 需用匹配底包合成，不能直接刷写。
- 向 `main` 提交源码变更时排除固件、密钥与生成的安装包。用 `python scripts/check_compliance.py` 审查暂存区，在 PR 中说明模拟与离线测试的结果、范围和跳过项。
