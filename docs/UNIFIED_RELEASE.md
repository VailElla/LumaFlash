# 统一发布：迁移与验收

状态：本地契约和客户端适配验证。当前正式发布仍沿用现有渠道。

## 签名附件清单与老版入口

发布前先固定两个版本：单独交付一次的 `apps-<B>` 是桥接应用版本；后续 `release-<V>` 是严格更新的统一版本。同一统一页应用名称用完整 `<V>`，固件与库仍使用兼容的两位年份 `<F>`。**目前 `<B>` 尚无真实已验收的桥接包，统一发布保持阻塞。**

| 阶段 | 必须核对的附件和证明 |
| --- | --- |
| 老客户端能发现的 `apps-<B>` | `LumaFlash-updates.json`（沿用受信公钥及签名，绑定下列 3 个更新载荷的大小与 SHA-256）；`LumaFlash-<B>-Windows-x64.exe`；`LumaFlash-<B>-macOS-arm64.zip`（签名应用完整且可解包）；`LumaFlash-<B>-Android.apk`（原应用 ID、同原 APK 证书、更高版本码）；另附已核对的 `LumaFlash-<B>-macOS-arm64.dmg` 供手动安装、`SHA256SUMS`、`NOTICES.txt`。每个包都由同一确切桥接源码构建，且绑定当次收据。 |
| 统一 `release-<V>` 应用部分 | `LumaFlash-updates.json`，`LumaFlash-<V>-Windows-x64.exe`，`LumaFlash-<V>-macOS-arm64.dmg`，`LumaFlash-<V>-macOS-arm64.zip`，`LumaFlash-<V>-Android.apk`，`App-SHA256SUMS`，`NOTICES.txt`。若既有签名清单列出 Studio／Linux／Intel Mac，则同时附上对应成品并核验，不把缺少的包标成支持。 |
| 完整固件部分 | `LumaFlash-firmware.json`，`Firmware-SHA256SUMS`，`LumaFlash-Firmware-<F>.zip`，以及同名 `-receivers`、`-speedlights`、`-strobes`、`-triggers` 四个分类 ZIP。必须保留原有机型、分类、校验与适用性核对。 |
| 差分部分 | `LumaFlash-patches.json`，`Patches-SHA256SUMS`，`LumaFlash-<F>.zip`，`LumaFlash-<F>.zip.sha256`。用原始验证器核对同版且同一源码的完整与差分，ZIP 内文件名和清单保持原样。 |
| 离线库部分（声明时必全） | 签名 `LumaFlash-library.json` 及其全部同版 `LumaFlash-Library-<F>-<基线清单摘要>.zip`，逐项核对摘要、大小与安装基线；没有当次库增量就保留历史路径，不混入另一个版本。 |
| 唯一资产收件与发布检查 | `LumaFlash-release.json`、`SHA256SUMS`；CI 产物的运行编号、角色、源码、大小与 SHA-256 全部一致，暂存目录和线上候选资产集逐字节相同。18 个基础成品及 2 个总索引/校验附件，库或额外平台按实际验证结果加计。主线/版本一旦推进需重新检查；闭环前保持发布关闭。 |

手动桥接入口使用第一方固定发布页 `https://github.com/VailElla/LumaFlash/releases/tag/apps-<B>`，而不是 `releases/latest`。在最终统一页和使用指南同时给出平台直接下载：

- Windows：`https://github.com/VailElla/LumaFlash/releases/download/apps-<B>/LumaFlash-<B>-Windows-x64.exe`
- macOS：`https://github.com/VailElla/LumaFlash/releases/download/apps-<B>/LumaFlash-<B>-macOS-arm64.dmg`
- Android：`https://github.com/VailElla/LumaFlash/releases/download/apps-<B>/LumaFlash-<B>-Android.apk`

自动更新的 macOS 使用同一标签下经签名清单认证的 `-macOS-arm64.zip`，DMG 只作手动安装。`2026.12.28.3` 和 `2026.12.28.1` 无这个自动更新路径，先手动装 `<B>`；支持更新但已错过发布列表前 30 条的旧版也走固定页。预先用真实的三端旧包（以及无更新器版的手动入口）验收 `<B>`，再验收 `<B>` 到更新的统一候选；旧 `fw-*`、`v*`、`library-*` 的历史文件和最后一个可用固件目录应保留。文档中的占位版本只描述待验证的目标，历史 `.5` 不能填作真实桥接。

## 单页组装规则

组装保留 ZIP 内原名、清单与校验。发布页外层的清单分名，外层校验表同步改名。差分校验表里的 `patches/` 行用于解包后的文件；发布页总校验表直接核对外层资产。现有签名验证、底包检查与设备选择仍由各自读取器执行。

## 向前兼容的顺序

