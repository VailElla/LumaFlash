"""Native dedicated controllers. Check events through the radio boundary."""
from pathlib import Path
import struct
import sys
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_LR as LR,
    UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
)

import antireplay
import feature_catalog as catalog
import mode_link
from families import mode_x3, x3_family as x, x3pro_family as p
from families.shoot_x3 import _clock
from families import x3pro_panel, x3pro_step_ttl_panel_code
from verify_hss import _Transmitter
from verify_it32_panel import get, put
from verify_panel_ui import _image
from verify_x3_controls import X3, profile
from verify_x3pro_panel import call, ENTRIES

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.sim.manager import StudioSimManager

KEY = 0x5261


class Small:
    def __init__(self, d, image, channel=18, ident=5, disabled=False, *, open_page=True):
        s = self.s = profile(d)
        self.d, self.base, self.q = d, mode_x3.X3, mode_x3.STATE
        u, self.state = x._uc_led_env(s, image, ident=ident, id_off=disabled)
        self.u = u
        self.ar = x.build_ar_injection(s, KEY)[1]
        put(u, s.channel_ram, channel)
        put(u, s.persisted_epoch_ram, 1, 2)
        self.ui = x.build_ui_injection(s, KEY, True, self.ar["font_ar_cn"], self.ar["ar_send_frame"])[1]

        def spi(cpu, pc, *_):
            if pc == s.cc2500_write_txfifo:
                data = bytes(cpu.mem_read(cpu.reg_read(R0), cpu.reg_read(R1)))
                self.state["rf"].append(("send_prop", data, None))
            cpu.reg_write(PC, cpu.reg_read(LR))

        for fn in (s.cc2500_tx_prep, s.cc2500_write_txfifo, s.cc2500_rx_restore):
            u.hook_add(UC_HOOK_CODE, spi, begin=fn, end=fn)
        if open_page:
            self.run(self.ui["build_key_page"], 0x20050040)
        self.flag = s.persisted_key_ram
        self.pref = s.persisted_ar_ram
        self.toggle = get(u, x.KEY_UI_EXTRA_RAM+20, 4)
        self.buttons = struct.unpack("<4I", u.mem_read(s.key_ui_state_ram, 16))
        self.fifo = s.tx_buf_ram

    def run(self, entry, r0=0):
        u = self.u
        u.reg_write(SP, x.UC_STACK)
        u.reg_write(LR, x.UC_SENTINEL | 1)
        u.reg_write(R0, r0)
        u.emu_start(entry | 1, x.UC_SENTINEL, count=60000)
        assert u.reg_read(PC) == x.UC_SENTINEL and u.reg_read(SP) == x.UC_STACK, hex(u.reg_read(PC))

    def tap(self, button):
        self.u.mem_write(0x20045000, struct.pack("<4I", 0, button, 4, 0))
        self.run(self.ui["key_page_cb"], 0x20045000)

    def enable(self):
        self.tap(self.toggle)

    def select(self, mode):
        if mode == 2:
            self.tap(self.buttons[1])
            self.tap(self.buttons[3])
        else:
            self.tap(self.buttons[1 if mode else 2])

    def clear(self):
        self.state["rf"].clear()

    def packets(self):
        return [data for cmd, data, _ in self.state["rf"] if cmd in ("send_prop", "send_short")]


class Pro:
    def __init__(self, d, image, channel=18, ident=5):
        tx = self.tx = _Transmitter(d, image, ident=ident, ch=channel-1)
        self.d, self.s, self.u = d, tx.s, tx.u
        self.entries = x3pro_step_ttl_panel_code.ENTRIES if x3pro_panel.has_step_ttl(tx.s, image) else ENTRIES
        self.q, self.base = mode_x3.PRO_STATE, mode_x3.PRO
        self.flag, self.pref, self.fifo = p.DEDICATED_KEY_ON_RAM, p.AR_ON_FLAG_RAM, self.s.tx_buf
        put(self.u, p.KEY_PAGE_FLAG_RAM, 1)
        put(self.u, 0x20000E13, 0xB4)

    def run(self, entry):
        self.tx.call(entry)

    def enable(self):
        call(self.tx, self.entries["panel_toggle"], 3)

    def select(self, mode):
        view, presenter, event = 0x20020000, 0x20010000, 0x20010400
        put(self.u, view+0x3C, presenter, 4)
        self.u.mem_write(presenter, struct.pack("<III", self.s.ui_dist_presenter_vtbl, 0, presenter+256))
        self.u.mem_write(event, b"\0\0\0\0\1\0\0\0\0\0")
        for address in (self.s.extras.inv_fn, self.s.screen_click_fn):
            self.u.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(PC, u.reg_read(LR)),
                            begin=address, end=address)
        put(self.u, view+0x2621, (2, 1, 3)[mode])
        call(self.tx, self.s.ui_dist_click_fn, view, event)

    def clear(self):
        self.tx.fifo.clear()

    def packets(self):
        return self.tx.fifo


