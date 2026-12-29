# 完整离线固件库

## 第一次使用

当前源码固定使用 26.12.29.3 的完整库和配套变更包。打包时校验原包摘要并转换随附变更包，完整库则在选择时转换。两种入口默认生成 `D789`，已下载的历史文件保持原样。

[应用 2026.12.28.6](USAGE.zh-CN.md#install) 的 macOS、Windows 和 Android 安装包都内置 **26.12.28.5** 固件库，覆盖 40 个型号、127 个硬件版本，另有 5 份 X3 Pro 联动版。首次启动不需要网络、已有缓存或另备设备底包。请先在电脑点 **模拟刷写**，或在 Android 点 **模拟演练**，核对结果后再考虑是否写入设备。模拟不验证实机兼容性、无线通信和出光。

| 平台 | 选择与演练 | 查看版本、检查更新或导出源码 |
| --- | --- | --- |
| macOS、Windows | 进入 **刷写固件**，核对型号、卡口和板型，在 **使用离线固件** 下选好配对值，点 **获取并校验** 准备普通版。X3 Pro 也可点 **LumaSync 联动试用版** 准备联动版。准备好文件后点 **模拟刷写**。 | 在选机页点 **离线固件库**。 |
| Android 独立刷写器 | 在 **固件来源** 旁设置 KEY，点 **离线选择设备**，先选型号再选硬件版本，最后点 **模拟演练**。没有 USB Host 也能演练。 | 在固件来源区点 **离线固件库**。改过下载地址时，点 **设置与记录 → 更换下载地址 → 恢复默认 → 保存**，再重新选机。 |

默认配对 KEY 为 `D789`。同组设备需使用相同的四位十六进制值。自定义 KEY 只在本机处理，每次从经核对的完整镜像重新生成，保留原始库数据。更改设置后请重新选择固件。随附兼容差分包仍需指定输入，与完整库分开使用。旧版完整库只读保留发布时的字节，选择时按对应的配对记录在内存中转换到新默认值。打包时核实同版本差分包与完整库的原始输出，再生成与新默认值一致的随附差分包。转换配对值不会升级旧镜像的菜单或无线行为。

下载和演练不会改动设备。**实际刷入 X3 Pro N 的普通版或联动版时，都会改写热靴固件**，对应 1,939,048 字节的 V1.14。要保留热靴，请使用桌面本机制作，提供受支持的输入并关闭双芯片 TTL。请核实硬件标记，保留合法取得的回退文件，阅读[写入风险](../DISCLAIMER.md)。

## 更新和恢复

上版应用可在库内安装 [V1mid N、V100 O 与 V480 的修复](https://github.com/VailElla/LumaFlash/releases/tag/library-26.12.28.3)。新版已包含这些修复。新增 V1mid S、F 的支持需要完整更新应用，无需另下旧增量。请勿把 ZIP、清单或差分文件直接刷入设备。

1. 正式版启动后会在后台查找并下载适用的增量包，可能消耗网络流量。无需等待网络即可使用当前固件。也可以点 **检查更新**。桌面 `--no-update` 跳过启动检查。
2. 看到 **固件更新已就绪** 后，等设备操作结束，点开这条提示，再点 **启用新固件库**。已准备好的文件继续绑定原来选定的版本和 KEY。如需使用新固件，请重新选择设备并核对版本和摘要。
3. 下载中断、断网、校验失败或空间不足时继续使用当前库，恢复后重新检查。未完成的包不会激活。下载并验证完成后可以断网重启再启用。启动时会再次验签并检查文件，必要时回退到上一份可用库或内置版。若内置包受损，请重新安装完整应用。
4. 型号、硬件定义或配对处理程序不兼容时，请先[更新应用](APP_UPDATES.md)。新硬件支持与程序代码通过完整应用交付。固件库更新不会刷新界面、安装程序、扫描设备或自动刷写。

**内置版源码** 导出的是随安装包的固件源码快照。源码 ZIP 中的 `SOURCE_COMMIT.txt` 标记构建来源。更新后的版本可在 [firmware 分支](https://github.com/VailElla/LumaFlash/tree/firmware)对应的 `info.json` 中查到源码提交。新增 V1mid S、F 的完整应用及后续版本会导出该固件源码提交的全部项目文件，包括设备代码、Studio 机型目录、蓝牙桥、构建脚本、回归测试和许可证。要获取安装应用本身的对应代码，请查看该应用的 `apps-` 标签。源码 ZIP 不包含 Git 历史。其中不含未修改的设备固件、外部基线、私钥或编译器。若要自行编译，请按[构建指南](FIRMWARE.md)准备有权使用的输入。

## 数据和信任边界

- 同一次启动中，应用和固件库的自动检查共用一次公开发布列表查询。两个通道仍分别下载并验证各自的签名清单。断网时可以继续使用当前库，恢复联网后手动检查会重新查询。若服务暂时限流，请稍后再试。
- [内置固定记录](../studio/firmware_library.json)分别绑定整包、完整清单和源码 ZIP。打包时会核对 `fw-` 版本标签的校验表、全部文件、源码发行记录、设备定义、容器、摘要和配对探针。仅从明确指定的已发布增强成品生成安装资源。请按 [NOTICE](../NOTICE) 和 [LEGAL.md](../LEGAL.md) 核对许可范围。项目源码的 GPL 许可不授予第三方内容权利。发布记录和哈希用于追溯来源，无法证明制造商授权。
- 客户端从最近 30 条公开发布中识别 `library-<固件版本>`，忽略草稿与预发布。它从固定仓库拼接 HTTPS 地址，沿用应用更新器的主机限制和现有签名身份。私钥留在签发环境。签名覆盖独立前缀 `LumaFlash firmware library v1`、一个换行和清单的原始字节。应用清单不能代替固件库清单。
- `LumaFlash-library.json` 绑定数据引擎版本、目标版本、目标清单摘要，以及以旧清单 SHA-256 为键的各增量包长度和摘要。优先从当前库更新，跨版可从内置库直接更新。没有匹配基线时提示升级应用。更改协议解释或配对算法时，须提高两端的引擎版本并先发完整应用。
- 每个 ZIP 只含 `manifest.json` 和变化的目标。若仅更正配对记录，ZIP 中只有清单，应用复用原镜像并验证新记录。能使用稀疏差分时采用 `edits/<id>.lfp`，否则传输该目标的成品 `edits/<id>.fw`。联动版的标识追加 `-linked`。不通过此通道安装脚本或执行远端代码。应用先核对签名、版本、硬件和成员，再重建并验证全部目标。
- 缓存以内容摘要命名。桌面按数据引擎版本和内置清单摘要分目录保存，当前使用固件缓存下的 `libraries-v1`。内置库变化时从新库开始检查更新，旧应用仍可使用自己的缓存，不能覆盖或清理新应用的更新。Android 使用私有非备份目录。刷写期间只可准备更新。切换时原子替换签名记录，保留上一版，桌面另保护其他进程仍在使用的旧数据。回退库只影响之后准备的文件，不能恢复已写入的设备。

## 构建离线应用

使用完整历史及对应的 `fw-` 标签，在仓库根目录准备 CPython 3.12、`requirements.txt` 及各平台应用构建依赖。下列第一条命令只下载两个已固定摘要的公开附件。也可自行将它们放到被忽略的 `changes/` 目录并去掉 `--download`。未提供资源的普通开发构建仍保留在线选择和本地导入。

```sh
python scripts/package_firmware_library.py prepare --download
python scripts/build_flasher_exe.py --offline-library
python tests/check_packaged_updates.py
(cd android_flasher && gradle --offline -PofflineLibrary :app:testDebugUnitTest :app:testReleaseUnitTest :app:assembleRelease)
```

更新内置版本时，先用 `python scripts/package_firmware_library.py pin --current <完整公开ZIP>` 在本机核对并打印候选记录。单独审查版本来源、源码、许可和配套兼容包。将固定记录和对应的旧版差分包常量同步提交，仅在完成验证后打包。应用版本按[正式签发步骤](APP_UPDATES.md)递增，首次交付离线库需要完整安装包。

## 发行增量数据

完整固件的来源仍由[原发布流程](PUBLIC_RELEASE.md)管理。每次新固件发布后，在受信发布机取得新版本、上一版以及仍支持的各内置版本整包和对应标签。下列示例用两次公开发布演示本机构建。输出目录须为新目录。多条基线可重复传入 `--base`，每个旧清单只需一份。

```sh
PREVIOUS=changes/LumaFlash-Firmware-26.12.28.zip
CURRENT=changes/LumaFlash-Firmware-26.12.28.1.zip
python scripts/package_firmware_library.py build --current "$CURRENT" --base "$PREVIOUS" --folder .artifacts/trial
python tests/check_firmware_library.py "$PREVIOUS" .local/library-test --current "$CURRENT"
export LUMAFLASH_LIBRARY_TEST="$PWD/.local/library-test"
(cd android_flasher && gradle --offline -PofflineLibrary :app:testDebugUnitTest :app:testReleaseUnitTest)
```

上面的跨端测试生成一次性证书，不会生成可供正式客户端信任的更新。正式签发只在已获授权的发布环境进行，沿用应用签名密钥库和口令管理方式。不得将口令、私钥、测试证书或原始输入放进发布目录。

硬件集合发生变化时，先发行包含全部新目标的完整应用。首次扩容不能把旧库当作新库的增量基线。执行 `python tests/check_firmware_library.py --download-history .local/rotation-test` 可补齐两份固定摘要的历史整包，先回放兼容的 49 份镜像更新，再用当前安装包的内置库打开同一缓存。将 `LUMAFLASH_LIBRARY_TEST` 指向该输出目录可在 Android 重放这两步。测试会检查旧数据不会覆盖新库，且所有内置镜像仍能离线改配对 KEY。后续增量应选择硬件集合和处理逻辑都兼容的基线。

```sh
python scripts/package_firmware_library.py sign --current "$CURRENT" --base "$PREVIOUS" \
  --folder "$RELEASE_DIR" --keystore "$KEYSTORE" --alias "$ALIAS"
python scripts/package_firmware_library.py verify --current "$CURRENT" --base "$PREVIOUS" --folder "$RELEASE_DIR"
```

在新建的 `library-<目标版本>` 发布草稿中放入签名清单及其全部增量 ZIP。复核下载回来的文件后再公开，保留原 `fw-`、`v`、`apps-` 版本和附件，不改变应用的最新版本入口。若有错误，请发更高版本修正。
