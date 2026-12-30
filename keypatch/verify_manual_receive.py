"""Replay real A9 handlers down to native M storage and relay mute flags.

The expected values describe stored detents, not measured flash energy.
Use the board's assigned A slot. Over-the-air addresses are never table indices.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
import unittest

import common
import feature_catalog as catalog
import verify_direct_ev as ev
from devices import load
from verify_hss import _original
from verify_panel_ui import _image

RAM = 0x20000000
# Independent observations of the M slot used by the A9 dispatcher.
# The table for P2400 has a different shape and a combined power budget.
SLOTS = {
    "ad100": 0x19D, "ad100proii": 0x116, "ad1200": 0x1A0,
    "ad200": 0x185, "ad200a": 0x069, "ad200_v1": 0x061,
    "ad200proii_mask": 0x010, "ad300": 0x1CD, "ad300proii": 0x09F,
    "ad400": 0x133, "ad400proii": 0x002, "ad600pro": 0x13F, "ad600proii": 0x0A4,
    "ad600bmii": 0x10F, "ad600bm_g3": 0x14D, "luxmaster": 0x185,
    "it30proc": 0x58B, "it30prof": 0x53F, "it30prol": 0x591,
    "it30pron": 0x547, "it30proo": 0x585, "it30pros": 0x58D,
    "it32_wz": 0xB06, "it32": 0x1000FF21, "it32r": 0x1000FF21,
    "tt350c": 0x063, "tt350f": 0x079, "tt350n": 0x067, "tt350o": 0x069,
    "tt350p": 0x169, "tt350s": 0x067, "v350c": 0x07F,
    "v350f": 0x173, "v350n": 0x069, "v350o": 0x069, "v350s": 0x061,
    "v100c": 0x51F, "v100f": 0x4D1, "v100n": 0x4E1, "v100o": 0x51B, "v100s": 0x521,
    "v1midc": 0x577, "v480c": 0x57B, "v480f": 0x529, "v480n": 0x539, "v1mido": 0x573, "v480o": 0x573,
    "v480s": 0x579, "v1midn": 0x539, "v1mids": 0x579, "v1midf": 0x529, "v860iin_g3": 0x40E,
    "v1c": 0x4C6, "v1f": 0x45F, "v1n": 0x584, "v1o": 0x179,
    "v1p": 0x3C7, "v1s": 0x4A8, "v1proc": 0x4DA, "v1prof": 0x46C,
    "v1pron": 0x590, "v1proo": 0x186, "v1pros": 0x4B7,
    "v860iiic": 0x4C8, "v860iiif": 0x56E, "v860iiin": 0x582,
    "v860iiio": 0x4F4, "v860iiis": 0x4AE,
    "x1rc": 0x128, "x1rn": 0x10E, "x1rs": 0x112, "xr": 0x09E, "xrs": 0x094,
}
# M slot, mute bit, entry displacement for the three G1 external receivers.
G1 = {
    "x1rc_g1": (0x2302, 0x227E, 16),
    "x1rn_g1": (0x21DD, 0x215A, 20),
    "x1rs_g1": (0x22D9, 0x2276, 18),
}
MUTE = {"x1rc": 0x16E, "x1rn": 0x16C, "x1rs": 0x16E, "xr": 0x0EE, "xrs": 0x0E2}
AVR = catalog.AVR | catalog.G1_RELAY | {"ad600", "ad600m"}
EIGHT = {"ad200_v1", "ad600bm_g3", "ad600", "ad600m", "tt350c", "v350c",
         "x1rc", "xr", "x1rc_g1"} | {d for d in catalog.AVR if d.endswith("c")}
SIX = (catalog.COMPACT | catalog.AVR | {"v860iin_g3"}) - EIGHT
PASS_FE = {"x1rn", "x1rs", "xrs"}


def expected(device, code, limit=None):
    if code == 254:
        return 254 if device in PASS_FE else 0
    if code > 130:
        return 255
    if limit is None:
        limit = 80 if device == "ad600bm_g3" else 100
    v = min(code, limit)
    if device in ("x1rn_g1", "x1rs_g1"):
        return (((v * 3 + 1) // 10) * 10 + 1) // 3
    if device in EIGHT | SIX:
        return (v * 3 + 1) // 10 * (8 if device in EIGHT else 6) // 3
    return v


@dataclass
class Path:
    device: str
    entry: int
    cpu: object
    power: int
    mute: int | None = None

    def read(self, addr):
        return self.cpu.sram[addr] if self.device in AVR else self.cpu.mem_read(addr, 1)[0]

    def send(self, group, key, value, *, budget=None):
        if self.device in AVR:
            cpu = self.cpu
            sp = cpu.sp
            cpu.regs[24], cpu.regs[22], cpu.regs[20] = group, key, value
            if not cpu.run(self.entry, max_insns=2500 if budget is None else budget) or cpu.sp != sp:
                raise AssertionError((self.device, group, key, value, cpu.stop_reason))
        else:
            ev._prop(self.cpu, self.entry, group, key, value, budget=500 if budget is None else budget)

    def manual(self, value, group=10):
        self.send(group, 188, value)
        return self.read(self.power), self.read(self.mute) if self.mute is not None else None

    def addresses(self):
        """Select each supported slot, keeping a separate local M row intact."""
        from verify_receiver_groups import selector

        d, first = self.device, self.power
        if d in AVR:
            s = load(d).SPEC
            addr = s["x1r_ext"]["gr_addr"] if d in G1 else s["flash_ext"]["ext_gr_ram"]
            base = int(d in ("ad600", "ad600m"))
        elif d == "ad600bm_g3":
            addr, base = RAM + 0x11F, 1
        else:
            addr, base = selector(d, ev._arm(d, _original(d))[-1])
        native = {"v860iin_g3": (3, 0xF7), "ad600bm_g3": (5, 0xCFC)}.get(d)
        for i in range(16):
            group = (i + 10) & 15
            if d in AVR:
                self.cpu.sram[addr] = base + i
            elif native:
                rows, shadow = native
                self.cpu.mem_write(addr, bytes([min(rows, i+1)]))
                self.cpu.mem_write(RAM + shadow, bytes([0x81 + i if i >= rows else 0]))
                self.power = first + min(rows-1, i)
            else:
                self.cpu.mem_write(addr, bytes([group if base == 10 else base + i]))
            yield group


def paths(d, image):
    m = load(d)
    if d in AVR:
        s = m.SPEC
        u = ev.g1_fri.AvrEmu(ev.fri.unpack_fri(image)["payload"])
        if d in G1:
            x = s["x1r_ext"]
            u.load_data_section(x["df"])
            u.sram[x["gr_addr"]] = 0
            power, mute, adjust = G1[d]
            yield Path(d, x["rf_entry"] - adjust, u, power, mute)
        else:
            p, f = s["power_spec"], s["flash_ext"]
            u.load_data_section(p["df"])
            studio = d in ("ad600", "ad600m")
            slot = 1 if studio or f["gr_1based"] else 0
            u.sram[f["wireless_ram"]] = 4
            u.sram[f["ext_gr_ram"]] = int(studio)
            u.sram[p["dial_up"]["gr_ram"] if studio else f["gr_ram"]] = slot
            yield Path(d, f["rf_entry"] - 4, u, p["pwr_arr"] + slot)
        return

    if m.DEVICE["image"].lower().endswith(".dfu"):
        image = ev.dfuse.unpack_dfu(image)["payload"]
    if d == "ad600bm_g3":
        entries, mem = (0x0800BCD8,), {RAM + 0x11F: 1}
    else:
        entries, _, _, mem = ev._arm(d, _original(d))
    if d == "ad200proii_mask":
        mem[m.RAM_HEAD_TYPE] = 1  # a supported head, not an unidentified accessory
    for entry in entries:
        u = ev._selector_cpu(image, m.DEVICE["base"], mem)
        slot = SLOTS[d]
        yield Path(d, entry, u, slot if d in catalog.IT32 else RAM + slot,
                   RAM + MUTE[d] if d in MUTE else None)


def exercise(path, *, high=False, limit=None):
    d = path.device
    path.send(10, 177, 1)
    path.send(80, 179, int(high))
    for code in (*range(256), 254, 0, 254, 130, 254, 131, 80):
        actual = path.manual(code)
        want = expected(d, code, limit)
        if actual != (want, int(want == 255) if path.mute else None):
            raise AssertionError((d, hex(path.entry), high, code, actual, want))
    # A different single group cannot turn a live output off or re-enable it.
    for code in (0, 100, 130, 131, 254, 255, 30):
        current = path.manual(code, 80)
        if current[0] != expected(d, code, limit):
            raise AssertionError((d, hex(path.entry), "ALL", code, current))
        if current != path.manual(0 if current[0] == 255 else 255, 11):
            raise AssertionError((d, hex(path.entry), "wrong group", code))
    return path


class ManualIngress(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(set(SLOTS) | AVR | {"p2400"}, catalog.LAMPS | catalog.RELAY)
        self.assertEqual(set(MUTE) | set(G1), catalog.RELAY)
        self.assertEqual(EIGHT | SIX | {"x1rn_g1", "x1rs_g1"}, catalog.RX_THIRDS)
        self.assertEqual(PASS_FE, catalog.RX_FORWARD_OD)

    def test_g1_legacy_shoe_calls(self):
        for d, entry in (("x1rn_g1", 0x2424), ("x1rs_g1", 0x1CE2)):
            original = next(paths(d, _original(d))).cpu
            patched = next(paths(d, _image(d))).cpu
            for mode, code in product((0, 1), range(256)):
                if code in (83, 87, 90, 93, 97, 100):
                    continue
                for cpu in (original, patched):
                    cpu.regs[24], cpu.regs[22] = code, mode
                    self.assertTrue(cpu.run(entry, max_insns=100), cpu.stop_reason)
                self.assertEqual(original.regs[24:26], patched.regs[24:26], (d, mode, code))

    def test_g1_shoe_extension(self):
        # Follow BC through native M storage and the separate shoe converters.
        # Independent vectors include the last legacy detent and all six new ones.
        codes = (80, 83, 87, 90, 93, 97, 100)
        for d, entry, outputs in (
            ("x1rn_g1", 0x2424, ((72, 68, 64, 60, 56, 52, 48), (60, 56, 52, 48, 44, 40, 36))),
            ("x1rs_g1", 0x1CE2, ((240, 239, 238, 236, 235, 234, 232), (231, 230, 229, 228, 227, 226, 225))),
        ):
            path = next(paths(d, _image(d)))
            path.send(10, 177, 1)
            cpu = path.cpu
            for mode, values in enumerate(outputs):
                for code, value in zip(codes, values):
                    stored, mute = path.manual(code)
                    self.assertEqual((stored, mute), (code, 0))
                    for trim in ((0, 30, 60) if d == "x1rn_g1" else (30,)):
                        if d == "x1rn_g1":
                            cpu.sram[0x21B0] = trim
                        sp = cpu.sp
                        cpu.regs[24], cpu.regs[22] = stored, mode
                        self.assertTrue(cpu.run(entry, max_insns=100), cpu.stop_reason)
                        self.assertEqual(cpu.sp, sp)
                        self.assertEqual(cpu.regs[24] + 256 * cpu.regs[25],
                                         max(0, value + 2 * (trim - 30)), (d, code, mode, trim))

    def test_receiver_build_limits(self):
        # Keep the oracle for native slots independent of the Studio detent
        # projection. Include fixed ranges and the 512-only and 8192 builds.
        for d in sorted(set(SLOTS) | AVR):
            info = load(d).DEVICE
            defaults = common.normalize_options(info, {})
            disabled = {opt: False for opt in ("unlock_512", "unlock_1024", "overdrive_11")
                        if opt in defaults}
            variants = [disabled]
            if d == "ad100proii":
                variants.extend({"min_power": floor} for floor in ("256", "512", "1024"))
            for key in ("unlock_512", "unlock_8192"):
                if key in defaults:
                    variants.append({**disabled, key: True})
            for options in variants:
                with self.subTest(device=d, options=options):
                    normalized = common.normalize_options(info, options)
                    limit, _ = catalog.manual_receiver(d, normalized)
                    for path in paths(d, _image(d, **options)):
                        exercise(path, limit=limit)

    def test_all_codes(self):
        for d in sorted(set(SLOTS) | AVR):
            image = _image(d)
            for path in paths(d, image):
                with self.subTest(device=d, entry=hex(path.entry)):
                    for high in (False, True, False):
                        exercise(path, high=high)

    def test_address_and_mute(self):
        for d in sorted(set(SLOTS) | AVR):
            image = _image(d)
            for path in paths(d, image):
                with self.subTest(device=d, entry=hex(path.entry)):
                    for group in path.addresses():
                        path.send(group, 177, 1)
                        for code in (30, 130, 254, 131, 255, 70):
                            got = path.manual(code, group)
                            want = expected(d, code)
                            self.assertEqual(got[0], want, (d, group, code))
                            if path.mute is not None:
                                self.assertEqual(got[1], int(want == 255))
                            for other in ((group + 1) & 15, 0x10, 0x51, 255):
                                self.assertEqual(path.manual(0 if want else 255, other), got,
                                                 (d, group, other, code))
                        self.assertEqual(path.manual(255, 80)[0], 255)
                        self.assertEqual(path.manual(50, 80)[0], expected(d, 50))

    def test_relay_modes(self):
        for d, ar in product(sorted(catalog.RELAY), (False, True)):
            image = _image(d, anti_replay=ar)
            for path in paths(d, image):
                with self.subTest(device=d, ar=ar):
                    exercise(path)
                    if d == "x1rc":
                        # The live mask is 3. A leaked lookup pointer changes unrelated bits.
                        self.assertEqual(path.read(RAM + 0x132), 3)


if __name__ == "__main__":
    unittest.main()
