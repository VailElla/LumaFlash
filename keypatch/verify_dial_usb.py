"""Exercise optional USB control on every supported first-generation dial.

Use the application image, not a detached USB routine. The host drives
endpoint RAM. Observe channel/ID, address mapping and both native senders
at the SPI boundary before replaying their output in a receiving flash.
"""
from __future__ import annotations

from itertools import product
from pathlib import Path
import sys
import unittest

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1
from unicorn.arm_const import UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR

import feature_catalog as c
import trigger_usb_hid as hid
import verify_hss as hss
from devices import load
from dfuse import unpack_dfu
from families import dial_usb as usb, panel_image, x1t_panel, xpro_panel
from verify_button_channel import DIAL
from verify_panel_ui import _image, _original
from verify_studio_cct import modeling_paths
from studio.sim.protocol import channel_to_regs, encode_public_sync, sync_to_bytes


def payload(did, image):
    return image if did == "xprop" else unpack_dfu(image, verify_crc=True)["payload"]


def check_release(case, lamp, packets):
    for group, ready in ((10, 1), (10, 0), (11, 1)):
        unit = hss._Receiver(lamp, group=group, ready=ready, power=30,
                             trace_hss=True, trace_regular=True)
        edges = [unit.feed(p.ljust(4, b"\0")) for p in packets]
        case.assertEqual(hss._byte(unit.u, hss.ad.RAM_M_POWER), 50 if group == 10 else 30)
        case.assertEqual(edges, [None, "REG" if ready else None, None])
        case.assertEqual(unit.gates, [True, False] if ready else [])


def check_lighting(case, packets):
    for rx in modeling_paths():
        for i, packet in enumerate(packets):
            rx.send(*packet[1:])
            if i >= 2:
                dim, color = (5, 40) if rx.did == "ad300" else (55, 42)
                case.assertEqual(rx.read(), (dim, int(i < 7), color if i < 5 else 60), (rx.did, i))


