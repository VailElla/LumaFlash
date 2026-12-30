"""Run A9 lighting and compensation at every registered head's receive entry.

Observe the native settings, not LED brightness, a display, or optical energy.
A silent path is scoped to the tested address, head, mode and RAM windows.
"""

from pathlib import Path
import sys
import unittest

import feature_catalog as catalog
import verify_dual_manual as dual
from devices import ad200proii_mask as ad200
from verify_manual_receive import AVR, RAM, Path as Receiver, paths
from verify_panel_ui import _image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.sim import modeling

# D6 updates the active and retained mode only when the lamp is on.
MODE_SAVED = {"ad200proii_mask": 0x038, "ad300proii": 0x0D1,
              "ad400proii": 0x061, "ad600proii": 0x0D9, "ad1200": 0x15F,
              "ad400": 0x127, "ad600bmii": 0x145, "ad600pro": 0x133, "p2400": 0x1D8}

THREE_SAVED = {"ad200": 0x1F4, "ad200_v1": 0x031, "ad200a": 0x031, "ad600bm_g3": 0x121}

# Independently observed D1 and D3 destinations in the selected A bank.
# A value at D1 does not guarantee an independent on/off control.
LEVELS = {
    "ad100": (0x169, 0x16A), "ad100proii": (0x0C7, 0x096), "ad1200": (0x15D, 0x15E),
    "ad200": (0x16F, None), "ad200_v1": (0x052, None), "ad200a": (0x053, None),
    "ad200proii_mask": (0x01D, 0x00A), "ad300": (0x195, 0x196), "ad300proii": (0x07B, 0x07C),
    "ad400": (0x125, 0x126), "ad400proii": (0x008, 0x009), "ad600bm_g3": (0x120, None),
    "ad600bmii": (0x0EB, 0x0EC), "ad600pro": (0x131, 0x132), "ad600proii": (0x07F, 0x080),
    "luxmaster": (0x1B2, 0x1B3), "p2400": (0x1D6, 0x1D7),
    "it30proc": (0x56F, 0x56E), "it30prof": (0x523, 0x522), "it30prol": (0x575, 0x574),
    "it30pron": (0x52B, 0x52A), "it30proo": (0x569, 0x568), "it30pros": (0x571, 0x570),
    "it32": (0xAE9, 0xAE8), "it32_wz": (0xAE9, 0xAE8), "it32r": (0xAEB, 0xAEA),
    "v100c": (0x501, 0x500), "v100f": (0x4B3, 0x4B2), "v100n": (0x4C3, 0x4C2),
    "v100o": (0x4FD, 0x4FC), "v100s": (0x503, 0x502),
    "v1midc": (0x559, 0x558), "v1mids": (0x55B, 0x55A), "v1midf": (0x50B, 0x50A),
    "v1midn": (0x51B, 0x51A), "v1mido": (0x555, 0x554),
    "v480c": (0x55D, 0x55C), "v480f": (0x50B, 0x50A),
    "v480n": (0x51B, 0x51A), "v480o": (0x555, 0x554), "v480s": (0x55B, 0x55A),
    "v1c": (0x4AE, 0x4AD), "v1f": (0x447, 0x446), "v1n": (0x56B, 0x56A),
    "v1o": (0x161, 0x160), "v1p": (0x3B0, 0x3AF), "v1s": (0x490, 0x48F),
    "v1proc": (0x4BE, 0x4BD), "v1prof": (0x44F, 0x44E), "v1pron": (0x573, 0x572),
    "v1proo": (0x169, 0x168), "v1pros": (0x498, 0x497),
    "v860iiic": (0x4B0, 0x4AF), "v860iiif": (0x555, 0x554), "v860iiin": (0x569, 0x568),
    "v860iiio": (0x4DB, 0x4DA), "v860iiis": (0x496, 0x495),
}


def receivers(did, image=None):
    if image is None:
        image = _image(did)
    if did == "p2400":
        pack = dual.Pack(image)
        yield Receiver(did, dual.RX, pack.u, dual.POWER[0] + 10)
    else:
        for path in paths(did, image):
            if did == "ad200proii_mask":
                # The bi-color head uses a different conversion from the
                # three-step head. Exercise both receiver functions.
                path.cpu.mem_write(ad200.RAM_HEAD_SUB, b"\x06")
            yield path