1. 在现有应用入口交付最后一版桥接客户端。桌面和 Android 均验证已发布旧包可收到桥接；对只使用离线库的用户保留现有离线能力。保留旧应用和固件目录的下载、回退路径。
2. 将识别新标签、直接检查同页清单和下载校验接入所有默认入口。桌面应用和签名固件库、Android 两路更新已有本地适配。已有试验注入可从同页 ZIP 读取完整固件与差分，并提供只读的命令行试验。正式默认入口切换仍待下一阶段。保留用户明确设置的源地址。旧客户端使用的固件分支清单保留在最后一组有历史配对差分标签的版本，新默认清单走统一发布。也应继续从现有旧版下载页提供手动获取桥接版的指引，验证远期无桥接客户端的手动升级。
3. 在固定的最新受审源码上并行生成应用、完整固件、兼容差分与可用库增量。有新提交则重做对应版本提案和验收。组装前以及最终公开前再次核对主线提交。由一个发布入口处理所有产物，核对线上草稿资产与本地目录一致后才一次公开；不由各构建任务分别发布。历史标签保持原位。
4. 按 Windows、macOS、Android 的实际安装与更新路径验证桥接到统一版；逐一测试 Studio／CLI 固件目录、手动源、断网旧缓存、库增量和所有下载。确认统一版本只有一条公开发布后更新首页和维护指南。

## 本地验收入口

```sh
python -m unittest discover -s tests -p test_unified_release_workflow.py -v
python -m unittest discover -s tests -p test_release_readers.py -v
python scripts/unified_release_workflow.py --help
```

CLI 只生成本地候选目录，`scripts/stage_unified_release.py` 是它调用的内部组装库。示例 YAML 位于 `docs/examples/`，GitHub 不加载；只核对已有构建来源和产物，不内置签名或发布动作。同页读取使用主线上已审查的读取器，不随本演练改变默认渠道。

## 发布编排演练

`docs/examples/unified-release-dry-run.yml` 将一次演练拆成一个版本／主线检查、并行的 6 个附件任务（Windows、macOS、Android、应用清单、完整固件、兼容差分；有签名同版库增量时增加第 7 个），以及唯一的组装与判定任务。正式构建任务应按本次运行编号各交一份不可变的附件；演练只接收已经生成的原始附件和独立构建记录，不签名。每条通道核对同一版本、源码 SHA 和本次运行编号，并记录所有附件字节数与 SHA-256。完整固件的内部原始构建树随该通道交给组装者，用原验证器对照分类 ZIP 验证；构建树和收据本身不在公开附件列表。

同一版本的应用和完整／差分固件三部分必须齐全；一旦计划纳入离线库，签名清单承诺的全部同版基线包都要到齐。缺角色、混不同运行、重复或错版本的附件、原文件或暂存文件校验不符，均停止组装且不保留半套输出。主线在开始和组装时分别读回；未来正式发布仍需在公开之前再次确认主线、签名、线上草稿的精确附件集合和旧版桥接可达。示例只有读取权限，不含生产发布步骤。

| 迁移验收顺序 | 放行证据 |
| --- | --- |
| 保留旧版下载 | 历史标签和附件保留；旧客户端用到的固件分支清单固定在最后一个完整配套版本，不引向只有统一标签的新版本。 |
| 按原应用渠道交付唯一桥接版 | 把实现过新旧协议读取的 Windows、macOS、Android 版放在旧客户端识别的 `apps-*` 标签。由现有签名发布流程处理。 |
| 桥接可达 | 采集第一方原始第一页、平台桥接包及其签名清单，逐平台验证较旧客户端实际选中该标签、桥接版能读到下一次统一标签、手动入口与已验证包一致。已签名的历史普通版不算桥接；`apps-*` 掉出前 30 条时，已有旧版下载页的长期手动入口仍需可用。 |
| 一次组装、一次公开 | CI 各平台独立输出，唯一组装器核对全部收据、清单、签名和摘要，在同一版本的一个候选发布目录汇总；验证线上草稿与该目录同字节、且主线未变化，才由独立受审发布任务一次公开。后续正式版每个版本只有一个发布页。 |
| 真实升级复核 | 用已发布 Windows／macOS 包与 Android 旧安装包重放升级，核对跨版本下载、Studio／CLI 固件查询、库增量、手动源和断网缓存；记录旧版手动升级路径和确切结果。 |

在外置工作目录重放历史附件（输入根包含 `app/`、`full/assets/`、`full/tree/`、`patch/`；同版 `library/` 才启用 `--include-library`）：

```sh
python -m unittest discover -s tests -p test_unified_release_workflow.py -v
python scripts/unified_release_workflow.py run --provenance archive \
  --version 2026.12.28.6 --source "$FIRMWARE_SOURCE" --latest "$FIRMWARE_SOURCE" \
  --run local-archive --input "$ORIGINAL_ARTIFACTS" --output "$STAGED_DIRECTORY"
```

