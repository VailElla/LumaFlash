# -*- coding: utf-8 -*-
"""External baseline for T.hiery (@ggssghatsys-beep) iT32 V1.18 X5 Gr Test3 release.

Requires both the checked stock image and the published iT32 V1.18 X5 Gr Test3 BIN
(ggssghatsys-beep/godox-low-power-firmware commit ff7c4ed / tag it32-v1.18-x5-gr-test3).
The historical PR3 function name remains the entry point for the combined patch.
"""
from __future__ import annotations

import hashlib

import baselines

STOCK_FILE_SHA256 = "34667d1b2b9dabad7b368cd8c711ad56520b327eddf34e76273cef9985705dc2"
PR3_FILE_SHA256 = "c3182ee2eb9c7903b17209df05e0ea2d4bf14f3ecd95deeade682b34886607ce"
PR3_PAYLOAD_SHA256 = "a74a3d52eb20a7735c8a2435fa36e3314324bafd34b9130910bf64d02062851f"
PR3_PAYLOAD_SIZE = 921600
PR3_CHUNK_COUNT = 10683
PR3_DIFF_BYTES = 175498
RELEASE_TAG = "it32-v1.18-x5-gr-test3"
RELEASE_COMMIT = "ff7c4ed"

def apply_pr3_baseline(stock_image: bytes) -> bytes:
    """Require both known inputs. Keep the existing public patch interface."""
    if hashlib.sha256(stock_image).hexdigest() != STOCK_FILE_SHA256:
        raise ValueError("输入不是已登记的 iT32 V1.18 镜像")
    return baselines.read("it32", PR3_FILE_SHA256, len(stock_image))
