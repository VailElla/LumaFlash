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
if [ "$#" -eq 0 ]; then
    python scripts/package_firmware_library.py prepare --download
elif [ "$#" -eq 3 ] && [ "$1" = --snapshot ]; then
    snapshot=$(cd "$2" && pwd)
    python scripts/prepare_release_apps.py "$snapshot" "$3"
    cd "$3"
else
    echo "Usage: sh scripts/check_macos.sh [--snapshot SNAPSHOT NEW_BUILD_DIRECTORY]" >&2
    exit 2
fi
python scripts/build_flasher_exe.py --offline-library
python tests/check_packaged_updates.py
if [ "$#" -eq 3 ] && [ -f "$snapshot/../handoff.json" ]; then
    python scripts/release_handoff.py mac "$snapshot/.." --run "${RUN:?Set RUN to the CI run ID}" --source "$(cat SOURCE_COMMIT.txt)"
fi
