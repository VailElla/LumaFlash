"""Reinstall across builds of the same pinned image using native storage routines."""
from __future__ import annotations

import importlib
import itertools
import sys
import unittest
from pathlib import Path

import feature_catalog as catalog
import verify_direct_ev as ev
from verify_hss import _original

from devices import load

IT30 = Path(__file__).resolve().parents[1] / "devices/it30pros/gr_scroll"


class Upgrade(unittest.TestCase):
    def test_xpro_both_record_types(self):
        from verify_xpro_panel import Bench
        for did in catalog.XPRO:
            enabled, disabled = Bench(did), Bench(did, False)
            for flag, old in itertools.product(range(2), repeat=2):
                with self.subTest(device=did, tx=flag, cfn=old):
                    saved = enabled.record(old, flag)
                    mask, native = disabled.restore(saved)
                    self.assertEqual(enabled.restore(disabled.record(native, mask)), (flag, old))

    def test_segment_tx_rx_and_standby(self):
        from verify_segment_panel import Bench
        for did in catalog.COMPACT:
            enabled, disabled = Bench(did), Bench(did, 60)
            for flags, standby in itertools.product(range(4), range(2)):
                with self.subTest(device=did, settings=flags, standby=standby):
                    st, mask, _ = disabled.read(enabled.store(standby, flags))
                    self.assertEqual(enabled.read(disabled.store(st, mask)), (standby, flags, 0))

    def test_pro_shadow_when_menu_or_codec_is_hidden(self):
        from verify_x3pro_panel import (
            ENTRIES,
            SHADOW_RAM,
            TTL_PROTO_RAM,
            _Transmitter,
            build,
        )

        from families.x3pro_step_ttl_panel_code import ENTRIES as STEP_ENTRIES

        for did in catalog.X3_PRO:
            cfg = load(did).SPEC.extras
            normal = _Transmitter(did, build(did))
            for switches in ({"native_ttl": False}, {"touch_ui": False}):
                other = _Transmitter(did, build(did, **switches))
                for choice in (1, 0):
                    with self.subTest(device=did, switches=switches, tx=choice):
                        normal.call(ENTRIES["panel_reset"])
                        normal.u.mem_write(TTL_PROTO_RAM, bytes([choice]))
                        for source, dest in ((normal, other), (other, normal)):
                            source.call(cfg.unpack_settings - 0x2E4)
                            data = bytes(source.u.mem_read(SHADOW_RAM, 224))
                            self.assertEqual(data[217], choice)
                            dest.u.mem_write(SHADOW_RAM, data)
                            receiver = STEP_ENTRIES if dest is other and switches.get("touch_ui") is False else ENTRIES
                            dest.call(receiver["panel_boot"])
                        self.assertEqual(normal.u.mem_read(TTL_PROTO_RAM, 1)[0], choice)

    def test_x3_native_shadow(self):
        from verify_x3_controls import X3
        from x3_brand_ttl import X3_BRAND_SPECS
        from x3c_canon_ttl import CTTL_PROTO_RAM

        for did in catalog.X3:
            normal = X3(did)
            address = CTTL_PROTO_RAM if did == "x3c" else X3_BRAND_SPECS[did]["main"]["proto_ram"]
            base = normal.spec.save_shadow_ram
            other = X3(did, **{catalog.ttl_controls(did)["tx"][0]: False})
            for choice in (1, 0):
                with self.subTest(device=did, tx=choice):
                    normal.set(address, choice)
                    for src, dst in ((normal, other), (other, normal)):
                        src.call(src.pack)
                        data = bytes(src.uc.mem_read(base, 138))
                        self.assertEqual(data[address-base], choice)
                        dst.uc.mem_write(base, data)
                        dst.call(dst.spec.boot_clamp_fn)
                    self.assertEqual(normal.byte(address), choice)

    def test_compact_touch_keeps_both_choices(self):
        from verify_compact_panel import _image, _Panel
        from verify_compact_panel import compact_preferences as layout
        for did in catalog.V480:
            ram, pack, unpack, _ = layout.LAYOUT[did]
            normal = _Panel(did, _image(did))
            other = _Panel(did, _image(did, native_ttl=False))
            page = normal.word(((unpack - 8) & ~3) + 4 * normal.uc.mem_read(unpack - 12, 1)[0])
            for tx, rx, valid in itertools.product(range(2), repeat=3):
                with self.subTest(device=did, tx=tx, rx=rx, valid=valid):
                    normal.set(ram + 0x13, 0x5A if valid else 0)
                    normal.uc.mem_write(ram + layout.TX, bytes([tx, rx, 0, 0]))
                    for src, dst in ((normal, other), (other, normal)):
                        src.call(pack - 10, page)
                        dst.uc.mem_write(page, bytes(src.uc.mem_read(page, 80)))
                        dst.uc.mem_write(ram + layout.TX, bytes(4))
                        dst.call(unpack - 16)
                    self.assertEqual(normal.uc.mem_read(ram + layout.TX, 2), bytes([tx, rx]) if valid else bytes(2))

    def test_dot_matrix_record(self):
        from verify_speedlite_menu import board, call, cpu
        for did in catalog.DOT:
            raw, image, spec, _, ext, _ = board(did)
            source = cpu(image)
            other = cpu(load(did).apply(raw, 0x3112, options={"native_ttl": False})[0])
            sb = spec["settings_base"]
            save = ext["fs0f_hook_site"] + (8 if ext["fs0f_kind"] == "pro" else 6)
            read = ext["fl_entry"] + 0x74
            page = 0x20003000
            for flags in range(4):
                with self.subTest(device=did, flags=flags):
                    source.mem_write(sb, bytes(15) + bytes([flags]))
                    source.mem_write(page, bytes(80))
                    for src, dst in ((source, other), (other, source)):
                        call(src, save, page, page + 80, end=save + 234)
                        dst.mem_write(sb, bytes(16))
                        dst.mem_write(page, bytes(src.mem_read(page, 80)))
                        call(dst, read, page + 80, page, end=read + 230)
                        self.assertEqual(dst.mem_read(sb + 15, 1)[0], flags)

    def test_wz_record(self):
        from verify_it32_wz import Board, F, R, cold, pair, panel, put, sector
        for tx, rx in itertools.product((6, 10), repeat=2):
            with self.subTest(tx=tx, rx=rx):
                current = cold(Board())
                expected = bytes([0x60 + tx, 0xB0 + rx])
                current.u.mem_write(panel.STATE, expected)
                for next_board in (Board(pair(native_ttl=False)[1]), Board()):
                    put(current.u, R + 0x820, 1)
                    current.call(F + 0x1FEF0)
                    current = cold(next_board, sector(current))
                    self.assertEqual(current.u.mem_read(panel.STATE, 2), expected)

    def test_it30_dormant_menu_and_record_integrity(self):
        sys.path.insert(0, str(IT30))
        try:
            import settings
            import targets
            for did in targets.DEVICES:
                targets.select_device(did)
                ts = importlib.reload(settings)
                source = _original(did)
                dev = load(did)
                original = dev.apply(source, 0x5261)[0]
                ts.verify_settings(source, original)
                native = dev.apply(source, 0x5261, options={"tx_gr_scroll": False})[0]
                # The unmarked snapshot uses the legacy Shoot tag in byte 79.
                # No Gr metadata is present on a freshly reset compact panel.
                for key, optical, shoot in itertools.product(range(3), range(2), range(2)):
                    with self.subTest(device=did, key=key, optical=optical, shoot=shoot):
                        a, b = ts._cpu(native), ts._cpu(original)
                        ts._run(a, ts.FACTORY)
                        a.mem_write(0x2001FF94, bytes([shoot]))
                        a.mem_write(ts.KEY_AND_OPT, bytes([key, optical]))
                        record = ts._pack(a)
                        self.assertTrue(all(v in (0, 1) for v in record[41:46]))
                        ts._boot(b, record)
                        self.assertEqual(b.mem_read(0x2001FF94, 1)[0], shoot)
                        self.assertEqual(b.mem_read(ts.KEY_AND_OPT, 2), bytes([key, optical]))
                        self.assertEqual(ts._mask(b), targets.hw.initial)
                        ts._boot(a, ts._pack(b))
                        self.assertEqual(a.mem_read(ts.KEY_AND_OPT, 2), bytes([key, optical]))
                        self.assertEqual(a.mem_read(0x2001FF94, 1)[0], shoot)
                for gr, codec, lamp in itertools.product((False, True), repeat=3):
                    if gr and codec:
                        continue
                    switches = {"native_ttl": codec, "tx_gr_scroll": gr, "led_mgr": lamp}
                    hidden = dev.apply(source, 0x5261, options=switches)[0]
                    for flags in (0, 8, 16, 24, 25):
                        with self.subTest(device=did, switches=switches, flags=flags):
                            a, b = ts._cpu(original), ts._cpu(hidden)
                            ts._seed(a, 0xC223, 0)
                            a.mem_write(0x2001FF94, bytes([flags]))
                            a.mem_write(ts.KEY_AND_OPT, bytes([1, 1]))
                            record = ts._pack(a)
                            ts._boot(b, record)
                            loc = 0x2001FF94 if gr else 0x2001FF9C
                            self.assertEqual(b.mem_read(loc, 1)[0], flags)
                            saved = ts._pack(b)
                            ts._boot(a, saved)
                            self.assertEqual(ts._mask(a), 0x223)
                            self.assertEqual(a.mem_read(ts.KEY_AND_OPT, 2), bytes([1, 1]))
                            self.assertEqual(a.mem_read(0x2001FF94, 1)[0], flags)
                            self.assertEqual(int.from_bytes(a.mem_read(0x2001FF9A, 2), "little"), 0xC000)
                            broken = bytearray(record)
                            broken[41] ^= 0x20
                            ts._boot(b, bytes(broken))
                            self.assertEqual(b.mem_read(loc, 1)[0], 0)
                            # The last native record was interrupted. A previous
                            # verified selection can be recovered up to, never
                            # across, a native factory reset record.
                            if flags == 24:
                                for reset in (False, True):
                                    ts._run(b, ts.FACTORY)
                                    empty = ts._pack(b)
                                    b.mem_write(0x20000000, ts.RAM)
                                    b.mem_write(ts.FLASH_PAGE, b"\xff" * 0x800)
                                    b.mem_write(ts.FLASH_PAGE, record + (empty if reset else b"") + bytes(broken))
                                    ts._run(b, ts.LOAD)
                                    self.assertEqual(b.mem_read(loc, 1)[0], 0 if reset else flags)
                            ts._boot(b, record)
                            ts._run(b, ts.FACTORY)
                            ts._boot(a, ts._pack(b))
                            self.assertEqual(a.mem_read(0x2001FF94, 1)[0], 0)
        finally:
            try:
                if "settings" in locals():
                    targets.select_device("it30pros")
                    importlib.reload(settings)
            finally:
                sys.path.pop(0)

    def test_it30_tx_and_rx_with_hidden_menu(self):
        import speedlite_cm4_native_ttl as tx
        for did in catalog.IT30:
            src = _original(did)
            dev = load(did)
            image = dev.apply(src, 0x5261, options={"tx_gr_scroll": False})[0]
            spec = tx.SPEEDLITE_NATIVE_TTL_SPECS[did]
            base = dev.DEVICE["base"]
            _, labels = tx.plan_patches(did, base, gr=False)
            handlers, energy, profile, memory = ev._arm(did, src)
            for send, receive in itertools.product(range(2), repeat=2):
                with self.subTest(device=did, tx=send, rx=receive):
                    sent, waits = tx._uc_run_master_tx_hook(
                        spec, image, base, labels["master_tx_b9"], 10, 0xB9, 71, 0, linear=send, rx=receive)
                    self.assertEqual([key for _, key, _ in sent], [0xE0, 0xB9, 0xE5] if send else [0xB9])
                    if not send:
                        self.assertEqual(waits, [])
                    for entry in handlers:
                        cpu = ev._selector_cpu(image, base, memory)
                        cpu.mem_write(0x2001FF9C, bytes([(send << 3) | (receive << 4)]))
                        ev._prop(cpu, entry, 80, 0xC0, 3)
                        ev._prop(cpu, entry, 10, 0xB9, 72)
                        ev._prop(cpu, entry, 10, 0xE5, 160)
                        self.assertEqual((cpu.mem_read(energy, 1)[0], cpu.mem_read(profile, 1)[0]),
                                         (72, 3) if receive else (160, 1))


if __name__ == "__main__":
    unittest.main()
