"""Compare Studio with real lamp buttons and USART commands, in order.

Observe the lamp frames at the radio driver, not intermediate edits.
The selector for the X2T group branch is supplied separately. It is
not taken as evidence that the normal menu can reach that branch.
"""
from __future__ import annotations

import unittest

import feature_catalog as c
from verify_all_model_workflows import FirmwareStudio
from verify_lamp_master import LampRadio, ON, OFF, DARK
from verify_module_control import Module, R
from verify_xpro_lamp import MASTER, Remote
from verify_x3pro_split_program import timeline

# Button handler, cursor, optional group selector and editing state.
BUTTON = {
    "x2tc":        (0xF298, 0x0048, 0x000D, 0x0065),
    "x2tc_v1":     (0xC300, 0x014C, 0x0116, 0x0169),
    "x2tc_z01":    (0xAA3C, 0x20024, 0x20144, 0x20042),
    "x2tf":        (0xBE0C, 0x0148, 0x0112, 0x0165),
    "x2tn":        (0xBDBC, 0x014C, 0x0116, 0x016C),
    "x2tn_z01":    (0xA53C, 0x2002C, 0x2016C, 0x2004E),
    "x2to":        (0xB87C, 0x0148, 0x0112, 0x0164),
    "x2tp":        (0xBAF4, 0x0148, 0x0112, 0x0164),
    "x2ts":        (0xA5CC, 0x2002C, 0x2013E, 0x20049),
    "x2ts_v1":     (0xBFE4, 0x0148, 0x0112, 0x0164),
    "xpro2c":      (0xF6CC, 0x0161, 0x0000, 0x0000),
    "xpro2f":      (0xF184, 0x0161, 0x0000, 0x0000),
    "xpro2l":      (0xF0C4, 0x0169, 0x0000, 0x0000),
    "xpro2n":      (0xF280, 0x0161, 0x0000, 0x0000),
    "xpro2o":      (0xECD4, 0x0161, 0x0000, 0x0000),
    "xpro2s":      (0xF44C, 0x0161, 0x0000, 0x0000),
}


def poll(m):
    return [f for f in m.poll() if f[0] == 0xD5 or (f[0] == 0xA9 and f[2] in (0xD1, 0xD3, 0xD6))]


def fixture(did, bank, linked):
    m = Module(did)
    m.set(m.link, 2 if linked else 0)
    if m.x2:
        m.set(m.cfg + 12, (6, 3, 16).index(bank))
    else:
        m.set(R + (0x1C7 if did == "xpro2l" else 0x1BF), int(bank == 16))
    for _ in range(3):
        if poll(m):
            raise AssertionError(("Unexpected startup lamp command", did))
    return m


def key(m, row):
    addr, cursor, selector, state = BUTTON[m.did]
    if m.x2:
        m.set(R + selector, int(row != MASTER))
        m.set(R + state, 0 if row == MASTER else 0x18)
    if not m.x2 or row != MASTER:
        m.set(R + cursor, row)
    m.call(addr)
    return poll(m)


