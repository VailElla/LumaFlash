"""Exercise the original keys, compensation arrays and actual radio calls.

Distinct gain bytes injected at the group loop are a downstream test
fixture. They do not prove that the camera supplied independent values.
"""

from __future__ import annotations

import unittest
from importlib.util import find_spec

import verify_shoot_trigger as shot
from dfuse import unpack_dfu
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC
from verify_hss import _original

from devices import load

F, R = 0x08000000, 0x20000000

# MODE entry, group cursor base, number of TTL choices in the five-group
# view. In particular the I and II models do not share a UI constraint.
MODE = {
    "xpro2c": (0xF594, 0x15C, 5),
    "xpro2f": (0xF04C, 0x15C, 5),
    "xpro2o": (0xEB9C, 0x15C, 5),
    "xpro2n": (0xF114, 0x15C, 3),
    "xpro2s": (0xF2F0, 0x15C, 3),
    "xpro2l": (0xEF68, 0x164, 3),
    "xproc": (0xAB50, 0x02A, 5),
    "xpron": (0xA678, 0x01A, 5),
    "xpros": (0xA5F8, 0x01C, 5),
    "xprof": (0xA474, 0x020, 5),
    "xproo": (0xA88C, 0x018, 5),
    "xprop": (0xA8F8, 0x11C, 5),
}
SYNC = {
    "xprop": 0x15E,
    "x2tp": 0x1EF,
    "x2tf": 0x201,
    "xprof": 0x67,
    "xpro2f": 0x228,
    "x2to": 0x1EE,
    "xproo": 0x5F,
    "xpro2o": 0x21A,
}
X2 = {
    "x2tc": 5,
    "x2tc_v1": 5,
    "x2tc_z01": 5,
    "x2tf": 5,
    "x2to": 5,
    "x2tp": 3,
    "x2ts": 3,
    "x2ts_v1": 3,
    "x2tn": 3,
    "x2tn_z01": 3,
}


def make_cpu(name, direct):
    device = load(name)
    image = _original(name)
    if direct is not None:
        image = device.apply(image, 0x5261, {"native_ttl": direct})[0]
    if image.startswith(b"DfuSe"):
        image = unpack_dfu(image)["payload"]
    cpu = shot._cpu()
    cpu.mem_write(device.DEVICE["base"], image)
    return cpu


