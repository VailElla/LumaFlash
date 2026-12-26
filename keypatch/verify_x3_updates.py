"""ONE range corrections must beat the shutter even before a foreground tick."""

from __future__ import annotations

from itertools import product
import unittest

from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2

import feature_catalog as catalog
from families import shoot_x3
from families.x3_power_code import ENTRIES as POWER
from verify_multi import Train
from verify_panel_ui import _image
from verify_trigger_sync import camera_frame, h, replay, setup
from verify_x3pro_panel import ENTRIES, group, set_limits

MODELS = sorted(catalog.X3 | catalog.X3_PRO)


def enable(r):
    if r.tx:
        set_limits(r.tx, True, True)
    else:
        for offset in (0x37, 0x4F):
            h._put(r.u, r.s.save_shadow_ram + offset, 0xB4)
        r.call(POWER["x3p_enforce"], 130)


def change(r, boost):
    if r.tx:
        r.tx.call(ENTRIES["panel_toggle"], 2 if boost else 1)
    else:
        # Same saved selection and callback as the two native footer buttons.
        h._put(r.u, r.s.save_shadow_ram + (0x4F if boost else 0x37), 0)
        r.call(POWER["x3p_enforce"], 130)
    assert not r.raw, r.raw


def row(r, index, code, flags=0xC0, mode=0):
    if r.tx:
        group(r.tx, index, code, enabled=flags, mode=mode)
    else:
        r.u.mem_write(r.s.grp_ram + 6 * index, bytes([mode, code, 30, flags, 178, 0]))


def foreground(r):
    if r.tx:
        r.tx.call(h.GROUP_SEND[r.d])
    else:
        # The small boards send individual changes through send_prop.
        for key, value in ((177, 1), (188, h._byte(r.u, r.s.grp_ram + 1))):
            r.u.reg_write(UC_ARM_REG_R1, key)
            r.u.reg_write(UC_ARM_REG_R2, value)
            r.call(r.s.send_prop, 10)
    frames = [p.hex() for p in r.raw]
    r.raw.clear()
    assert not any(f.startswith("d5") for f in frames)
    return frames


def run(d, image, light, code, shot, high, linear, tick):
    r = setup(d, image, linear, ("M", "OFF"), shoot=shot)
    enable(r)
    row(r, 0, code)
    first = foreground(r)
    assert f"a90abc{code:02x}" in first
    change(r, code == 254)
    address = r.tx.native.g_groups if r.tx else r.s.grp_ram
    value = h._byte(r.u, address + 1)
    assert value == (0 if code == 254 else min(code, 90))
    assert h._byte(r.u, address + 3) & 0xC0 == 0xC0
    update = foreground(r) if tick else []
    prepared = replay(r, camera_frame(r, high, "M", "OFF"), "first")
    frames = prepared["frames"]
    end = frames.index("a950b402")
    assert len(prepared["dispatch"]) == 1 and prepared["dispatch"][0] > end
    assert not any(f.startswith("d5") for f in frames[:end + 1])
    commands = [f for f in frames if f.startswith("a90abc")]
    assert all(f in frames[:end] for f in commands)
    # Replay the real initial request, any foreground update, and the camera
    # sequence in order through the same powered receiver, including copies.
    profile = h.PRO[d][0] if r.tx else {"s": 3, "c": 1, "n": 2, "o": 4, "f": 5, "l": 7}[d[-1]]
    rx = h._Receiver(light, ttl=False, brand_id=profile, sub=1, head=1,
                     trace_regular=not high, trace_hss=True)
    unit = Train(None, rx=rx)
    released = []
    for f in first + update + frames:
        if f.startswith("d5") and not released:
            unit.calculate()
        result = rx.feed(bytes.fromhex(f))
        if result:
            released.append(result)
    assert released == ["HSS" if high else "REG"], released
    assert (rx.enabled if high else rx.gates) == [1, 0]
    return dict(device=d, requested=code, shoot=shot, high=high, linear=linear,
                foreground=tick, selected=value, queued=" ".join(update),
                during=" ".join(commands), frames=" ".join(frames),
                stored=h._byte(rx.u, h.ad.RAM_M_POWER), branch=released[0],
                drive=rx.compares[-1] if high else rx.widths[0])