`archive` 只能报告可否复现同一目录的字节与原验证结果，始终返回 `blocked-no-verified-bridge`。`same-run` 还要求旧客户端回放材料，只有真正验收三平台桥接路径后，才可报告 `assembly-verified`；两种模式均固定 `published: false`。本地开发者准备的回放 JSON 无法替代由可信测试任务产出的证据；正式发布前需从已安装的旧客户端复核，现阶段仍需实现或接通这些产证任务。

## 三端桥接：只下载并验收的历史回放

正向回放分开验证两件事：

- 已发布 `2026.12.28.4` 对应的历史 Windows/macOS/Android 更新源码，从当时已经可见的 `apps-2026.12.28.5` 项目中选取正确平台包，并用原有签名、字节数和摘要校验成功暂存；统一标签同时出现时仍会选择旧标签。`2026.12.28.5` **是历史过渡输入，仅代表旧标签的真实格式，不是桥接兼容版**。
- 包含 #117 的候选源码，用历史 `2026.12.28.5` 作为版本起点，读取本地模拟的 `release-2026.12.28.6`，并从该页校验、暂存历史发行的真实三端包。三个客户端都拒绝篡改一个字节的下载；老源码在只看见统一标签的情况下三个都不会选中更新。三端走的是真实选择与校验代码，只有网络响应来自本地夹具。

Windows 和 macOS 用历史源码及候选源码的现有下载／暂存路径。已有 macOS 打包签名验证也照常执行；Windows 未启动 EXE。Android 用 `aapt` 读取真实 APK 安装身份，用 `apksigner verify --print-certs-pem` 提取已签名历史 APK 的公开证书，再跑两个确切 Kotlin 更新器的 JVM 回放。三份 APK 的应用 ID 和证书相同，版本码为 6 → 7 → 8；实际安装未执行。`2026.12.28.3` 和 `.1` 对应源码没有这套更新器，发布页也没有签名更新清单，必须给这些老版本长期保留手动桥接下载指引。带更新器的版本如果在前 30 条列表中看不到桥接，也需要相同的手动入口。

准备可重放的文件：保存真实 GitHub 发布列表第一页的 JSON；下载三端历史附件及相应签名清单；第三套放进之前验证过的同页夹具目录；另外准备旧源码和独立候选源码。对实际 APK 的验证只使用官方 Android SDK 的只读工具，不需要任何私钥。

```sh
python scripts/rehearse_client_bridge.py prepare \
  --versions 2026.12.28.4 2026.12.28.5 2026.12.28.6 \
  --index "$FIRST_PAGE_JSON" --old-assets "$APPS_28_4" \
  --historical-bridge-proxy "$APPS_28_5" --unified-assets "$STAGED_28_6" \
  --android-build-tools "$ANDROID_HOME/build-tools/34.0.0" --output "$FIXTURE"

python scripts/rehearse_client_bridge.py desktop --source "$OLD_SOURCE" \
  --index "$FIXTURE/historical-first-hop.json" --assets "$APPS_28_5" \
  --current 2026.12.28.4 --expected-version 2026.12.28.5 --tag apps-2026.12.28.5 \
  --output "$OLD_CACHE"

python scripts/rehearse_client_bridge.py desktop --source "$CANDIDATE_SOURCE" \
  --index "$FIXTURE/fixture-unified.json" --assets "$STAGED_28_6" \
  --current 2026.12.28.5 --expected-version 2026.12.28.6 --tag release-2026.12.28.6 \
  --output "$NEW_CACHE"
```

同一条 `desktop` 命令可带 `--expect-no-candidate`（旧源码注入 `fixture-unified-only.json`）或 `--corrupt`（候选源码验证同一个已签名索引，但回放输入改变一字节）。Android `docs/examples/ClientBridgeReplay.kt` 需分别与历史或当前 `AppUpdates.kt`（候选另含 `ReleaseContract.kt`）及项目原有 JVM 测试依赖编译。入口接收：索引、附件目录、全新缓存目录、已安装版本的 PEM 公钥证书、当前版本、期望版本、标签、`stage`／`expect-none`／`corrupt`、当前版本码、待更新版本码。

准备脚本的报告固定 `published_bridge_verified: false`，并且不产生正式编排要求的 `replay.json`。macOS 的自动更新附件是签名应用 ZIP，和手动 DMG 各自核验；手动 DMG 必须用确切同版文件对照官方发布列表里的文件名、大小、下载链接与 SHA-256。历史报告只有取得这些证据才标记 `published-bytes-verified`，仅有自动 ZIP 则为 `not-verified`，两者均未执行系统安装。历史签名证明这些历史载荷真实，不能证明将来的桥接客户端已带新读取器。实际迁移仍需经过既有签名流程交付一个 `apps-*` 桥接版本，从旧版真实平台包验收自动升级及三端各自的手动安装包，并让这个桥接版本再次通过真实较新单页预演。在此之前统一发布门禁保持阻塞。
