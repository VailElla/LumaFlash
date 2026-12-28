"""Foreground mode sender on the EEPROM dial controllers."""
from hashlib import sha256
import struct

import antireplay
import mode_link

from . import mode_rotary_code as radio

SIZE = 896
Q = 0x20000D40


def driver(start, key, secure, station, spec, *, state, flags, channel, busy, shot,
           fifo, tick, a9, contact=0):
    from .trigger_cm0_m4 import _Thumb1Asm

    if sha256(radio.CODE).hexdigest() != radio.SHA256:
        raise ValueError("Invalid dial sender")
    params = start + 12
    engine = params + 72
    a = _Thumb1Asm(start)
    a.mov(1, 0)
    a.ldr_lit(0, params)
    a.b(engine + radio.OFFSETS["event"])
    veneer = a.finish()[0]
    assert len(veneer) == params - start
    block = antireplay.emit_speck64_128_thumb1()
    table = struct.pack(
        "<16IHBBI", (engine + len(radio.CODE)) | 1,
        *antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN),
        state, flags, spec.key_flag_addr, channel, busy, shot, contact, fifo, tick,
        spec.sync_fn | 1, a9 | 1, int(spec.device["sha256"][:4], 16), station, 3 if secure else 2,
        spec.settings_base + spec.id_idx,
    )
    data = veneer + table + radio.CODE + block
    if len(data) > SIZE:
        raise ValueError("Dial mode sender overflow")
    return data.ljust(SIZE, b"\xff")
