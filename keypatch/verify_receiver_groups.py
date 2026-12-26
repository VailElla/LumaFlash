"""Replay directed B9 and E5 at every supported receive address.

Only the receiver address is changed. Keep the local power slot at a
known valid value. Never index the shorter native arrays by a wire ID.
"""

from __future__ import annotations

import unittest

import verify_direct_ev as ev
from verify_hss import _original, _put

R = 0x20000000
# Per-board EXT_GROUP. The first five layouts start at 1.
EXT = {
    "ad100": 0x487,
    "ad200": 0x421,
    "ad200_v1": 0x335,
    "ad200a": 0x370,
    "ad300": 0x495,
    "ad1200": 0x1440,
}


def selector(name, memory):
    if name in EXT:
        return R + EXT[name], int(name != "ad1200")
    if name in ev._MATRIX:
        return ev.cm0_speedlite._GR16_RAM_ADDR, 0
    if name == "tt350p":
        return ev.load(name)._EXT_GRP_ADDR, 0
    if name in ev._COMPACT:
        spec = ev.load(name).SPEC
        return spec.settings_base + len(spec.cfn_max_table) + 3, 0
    if (
        name in ev.legacy_direct.RECEIVERS
        or name in ev.cm4_proii.PROII_NTTL_SPECS
        or name == "ad100proii"
    ):
        return next(iter(memory.items()))
    (address,) = (a for a, value in memory.items() if value == 10)
    return address, 10


def thumb(name, original, image):
    dev = ev.load(name).DEVICE
    if dev["image"].lower().endswith(".dfu"):
        image = ev.dfuse.unpack_dfu(image)["payload"]
    handlers, energy, profile, memory = ev._arm(name, original)
    address, base = selector(name, memory)
    for handler in handlers:
        cpu = ev._selector_cpu(image, dev["base"], memory)

        # G3's dial wraps 1..3 (0x0800c806). Native D/E array cells
        # are not selectable. Do not feed them to the dispatcher.
        for index in range(3 if name == "v860iin_g3" else 16):
            _put(cpu, address, (base + index) % 16 if base == 10 else base + index)
            slot = energy + (index if name == "v860iin_g3" else 0)

            def receive(group, key, value, cpu=cpu, handler=handler, slot=slot):
                ev._prop(cpu, handler, group, key, value)
                return (
                    cpu.mem_read(slot, 1)[0],
                    cpu.mem_read(profile, 1)[0] if profile else None,
                )

            if name.startswith("v100"):
                manual = {
                    "v100s": 0x521,
                    "v100n": 0x4E1,
                    "v100o": 0x51B,
                    "v100f": 0x4D1,
                    "v100c": 0x51F,
                }[name]
                group = (index + 10) % 16
                for value in (53, 76):
                    receive(group, 0xBC, value)
                    receive((group + 1) % 16, 0xBC, 65)
                    if cpu.mem_read(R + manual, 1)[0] != value:
                        raise AssertionError(f"{name} BC group {group} mismatch")
                if index >= 5:
                    before = receive(80, 0xC0, 3)
                    for key in (0xB9, 0xE5):
                        if receive(group, key, 106) != before:
                            raise AssertionError(
                                f"{name} TTL changed on manual group {group}"
                            )
                    continue
            yield handler, index, receive


def avr(name, image):
    spec = ev.load(name).SPEC
    profile, value = ev.avr_direct.RX[name]
    layout = spec.get("flash_ext") or spec["x1r_ext"]
    addr = layout.get("ext_gr_ram", layout.get("gr_addr"))
    entry = layout["rf_entry"] - {"x1rc_g1": 16, "x1rn_g1": 20, "x1rs_g1": 18}.get(
        name, 4
    )
    cpu = ev.g1_fri.AvrEmu(ev.fri.unpack_fri(image)["payload"])
    if spec.get("power_spec"):
        cpu.load_data_section(spec["power_spec"]["df"])
    sp = cpu.sp

    def receive(group, key, power):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = group, key, power
        if not cpu.run(entry, max_insns=2000) or cpu.sp != sp:
            raise AssertionError(f"{name} {group}/{key:#x} failed to return")
        return cpu.sram[value], cpu.sram[profile]

    for index in range(16):
        cpu.sram[addr] = index + int(name == "ad600")
        yield entry, index, receive


def shot_traces(name, original, image):
    """Normal and HSS at each receiver entrance, never inferring light output."""
    handlers = ev._avr(name, image) if name in ev.avr_direct.RX else ev._thumb(name, original, image)
    for index, rx in enumerate(handlers):
        for high in (0, 1):
            for end in (0, 2):
                rx(80, 0xC0, 3)
                reference = rx(10, 0xB9, 64)
                rx(80, 0xB3, high)
                rx(80, 0xE0, 0x20 | high)
                direct = rx(10, 0xE5, 156)
                rx(11, 0xE5, 140)
                rx(80, 0xE5, 7)
                fallback = rx(10, 0xB9, 69)
                # Start a new preparation without finishing the previous one,
                # as after a lost packet or a cancelled half-press.
                rx(80, 0xB3, high)
                next_shot = rx(10, 0xB9, 64)
                ordinary = rx(10, 0xE5, 156)
                rx(80, 0xB4, end)
                legacy = rx(10, 0xB9, 64)
                yield dict(device=name, path=index, high=high, end=end, reference=reference, direct=direct,
                           fallback=fallback, next_shot=next_shot, ordinary=ordinary, legacy=legacy)


