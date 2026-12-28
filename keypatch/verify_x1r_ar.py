"""Exercise G1 X1T to X1R FIFO paths on locally supplied, pinned images."""

from functools import lru_cache
from pathlib import Path
import unittest

import common
import fri
from devices import load
from families import panel_fri, x1r_mode
from families.g1_fri import AvrEmu

KEY = 0x6B21


@lru_cache(None)
def build(name, enabled=True):
    mod = load(name)
    path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
    if not path.is_file():
        raise unittest.SkipTest(f"No local input for {name}")
    source = common.checked_source(mod.DEVICE, path.read_bytes())
    options = {"anti_replay": enabled}
    data, _ = mod.apply(source, KEY, options)
    common.validate_patch_output(mod.DEVICE, source, data, options=options)
    return mod.SPEC, data, fri.unpack_fri(data)["payload"]


def radio(spec, image):
    cpu = AvrEmu(image)
    cpu.load_data_section((spec.get("x1r_ext") or spec["x1t_ext"])["df"])
    cpu.sram[spec["flag_addr"]] = 2
    cpu.sram[spec["ar_ext"]["ch_ram"]] = 7
    cpu.sram[spec["id_addr"]] = 37
    return cpu


class LegacyReceiver(unittest.TestCase):
    def test_data_copy_matches_startup(self):
        for mount in "cns":
            for enabled in (False, True):
                with self.subTest(mount=mount, ar=enabled):
                    spec, _, image = build("x1r" + mount + "_g1", enabled)
                    start = spec["x1r_ext"]["df"]
                    end = spec["payload_size"]
                    work = spec["ar_ext"]["sram_base"]
                    # Run __do_copy_data alone. Stopping before __do_clear_bss
                    # keeps any accidental writes beyond .data visible.
                    pc = spec["bss_cpi_addr"]
                    actual, startup = AvrEmu(image), AvrEmu(image)
                    for cpu in (actual, startup):
                        cpu.sram[0x2000:] = b"\xA5" * (len(cpu.sram) - 0x2000)
                    self.assertTrue(startup.run(pc - 36, sentinel=pc - 10), startup.stop_reason)
                    actual.load_data_section(start)
                    self.assertEqual(actual.sram[work:work + 49], b"\xA5" * 49)
                    self.assertEqual(actual.sram, startup.sram)
                    self.assertEqual(panel_fri.data_end(image), end)
                    self.assertEqual(actual.sram[0x2000:0x2000 + end - start], image[start:end])

    def test_cross_mount(self):
        plain = bytes.fromhex("D5090001")
        for mount in "cns":
            tx, _, image = build("x1t" + mount)
            cpu = radio(tx, image)
            frames = []

            def capture(e):
                ptr = e.regs[22] | (e.regs[23] << 8)
                frames.append(bytes(e.sram[ptr:ptr + e.regs[20]]))

            cpu.stubs[tx["ar_ext"]["write_burst_fn"]] = capture
            cpu.sram[0x2100:0x2104] = plain
            cpu.regs[24], cpu.regs[25], cpu.regs[22] = 0, 0x21, 4
            self.assertTrue(cpu.run(tx["ar_ext"]["tx_fifo_addr"]), cpu.stop_reason)
            self.assertEqual([len(f) for f in frames], [12])
            for target in "cns":
                with self.subTest(tx=mount, rx=target):
                    rx, _, image = build("x1r" + target + "_g1")
                    ar = rx["ar_ext"]
                    unit = radio(rx, image)
                    dst = ar["rx_buffer"]

                    def receive(e):
                        ptr = e.regs[22] | (e.regs[23] << 8)
                        self.assertEqual(e.regs[20], 12)
                        e.sram[ptr:ptr + 12] = frames[0]

                    unit.stubs[ar["read_burst_fn"]] = receive
                    site, _ = ar["rx_calls"][-1]
                    for expected in (plain, bytes(4)):
                        self.assertTrue(unit.run(site - 6, sentinel=site + 2), unit.stop_reason)
                        self.assertEqual(unit.sram[dst:dst + 4], expected)

    def test_sizes_and_integrity(self):
        for mount in "cns":
            name = "x1r" + mount + "_g1"
            mod = load(name)
            for enabled in (False, True):
                with self.subTest(name=name, ar=enabled):
                    spec, data, image = build(name, enabled)
                    opts = {"anti_replay": enabled}
                    base, mask = panel_fri.restore(data, x1r_mode.SIZE)
                    old = fri.unpack_fri(base)["payload"]
                    self.assertEqual(len(old), spec["payload_size"] + (834 if enabled else 0))
                    self.assertEqual(mask, enabled)
                    self.assertLessEqual(len(old), 16 * 1024)
                    self.assertEqual(len(image), len(old) + x1r_mode.SIZE)
                    self.assertLessEqual(len(image), 18 * 1024)
                    self.assertTrue(all(ok for ok, _ in mod.verify(data, KEY, opts)))
                    for index in (32, -1):
                        damaged = bytearray(image)
                        damaged[index] ^= 1
                        altered = fri.repack_fri(data, bytes(damaged))
                        self.assertFalse(all(ok for ok, _ in mod.verify(altered, KEY, opts)))


if __name__ == "__main__":
    unittest.main()
