"""Collect group A TTL shutter packets from each native camera fixture.

Keep the settings burst where the fixture captures it separately. Keep
D5 byte lengths, repeats and trailing commands intact for actual RX replay.
"""

from __future__ import annotations

import json
import subprocess
import sys
from functools import cache

import feature_catalog as catalog
from verify_panel_ui import _image


def _touch(did, all_shoot=False, linear=1):
    import verify_sync as sync

    family = sync.it30 if did in catalog.IT30 else sync.v100
    configure, replay, board = family(did, _image(did))
    rows = []
    for high in (0, 1):
        configure("TTL", "OFF", linear)
        if all_shoot:
            if did in catalog.IT30:
                import shoot

                board.byte(shoot.FLAGS, board.byte(shoot.FLAGS) | shoot.ALL)
            else:
                board.u.mem_write(0x1000FF80, (0x56463032).to_bytes(4, "little"))
                board.u.mem_write(0x1000FFE4, (0x41534F4E).to_bytes(4, "little"))
                board.u.mem_write(0x1000FE92, b"\x01")
        rows.append(replay("late", high, True, reset=not all_shoot)["frames"])
    return rows


def _captures(did, all_shoot, slot, linear):
    if did in catalog.IT30 | catalog.V100:
        # The Gr fixtures import per-board modules under the same names.
        # Isolate them just as verify_sync does.
        yield from json.loads(subprocess.check_output(
            [sys.executable, "-B", __file__, did, str(int(all_shoot)), str(int(linear))], text=True
        ))
    elif did in catalog.X3 | catalog.X3_PRO:
        import verify_trigger_sync as sync

        image = _image(did)
        for high in (0, 1):
            tx = sync.setup(did, image, linear, ("TTL", "OFF"))
            frame = sync.camera_frame(tx, high, "TTL", "OFF")
            yield sync.replay(tx, frame, "late")["frames"]
    elif did in catalog.V480:
        from families import shoot_touch
        from verify_compact_sync import Camera

        camera = Camera(did, _image(did))
        for high in (0, 1):
            camera.configure("TTL", "OFF", linear)
            if all_shoot:
                camera.u.mem_write(camera.spec.ext_sl.ext_sram + shoot_touch.FLAG, b"\x01")
            yield camera.replay("late", high, reset=not all_shoot)["frames"]
    elif did in catalog.X5:
        from verify_it32_sync import Camera

        camera = Camera(did, _image(did), slot)
        for high in (0, 1):
            camera.configure(0, 2, linear, high)
            if all_shoot:
                camera.u.mem_write(camera.all, b"\x01" if camera.wz else b"\xa5")
            yield camera.shutter(high, "late", repeated=True)["frames"]
    elif did in catalog.DOT | catalog.COMPACT | catalog.AVR:
        if did in catalog.DOT:
            from verify_speedlite_sync import Digital
        elif did in catalog.COMPACT:
            from verify_segment_sync import Digital
        else:
            from verify_avr_sync import Digital

        camera = Digital(did)
        for high in (0, 1):
            if did in catalog.AVR:
                row = camera.capture("TTL", "OFF", high, linear, "late")
            else:
                row = camera.round("TTL", "OFF", high, linear, "late", 0)
            yield row["settings"] + row["frames"]
    elif did in catalog.XPRO | catalog.XPRO_II | catalog.X2T:
        import verify_key_sync as sync

        image = sync.image(did)
        for high in (0, 1):
            yield sync.Shot(did, image, linear, (0, 2)).prepare(high, phase="late")
    elif did in catalog.X1T:
        if did in {"x1tf", "x1to"}:
            from verify_segment_contact import digital
            rows = (r for r in digital(did, ttl_row=1, include_settings=all_shoot)
                    if r["build"] == 15 and r["bank"] == 0)
        else:
            from verify_segment_avr import digital
            rows = digital(did, all_shoot=all_shoot)
        for high in (0, 1):
            row = next(r for r in rows if r["high"] == high and r["linear"] == linear)
            yield [bytes(f).hex() for f in row["settings"] + row["frames"]] + row["main"]
    elif did == "v860iin_g3":
        from verify_g3_shoe import digital

        for r in digital():
            if r["A"] == "TTL" and r["B"] == "OFF" and r["phase"] == "late" and r["linear"] == linear:
                yield r["settings"] + r["frames"]
    else:
        raise ValueError(f"No native shutter for {did}")


@cache
def shutters(did, *, all_shoot=False, slot=4, linear=1):
    """Optionally include the complete ALL burst. X5 defaults to slot S."""
    normal, high = _captures(did, all_shoot, slot, linear)
    return tuple(tuple(bytes.fromhex(f) for f in frames) for frames in (normal, high))


if __name__ == "__main__":
    did, *options = sys.argv[1:]
    if did not in catalog.IT30 | catalog.V100:
        raise ValueError(did)
    print(json.dumps(_touch(did, *map(int, options))))
