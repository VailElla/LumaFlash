#!/usr/bin/env python3
"""Build one V100 M image locally. No USB access, network, packaging or publication."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import sys

from firmware_release import DEFAULT_INPUTS

ROOT = Path(__file__).resolve().parents[1]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--inputs", type=Path, default=DEFAULT_INPUTS)
    cli.add_argument("--output", type=Path, required=True, help="A new .bin file or existing output directory")
    args = cli.parse_args()
    inputs = args.inputs.resolve()
    os.environ.pop("GODOX_AR_SECRET", None)
    os.environ["GODOX_DATA_DIR"] = str(inputs)
    os.environ["LUMAFLASH_BASELINES"] = str(inputs / "baselines")
    sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]
    from families import v100_single
    import v100_image

    path = args.output
    if path.is_dir():
        path /= v100_single.FILENAME
    if path.suffix.lower() != ".bin":
        cli.error("Use a .bin output path")
    data = v100_single.build(inputs)
    v100_image.validate(data)
    with path.open("xb") as stream:
        stream.write(data)
    if path.read_bytes() != data:
        raise OSError("Output read-back differs from the build")
    print(f"{hashlib.sha256(data).hexdigest()}  {path}")


if __name__ == "__main__":
    main()
