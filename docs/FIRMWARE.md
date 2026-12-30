# 全系固件构建与版本管理

[返回项目说明](../README.md) · [源码重建清单](../scripts/firmware/rebuild.py) · [刷写注意事项](../DISCLAIMER.md)

> 本文生成的回归归档仅供本机使用。请按[发布说明](PUBLIC_RELEASE.md)另行生成 D789 完整成品目录与兼容差分包。

每个注册目标生成一份通用固件。全系构建使用公开配对值 `D789` 和各目标的默认选项。非默认组合在验证时生成，验证后即丢弃。全程无需连接设备。请自行准备有权使用的输入，保留原始文件。

## 先检查源码

在仓库根目录使用 CPython 3.12 及完整 Git 历史。以下命令适用于 macOS 和 Linux。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/check_compliance.py --ref HEAD --history
python scripts/firmware_release.py inputs --list
```

清单列出每个输入的 SHA-256 和相对路径。这里的单元测试使用合成数据，覆盖输入校验、版本对比、归档完整性、异常回退与源码审查。受信任的 CI 从加密缓存重建并验证完整成品。原生工具链回归在有输入的本地环境运行。

## 准备本地输入

默认根目录为 `.local/inputs/`。也可给 `inputs`、`sources`、`regress`、`build` 传入 `--inputs <目录>`。以当前提交的 `inputs --list` 为准。

| 相对路径 | 内容 |
| --- | --- |
| `devices/<目录>/firmware/<文件名>` | 每个注册目标的指定版本和容器。目录名、版本及大小写按清单保留 |
| `baselines/v100{c,n,s,f,o}.bin` | 五份 V100 RC9 RTC-Standby Test1 基线，见[来源和摘要](../keypatch/devices/v100_thiery_delta.py) |
| `baselines/it32.bin` | 普通版 iT32 V1.18 X5 Gr Test3，[来源和摘要](../keypatch/devices/it32_pr3_delta.py) |
| `baselines/it32-legacy.bin` | [早期主控空闲版](../devices/it32/modeling_standby/build.py)，只用于重建历史版本 |
| `fonts/NotoSansSC.ttf` | 固定摘要的 Noto Sans SC 字体。字体版本和 FreeType 版本会影响字形 |

当前登记 129 个目标，另需 7 份外部基线和 1 份字体。以文件名和摘要共同确认版本。V100 和普通版 iT32 需要同时提供指定底包和独立基线。项目没有提供下载器来获取这些附加文件。

[V1mid 官方目录](https://www.godox.com/product-e/Flash/V1mid.html)按卡口提供独立底包。C、S、F、O 使用各自的 V1.00，N 使用 V1.01。只修改主控，沿用对应卡口的热靴固件。CI 恢复时可用 `--fetch-v1mid` 从官方补齐缓存中缺少的 C、S、F、O 文件，逐项核对压缩包内路径和登记的 SHA-256。其他文件仍须由已验证的缓存提供。

```sh
python scripts/firmware_release.py inputs
GODOX_DATA_DIR="$PWD/.local/inputs" python keypatch/keypatch.py list
```

单机定制见[命令行说明](../keypatch/README.md)。单机命令按 `GODOX_DATA_DIR` 查找底包，附加基线默认在该目录的 `baselines/`，可用 `LUMAFLASH_BASELINES` 单独指定。全系构建只读取清单列出的输入，并把校验通过的字节复制到临时源码目录，不继承上述路径或个人配对设置。

### V100 单触点

[同一镜像的构建与验收](V100-SINGLE.md)使用已登记的五款输入。单独运行 `python scripts/build_v100_single.py --output V100_SingleContact_V9.1.2M.bin` 即可生成完整文件，无需打包。正式发行构建在清单的 `v100_single` 项登记成品和兼容差分，保留原先五个品牌目标。

### iT32 历史层与菜单字形

普通版 iT32 V1.18 的历史重建依次经过 `modeling_standby`、`preset_page` 和 `stable_release`。最后一层重建的是[旧预设修复版](https://github.com/ggssghatsys-beep/godox-low-power-firmware/tree/33644894be9f8fa674ebbbe186c3623281296408)。当前生成器单独读取 [T.hiery 的 X5 Gr Test3](https://github.com/ggssghatsys-beep/godox-low-power-firmware/releases/tag/it32-v1.18-x5-gr-test3)，两份基线不能互换。

iT30 Pro 的菜单标题和图标由 [menu_font.py](../devices/it30pros/gr_scroll/menu_font.py) 从 Noto Sans CJK SC Regular 生成，见[菜单字体许可](../devices/it30pros/gr_scroll/menu-font-OFL.txt)。共享字形由 [rebuild_display_fonts.py](../devices/shared/rebuild_display_fonts.py) 核对，见 [Noto Sans SC 许可](../keypatch/families/OFL-NotoSansSC.txt)。

### X3 Pro N 桌面制作回归

固件快照会用登记的 V1.14 底包核对含 LumaSync 的标准固件，分别验证保留原热靴和双芯片 TTL 两种选择。任一制作、模拟 G3 回读或无本机记录的导入失败，都会中止构建。

两份 V1.14 底包的热靴内容不同。若同时持有较短的版本，可将它按完整 SHA-256 命名，放入指定的 `LUMAFLASH_CACHE_DIR/inputs/` 下，运行以下命令核对全部八种组合。

```sh
GODOX_DATA_DIR="$PWD/.local/inputs" LUMAFLASH_CACHE_DIR="$PWD/.local/cache" \
  python -m unittest -v flasher.tests.test_catalog_flash.TestCatalogFlash.test_x3pron_shoe_and_panel_variants