def matrix(d, image, light):
    for code, shot, high, linear, tick in product((130, 254, 70), *([range(2)] * 4)):
        yield run(d, image, light, code, shot, high, linear, tick)


class ChangedSettings(unittest.TestCase):
    def test_foreground_and_shutter_boundaries(self):
        light = _image("ad200proii_mask", unlock_8192=True)
        for d in MODELS:
            image = _image(d, min_power="8192")
            for case in matrix(d, image, light):
                with self.subTest(case=case):
                    target = case["selected"]
                    self.assertEqual(case["stored"], target)
                    extra = case["shoot"] or (not case["foreground"] and case["requested"] != 70)
                    self.assertEqual(case["during"], f"a90abc{target:02x}" if extra else "")
                    if not case["high"]:
                        self.assertEqual(case["drive"], {0: 5300, 70: 77, 90: 50}[target])

    def test_pending_groups_are_current_and_consumed_once(self):
        for d in MODELS:
            image = _image(d, min_power="8192")
            with self.subTest(device=d):
                r = setup(d, image, 0, ("M", "M"), shoot=0)
                enable(r)
                last = 15 if r.tx else 9
                for i, code in ((0, 130), (1, 70), (2, 254), (3, 124), (4, 105), (5, 115), (last, 130)):
                    row(r, i, code)
                row(r, 7, 130, flags=0x80)
                change(r, False)
                change(r, True)
                row(r, 3, 75, flags=0x80)
                row(r, 4, 40, mode=1)
                row(r, 5, 40, flags=0)
                frame = camera_frame(r, 0, "M", "M")
                expected = ["a90abc5a", "a90cbc00", "a90dbcff", f"a9{(last+10)%16:02x}bc5a"]
                # The N standard path also rejects the unsupported E TTL row above.
                veto = ["a90ebcff"] if d == "x3n" else []
                for wanted in (expected + veto, veto):
                    frames = replay(r, frame, "first")["frames"]
                    self.assertEqual([f for f in frames if f[4:6] == "bc"], wanted)

    def test_partial_foreground_update(self):
        for d in MODELS:
            image = _image(d)
            with self.subTest(device=d):
                r = setup(d, image, 1, ("M", "M"), shoot=0)
                enable(r)
                row(r, 0, 100)
                row(r, 1, 100)
                change(r, False)
                # A is current. An older but valid B packet must not retire B.
                for address, value in ((10, 90), (11, 40)):
                    r.u.reg_write(UC_ARM_REG_R1, 188)
                    r.u.reg_write(UC_ARM_REG_R2, value)
                    if r.tx:
                        r.tx.call(r.send, address)
                    else:
                        r.call(r.send, address)
                self.assertEqual([f.hex() for f in r.raw], ["a90abc5a", "a90bbc28"])
                packets = replay(r, camera_frame(r, 0, "M", "M"), "first")["frames"]
                self.assertEqual([f for f in packets if f[4:6] == "bc"], ["a90bbc5a"])

    def test_no_app_or_multi_publication(self):
        for d in MODELS:
            image = _image(d, min_power="8192")
            for mode, flags in ((2, 0), (0, 0x81)):
                with self.subTest(device=d, mode=mode, flags=flags):
                    r = setup(d, image, 0, ("M", "OFF"), shoot=0)
                    enable(r)
                    row(r, 0, 130)
                    change(r, False)
                    entry, shoot, status, *_ = shoot_x3._config(r.s)
                    h._put(r.u, shoot, mode)
                    h._put(r.u, status, flags)
                    if r.tx:
                        r.tx.call(entry)
                    else:
                        r.call(entry, 0)
                    self.assertEqual(r.raw, [])


if __name__ == "__main__":
    unittest.main()
