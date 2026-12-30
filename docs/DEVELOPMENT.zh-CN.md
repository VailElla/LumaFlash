# LumaFlash 开发指南

[返回中文主页](../README.md) · [文档目录](README.md)

LumaFlash 是独立维护的闪光灯、引闪器与接收器固件工具集。项目从受测源码 `54b1a7d` 开始，保留型号适配、Studio、命令行、移动端引擎、模拟器和硬件接口。来源与贡献者见 [NOTICE](../NOTICE) 和 [历史技术参考](../REFERENCE.md#credits)。

待讨论的设计见[应用内匿名 Bug 反馈方案](proposals/ANONYMOUS-FEEDBACK.md)。该功能尚未上线。

## 本地构建

第一次使用请先按[离线构建与版本管理](../docs/FIRMWARE.md)准备工具链和本地输入。只检查源码可直接运行 `python -m unittest discover -s tests -v`。

每个版本按注册表为每个目标生成一份通用固件。桌面、命令行与 Android 的生成引擎使用相同的输入和选项做离线核对。通用版采用已有自测配对值 `D789`，同一版本的测试和下载使用相同文件。自定义配对设置请用独立的 [命令行](../keypatch/README.md) 构建。

```sh
python scripts/firmware_release.py inputs --list
python scripts/firmware_release.py inputs
python scripts/firmware_release.py build local-01
python scripts/firmware_release.py verify local-01
```

构建使用已提交的源码和本地提供的输入。成功后打开 `.artifacts/firmware/index.html`，按机型、卡口、升级协议、基版或底包名筛选。每个版本可下载单个文件、全系 ZIP、构建清单和 SHA-256 校验文件。保留本机版本目录即可回看历史。离线生成和校验不会连接设备。

- 输入文件放在 `.local/inputs/` 下，保留 `inputs --list` 所列相对路径。可用 `--inputs` 指定其他根目录。
- 用 CPython 3.12 和 `requirements-firmware.txt` 准备独立环境。完整离线验证还使用 Arm GCC 14.2.1、Zig 0.16.0、Keystone 0.9.2、宿主 C 编译器、ESP 交叉编译器及 Node.js。
- `main` 保存源码、配置、技术文档与测试。设备底包、外部基线、工具二进制、本地规则、个人配置和构建产物均不进入源码历史。应用和设备固件在[统一发布页](https://github.com/VailElla/LumaFlash/releases/latest)按同一版本交付。完整镜像和需匹配底包的兼容差分包见[发布说明](PUBLIC_RELEASE.md)。
- 请先阅读[刷写注意事项](../DISCLAIMER.md)，核对设备版本和底包摘要。

## 应用图标和界面插图

<img src="../studio/static/favicon.svg" height="86" alt="浅色"> <img src="../studio/static/favicon-dark.svg" height="86" alt="深色"> <img src="../studio/static/favicon-mono.svg" height="86" alt="单色">

Gemini Neon R4 的[浅色](../studio/static/favicon.svg)、[深色](../studio/static/favicon-dark.svg)和[单色](../studio/static/favicon-mono.svg)母版共用光环和闪电轮廓。保留 1024 × 1024 画布、`tile`、`outer-rim`、`optical-ring`、`flash-impulse` 和渐变 ID。两个 Android 客户端共用同一图案，以应用名称区分。Studio 侧栏使用 [lights.svg](../studio/static/lights.svg)，设备卡片由 [surface.js](../studio/static/surface.js) 按系列绘制。

在装好 `requirements.txt` 的虚拟环境中运行以下命令。仅在修改母版后使用第一条同步 Android 矢量图和独立 HTML 页面。

```sh
python studio/artwork.py --write
python studio/artwork.py --check
python studio/artwork.py --export .artifacts/icons
python -m unittest discover -s tests -p test_artwork.py -v
```

| 入口 | 输出和检查 |
| --- | --- |
| macOS | 在 Mac 上导出 16、32、128、256、512 pt 的 1× 和 2× 图及 ICNS。Xcode 26 及以上通过 Icon Composer 格式将三种外观编译到 `Assets.car`，系统负责裁剪和着色。旧版 Xcode 编译浅色目录，仅安装命令行工具时使用 ICNS。 |
| Windows 和 Linux | ICO 内含从 16 到 256 px 的 15 个独立画框。Linux 可使用导出的 `LumaFlash.svg` 作为桌面快捷方式图标。 |
| Android | 两个客户端最低支持 API 26。普通和圆形入口共用自适应图层，`drawable-night` 提供深色资源。Android 13 及以上支持主题图标的启动器可为透明背景的 `<monochrome>` 层着色。通知小图标单独导出。检查圆形、圆角矩形和主题着色，确保图案保留在 66 dp 安全区内。 |
| Studio 和离线页面 | Studio 标识和 SVG 页签图标跟随界面外观，强制颜色模式使用单色母版。另有四尺寸 ICO、192 和 512 px PNG，主屏幕使用不透明的 180 px PNG。打包时预先生成位图。三种独立模拟器和本地固件目录内嵌简化矢量图。 |

打开 `.artifacts/icons/preview.png`，按原始比例核对明暗背景上的 ICO 各帧和两个主屏幕图标。导出物只在本机保留。发布桌面图标改动需要完整应用包，单独更新 Studio 不会替换已安装应用的图标。

## 跨系列功能模块横向复用审计

机内 TCM 统一由 `devices/shared/tcm.h` 管理最终测光、主闪提交、功率归档、补偿核对、读取消费和手动锁定。`keypatch/tcm.py` 绑定主闪、卡口参数与表，标定来自 `ttl_meter` 和生成的 `scene_fields.h`。X3、X3 Pro 与第一代 XPro 共用同一段从 C 编译的线性换算指令。X3 两代面板直接调用从公共层编译的档位量化指令。第一代 XPro 的标准测光先用公共层生成表索引，再读取各卡口原生标定表。原生查表、组记录布局、后帘计时、寄存器保存和显示单位由板级适配。主闪提交先检查组掩码，再访问该组的模式和补偿。逐组转换在核对当前设置时消费读数，恢复旧设置不会复活已经取过的值。禁止在设备目录或生成器内另写转换公式。改动后执行 `python scripts/check_feature_reuse.py`、`python tests/test_feature_reuse.py` 和 `python keypatch/verify_native_tcm.py -v`，再回放对应系列的旧入口。

新增型号、开关或协议前，从 `devices.DEVICE_IDS` 和 `feature_catalog` 列出同功能的所有系列，包含默认关闭、原生面板、历史槽位和仅下行机型。沿设备文件、局部导入、系列生成器、嵌套头文件、重建脚本及生成物，追到机内入口、Studio、Android 和独立回放。禁止从相邻机型复制公共协议、测光换算或档位表再改常量。

| 功能 | 公共规则归属 | 按板保留并验证 |
| --- | --- | --- |
| 线性测光、转换与收发 | `x3_meter` 管原始热靴读数、补偿和遥测，`ttl_meter` 管修正后的 B9 标定、TCM 三分档和开关初态，`scene_fields.h` 投影到 Gr、非 Gr 与 XPro II 面板，`native_ttl_rx` 管帧序、掩码和临时借用，`radio_settings` 管有效偏好 | 注册卡口、同步、输入阶段、是否含补偿及偏好位。回放先后顺序、跨组、广播、手动、切换、冷启动、坏记录和复位 |
| Pro II 频闪 | `families/proii_multi` 在组址过滤后记录模式、功率、次数和频率，定向 ONE 仅可沿用完整准备的功率 | AD200 复用图标迁移空位和原有去重入口，AD300、AD400、AD600 由 `proii_round` 过滤主闪。双射频回放缺字段、连续准备及恢复 |
| 运行期 USB | `hid_protocol`、`devices/shared/runtime_hid.h` 与 `hid_dispatch.h` 管报告、命令和分发。测试样本见 `tests/vectors/usb_pong.csv` | PMA、OTG、AVR 与原生 OUT 各保留端点、忙态和时序。分别测开关、非法包与重连。PONG 的标志在版本前，不能据此认定能回传事件 |
| 功率、组址、快照 | `radio_values`、`ttl_groups`、`families/{hss_curve,x3_slider,shoot_plan}`、`devices/shared/manual_*.h` | 定时器、舍入、负载极性、行偏移、脏行和 Multi。检查三分档、关闭、超额、广播和未绑定 |
| 灯光、面板、场景 | `families/lighting`、`devices/shared/{scene_fields,it32_slider,touch_steps,lamp_sequence}.h` | 紧凑面板亮度下限、色温哨兵、旧槽迁移、日志和整库提交。保留各板槽数与独立入口 |
| 射频与指令 | `families/ad_radio`、`families/cm0_flash`、`thumb_encoding` | 地址、容量、挂钩原字节、寄存器约定及回退路径 |

从仓库根目录执行 `python scripts/check_feature_reuse.py`。常规测试中的 `tests/test_feature_reuse.py` 同步核对直接依赖、关键调用、收发与 USB 导入路径、跨文件同体函数（任一实现跨度至少六行、去文档串后至少两条语句）、生成内容、原生测光调用和重建清单。修改协议后运行 `python scripts/generate_radio_contract.py` 并按受影响的 `rebuild.py` 重建。新增消费者须同步更新 `OWNERS`、`SHARED_HEADERS` 和回放。仅逐函数登记确需独立的参考实现。

审查人还须横读改名、改写分支和跨语言的同义代码。静态导入不能证明运行时可达。PR 逐项列出规则来源、适配差异及依据、实际入口、独立样本与跳过项。纯重构在同一底包、密钥和选项上逐字节比对全部默认镜像、解包后的差分与核心变体，另跑模拟行为测试。出现差异时定位到目标、偏移和生成步骤，说明原因并重新回归。

## 按变更范围验证

[范围判定](../scripts/ci_scope.py)比较 PR 合并结果与其基线，主线推送则比较推送前后的完整目录树。重命名同时检查旧路径和新路径，混合变更取并集。没有可靠基线或手动运行时，所选工作流执行完整检查。所有推送和 PR 保留独立的全历史 Source audit。

| 变更 | 自动检查 |
| --- | --- |
| 仅 Markdown，包括各语言首页、Android 说明和桌面下载指南 | 校验范围规则，用 GitHub 的正式发布记录核对文档中的标签和附件，不下载二进制文件。操作清单 `MODEL-WORKFLOWS.md` 另跑源码回归，打包资源目录中的 Markdown 按代码处理。 |
| 应用或共用运行代码、打包脚本、更新测试 | 源码回归，PR 上打包 Linux 和 Windows，验证临时签名更新及 Android 模拟器升级。macOS 在本机单独验证。 |
| 固件输入、版本记录、生成与发布脚本或相关客户端路径 | 源码回归，受信任务全量重建和回放。与应用共用的输入也触发应用检查。 |

在干净提交上用 `python scripts/ci_scope.py --event push --base "$(git merge-base origin/main HEAD)"` 预览，用 `python scripts/check_downloads.py` 核对当前提交的链接。变更判定规则时，运行 `python -m unittest discover -s tests -p test_ci_scope.py -v`。正式发行仍须按[应用](APP_UPDATES.md)与[固件](FIRMWARE.md)说明完成全套检查、独立审查和发布审批。

### macOS 本机验证

GitHub Actions 的 PR 和手动运行均不调度或等待 Mac。请在本机 Mac 上审阅待测提交，使用完整 Git 历史和对应的发布标签，准备 Node.js、JDK 17 或更高版本，在仓库根目录运行以下命令。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt "pyinstaller>=6.10,<7"
sh scripts/check_macos.sh
```

脚本检查两份更新脚本的语法，运行应用和固件库更新测试，联网下载并校验固定版本的离线库，用 `--offline-library` 打包，最后使用临时证书验包并离线启动。将提交号、macOS 版本、架构、结果和跳过项写入 PR。正式签名仍需发布审批。

仅在[应用公开后](APP_UPDATES.md#复核已公开的完整应用)，按[发布后回放](UNIFIED_RELEASE.md#发布后与历史回放)指定标签和提交，进入生成的回放目录复核正式包。将 `PREVIOUS_VERSION` 设为上版应用版本号（四位年份）。完整升级在当前应用仍为最新版时运行第一条。增量发布后将 `LIBRARY_VERSION` 设为最新兼容库签名清单中的版本号，运行第二条。

```sh
python tests/check_packaged_updates.py --published "${PREVIOUS_VERSION:?}"
LUMAFLASH_TEST_PUBLISHED_LIBRARY="${LIBRARY_VERSION:?}" python tests/check_packaged_updates.py --published "${PREVIOUS_VERSION:?}"
```

### 局域网补充验证

仅在已授权的电脑上验证已审查并合入主线的固定提交。通过已核验主机身份的连接传送 `git archive --format=tar <完整提交号>` 的结果，核对两端 SHA-256 后解到新的临时目录。Windows 可用 `python -m tarfile -e source.tar work` 保留中文文件名。不要转发凭据、复制工作树、底包或签名材料，也不要将个人电脑注册为接收 PR 的运行器。

在目标机使用独立的 CPython 3.12 虚拟环境和 JDK 17 或更高版本，从解包目录依次运行以下命令。记录提交号、平台、测试结果和跳过项，随后清理临时目录。临时证书验包仅作补充，不替代托管检查或正式签名。

```sh
python -m pip install -r requirements.txt "pyinstaller>=6.10,<7"
python -m unittest discover -s tests -p test_app_updates.py -v
python -m unittest discover -s tests -p test_library_updates.py -v
python scripts/build_flasher_exe.py
python tests/check_packaged_updates.py
```

以上源码归档可验证普通开发包。验证内置离线库的发行包还需完整 Git 历史和对应的发布标签。托管工作流按[离线应用构建步骤](OFFLINE_LIBRARY.md#构建离线应用)核对固定版本、使用 `--offline-library` 打包并离线验包。仅仓库所有者在主线手动运行 Unified release 并选中 `windows_asset` 时，才会将通过检查的 Windows 程序、未签名 APK 和固件汇总为[交接包](UNIFIED_RELEASE.md#从受审主线交接到本机-mac)，保留七天，供本机验收和获授权后的签名。

## Windows 多设备模拟验收

用标准 CPython 3.12 环境运行 `python scripts/build_flasher_exe.py`。单文件桌面版随附同一环境的 CPython 主程序和依赖。绑定本地固件后，主程序只把本次机位、接收设备和已核验的镜像数据通过管道交给独立进程。子进程复核文件，执行一次模拟后退出。未绑定文件时直接使用协议模型。

发布前请用打包后的 EXE 验证。选择一台主控及至少两盏灯，各自绑定匹配的原版或随附更新包制作的增强版，分组设为不同功率再试闪。逐台核对执行方式、文件摘要、收信和关组结果。仅出现协议模拟或回退提示时，不能计作固件执行通过。子进程失败或超时时，界面应保留绑定并显示回退状态，用户仍可继续操作。

## 版本与配置

用 `python scripts/feature_matrix.py > .local/features.csv` 导出逐版功能表。每个目标列出 42 个功能码，迁移判定、构建依赖、机内入口和待核项目分栏显示。设备登记以后还要核对底包及部件摘要，才能使用该版本的菜单与存储声明。

按目标 ID 查看[全型号操作与输出回归](MODEL-WORKFLOWS.md)及[逐型号清单](model-workflows.csv)，可以区分 Studio 操作、固件接收槽、数字门控和回放的覆盖边界。

Studio 和 Android 在设备增强选项中提供“预览与保存”“导入配置”和“恢复默认”。命令行的 `preview`、`patch` 和 `verify` 可使用相同的构建配置文件。详见[配置与升级兼容](../docs/FEATURES.md#保存与导入构建配置)和[公共基础维护说明](../docs/FOUNDATIONS.md)。

## 工程导航

| 位置 | 内容 |
| --- | --- |
| [设备声明](../keypatch/devices) | 型号、板型、输入摘要、构建与验证接口 |
| [嵌入代码源码](../devices) | C、汇编、链接布局与重建入口 |
| [触发与曝光](../docs/SHOOT.md) | 单触点、分体热靴、群拍、同步、测光与 TTL 转手动 |
| [功能目录](../docs/FEATURES.md) | 功能声明、配置和跨端约定 |
| [构建工具](../scripts/firmware) | 源码重建、逐版核对、离线测试、打包和下载目录 |
| [Studio](../studio/README.md) | 继承的本地工作台与模拟功能 |
| [技术参考](../REFERENCE.md) | 受测版的设备说明、操作与历史记录 |

项目源码依 [GPL-3.0-or-later](../LICENSE) 提供。第三方固件、字体、工具与商标各自保留其权利。详见 [许可范围与联系渠道](../LEGAL.md)。
