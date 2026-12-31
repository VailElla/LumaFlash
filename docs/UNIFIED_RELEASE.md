# 单页发布与回放

从[统一发布页](https://github.com/VailElla/LumaFlash/releases/latest)直接安装适合当前平台的应用。下载固件时在同一页选择完整包、分类包或兼容差分包。已发布的 26.12.29.4 及更早客户端会严格检查旧附件名，无法识别精简后的页面时，请从该页手动覆盖安装一次。无需另外安装过渡版。

新版本的标签为 `release-<V>`。应用、完整包、差分、库增量和清单都使用两位年份 `YY.MM.DD[.N]`，例如 `26.12.31.2`。同日修订为 1 到 999，首版省略修订。版本来自 `scripts/firmware/release.json`，改版号要单独审查。旧版记录与签名原文保持原样。

- `LumaFlash-release.json` 是下载索引，记录来源提交和各附件的用途、长度及摘要。用唯一的 `SHA256SUMS` 核对索引和全部下载。各 ZIP 内仍有逐文件校验。各生产任务的校验表在汇总前核对，留在私有构建目录。
- 应用和可选的固件库增量分别保留签名清单，校验域和安装流程各自独立。完整镜像及差分清单供客户端按 ID 选择目标，避免浏览时下载整个 ZIP。单页包括完整包、四个分类包、差分包和三端应用。macOS 手动安装用 DMG，自动更新用 ZIP。
- 发布索引不可代替签名。自定义 KEY、设备操作和恢复仍受原有校验及用户确认约束。

## 从受审主线交接到本机 Mac

[工作流](../.github/workflows/release.yml)只读。PR 与推送不会创建发布。仓库所有者在最新受审 main 手动运行 **Unified release**，选中 `windows_asset`，留空所有 `published_*`。Linux 验证重建记录和模拟刷写，Windows 和 Android 使用同一快照打包。三项都成功后，`handoff` 将 Windows EXE、未签 APK、完整与差分目录及每个文件的 SHA-256 汇总为保留七天的交接包，绑定运行号、提交和版本。任何 Mac 构建、测试与签名均在本机执行。

默认在临时 Android 14 模拟器上验证安装。经授权以本机模拟验收时，仓库所有者可在上述 main 交接中同时选中 `local_android_replay`。这只跳过托管模拟器步骤，保留 Android 构建、单元测试、离线库回放和新旧 APK 测试包验签。发布记录中应注明本机模拟范围。普通 PR 和已发布版本的回放不受影响。

在本机用带完整标签的干净源码，激活 CPython 3.12 环境，准备 Node、JDK 17+、PyInstaller 6.x 和 Android SDK 的 `apksigner`。在仓库外创建全新 `WORK` 目录，设置 `RUN` 为上述运行号。下列命令只取回已成功的主线运行并在本地验收。

```sh
export RUN
SHA=$(git rev-parse HEAD)
V=$(python -c 'from scripts.build_flasher_exe import DESKTOP_VERSION; print(DESKTOP_VERSION)')
CI="$WORK/ci"
SNAPSHOT="$CI/LumaFlash-Firmware-$SHA"
APP_BUILD="$WORK/mac"
python scripts/release_handoff.py fetch "$CI" --run "$RUN" --source "$SHA"
sh scripts/check_macos.sh --snapshot "$SNAPSHOT" "$APP_BUILD"
```

本机检查核对快照、源码、配对记录和每个差分结果。在单独副本构建并用临时证书回放，成功后于 `WORK` 生成 `mac-verification.json`。源码 ZIP 始终来自确切 Git 提交。请核对原始 EXE、APK、DMG 和 ZIP 的版本与许可。

## 授权签名与组装

仅在获准签名后操作。将 `$CI/LumaFlash-Windows-$SHA/LumaFlash.exe`、`$APP_BUILD/dist/LumaFlash-macOS-arm64.{zip,dmg}` 复制到新的 `$WORK/app`，按[平台命名表](APP_UPDATES.md)加入版本号。以原证书签署 `$CI/LumaFlash-Android-$SHA/app-release-unsigned.apk`，将签名结果存为同目录的 `LumaFlash-$V-Android.apk`，核对证书、包名和版本码。补齐 `NOTICES.txt`。不要改动下载目录。按应用签名说明执行 `package_app_updates.py sign` 和 `verify`，签名脚本生成私有校验表。如需界面包，请在打包副本执行签名脚本并加 `--studio`。

以下示例使用 Bash。若有[签名增量](OFFLINE_LIBRARY.md)，将其放入 `$WORK/library`，同时为所有角色添加 `--include-library`。每个角色有独立收据，混用不同运行、提交或版本会停止组装。

```bash
MAIN=$(git ls-remote origin refs/heads/main | cut -f1)
common=(--provenance same-run --version "$V" --source "$SHA" --latest "$MAIN" --run "$RUN")
roles=(windows android macos app-feed full patch)
if [[ -d "$WORK/library" ]]; then
  roles+=(library)
  common+=(--include-library)
fi
mkdir "$WORK/receipts"
for role in "${roles[@]}"; do
  case "$role" in
    full) product="$SNAPSHOT/full/assets" ;;
    patch) product="$SNAPSHOT/legacy/$V" ;;
    library) product="$WORK/library" ;;
    *) product="$WORK/app" ;;
  esac
  python scripts/unified_release_workflow.py collect "${common[@]}" --role "$role" \
    --input "$product" --output "$WORK/receipts/$role" || exit 1
done
python scripts/unified_release_workflow.py publish "${common[@]}" --handoff "$CI" \
  --input "$WORK/receipts" --output "$WORK/preview"
```

默认只预演。逐项复核 `preview` 和用户说明。只有另获发布授权后才可换新输出目录并追加 `--execute`。执行时重新取得成功运行的交接包，对照 EXE、APK 签名前后的非签名成员、APK 公钥、Mac 本机收据和固件字节，再核对最新主线。按页创建草稿，逐件下载比对，在公开前再次检查主线。中断后只补缺件，不替换同名异物。工作流成功和预演成功都不代表已公开。

### 首次切换到两位年份

首版在上面的预演和获准执行命令中都加 `--compat-apps`。旧版 26.12.30 和 26.12.30.1 能比较两种年份，但会跳过两位年份的 `release-` 标签。该选项先发布统一主页面，再将同一提交、同一签名清单和其中列出的应用包原样放到 `apps-<V>` 兼容页。兼容页不设为 Latest，不重复发布固件。两页都核对公开文件摘要，并用上版三端回放。新版同日同修订优先选择统一页。后续版本使用常规命令。

旧客户端只看最近 30 条发布记录。兼容入口离开该范围或旧附件规则不匹配时，从主页面覆盖安装一次。历史下载地址、签名内容和缓存路径保留原文，显示与比较使用同一日期。新增硬件或引擎变更时先更新完整应用，再使用匹配的库增量。

## 发布后与历史回放

在工作流中同时填写 `published_from`、`published_tag` 和 `published_commit`。本机对应命令如下，`SHA` 为已审查的 40 位发布提交，`TAG` 为确切标签。即使 main 后来只更新了文档，也要用标签所指提交的记录、源码和公开包。

```sh
python scripts/prepare_release_apps.py --published --tag "$TAG" --commit "$SHA" "$WORK/replay"
(cd "$WORK/replay" && python tests/check_packaged_updates.py --published "$PREVIOUS_VERSION")
```

第一步校验标签、提交、索引、ZIP、清单、固件记录和配对摘要。第二步测试应用真实更新，应在待验版本仍为最新版时运行。核验公开页后再同步十语下载直链。历史迁移证据仅用于一次性兼容性审计，可单独用 `scripts/rehearse_client_bridge.py` 和[离线读取工具](UNIFIED_RELEASE_READERS.md)回看。常规发布不会查询或要求旧版迁移页面。`archive` 模式只作本地回放，不能公开。

## 离线验收

```sh
python -m unittest discover -s tests -p 'test_*release*.py' -v
python tests/check_unified_release.py "$SNAPSHOT" --inputs "$INPUTS" --check-apps
```

若快照比内置库新，追加 `--seed` 验证签名库增量。离线演练使用临时证书及不可安装的应用样本，验证真实固件、下载、逐项还原和缓存，不连接 USB。
