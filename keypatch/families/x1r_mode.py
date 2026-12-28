"""B1 receiver-only mode link layered after the pinned X1R base."""

import struct

import common
import fri

from . import avr_mode, g1_fri as base, panel_fri as container

SIZE = 2304
LIMIT = 18 * 1024


def configure(device):
    for field in ("out_size", "out_size_no_ar"):
        device[field] += container.extra_length(SIZE)


def _attach(spec, data, key, secure, report=None):
    info = fri.unpack_fri(data)
    if (
        info["arch_flag"] != 1
        or len(info["payload"]) > base._X1R_LIMIT
        or container.data_end(info["payload"]) != spec["payload_size"]
    ):
        raise ValueError("Unexpected G1 receiver startup or application size")
    return container.install(
        data,
        SIZE,
        LIMIT,
        int(secure),
        lambda rom: avr_mode.attach(spec, rom, b"", {}, key, secure=secure),
        report,
    )


def apply(spec, device, data, key, options=None):
    opts = common.normalize_options(device, options)
    image, log = base.apply_spec(spec, device, data, key, opts)
    return _attach(spec, image, key, opts["anti_replay"], log), log


def verify(spec, device, data, key, options=None):
    try:
        image, mask = container.restore(data, SIZE)
        opts = common.normalize_options(device, {"anti_replay": bool(mask)} | dict(options or {}))
        if mask != opts["anti_replay"] or _attach(spec, image, key, bool(mask)) != data:
            raise ValueError("G1 receiver mode controls differ")
    except (ValueError, AssertionError, IndexError, struct.error) as exc:
        return [(False, str(exc))]
    return base.verify_spec(spec, device, image, key, opts) + [(True, "G1 X1R mode receiver")]