class Controllers(unittest.TestCase):
    def test_model_beep_is_separate_from_link(self):
        bus = StudioSimManager(default_key=KEY)
        self.addCleanup(bus.close)
        for options in ({}, {"touch_ui": False}, {"led_mgr": True}, {"anti_replay": False}):
            for d in sorted(catalog.X3 | catalog.X3_PRO):
                bus.add_node(dict(node_id=d, device_id=d, wireless_mode="TX",
                                  key_enabled=False, channel=18, rf_id=5, options=options))
                radio = bus._get_node(d)
                physical = d in catalog.X3 or options.get("touch_ui") is False
                self.assertEqual("long_press_wheel" in radio.supported_actions(), physical)
                if not physical:
                    with self.assertRaises(ValueError):
                        radio.perform_action("long_press_wheel", {"enabled": True})
                    self.assertFalse(radio.key_enabled)
                for action in ("long_press_wheel", "touch_key_mode"):
                    if action not in radio.supported_actions():
                        continue
                    with self.subTest(d=d, options=options, action=action):
                        radio.configure({"key_enabled": False})
                        for value in (True, True, False):
                            old = radio.key_enabled
                            out = radio.perform_action(action, {"enabled": value})
                            raw = [(f["payload"], f["sync"]) for f in out["tx_burst"]]
                            self.assertEqual(radio.key_enabled, value)
                            self.assertEqual(raw, [(b"\xd5\0", KEY ^ 5)] if not old and value else [])
                bus.remove_node(d)

    def test_native_shortcut_routes_and_beep_before_link(self):
        # Do not substitute a touchscreen callback for the PA6 power button.
        for d in sorted(catalog.X3 | catalog.X3_PRO):
            for opts in ({}, {"touch_ui": False}, {"led_mgr": True}, {"anti_replay": False},
                         {"touch_ui": False, "anti_replay": False},
                         *([{"mode": "id99", "touch_ui": False}] if d == "x3pros" else [])):
                with self.subTest(device=d, build=opts):
                    image = _image(d, **opts)
                    pro = d in catalog.X3_PRO
                    touch = opts.get("touch_ui", True)
                    if pro:
                        board = Pro(d, image)
                        u, s = board.u, board.s
                        if touch:
                            off = s.keyscan_fn - s.base
                            self.assertEqual(image[off:off+len(s.keyscan_orig)], s.keyscan_orig)
                            continue
                        flag = p._effective_flag_ram(s, False)
                        board.enable()
                        gpio = s.gpio_read
                        put(u, s.btn_cnt_ram, s.btn_ticks-1, 2)
                        put(u, s.btn_latch_ram, 0)
                    else:
                        board = Small(d, image, open_page=False)
                        u, s = board.u, board.s
                        flag = s.persisted_key_ram if touch else s.legacy_key_on_flag_ram
                        put(u, s.save_shadow_ram+0x55, 0xB4)
                        gpio = s.read_key
                        put(u, s.btn_cnt16_ram, s.btn_ticks-1, 2)
                        put(u, s.btn_streak_ram, s.btn_debounce)
                        put(u, s.btn_gpio_base, 0, 4)
                    put(u, flag, 0)
                    board.clear()

                    def pressed(cpu, *_):
                        cpu.reg_write(R0, 0)
                        cpu.reg_write(PC, cpu.reg_read(LR))

                    u.hook_add(UC_HOOK_CODE, pressed, begin=gpio, end=gpio)
                    u.reg_write(SP, 0x2003FE00 if pro else x.UC_STACK)
                    u.reg_write(LR, (0x2003FF00 if pro else x.UC_SENTINEL) | 1)
                    u.emu_start(s.keyscan_fn | 1, s.keyscan_resume, count=65000)
                    self.assertEqual(u.reg_read(PC), s.keyscan_resume)
                    self.assertEqual((get(u, flag), get(u, board.q)), (1, 2))
                    self.assertEqual(board.packets(), [b"\xd5\x00"])
                    board.clear()
                    for i in range(15):
                        put(u, _clock(d), 120+5*i, 4)
                        board.run(board.base+8)
                    self.assertEqual(get(u, board.q), 0)
                    lengths = [len(packet) for packet in board.packets()]
                    ar = [12]*13 if opts.get("anti_replay", True) else []
                    self.assertEqual(lengths, ar + [4]*24)

    def test_cancel_pending_and_reselect(self):
        for d in sorted(catalog.X3 | catalog.X3_PRO):
            with self.subTest(d=d):
                board = (Pro if d in catalog.X3_PRO else Small)(d, _image(d))
                board.enable()
                u = board.u
                put(u, _clock(d), 140, 4)
                put(u, board.s.settings if isinstance(board, Pro) else board.s.channel_ram, 10)
                board.run(board.base+8)
                self.assertFalse(board.packets())
                self.assertEqual(get(u, board.q), 0)
                board.select(0)
                self.assertEqual(get(u, board.q), 1)
                put(u, _clock(d), 5000, 4)
                board.run(board.base+8)
                self.assertFalse(board.packets())
                self.assertEqual(get(u, board.q), 0)

    def test_no_key_page(self):
        for d in sorted(catalog.X3):
            with self.subTest(d=d):
                dev = X3(d, touch_ui=False)
                dev.open()
                card = dev.word(0x2005FF20)
                self.assertNotEqual(card, 0)
                dev.event(card)
                self.assertEqual(dev.byte(mode_x3.STATE), 1)
                saved = dev.spec.save_shadow_ram+0x55
                self.assertEqual(dev.byte(saved) & 254, 0xB4)
                dev.event(card)
                self.assertEqual(dev.byte(saved) & 254, 0)
                self.assertEqual(dev.byte(mode_x3.STATE), 0)

    def test_dedicated_radios(self):
        for d in sorted(catalog.X3 | catalog.X3_PRO):
            image = _image(d)
            for mode in range(3):
                with self.subTest(d=d, mode=mode):
                    board = Pro(d, image) if d in catalog.X3_PRO else Small(d, image)
                    u = board.u
                    self.assertEqual(get(u, board.q), 0)
                    board.enable()
                    self.assertEqual(get(u, board.q), 1)
                    board.select(mode)
                    self.assertEqual(get(u, board.q), mode+1)
                    self.assertEqual((get(u, board.flag), get(u, board.pref)), (int(bool(mode)), int(mode==2)))
                    before = u.mem_read(board.fifo, 4)
                    board.clear()
                    board.run(board.base+8)
                    self.assertFalse(board.packets())
                    for i in range(15):
                        put(u, _clock(d), 120+i*5, 4)
                        board.run(board.base+8)
                        self.assertEqual(u.mem_read(board.fifo, 4), before)
                    raw = board.packets()
                    self.assertEqual(len(raw), 37)
                    key = antireplay.derive_master_key_128(KEY, salt=mode_link.DOMAIN)
                    for start, end in ((0, 13), (13, 25), (25, 37)):
                        dec = mode_link.Decoder()
                        for pkt in raw[start:end]:
                            if start == 0:
                                result = antireplay.unpack_secure_frame(KEY, pkt, channel=18, rf_id=5)
                                self.assertTrue(result["ok"], pkt)
                                pkt = result["payload4"]
                            self.assertTrue(mode_link.fragment(pkt), pkt)
                            dec.feed(pkt, key, 18, 5, 0)
                        self.assertIsNotNone(dec.pending)
                        self.assertEqual(dec.pending.target, mode)
                    self.assertEqual(get(u, board.q), 0)
                    board.enable()
                    self.assertEqual(get(u, board.q), 0)


if __name__ == "__main__":
    unittest.main()