class Keys(unittest.TestCase):
    def setUp(self):
        self.studio = FirmwareStudio()
        self.addCleanup(self.studio.close)

    def start(self, did):
        self.studio.close()
        self.studio.add_node(dict(node_id="tx", device_id=did, wireless_mode="TX", key_enabled=False))

    def compare(self, action, data, native):
        out = self.studio.node_action("tx", action, data)
        actual = [bytes.fromhex(f["payload_hex"]) for f in out["frames"]]
        self.assertEqual(actual, [p.ljust(4, b"\0") for p in native], (action, data))
        self.assertEqual(out["action_result"]["frames_emitted"], len(native))

    def test_key_to_two_radio_paths(self):
        self.assertEqual(set(BUTTON), c.BUTTON_MODULE)
        for did in sorted(c.XPRO | c.BUTTON_MODULE):
            for bank in ((6,) if did in c.X2T else (5, 16)):
                with self.subTest(tx=did, bank=bank):
                    self.start(did)
                    if did in c.XPRO:
                        m = Remote(did, bank == 16)
                        self.assertEqual(m.action(), [])
                    else:
                        m = fixture(did, bank, False)
                    lights = [LampRadio("ad300proii") for _ in range(2)]

                    def press(row, active):
                        packets = m.action(row) if did in c.XPRO else key(m, row)
                        group = "ALL" if row == MASTER else "0123456789ABCDEF"[row]
                        self.compare("toggle_modeling", dict(group=group, bank=bank), packets)
                        for index, lamp in enumerate(lights):
                            for frame in packets:
                                lamp.send(frame, index)
                            calls = lamp.tick(101, dark=not active)
                            if active:
                                self.assertNotEqual(calls, [("off",)])
                            self.assertEqual(bool(lamp.state()[1]), active)
                        return packets

                    if did in c.X2T:
                        self.assertEqual(press(MASTER, True), [ON])
                        self.assertEqual(press(MASTER, False), [OFF])
                        # Separate diagnostic fixture, group state supplied.
                        self.assertEqual(key(m, 10), [])
                        self.assertEqual(key(m, MASTER), [ON])
                        self.assertEqual(key(m, 10), [b"\xa9\x0a\xd3\x01", b"\xa9\x0a\xd6\x01"])
                        self.assertEqual(key(m, 10), [DARK])
                    else:
                        self.assertEqual(press(10, False), [])
                        self.assertEqual(press(MASTER, True)[0], ON)
                        self.assertEqual(press(10, False), [DARK])
                        press(0 if bank == 16 else 11, False)
                        self.assertEqual(press(MASTER, False), [OFF])
                        self.assertEqual(press(10, False), [])
                        self.assertEqual(press(MASTER, False)[0], ON)
                        press(10, True)
                        self.assertEqual(press(MASTER, False), [OFF])

    def test_module_edits(self):
        for did in BUTTON:
            for bank in ((6, 3, 16) if did in c.X2T else (5, 16)):
                with self.subTest(tx=did, bank=bank):
                    self.start(did)
                    m = fixture(did, bank, True)
                    groups = "0123456789ABCDEF" if bank == 16 else "ABCDEF"[:bank]

                    def master(on):
                        m.master(on)
                        self.compare("module_lamp", dict(bank=bank, enabled=on), poll(m))

                    def set_row(group, mode, dim=0):
                        g = "0123456789ABCDEF".index(group)
                        m.group(g, dim, ("OFF", "PROP", "FREE").index(mode), power=50)
                        data = dict(group=group, bank=bank, mode=mode)
                        if mode == "FREE":
                            data["dim"] = dim
                        self.compare("module_lamp", data, poll(m))
                        self.assertEqual(m.row(g)[:2], (1, 50))

                    set_row("A", "FREE", 85)
                    set_row("B", "PROP")
                    master(True)
                    master(True)
                    set_row("B", "OFF")
                    master(False)
                    set_row("A", "FREE", 35)
                    master(True)
                    for group in dict.fromkeys((groups[0], "A", groups[-1])):
                        for mode, dim in (("FREE", 35), ("PROP", 0), ("FREE", 35), ("FREE", 0),
                                          ("FREE", 1), ("FREE", 105), ("OFF", 0), ("OFF", 0)):
                            set_row(group, mode, dim)
                    master(False)
                    master(True)

    def test_panel_after_module(self):
        for did in BUTTON:
            for bank in ((3, 6, 16) if did in c.X2T else (5, 16)):
                with self.subTest(tx=did, bank=bank):
                    self.start(did)
                    m = fixture(did, bank, True)

                    def press(connected=None):
                        args = dict(bank=bank)
                        if connected is not None:
                            m.set(m.link, 2 if connected else 0)
                            args["module_connected"] = connected
                        packets = key(m, MASTER)
                        self.compare("toggle_modeling", args, packets)
                        return packets

                    m.group(10, 35, 2, power=50)
                    self.compare("module_lamp", dict(group="A", bank=bank, mode="FREE", dim=35), poll(m))
                    self.assertIn(bytes.fromhex("a90ad123"), press())
                    self.assertEqual(press(), [OFF])
                    detached = press(False)
                    if did in c.X2T:
                        self.assertEqual(detached, [ON])
                    else:
                        self.assertIn(bytes.fromhex("a90ad123"), detached)
                    self.assertEqual(press(), [OFF])
                    self.assertIn(bytes.fromhex("a90ad123"), press(True))
                    self.assertEqual(press(), [OFF])
                    m.group(10, 35, 0, power=50)
                    self.compare("module_lamp", dict(group="A", bank=bank, mode="OFF"), poll(m))
                    self.assertEqual(DARK in press(), did in c.X2T)

    def test_program_frames_are_not_a_lamp_edit(self):
        for did in BUTTON:
            with self.subTest(tx=did):
                m = fixture(did, 6 if did in c.X2T else 5, True)
                before = [m.row(g) for g in range(16)]
                # Short commands can get a generic acknowledgment. There
                # is no corresponding step response or D8/C3 output.
                for packet, reply in zip(timeline(), (b"\xf0\xbd", b"", b"", b"\xf0\xbd"), strict=True):
                    self.assertEqual(m.receive(packet), reply)
                    self.assertEqual(m.poll(), [])
                for _ in range(8):
                    self.assertEqual(m.poll(), [])
                self.assertEqual([m.row(g) for g in range(16)], before)
                m.group(10, 42, 2)
                m.master(True)
                self.assertIn(b"\xa9\x0a\xd1\x2a", poll(m))


if __name__ == "__main__":
    unittest.main()
