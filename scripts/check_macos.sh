#!/bin/sh
# Run from an activated CPython 3.12 virtual environment on a local Mac.
set -eu
if [ "$(uname -s)" != Darwin ]; then
    echo "Run this check on macOS." >&2
    exit 1
fi
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
node --check studio/static/app_updates.js
node --check studio/static/library_updates.js
python -m unittest discover -s tests -p test_app_updates.py -v
python -m unittest discover -s tests -p test_library_updates.py -v
python scripts/package_firmware_library.py prepare --download
python scripts/build_flasher_exe.py --offline-library
python tests/check_packaged_updates.py