def memory(path):
    """Compare persistent application bytes, excluding saved registers and stack."""
    cpu = path.cpu
    if path.device in AVR:
        return (bytes(cpu.sram[:cpu.sp - 48]),)
    return (bytes(cpu.mem_read(RAM, 0x3F00)), bytes(cpu.mem_read(RAM + 0x4000, 0x1C000)),
            bytes(cpu.mem_read(0x10000000, 0x10000)))


class LampProperties(unittest.TestCase):
    def test_saved_step_and_switch_payload(self):
        self.assertEqual(set(THREE_SAVED), modeling.THREE)
        for did, (dim, switch) in LEVELS.items():
            for p in receivers(did):
                with self.subTest(device=did, entry=hex(p.entry)):
                    if did in THREE_SAVED:
                        saved = RAM + THREE_SAVED[did]
                        for key, val, step, stored in (
                            (0xD3, 1, 0, 0), (0xD1, 45, 2, 0), (0xD3, 0, 0, 2),
                            (0xD3, 0, 0, 2), (0xD3, 1, 2, 2), (0xD1, 75, 3, 2),
                            (0xD3, 1, 2, 2), (0xD1, 0, 1, 2), (0xD3, 0, 0, 1),
                        ):
                            p.send(10, key, val)
                            p.send(11, 0xD3, 1 - int(bool(step)))
                            self.assertEqual((p.read(RAM + dim), p.read(saved)), (step, stored))
                    p.send(10, 0xD3, 1)
                    p.send(10, 0xD1, 45)
                    p.send(10, 0xD3, 0)
                    state = RAM + (switch or dim)
                    lit = 2 if switch is None else 1
                    for value in (0, 1, 2, 3, 4, 5, 254, 255):
                        for initial in (0, 1):
                            p.send(10, 0xD3, initial)
                            p.send(10, 0xD3, value)
                            expected = initial if did == "ad200proii_mask" and value > 1 else bool(value & 3)
                            self.assertEqual(p.read(state), lit * expected)
                            decoded = modeling.switch(did, value)
                            self.assertEqual(initial if decoded is None else decoded, expected)
                    p.send(10, 0xD3, 1)
                    p.send(10, 0xD1, 45)
                    p.send(10, 0xD3, 0)
                    p.send(10, 0xD1, 75)
                    p.send(10, 0xD3, 1)
                    expected = 45 if did in modeling.RESTORE_DIM | modeling.THREE else 75
                    self.assertEqual(p.read(RAM + dim), modeling.slot(did, expected))

    def quiet(self, path, address, prop, values):
        before = memory(path)
        for value in values:
            path.send(address, prop, value)
            if memory(path) != before:
                self.fail((path.device, hex(path.entry), address, hex(prop), value, "RAM changed"))

    def test_native_receive(self):
        self.assertEqual(set(LEVELS), modeling.LEVEL)
        self.assertEqual(set(MODE_SAVED), modeling.PERCENT)
        self.assertEqual({d for d, (_, s) in LEVELS.items() if s is not None}, modeling.SWITCH)
        visited = set()
        for did in sorted(catalog.LAMPS):
            for p in receivers(did):
                visited.add(did)
                with self.subTest(device=did, entry=hex(p.entry)):
                    # Check the active group with a real, changing write before
                    # interpreting silence on any other property.
                    p.send(10, 0xB1, 1)
                    initial = p.manual(30)
                    self.assertNotEqual(initial, p.manual(70))
                    self.assertEqual(p.manual(30), initial)
                    # Some dispatchers set a common "property seen" bit for
                    # every unknown A9. Establish it with an unrelated key.
                    p.send(10, 0xDF, 0)
                    self.quiet(p, 10, 0xC3, (18, 28, 40, 55, 60, 100))
                    if did not in catalog.MODELING_CCT:
                        for address in (12, 10, 80):
                            self.quiet(p, address, 0xD8, (17, 18, 28, 40, 55, 60, 100, 101))
                    if did not in LEVELS:
                        self.quiet(p, 10, 0xD1, (1, 30, 55, 100, 0))
                        self.quiet(p, 10, 0xD3, (1, 0))
                        self.quiet(p, 10, 0xD6, (2, 1, 0))
                    else:
                        self.brightness(p)
                    self.assertEqual(p.read(p.power), initial[0])
                    if did in catalog.RX - catalog.FEC_ECHO:
                        # B1 00 selects TTL. The three known E6 paths are
                        # checked separately from the display service in verify_fec.
                        p.send(10, 0xB1, 0)
                        p.send(10, 0xDF, 0)
                        for address in (12, 10, 80):
                            self.quiet(p, address, 0xD2, (0, 30, 60, 61))
                            self.quiet(p, address, 0xE6, (159, 160, 166, 169, 171, 178, 179))
        self.assertEqual(visited, catalog.LAMPS)

    def brightness(self, path):
        did = path.device
        dim, switch = LEVELS[did]
        if switch is not None:
            for on in (1, 0, 1):
                path.send(10, 0xD3, on)
                self.assertEqual(path.read(RAM + switch), on)
                path.send(12, 0xD3, 1 - on)
                self.assertEqual(path.read(RAM + switch), on)
        else:
            # With an empty restore slot ON is silent. The saved-step
            # test above also exercises ON after a nonzero level and OFF.
            self.assertIn(did, THREE_SAVED)
            self.quiet(path, 10, 0xD3, (1, 0))
        for value in range(101):
            path.cpu.mem_write(RAM + dim, b"\x41")
            path.send(10, 0xD1, value)
            target = modeling.slot(did, value)
            level = 65 if target is None else target
            self.assertEqual(path.read(RAM + dim), level, (did, value))
            path.send(12, 0xD1, 95 if value < 50 else 11)
            self.assertEqual(path.read(RAM + dim), level, (did, "wrong group", value))
        if switch is not None:
            path.send(10, 0xD3, 0)
            path.send(80, 0xD3, 1)
            self.assertEqual(path.read(RAM + switch), int(did != "p2400"))
        path.send(10, 0xD1, 21)
        path.send(80, 0xD1, 92)
        self.assertEqual(path.read(RAM + dim), modeling.slot(did, 21 if did == "p2400" else 92))
        if did not in MODE_SAVED:
            self.quiet(path, 10, 0xD6, (2, 1, 0))
            return
        path.send(10, 0xD3, 1)
        saved = MODE_SAVED[did]
        broadcast = 2 if did == "p2400" else 1
        for group, key, value, active, retained in (
            (10, 0xD6, 0, 1, 1), (12, 0xD6, 1, 1, 1), (10, 0xD6, 1, 2, 2),
            (10, 0xD6, 2, 2, 2), (10, 0xD6, 255, 2, 2), (10, 0xD3, 0, 0, 2),
            (10, 0xD6, 0, 0, 2), (10, 0xD3, 1, 2, 2), (80, 0xD6, 0, broadcast, broadcast),
            (80, 0xD6, 1, 2, 2), (10, 0xD6, 0, 1, 1),
        ):
            path.send(group, key, value)
            self.assertEqual((path.read(RAM + switch), path.read(RAM + saved)),
                             (active, retained), (group, hex(key), value))

    def test_pack_lamps(self):
        image = _image("p2400")
        for a, b in ((10, 11), (11, 10), (9, 0), (10, 10)):
            pack = dual.Pack(image)
            pack.bind(a, b)

            def observe(group, prop, value):
                pack.call(dual.RX, group, prop, value)
                return tuple(pack.u.mem_read(RAM + offset, 1)[0]
                             for offset in (0x1D6, 0x1D7, 0x1D8, 0x10C, 0x10E, 0x128))

            with self.subTest(groups=(a, b)):
                same = a == b
                peer = (65, 1, 1) if same else (0, 0, 0)
                observe(a, 0xD3, 1)
                self.assertEqual(observe(a, 0xD1, 65), (65, 1, 1, *peer))
                # When both channels share an address, D1 and D3 reach
                # both heads. The mode handler stops at the first match.
                self.assertEqual(observe(a, 0xD6, 1), (65, 2, 2, *peer))
                if not same:
                    observe(b, 0xD3, 1)
                    observe(b, 0xD1, 45)
                    peer = (45, 2, 2)
                    self.assertEqual(observe(b, 0xD6, 1), (65, 2, 2, *peer))
                for prop, value in ((0xD1, 85), (0xD3, 0), (0xD6, 0)):
                    self.assertEqual(observe(80, prop, value), (65, 2, 2, *peer))
                off = (65, 0, 1) if same else peer
                self.assertEqual(observe(a, 0xD3, 0), (65, 0, 2, *off))
                self.assertEqual(observe(a, 0xD3, 1), (65, 2, 2, *peer))


if __name__ == "__main__":
    unittest.main()
