# 统一发布：迁移与验收

从 [2026.12.29.4](https://github.com/VailElla/LumaFlash/releases/tag/release-2026.12.29.4) 起，客户端、固件、差分包和离线库在同一页发布。只识别旧标签的客户端请先升级到[签名桥接版 2026.12.29.3](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.29.3)。

## 签名附件清单与老版入口

发布前先固定两个版本：单独交付一次的 `apps-<B>` 是桥接应用版本；后续 `release-<V>` 是严格更新的统一版本。同一统一页应用名称用完整 `<V>`，固件与库仍使用兼容的两位年份 `<F>`。首次切换使用的桥接版已通过[旧端公开包回放](https://github.com/VailElla/LumaFlash/actions/runs/52515733891)，macOS 在本机单独验收。

| 阶段 | 必须核对的附件和证明 |
| --- | --- |
| 老客户端能发现的 `apps-<B>` | `LumaFlash-updates.json`（沿用受信公钥及签名，绑定下列 3 个更新载荷的大小与 SHA-256）；`LumaFlash-<B>-Windows-x64.exe`；`LumaFlash-<B>-macOS-arm64.zip`（签名应用完整且可解包）；`LumaFlash-<B>-Android.apk`（原应用 ID、同原 APK 证书、更高版本码）；另附已核对的 `LumaFlash-<B>-macOS-arm64.dmg` 供手动安装、`SHA256SUMS`、`NOTICES.txt`。每个包都由同一确切桥接源码构建，且绑定当次收据。 |
| 统一 `release-<V>` 应用部分 | `LumaFlash-updates.json`，`LumaFlash-<V>-Windows-x64.exe`，`LumaFlash-<V>-macOS-arm64.dmg`，`LumaFlash-<V>-macOS-arm64.zip`，`LumaFlash-<V>-Android.apk`，`App-SHA256SUMS`，`NOTICES.txt`。若既有签名清单列出 Studio／Linux／Intel Mac，则同时附上对应成品并核验，不把缺少的包标成支持。 |
| 完整固件部分 | `LumaFlash-firmware.json`，`Firmware-SHA256SUMS`，`LumaFlash-Firmware-<F>.zip`，以及同名 `-receivers`、`-speedlights`、`-strobes`、`-triggers` 四个分类 ZIP。必须保留原有机型、分类、校验与适用性核对。 |
| 差分部分 | `LumaFlash-patches.json`，`Patches-SHA256SUMS`，`LumaFlash-<F>.zip`，`LumaFlash-<F>.zip.sha256`。用原始验证器核对同版且同一源码的完整与差分，ZIP 内文件名和清单保持原样。 |
| 离线库部分（声明时必全） | 签名 `LumaFlash-library.json` 及其全部同版 `LumaFlash-Library-<F>-<基线清单摘要>.zip`，逐项核对摘要、大小与安装基线；没有当次库增量就保留历史路径，不混入另一个版本。 |
| 唯一资产收件与发布检查 | `LumaFlash-release.json`、`SHA256SUMS`；CI 产物的运行编号、角色、源码、大小与 SHA-256 全部一致，暂存目录和线上候选资产集逐字节相同。18 个基础成品及 2 个总索引/校验附件，库或额外平台按实际验证结果加计。主线/版本一旦推进需重新检查；闭环前保持发布关闭。 |

旧端的固定下载入口为 [桥接版 2026.12.29.3](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.29.3) · [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-Windows-x64.exe) · [macOS Apple 芯片](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-macOS-arm64.dmg) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.29.3/LumaFlash-2026.12.29.3-Android.apk)。

自动更新的 macOS 使用同一标签下经签名清单认证的 `-macOS-arm64.zip`，DMG 只作手动安装。`2026.12.28.3` 和 `2026.12.28.1` 无这个自动更新路径，先手动安装桥接版；支持更新但已错过发布列表前 30 条的旧版也走固定页。预先用真实的三端旧包（以及无更新器版的手动入口）验收 `<B>`，再验收 `<B>` 到更新的统一候选；旧 `fw-*`、`v*`、`library-*` 的历史文件和最后一个可用固件目录应保留。文档中的占位版本只描述待验证的目标，历史 `.5` 不能填作真实桥接。

## 单页组装规则

组装保留 ZIP 内原名、清单与校验。发布页外层的清单分名，外层校验表同步改名。差分校验表里的 `patches/` 行用于解包后的文件；发布页总校验表直接核对外层资产。现有签名验证、底包检查与设备选择仍由各自读取器执行。

## 向前兼容的顺序

1. 在现有应用入口交付最后一版桥接客户端。桌面和 Android 均验证已发布旧包可收到桥接；对只使用离线库的用户保留现有离线能力。保留旧应用和固件目录的下载、回退路径。
2. 新客户端在官方入口读取同页清单和 ZIP。显式指定的镜像保持原地址。旧客户端使用的固件分支保留在最后一组有历史配对差分标签的版本。
3. 在固定的最新受审源码上并行生成应用、完整固件、兼容差分与可用库增量。有新提交则重做对应版本提案和验收。组装前以及最终公开前再次核对主线提交。由一个发布入口处理所有产物，核对线上草稿资产与本地目录一致后才一次公开；不由各构建任务分别发布。历史标签保持原位。
4. 按 Windows、macOS、Android 的实际安装与更新路径验证桥接到统一版；逐一测试 Studio／CLI 固件目录、手动源、断网旧缓存、库增量和所有下载。确认统一版本只有一条公开发布后更新首页和维护指南。

## 本地验收入口

```sh
python -m unittest discover -s tests -p test_unified_release_workflow.py -v
python -m unittest discover -s tests -p test_release_readers.py -v
python scripts/unified_release_workflow.py --help
```

### 唯一发布入口

[统一工作流](../.github/workflows/release.yml)只读验证。手动运行并选择 `windows_asset` 可在主线同一次运行中保留 Windows、未签名 Android 和已核验的两类固件产物一天。两个平台从本次运行回读固件，再生成各自的独立打包目录。常规 PR 打包继续回归已经公开的随附库。

在本机 Mac 检出同一干净提交，把该次运行的 `LumaFlash-Firmware-<提交号>` 解压到 `$SNAPSHOT`，目录下应有 `full` 和 `legacy`。指定一个尚不存在的打包目录，运行以下命令。

```sh
sh scripts/check_macos.sh --snapshot "$SNAPSHOT" "$APP_BUILD"
```

`scripts/prepare_release_apps.py` 核验提交、发布记录、完整镜像、配对计划和差分结果，再从 Git 原始文件生成源码 ZIP。仅在打包副本中生成库摘要、差分常量和随附版本文案，避免源码摘要引用自身。原仓库的历史库固定值保持不变。核对 `$APP_BUILD/dist` 内的成品，再按[应用签名说明](APP_UPDATES.md)在本机签名和汇总。若提供 Studio 界面包，从同一打包副本运行应用签名脚本，使界面资源与核心指纹一致。禁止把密钥或私有输入放进产物目录。

正式发布后，在同一提交上运行 `python scripts/prepare_release_apps.py --published "$NEW_BUILD"`，从已发布单页回读两份 ZIP、清单与差分校验文件，在该目录中执行升级验证。工作流填写 `published_from` 时会自动执行此步骤。

`scripts/firmware/release.json` 的短年版本决定三端版本。发版前单独审查下一日期或同日修订号的记录变更，Android 当日修订限 0–999。版本提案只生成本地文件。未获批时勿更新发布分支或标签。

离线验收使用真实固件、一次性签名和不可安装的应用样本。用 `--inputs` 指定已核验的输入目录，逐项对比单页完整包、CLI 差分验证和客户端合成结果。加 `--seed` 还会从同页回读签名库增量并逐字节核对。快照版本必须高于内置库版本。若当前记录与内置库同版，仅在独立的演练目录中用下一修订号重建快照，保留仓库版本记录。命令不接触网络或 USB。

```sh
python tests/check_unified_release.py .artifacts/snapshot --seed --inputs "$INPUTS"
```

正式组装时每个角色执行一次 `collect`，输出到空的收据根目录下各自同名的子目录。四个应用角色 `windows`、`android`、`macos`、`app-feed` 读取完整签名应用目录，`full` 读取 `snapshot/full/assets` 并核对相邻 `tree`，`patch` 读取 `snapshot/legacy/<F>`。可选 `library` 读取签名库目录，启用时所有命令都加 `--include-library`。每个生产者必须核对版本、源码和实际运行编号。使用同一组参数并保留原始收据，禁止重新标记历史产物。

```sh
python scripts/unified_release_workflow.py collect --provenance same-run \
  --version "$V" --source "$SHA" --latest "$MAIN" --run "$RUN" \
  --role "$ROLE" --input "$PRODUCT" --output "$RECEIPTS/$ROLE"
python scripts/unified_release_workflow.py publish --provenance same-run \
  --version "$V" --source "$SHA" --latest "$MAIN" --run "$RUN" \
  --bridge "$BRIDGE" --bridge-evidence "$EVIDENCE" --input "$RECEIPTS" --output "$STAGED"
```

默认仅预演。证据目录包含旧客户端所见的 `first-page.json`、`app/` 内的已签名桥接包与手动安装文件、三端实际回放记录 `replay.json`。字段与核验见 `bridge_replay`。仅有历史代理数据无法放行。获明确授权并复核后，发布者才可换用全新输出目录并追加 `--execute`。程序核对主线、来源、版本与签名，只为 `release-<V>` 建一个草稿，下载并逐字节核对全部附件后设为 Latest。重试只补缺件，不替换旧附件。发现主线推进、错版、缺件或同名异物时停止。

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