class TriggerGroups(unittest.TestCase):
    def test_ttl_selection(self):
        for name, (entry, cursor, available) in MODE.items():
            with self.subTest(name=name):
                cfg = shot._layout(name)[0]
                for variant in (None, False, True):
                    cpu = make_cpu(name, variant)
                    for zoom in (0, 1):
                        control = 0x114 if name.startswith("xpro2") else cursor - 12
                        cpu.mem_write(R + control, bytes([zoom]))
                        for group in range(10, 15):
                            cpu.mem_write(R + cursor + 4, bytes([group] * 3))
                            cpu.mem_write(cfg - 64, bytes([2] * 16))
                            self.assertEqual(shot._run(cpu, F + entry), shot._END)
                            self.assertEqual(
                                cpu.mem_read(cfg - 64 + group, 1)[0],
                                int(group >= 10 + available),
                                (variant, zoom, group),
                            )

    def test_p_shared_camera_input(self):
        from verify_key_sync import Shot, image

        for original in (True, False):
            data = _original("xprop") if original else image("xprop")
            count = 3 if original else 5
            for hs in range(2):

                def run(changed):
                    x = Shot("xprop", data, 1)
                    u = x.u
                    # Two nibbles form the single sample in the native
                    # camera decoder. Poison D/E to catch a stale field.
                    for offset, v in [(0x1B6, 0), (0x1B7, 3), (0x175, hs), (0x155, 3)]:
                        u.mem_write(R + offset, bytes([v]))
                    u.mem_write(x.cfg - 54, bytes(5))
                    u.mem_write(
                        x.cfg - 6, bytes(250 if i == changed else 0 for i in range(5))
                    )
                    u.mem_write(x.cfg + 54, bytes([7] * 5))
                    self.assertEqual(shot._run(u, F + 0xD128), shot._END)
                    self.assertEqual(u.mem_read(x.cfg + 54, 5), bytes([48] * 5))
                    radio = [p for p, *_ in x.rx]
                    for key in [177, 185] if original else [177, 185, 229]:
                        self.assertEqual(
                            [p[1] for p in radio if p[2] == key],
                            list(range(10, 10 + count)),
                        )
                    return [p for p in radio if p[2] in (185, 229)]

                baseline = run(-1)
                for i in range(5):
                    with self.subTest(stock=original, high=hs, group=i):
                        diff = [
                            p[1]
                            for p, q in zip(baseline, run(i), strict=True)
                            if p != q
                        ]
                        self.assertEqual(
                            diff, [i + 10] * (1 if original else 2) if i < count else []
                        )

    def test_p_no_extra_idle_intervals(self):
        from verify_key_sync import Shot, image

        for mode in range(3):
            for groups in ((1, 2, 1, 2, 1), (0, 0, 2, 0, 0)):
                for stock in (False, True):
                    radio = Shot(
                        "xprop",
                        _original("xprop") if stock else image("xprop"),
                        0,
                        shoot=mode,
                    )
                    delays = []
                    radio.stub(0xBAEC, lambda *_: delays.append(1))
                    radio.u.mem_write(radio.cfg - 54, bytes(groups))
                    radio.prepare(0)
                    self.assertEqual(
                        len(delays),
                        sum(bool(i) for i in groups[:3]) if mode != 1 else 0,
                    )

    def test_per_group_compensation(self):
        self.assertEqual(set(shot._PHASES), set(MODE) | set(X2))
        for name in shot._PHASES:
            for direct in (False, True):
                with self.subTest(name=name, direct=direct):
                    self.check_wire(name, direct)

    def check_wire(self, name, direct):
        cfg, _, send, _ = shot._layout(name)
        m = load(name)
        u = make_cpu(name, direct)
        packets = []

        def radio(cpu, pc, size, ctx):
            item = tuple(shot._reg(cpu, i) & 255 for i in range(3))
            if item == (80, 0xB4, 2):
                cpu.emu_stop()
            else:
                if item[1] in (0xB9, 0xE5):
                    packets.append(item)
                cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        u.hook_add(UC_HOOK_CODE, radio, begin=send, end=send)
        count = X2[name] if name in X2 else MODE[name][-1]
        emitted = count
        shape = 5
        if name in X2 and find_spec("families.x2t_panel"):
            from families import x2t_panel

            shape = 6
            # Persisted choice is valid only after the panel boot marker.
            u.mem_write(x2t_panel.state(m.SPEC), bytes([0x3D, int(direct)]))
        first = name.startswith("xpro") and not name.startswith("xpro2")
        fec = cfg - (6 if first else 22)
        raw = cfg + {"xproc": 76, "xpros": 94, "x2tn": 289, "x2tn_z01": 330}.get(
            name, 190 if name in X2 else 54 if first else 174
        )
        gain = {"xproc": 148, "xpros": 16, "xpro2s": 16, "x2ts": 16, "x2ts_v1": 16}.get(
            name, 48
        )
        u.mem_write(
            cfg - 64, bytes([2] * 10 + [0] * count + [2] * (6 - count) + [70] * 16)
        )

        for high in (False, True):

            def run(changed=-1, high=high):
                if name in SYNC:
                    u.mem_write(R + SYNC[name], bytes([26 if high else 10]))
                u.mem_write(raw, bytes([gain] * 5))
                step = 6 if name == "xpro2l" and not high else 250
                u.mem_write(fec, bytes(step if i == changed else 0 for i in range(5)))
                packets.clear()
                shot._shoot(u, name, cfg, high, shape)
                expected = [
                    (i + 10, k)
                    for i in range(emitted)
                    for k in ((0xB9, 0xE5) if direct else (0xB9,))
                ]
                self.assertEqual([(g, k) for g, k, v in packets], expected)
                return [v for g, k, v in packets]

            baseline = run()
            for i in range(5):
                after = run(i)
                width = 2 if direct else 1
                self.assertEqual(
                    [
                        j // width
                        for j, pair in enumerate(zip(baseline, after))
                        if pair[0] != pair[1]
                    ],
                    [i] * width if i < emitted else [],
                    (high, i, baseline, after),
                )


if __name__ == "__main__":
    unittest.main()