class DialUsb(unittest.TestCase):
    def test_option_and_image_extent(self):
        self.assertEqual(set(usb.FOREGROUND), c.USB_ARM_DIAL)
        self.assertEqual(set(usb.MENU) | usb.TAIL, c.USB_ARM_DIAL)
        for did in sorted(c.USB_ARM_DIAL):
            m = load(did)
            source = _original(did)
            default = payload(did, _image(did))
            self.assertFalse(usb.detected(did, default))
            self.assertEqual(len([o for o in m.DEVICE["options"] if o["id"] == "usb_trigger"]), 1)
            for led in (False, True):
                with self.subTest(device=did, led=led):
                    options = {"usb_trigger": True, "anti_replay": led, "led_mgr": led, "native_ttl": led}
                    if did in c.X1T:
                        del options["native_ttl"]
                    image, _ = m.apply(source, 0x6523, options=options)
                    data = payload(did, image)
                    self.assertEqual(len(data), len(default))
                    self.assertEqual(len(image), m.DEVICE["out_size"])
                    self.assertLessEqual(usb.BASE + len(data), usb.LIMIT)
                    control = m.apply(source, 0x6523, options={**options, "usb_trigger": False})[0]
                    self.assertEqual(data[:0xC0], payload(did, control)[:0xC0])
                    self.assertTrue(usb.detected(did, data))
                    for selection in (options, None):
                        bad = [t for ok, t in m.verify(image, 0x6523, options=selection) if not ok]
                        self.assertFalse(bad, bad[:1])
                    site = usb.F+usb.FOREGROUND[did][0]
                    offset = site-usb.BASE
                    poll = hid._decode_bl(site, data[offset:offset+4])
                    self.assertTrue(usb.BASE < poll < usb.BASE+len(data))
                    wrong = bytearray(data)
                    wrong[poll-usb.BASE] ^= 1
                    altered = bytes(wrong) if did == "xprop" else panel_image.resize(image, wrong)
                    self.assertTrue(any(not ok for ok, _ in m.verify(altered, 0x6523, options=options)))

    def check_radio(self, did, u, send, replay, channel, board):
        m = load(did)
        spec = m.SPEC
        x1t = did in c.X1T
        self.assertEqual(channel, usb.R+DIAL[did][3])
        self.assertEqual(bool(board.group_ram), x1t)
        flags = x1t_panel.RAM if x1t else xpro_panel.RAM
        if did == "xprop":
            cmd, fifo = spec.strobe, spec.xpro_wt_fifo_fn
        else:
            cmd, fifo = spec.write_cmd, m.AR_SPEC.tx_fifo_va
            if x1t:
                # Copied to RAM during initialization before the poll loop.
                u.mem_write(m.AR_SPEC.freq_tbl_va, m.AR_SPEC.freq_tbl_data)
        u.mem_map(0x48000000, 0x10000)
        u.mem_map(0x50000000, 0x10000)
        events, packets = [], []

        def spi(cpu, pc, *_):
            a, b = cpu.reg_read(R0), cpu.reg_read(R1)
            if pc == spec.write_reg:
                events.append((a, b & 255))
            elif pc == cmd:
                events.append(a)
            elif pc == fifo:
                self.assertIn(b, (2, 4))
                packets.append(bytes(cpu.mem_read(a, b)))
            cpu.reg_write(PC, cpu.reg_read(LR))

        for address in (cmd, spec.write_reg, spec.delay_us, fifo):
            u.hook_add(UC_HOOK_CODE, spi, begin=address, end=address)
        for index in (*range(32), 0):
            ident = index * 99 // 31
            events.clear()
            send(4, index, ident, 0, index)
            self.assertEqual(u.mem_read(channel, 1), bytes([index]))
            self.assertEqual(u.mem_read(board.id_ram, 1), bytes([ident]))
            freq = list(enumerate(channel_to_regs(index+1), 13))
            mode = [(6, 4), (8, 0), (19, 0x22)] if replay else []
            tune = (freq+mode if did == "xprop" else mode+freq) + [0x33]
            repeat = ([0x36] if x1t else []) + tune if replay else ([0x33] if did == "xprop" else [])
            self.assertEqual(events, [0x36, *tune, *enumerate(sync_to_bytes(encode_public_sync(ident)), 4),
                                      *repeat], (did, index))
        self.assertEqual(packets, [])
        for layout, mask in product(range(3) if x1t else [0], (0, 2, 4, 6)):
            if x1t:
                u.mem_write(board.group_ram, bytes([layout]))
            u.mem_write(flags, bytes([mask]))
            for group in (*range(16), 80):
                packets.clear()
                for n in (130, 254, 255):
                    send(2, group, 188, n, group)
                want = (100 if mask & 2 else 70, 254 if mask & 4 else 0, 255)
                self.assertEqual(packets, [bytes((169, group, 188, v)) for v in want], (layout, mask, group))

        events.clear()
        packets.clear()
        for n in range(64):
            send(1, 1, 0, 0, 3, size=n)
        send(2, 10, 188, 30, 4, bad_xor=True)
        self.assertEqual((events, packets), ([], []))
        send(2, 10, 188, 50, 7)
        send(1, 2, 0, 0, 8)
        self.assertEqual(packets, [b"\xa9\x0a\xbc\x32", b"\xd5\x09", b"\xd5\x09"])
        short = [0x35, 0x3B, 0x36] if did == "x1to" else [0x35, 0x3B]
        self.assertEqual(events, [0x35, 0x3B, *short, *short])
        check_release(self, self.lamp, packets)

        packets.clear()
        send(3, 0x89, 0, 0, 9)
        self.assertEqual(packets, [b"\xd5\x89"])
        if replay:
            return
        packets.clear()
        for group, key, value in ((10, 211, 1), (10, 209, 55), (10, 216, 42), (11, 209, 99),
                                   (11, 216, 60), (10, 216, 86), (10, 195, 48), (10, 211, 0)):
            send(2, group, key, value, 9)
            self.assertEqual(packets[-1], bytes((169, group, key, value)))
        self.assertEqual(len(packets), 8)
        check_lighting(self, packets)

    def test_host_to_fifo_and_receiver(self):
        self.lamp = _image("ad200proii_mask")
        for did, replay in product(sorted(c.USB_ARM_DIAL), (False, True)):
            with self.subTest(device=did, anti_replay=replay):
                m = load(did)
                channel, profile = usb.profile(did, m.SPEC, getattr(m, "X1T_SPEC", None))
                image = payload(did, _image(did, usb_trigger=True, anti_replay=replay, led_mgr=replay))
                checks = hid.verify_trigger_usb_hid(
                    did, usb.BASE, image, profile=profile,
                    radio_probe=lambda u, send: self.check_radio(did, u, send, replay, channel, profile),
                )
                self.assertGreaterEqual(len(checks), 5)
                self.assertEqual([why for ok, why in checks if not ok], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
