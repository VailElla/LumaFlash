# LumaFlash 应用更新

当前[统一发布页](https://github.com/VailElla/LumaFlash/releases/tag/release-2026.12.29.4)同时提供安装包、固件和校验文件。使用 2026.12.28.6 或更早客户端时，先安装桥接版，重新打开应用后再检查更新。旧应用没有更新入口或未收到提示时，可直接安装最新版。

[桥接版 2026.12.29.3](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.29.3) · [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-Windows-x64.exe) · [macOS Apple 芯片](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-macOS-arm64.dmg) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-Android.apk)

**离线固件库** 有独立的版本、签名和切换流程。安装[正式应用](USAGE.zh-CN.md#install)后就能使用[内置库](OFFLINE_LIBRARY.md)。维护者构建安装包或更换内置版本时才需要[准备离线资源](OFFLINE_LIBRARY.md#构建离线应用)。单独更新固件或配对记录不需要重新安装应用。

首次需要安装包含此功能的桌面版或签名 Android 刷写器。旧客户端无法自行获得更新功能。已安装的版本可以离线使用。启动时会联系 GitHub 查找新版，并在后台下载适用的包，可能产生网络流量。应用更新不会启动 USB 扫描、连接设备或写入固件。

| 客户端 | 有新版时 |
| --- | --- |
| macOS、Windows 和 Linux 打包应用 | 点首页 **应用更新** 可查看状态或重试。若只需更新 Studio 界面，点 **刷新界面** 即可生效，当前未保存的页面选择会清除。设备操作进行中请稍候。 |
| 桌面完整版本 | 看到 **新版已就绪** 后，等设备操作结束，正常退出并从原图标打开。新版使用独立目录，原应用和数据保留。不会强制结束正在运行的进程。 |
| Android 独立刷写器 | 点 **新版已就绪**，按系统提示确认覆盖安装。系统要求授权时，只为 LumaFlash 打开安装权限，再返回点一次。受管理设备应遵守管理员规定。调试版不自动更新。 |
| 源码、命令行和其他客户端 | 源码工作树与 `--cli` 不参与应用更新。Linux 用户可以从源码运行，或在本机生成单文件应用。某平台能否获取完整升级取决于该次发布提供的架构和安装包。 |

应用只检查 [LumaFlash 正式发布](https://github.com/VailElla/LumaFlash/releases)中最近 30 条记录里的统一标签，迁移期间兼容历史应用标签。跳过草稿、预发布和没有签名清单的旧包。固件分支、旧更新服务、设备配对 KEY 和用户填写的固件地址均不参与此过程。应用版本按日历日期和同日修订号比较，兼容四位、两位年份。

## 失败时

断网、签名无效或文件不完整时可以继续使用原版。重新打开或点 **检查更新** 重试。每次从缓存启动都重新验签并核对包。启动器等待新版窗口首次响应，若新版在就绪前退出，会尝试上一份仍适用的已验证版本，再回退到原应用。不会为切换版本强行终止进程。

无法启动时，可从原始可执行文件加 `--no-update` 参数临时跳过应用更新。macOS 可使用 `open -n -a LumaFlash --args --no-update`。请在所有刷写结束且所有窗口关闭后处理缓存问题。

应用缓存与固件分开存放，按平台隔离在下列位置。

- macOS 使用 `~/Library/Application Support/LumaFlash/app-updates-v1`。
- Windows 使用 `%LOCALAPPDATA%\LumaFlash\app-updates-v1`。
- Linux 使用 `~/.local/share/LumaFlash/app-updates-v1`。
- Android 仅暂存在应用私有缓存的 `app-updates/`。系统安装界面取得所选 APK 的临时只读权限。

## 发布者操作

在同一份受审源码上构建。桌面、Android 和固件共用 `scripts/firmware/release.json` 的日期与修订号。应用补齐四位年份，Android 版本代码由同一日期和三位修订序号生成。用已有发布签名为 APK 签名并通过 `apksigner verify --print-certs` 验证。核对各平台实包与版本。请保留现有软件许可、系统安全检查及发布审批。

1. 在各桌面系统使用 CPython 3.12 安装 `requirements.txt` 和 PyInstaller 6.10 或更高的 6.x 版本，执行 `python scripts/build_flasher_exe.py`。可用 `python tests/check_packaged_updates.py` 以临时证书测试本机包。测试不使用正式签名凭据。
2. 将可更新的成品按下表命名，汇集到一个新发布目录。可另放供首次安装的 DMG、校验清单和发行说明。未提供的平台不会收到该完整包。
3. 使用 JDK 17 或更高版本，在受信发布机上运行下方命令。签名程序使用独立 Android 刷写器已有的 RSA 签名证书，交互读取密钥库口令。隔离构建环境可通过 `LUMAFLASH_STORE_PASSWORD` 传入，私钥口令不同才需要 `LUMAFLASH_KEY_PASSWORD`。不得在命令参数、代码、日志或发布目录中放置密钥或口令。
4. 核对 DMG、签名 ZIP、EXE、APK、许可说明和应用校验表，按[统一发布流程](UNIFIED_RELEASE.md)与完整固件及差分包共同组装。只有获准的发布者才可公开已回读的唯一草稿。
5. 同步[中文首页](../README.md)和[各语言首页](readme/)的下载链接。用下方命令列出引用并检查链接一致性。首页直链与校验值固定到同一已发布标签。新源码版本尚未发布时，请保留上一版可下载的链接。

```sh
gh release view -R VailElla/LumaFlash --json tagName,url
git grep -nE '/releases/(tag|download)/(release-|apps-|fw-|v[0-9])' -- '*.md'
python -m unittest discover -s tests -p test_download_links.py -v
```

首页文件为 `README.md` 和 `docs/readme/README.*.md`。应用下载入口还包括[使用指南](USAGE.zh-CN.md)、[发布说明](PUBLIC_RELEASE.md)、[桌面刷写器](../flasher/ONLINE.md)和 [Android 刷写器](../android_flasher/README.md)。独立 `firmware` 分支的目录页由发布工具生成。

| 目标 | 文件名 |
| --- | --- |
| macOS | `LumaFlash-<版本>-macOS-arm64.zip` 或 `LumaFlash-<版本>-macOS-x86_64.zip` |
| Windows | `LumaFlash-<版本>-Windows-x64.exe` |
| Linux | `LumaFlash-<版本>-Linux-x64` 或 `LumaFlash-<版本>-Linux-arm64` |
| Android | `LumaFlash-<版本>-Android.apk` |
| 可选 Studio 界面 | `LumaFlash-<版本>-Studio.zip`，由 `--studio` 生成 |

```sh
python scripts/package_app_updates.py sign "$VERSION" "$RELEASE_DIR" --studio \
  --keystore "$KEYSTORE" --alias "$ALIAS"
python scripts/package_app_updates.py verify "$VERSION" "$RELEASE_DIR"
```

**何时带上 `--studio`**　当版本可以通过替换界面文件交付时使用。客户端仅在后端、模拟器、设备代码、构建脚本与依赖声明等源码指纹相同时才选用界面包。界面包必须完整匹配静态文件允许列表，验证后从内存提供，不能安装 Python、动态库或固件。指纹不覆盖外部构建环境和实际安装的依赖版本。若仅升级运行库、工具链或其他外部组件，或本次必须更换整套应用，请省略 `--studio`，让客户端取完整包。

### 复核已公开的完整应用

可在 **Unified release** 工作流中手动选择本次应用标签，在 `published_from` 填入上一个已公开的应用版本号，只填四位年份的版本号。默认留空时，应用更新与 Android 安装流程使用一次性测试证书。

仅填入上版应用版本号时，Windows 会在独立目录启动上版正式程序，从应用内检查和下载当前最新的完整应用。macOS 的打包、完整升级和增量验证均按[本机验证步骤](DEVELOPMENT.zh-CN.md#macos-本机验证)在 Mac 上执行。测试核对新旧签名记录，再离线启动新版，逐项选机、设置 KEY 并演练。请在完整应用仍为最新版时执行。

Android 会核对两版正式 APK 的签名清单、文件摘要、包名、证书和版本代码，通过 GitHub 托管的临时模拟器执行系统覆盖安装，再进入飞行模式，清除模拟器内的应用数据，重新选机、设置 KEY 并演练。此模式不签发或上传任何附件，也不连接实体设备。发布前仍应保留默认检查对应用内更新提示和系统确认流程的覆盖。

增量发布后，可同时填写 `published_library`，使用该应用当前能获取的最新兼容固件库版本号，只填两位年份的固件版本号。此时桌面直接启动所选应用标签的正式程序。三端从正式应用下载签名增量，重启后离线启用，并与签名清单绑定的目标摘要核对。远端服务限流时请等配额恢复再复验。首次发布完整应用而没有适用增量时留空。

## 信任与回退边界

桌面固化已发布 APK 签名公钥的 SHA-256 指纹，Android 从当前已安装应用提取公钥。双方验证带协议前缀的清单原始字节，再核对标签、平台、长度和 SHA-256。下载地址由客户端组合，跳转仅允许 GitHub 发布主机的 HTTPS 地址。GitHub 的文件摘要仅能辅助核对来源，无法代替签名。证书变更需要另外规划受信升级，不能用网络返回的新公钥覆盖本地信任。

macOS 还逐项核对应用包、相对链接、应用标识、版本和本地代码签名。这不提供 Apple 公证或 Windows 发布者签名。Android 在请求系统安装前再次验证文件、包名、完整签名证书、版本名及递增的版本号。安装由系统和用户决定。

发布方应保持同一版本内容不变。出现问题请以更高的版本号发布修复。撤回 GitHub 上的资源不能远程删除已经验证并缓存在用户本机的更新。