```

改动固件导致输出摘要变化时，先用系列校验器检查各组合，核对原始长度、热靴范围和模拟写入内容，再更新 `studio/guide.py` 中对应的完整摘要。

## 完整工具链

在独立环境安装 `python -m pip install -r requirements-firmware.txt`。以下是基线构建实际使用的工具。外部工具放到 `PATH` 或下表列出的本机目录即可。

| 用途 | 基线环境 | 查找位置 |
| --- | --- | --- |
| 面板、控制与汇编 | Arm GCC 14.2.1、同套 nm 和 objcopy | `.local/tools/gcc/bin/` |
| iT32 历史层 | Zig 0.16.0、Keystone 0.9.2 | 虚拟环境的 ziglang 包或 `.local/tools/ziglang/` |
| 字形与指令验证 | Pillow 13.0.0、FreeType 2.14.3、Unicorn 2.1.4、Capstone 5.0.9 | Python 虚拟环境 |
| 桥接与宿主验证 | 主机 C 编译器、ESP GCC 12.2.0，兼顾 C3 和 S3 | `cc`、`.local/tools/riscv32-esp-elf/bin/`、`.local/tools/xtensa-esp32s3-elf/bin/` |
| Studio 前端 | Node.js 24 | `.local/tools/bin/` 或系统 PATH |

确认 Python 能导入 Keystone 并加载同架构的动态库。macOS 上如果 Python 包只有绑定代码，需要另行提供匹配架构的 `libkeystone.dylib`。使用安装目录中的工具时，可先检查 `arm-none-eabi-gcc --version`、`zig version`、`node --version` 和下列导入。

```sh
python -c 'import capstone, unicorn, keystone; from PIL import features; print(features.version("freetype2"))'
```

## 构建、验证和比较

```sh
python scripts/firmware_release.py build local-01 --jobs 6
python scripts/firmware_release.py verify local-01
# 后续版本使用新的版本名
python scripts/firmware_release.py build local-02 --compare local-01 --jobs 6
python scripts/firmware_release.py compare local-01 local-02
```

1. 构建前检查工作树。暂存和未提交的文件需先整理，构建从确切的 Git 提交创建临时副本。版本名使用 1 至 56 个英文字母、数字、短横线、下划线或点。首字符须为字母或数字，不允许连续两个点或结尾的点。
2. 重建全部已登记的 C、汇编、字形模块，逐文件核对生成结果。分别校验 iT32 的 standby、preset 和 stable 历史产物。仅排查这一段可用 `python scripts/firmware_release.py sources`。
3. 逐目标核对输入、长度、容器、默认输出、机器码行为及非默认选项。首次迁移时可传入 `--expect-images <对照目录>`，目录内应按目标 ID 存放一份无扩展名的参考文件，所有目标必须逐字节相同。
4. 运行固件专项、桌面工具、升级模拟、桥接、前端和跨端生成测试。iT30 Pro 和 V100 还要在默认与常亮灯管理两种布局通过 Gr 逐版回放，检查分页、关组、功率显示和最终指令。三端默认镜像必须分别与归档候选文件的摘要一致。单独运行专项和跨端回归用 `python scripts/firmware_release.py regress`。Android 部分验证独立打包的 Python 生成引擎，应用安装另按平台验证。
5. 校验文件集、ZIP 成员和摘要后，版本才进入下载目录。缺输入、摘要不符、测试失败或跳过均会中止完整构建。已存在的版本不会被覆盖。换用 `--output <目录>` 时，后续验证和比较也要传入同一目录。

`compare` 先校验两个完整版本，再按目标 ID 比较。`added` 和 `removed` 表示目标增减，`changed` 只列镜像字节不同的目标。`details` 也列出仅底包、配置、卡口或硬件标记变化的情况。`inputs` 包括独立基线和字体的差异。版本号引起的文件名变化不影响镜像比较。

## 使用离线下载页

打开 `.artifacts/firmware/index.html`，选择版本与对照版本，按卡口、协议和变化状态筛选。展开 SHA-256 可核对底包、当前输出和发生变化的旧输出。按型号、卡口和升级协议[选择版本](USAGE.zh-CN.md#variants)。只有底包摘要的目标不推断卡口或硬件版本。

每个版本目录内有 `firmware/`、`manifest.json`、`SHA256SUMS`、`LumaFlash-<版本>.zip` 和对应的 `.zip.sha256`。ZIP 内含同一份固件、清单与逐文件摘要。

```sh
# 在含完整归档的版本目录中
shasum -a 256 -c LumaFlash-local-01.zip.sha256
shasum -a 256 -c SHA256SUMS
```

分体目标的清单还包含 `components`。构建会按适配器给出的偏移和长度逐段重算摘要。校验归档时核对主机、槽位、卡口和摘要，允许同一卡口有多个不同部件。旧版未登记部件的清单仍可读取。

保留各版本目录即可保留历史。恢复备份后，在仓库根目录运行 `python scripts/firmware_release.py catalog`。工具会复核全部版本，按源码提交时间和版本名倒序重新生成页面。若有损坏的版本，先用可信备份恢复完整目录。需要独立复测下载行为时，另备本机 Chrome 和 Python 的 Playwright 包，运行 `python tests/check_catalog_ui.py`。测试在离线浏览器中检查实际下载字节、过滤、布局和版本切换。

## 常见问题

- **输入错误**时按清单核对对应文件。保留原件，避免混用同名的不同板型。
- **生成模块不一致**时检查工具版本和对应的 `rebuild.py`。有意改动嵌入代码时，一并审查源文件与生成模块后再构建。
- **目录忙**时先确认没有其他任务正在写入。若进程异常退出并留下空的 `.catalog-lock`，确认没有写入者后移走该空目录并运行 `catalog`。
- **源码审查**可用 `python scripts/check_compliance.py --ref HEAD --history`。本机附加文本规则可通过 `--denylist <本地文件>` 提供给该脚本或 `firmware_release.py verify <版本>`。输入、固件、个人设置及本机规则均保留在本地。
- **项目验收**按型号核对离线回放、模拟刷写和归档校验结果。构建命令没有刷写或对外发布步骤。
