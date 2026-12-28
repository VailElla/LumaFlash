"""V-series physical menu, settings codec and inter-model receiver replay."""

from itertools import product
from unittest import TestCase, main

from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
from unicorn.arm_const import UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP

from devices import load
from families import cm4_v100 as v, compact_preferences as prefs, mode_radio
from mode_touch_replay import Radio
from verify_panel_ui import _Compact, _image


class TouchLink(TestCase):
    def test_compact_settings_to_radio(self):
        for device in prefs.LAYOUT:
            with self.subTest(device=device):
                image = _image(device)
                ui = _Compact(device, 3, image=image, manual=True)
                ui.set(load(device).SPEC.id_addr, 5)
                ui.open_menu()
                link = mode_radio.ROW
                tx = Radio(device, image, 0x5261, u=ui.uc)
                self.assertFalse(tx.byte(tx.state))
                for goal, slot in enumerate((link, 0x14, v.AR_OFF_ROW)):
                    ui.reveal(slot)
                    ui.tap(slot)
                    self.assertEqual(ui.text(ui.word(ui.ram + link + 8)), "开")
                    self.assertEqual(ui.text(ui.word(ui.ram + link + 4)), "Mode Link")
                    tx.verify_receivers(image, goal)
                    if device == "v480s":
                        tx.verify_receivers(_image("luxmaster"), goal, device="luxmaster", wire=tx.wire)
                ui.reveal(link)
                ui.tap(link)
                tx.wire.clear()
                tx.poll(6500)
                self.assertFalse(tx.wire or tx.byte(tx.state))
                rx = _Compact(device, 4, image=image, manual=True)
                rx.open_menu()
                self.assertFalse(rx.word(rx.ram + link))

    def test_checked_persistence_and_legacy_records(self):
        for d in (*prefs.LAYOUT, *prefs.RC9):
            with self.subTest(device=d):
                s = load(d).SPEC
                ram = s.ext_sl.ext_sram
                u = v._uc_create(s, _image(d))
                compact = d in prefs.LAYOUT
                store, read, _ = prefs.LAYOUT[d][1:] if compact else prefs.RC9[d]
                page, data = 0x20037a00, 0x20037600
                u.mem_write(ram + 0x13, b"\x5a")

                def invoke(pc, writing, index=0):
                    u.reg_write(R0, page)
                    u.reg_write(R1 if writing else R2, data + index)
                    end = pc + 4 + (2 if not compact and not writing and d != "v100s" else 0)
                    u.emu_start(pc | 1, end, count=500)
                    self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (end, v.UC_STACK))

                for flags, linked in product(range(16 if compact else 2), (0, 1)):
                    values = bytes((flags >> k) & 1 for k in range(4 if compact else 1))
                    dest = ram + (prefs.TX if compact else prefs.CENTER)
                    u.mem_write(dest, values)
                    u.mem_write(data, bytes((31, 5)))
                    u.mem_write(page, b"\x5a" + bytes(79))
                    u.mem_write(ram + mode_radio.STATE, bytes((linked,)))
                    invoke(store, True)
                    if compact:
                        invoke(store + 6, True, 1)
                    record = bytes(u.mem_read(page, 80))
                    self.assertEqual(record[1] & 31, 31)
                    if compact:
                        self.assertEqual(record[2] & 31, 5)
                    for bit in range(-1, 6 if compact else 3):
                        buf = bytearray(record)
                        if bit >= 0:
                            buf[1 + bit // 3] ^= 32 << (bit % 3)
                        u.mem_write(page, bytes(buf))
                        u.mem_write(ram + mode_radio.STATE, b"\xff")
                        u.mem_write(dest, b"\xff" * len(values))
                        invoke(read, False)
                        if compact:
                            invoke(read + 6, False, 1)
                        self.assertEqual(u.mem_read(ram + mode_radio.STATE, 1)[0], linked if bit < 0 else 0)
                        if bit < 0:
                            self.assertEqual(u.mem_read(dest, len(values)), values)


if __name__ == "__main__":
    main()
