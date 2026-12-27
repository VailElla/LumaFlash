#!/usr/bin/env bash
# ============================================================
#  LumaFlash · macOS 环境准备脚本
#  ------------------------------------------------------------
#  对齐 Windows 侧 tools/setup.ps1 的 -UseSystem 分支（用系统 Python，
#  不下载便携运行时）：
#     1. 建仓库内 .venv（已存在则复用）；
#     2. pip install -r requirements.txt；
#     3. 检查 USB 连接支持；
#     4. 打印下一步命令。
#
#  用法（仓库根目录或任意位置均可）：
#      bash scripts/setup.sh
#  可重复执行，第二次只会做增量安装。
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
REQ="$ROOT/requirements.txt"

step() { printf '[setup] %s\n' "$*"; }

step "仓库根目录: $ROOT"

# ------------------------------------------------------------
# 1) 虚拟环境
# ------------------------------------------------------------
if [ ! -x "$PY" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    step "错误: 未检测到 python3，请先安装 Python 3.10+（brew install python@3.13 或 python.org 安装包）"
    exit 1
  fi
  step "创建虚拟环境 $VENV ..."
  python3 -m venv "$VENV"
else
  step "复用已存在的虚拟环境 $VENV"
fi

if [ ! -x "$PY" ]; then
  step "错误: 虚拟环境创建失败，找不到 $PY"
  exit 1
fi

# ------------------------------------------------------------
# 2) 依赖
# ------------------------------------------------------------
step "升级 pip ..."
"$PY" -m pip install --upgrade pip

step "安装或更新模拟器与设备连接支持…"
"$PY" -m pip install -r "$REQ"

cd "$ROOT"
"$PY" -c 'import hid, usb.core; from flasher.usb_transport import _get_pyusb_backend; assert callable(hid.enumerate) and _get_pyusb_backend() is not None'
step "设备连接支持已就绪"

# ------------------------------------------------------------
# 3) 下一步
# ------------------------------------------------------------
step "完成。Python: $PY"
step "启动 LumaFlash: $PY studio/server.py --port 18780 --open"
step "或直接双击仓库根目录的 LumaFlash.command"