def echo_traces(name, original, image):
    """E6 must never act as a fallback level, even at either boundary."""
    handlers = ev._avr(name, image) if name in ev.avr_direct.RX else ev._thumb(name, original, image)
    for index, rx in enumerate(handlers):
        for high in (0, 1):
            for key, raw in ((0xB9, 64), (0xE5, 156)):
                rx(80, 0xC0, 3)
                rx(80, 0xB3, high)
                previous = rx(10, key, raw)
                for dst in (10, 11, 80):
                    for value in range(159, 180):
                        assert rx(dst, 0xE6, value) == previous, (name,index,high,key,dst,value)
                rx(80, 0xB4, 2)
                yield dict(device=name, path=index, high=high, key=key,
                           sample=previous[0], profile=previous[1], checks=63)


class ReceiveGroups(unittest.TestCase):
    def test_native_n_header_and_both_arrival_orders(self):
        # A real N sender carries C0=2 before B3 and E0=30/31. Test3
        # used to translate such an E5 back into the B9 domain.
        from itertools import product
        for name in ("it32", "it32r", "it32_wz"):
            original = _original(name)
            image = ev.load(name).apply(original, 0x6B21)[0]
            for rx in ev._thumb(name, original, image):
                for high, profile, version, order in product(
                        (0, 1), (2, 3), (0x30, 0x20), ("only", "first", "last")):
                    with self.subTest(model=name, hss=high, profile=profile,
                                      version=version, order=order):
                        rx(80, 0xC0, profile)
                        rx(80, 0xB3, high)
                        rx(80, 0xE0, version | high)
                        if order == "first":
                            rx(10, 0xB9, 152)
                        self.assertEqual(rx(10, 0xE5, 174), (174, 1))
                        if order == "last":
                            self.assertEqual(rx(10, 0xB9, 152), (174, 1))
                        self.assertEqual(rx(80, 0xB4, 2), (174, 1))
                        rx(80, 0xB3, high)
                        self.assertEqual(rx(10, 0xB9, 71), (71, profile))

    def test_overlay_return_to_standard(self):
        import feature_catalog as catalog
        for name in sorted(catalog.IT32 | catalog.V100):
            original = _original(name)
            image = ev.load(name).apply(original, 0x6B21)[0]
            (entry,), level, profile, memory = ev._arm(name, original)
            cpu = ev._selector_cpu(image, ev.load(name).DEVICE["base"], memory)
            cache = ev.speedlite_direct._OVERLAY[name if name in catalog.IT32 else "v100"][0]
            address, auto, standard = {
                "it32": (0x1000FA4C, 1, 0),
                "it32r": (0x1000FC00, 0, 1),
            }.get(name, (0x1000FE88, 3, 2))

            def feed(*frames):
                for f in frames:
                    ev._prop(cpu, entry, *bytes.fromhex(f))
                return tuple(cpu.mem_read(a, 1)[0] for a in (level, profile, cache))

            for end in ([], ["50b400"], ["50b402"]):
                for override in ([], ["50c004"]):
                    with self.subTest(model=name, end=end, profile=override):
                        _put(cpu, address, auto)
                        self.assertEqual(feed("50c003","50b300","50e020","0ab930",
                                              "0ae590",*end), (144,1,1))
                        _put(cpu, address, standard)
                        expect = 4 if override else 3
                        self.assertEqual(feed(*override, "50b300","50e020","0ab94d",
                                              "0ae5a2","50b402"), (77,expect,0))
                        _put(cpu, address, auto)
                        self.assertEqual(feed("50b300","0ab940","50b402"), (64,expect,0))

    def test_echo_never_changes_energy(self):
        count=0
        for name in sorted(ev._RECEIVERS):
            with self.subTest(device=name):
                original=_original(name)
                im=ev.load(name).apply(original,0x5261)[0]
                count+=sum(r["checks"] for r in echo_traces(name,original,im))
        self.assertEqual(count,88*4*63)

    def test_shared_delay_entries(self):
        """Verify timing-sensitive replacements against the entire pinned image."""
        import struct
        from families import legacy_direct as arm, avr_direct as avr

        for name, target in arm._WAIT.items():
            data = _original(name)
            layout = arm.RECEIVERS[name]
            base = ev.load(name).DEVICE["base"]
            self.assertEqual(data[target - base:target - base + 32], arm.DELAY32)
            self.assertEqual(data[layout.keep - base:layout.keep - base + 96], arm.DELAY32 * 3)
            sites = range(layout.keep, layout.keep + 96, 32)
            actual = {s: [] for s in sites}
            for s in sites:
                self.assertNotIn(struct.pack("<I", s | 1), data)
            for off in range(0, len(data) - 3, 2):
                if data[off + 1] & 0xF8 != 0xF0:
                    continue
                pc = base + off
                for s in sites:
                    if data[off:off + 4] == arm.t16_bl(pc, s):
                        actual[s].append(pc)
            self.assertEqual(tuple(map(tuple, actual.values())), arm._CALLS[name])
        for name, (gpio, _delay, keep) in arm._SPLIT.items():
            data = _original(name)
            base = ev.load(name).DEVICE["base"]
            self.assertEqual(data[keep - base:keep - base + 32], arm.DELAY32)
            self.assertEqual(data[gpio - base - len(arm._GPIO):gpio - base], arm._GPIO)
        for name, (keep, first, calls, last) in avr._DELAYS.items():
            data = ev.fri.unpack_fri(_original(name))["payload"]
            self.assertEqual(data[keep:keep + 40], avr._DELAY)
            self.assertEqual(data[first:first + 80], avr._DELAY * 2)
            for addr in (*calls, last):
                target = first + 40 if addr == last else first
                old, new = (ev.g1_fri._avr_call_auto(addr, dest) for dest in (target, keep))
                self.assertEqual(data[addr:addr + len(old)], old)
                self.assertEqual(len(old), len(new))

    def test_shot_arbitration(self):
        count = 0
        for name in sorted(ev._RECEIVERS):
            with self.subTest(device=name):
                original = _original(name)
                image = ev.load(name).apply(original, 0x5261)[0]
                for row in shot_traces(name, original, image):
                    count += 1
                    expected = (156, 1)
                    if name in ev._COMPACT:
                        expected = (ev.compact_direct._slot(name[-1], row["high"], 156), None)
                    self.assertEqual(row["direct"], expected, row)
                    self.assertEqual(row["fallback"], expected, row)
                    self.assertEqual(row["ordinary"], expected, row)
                    self.assertEqual(row["reference"][0], 64, row)
                    self.assertEqual(row["next_shot"], row["reference"], row)
                    self.assertEqual(row["legacy"], row["reference"], row)
        self.assertEqual(count, 88 * 2 * 2)

    def test_it30_gr_filter(self):
        for name in sorted(n for n in ev._RECEIVERS if n.startswith("it30pro")):
            with self.subTest(name=name):
                original = _original(name)
                image = ev.load(name).apply(
                    original, 0x5261, options={"tx_gr_scroll": True}
                )[0]
                for entry, index, rx in thumb(name, original, image):
                    group = (index + 10) % 16
                    with self.subTest(entry=hex(entry), group=group):
                        start = rx(80, 0xC0, 3)
                        standard = rx(group, 0xB9, 100 + index)
                        direct = rx(group, 0xE5, 140 + index)
                        self.assertEqual(
                            standard, (100 + index, 3) if index < 5 else start
                        )
                        self.assertEqual(
                            direct, (140 + index, 1) if index < 5 else start
                        )

    def test_address_isolation(self):
        self.assertEqual(len(ev._RECEIVERS), 83)
        for name in sorted(ev._RECEIVERS):
            with self.subTest(name=name):
                original = _original(name)
                opts = {"tx_gr_scroll": False} if name.startswith("it30pro") else {}
                image = ev.load(name).apply(original, 0x5261, options=opts)[0]
                cases = (
                    avr(name, image)
                    if name in ev.avr_direct.RX
                    else thumb(name, original, image)
                )
                for entry, index, rx in cases:
                    group = (10 + index) % 16
                    with self.subTest(entry=hex(entry), group=group):
                        rx(80, 0xC0, 3)
                        first = rx(group, 0xB9, 72)
                        second = rx(group, 0xB9, 121)
                        self.assertNotEqual(first, second)
                        if name not in ev._COMPACT:
                            self.assertEqual(second, (121, 3))
                        for other in range(16):
                            if other != group:
                                self.assertEqual(rx(other, 0xB9, 110), second, other)
                                self.assertEqual(rx(other, 0xE5, 140), second, other)
                        direct = rx(group, 0xE5, 160)
                        if name in ev._COMPACT:
                            self.assertEqual(
                                direct,
                                (ev.compact_direct._slot(name[-1], False, 160), None),
                            )
                        else:
                            self.assertEqual(direct, (160, 1))
                        self.assertEqual(rx(group, 0xB9, 121), second)
                        # The same addressed input is a fallback only between
                        # preparation boundaries, and never consumes a mask.
                        rx(80, 0xB3, 0)
                        self.assertEqual(rx(group, 0xE5, 160), direct)
                        self.assertEqual(rx(80, 0xE5, 9), direct)
                        self.assertEqual(rx(group, 0xB9, 121), direct)
                        rx(80, 0xB3, 0)
                        self.assertEqual(rx(group, 0xB9, 121), second)


if __name__ == "__main__":
    unittest.main()
