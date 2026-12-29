"""Run the X1T B1 scheduler, USB endpoint table and native radio writers.

Supply clocks, the factory row and host transactions. Capture the exact
FIFO bytes at the SPI boundary and feed them to the same receivers as the
Arm dial tests. This cannot establish connector routing or USB timing.
"""
from __future__ import annotations

from hashlib import sha256
from itertools import product
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import common
import feature_catalog as catalog
import fri
from devices import load
from families import g1_fri as avr, panel_fri, x1t_avr, x1t_numeric, x1t_usb as usb
from studio.sim.protocol import channel_to_regs, encode_public_sync, sync_to_bytes
from trigger_usb_hid import build_usb_data_block
from verify_dial_usb import check_lighting, check_release
from verify_panel_ui import _image, _original
from x3_usb_trigger import build_usb_packet

# ID and the three interlocks from the native panel settings.
INPUT = {
    "x1tc": (0x23A8, 0x23A7, 0x231D, 0x23B8),
    "x1tn": (0x26A5, 0x26A4, 0x25ED, 0x26B4),
    "x1ts": (0x21F4, 0x21F2, 0x2188, 0x2210),
}
BASE = 0x2B00
RX0, TX0, RX1, TX1 = (BASE + 64*n for n in range(1, 5))


class Host:
    def __init__(self, did, replay=False, boot=True):
        self.did = did
        self.spec = spec = load(did).SPEC
        image = _image(did, usb_trigger=True, anti_replay=replay, led_mgr=replay)
        self.u = u = avr.AvrEmu(fri.unpack_fri(image)["payload"], sram_size=0x4000)
        u.load_data_section(spec["x1t_ext"]["df"])
        u.production_row = bytes(range(64))
        u.regs[2:] = list(range(2, 32))
        u._set_sreg(0xE3)
        self.r = r = u.sram
        r[BASE-8:TX1+72] = b"\xCD" * (TX1+80-BASE)
        r[0x40] = 3
        r[0x50] = r[0x51] = 12
        self.events, self.packets = [], []
        u.stubs[spec["write_cmd_fn"]] = lambda cpu: self.events.append(cpu.regs[24])
        u.stubs[spec["write_reg_fn"]] = lambda cpu: self.events.append((cpu.regs[24], cpu.regs[22]))
        u.stubs[spec["delay_fn"]] = lambda cpu: None
        u.stubs[spec["ar_ext"]["write_burst_fn"]] = self.burst
        if boot:
            self.connect()
            self.setup(0, 9, 1)

    def burst(self, u):
        p = u.regs[22] | (u.regs[23] << 8)
        n = u.regs[20]
        if u.regs[24] != 0x7F or n not in (2, 4):
            raise AssertionError((self.did, p, n))
        self.packets.append(bytes(self.r[p:p+n]))

    def poll(self):
        pc, flag, _ = usb.POLL[self.did]
        u = self.u
        regs, status, bank = u.regs[:], u._sreg(), u.rampz
        if not u.run(pc, sentinel=pc+4):
            raise AssertionError((self.did, hex(u.pc), u.stop_reason))
        regs[24] = self.r[flag]
        if (regs, status, bank, 0x3FFF) != (u.regs, u._sreg(), u.rampz, u.sp):
            raise AssertionError((self.did, "foreground context changed"))
        if self.r[BASE-8:BASE] + self.r[TX1+64:TX1+72] != b"\xCD" * 16:
            raise AssertionError("endpoint memory overlap")

    def reset(self):
        self.r[0x4CA] = 16
        self.poll()
        self.r[0x4CA] = 0  # W1C

    def connect(self):
        self.poll()
        self.r[0x51] |= 2
        self.poll()
        self.reset()

    def setup(self, kind, op, value=0, length=0, *, count=8, ack=True):
        r = self.r
        r[RX0:RX0+8] = struct.pack("<BBHHH", kind, op, value, 0, length)
        r[BASE], r[BASE+2] = 0x12, count
        self.poll()
        if r[BASE+1] == 0x47:
            return None
        if (r[BASE], r[BASE+8]) != (1, 1):
            raise AssertionError("DATA1 not armed")
        reply = bytes(r[TX0:TX0+r[BASE+10]])
        if ack:
            self.ack()
        return reply

    def ack(self):
        self.r[BASE+8] = 34
        self.poll()

    def send(self, *args, size=64, corrupt=None, toggle=1):
        packet = bytearray(build_usb_packet(*args))
        if corrupt is not None:
            packet[corrupt] ^= 1
        r = self.r
        r[RX1:RX1+64] = packet
        r[BASE+16], r[BASE+18] = 34 | toggle, size
        self.poll()
        if r[BASE+32] and (r[BASE+16], r[BASE+18]) != (toggle, 0):
            raise AssertionError("OUT not rearmed")


class X1TUsb(unittest.TestCase):
    def test_option_and_address_windows(self):
        self.assertEqual(set(INPUT), catalog.USB_DIAL - catalog.USB_ARM_DIAL)
        root = Path(__file__).resolve().parents[1] / "devices/x1tc/controls"
        sources = ("usb.c", "board.h", "../../shared/runtime_hid.h", "../../shared/hid_dispatch.h")
        digest = sha256(b"".join((root / f).read_bytes() for f in sources)).hexdigest()
        for did in INPUT:
            m = load(did)
            module = x1t_numeric.MODULES[did]
            self.assertEqual(module.USB_SHA256, digest)
            original = _original(did)
            self.assertEqual(_image(did), _image(did, usb_trigger=False))
            for ar, led in product((False, True), repeat=2):
                with self.subTest(device=did, ar=ar, led=led):
                    opts = dict(usb_trigger=True, anti_replay=ar, led_mgr=led)
                    raw = _image(did, **opts)
                    common.validate_patch_output(m.DEVICE, original, raw, options=opts)
                    with self.assertRaises(common.PatchError):
                        common.validate_patch_output(m.DEVICE, original, raw)
                    for selection in (opts, None):
                        bad = [t for ok, t in m.verify(raw, 0x5261, options=selection) if not ok]
                        self.assertFalse(bad, bad[:1])
                    info = fri.unpack_fri(raw)
                    payload = info["payload"]
                    self.assertEqual(info["arch_flag"], 1)
                    self.assertLessEqual(len(payload), 0x20000)
                    self.assertEqual(info["ihex"].count(panel_fri.HIGH), int(did != "x1ts"))
                    self.assertEqual(panel_fri.data_end(payload), m.SPEC["payload_size"])
                    for addr in (usb.POLL[did][0], usb.SLEEP[did], module.USB_BASE+128):
                        wrong = bytearray(payload)
                        wrong[addr] ^= 1
                        edited = fri.repack_fri(raw, bytes(wrong))
                        self.assertTrue(any(not ok for ok, _ in m.verify(edited, 0x5261, options=opts)))

    def test_enumeration_reset_and_suspend(self):
        data, _ = build_usb_data_block()
        for did in INPUT:
            with self.subTest(device=did):
                h = Host(did, boot=False)
                r = h.r
                r[0x1CA] = 0x33
                r[0x40] = 0
                h.poll()
                self.assertEqual(r[0x50], 12)
                r[0x40], r[0x1CF] = 3, 128
                h.poll()
                self.assertEqual(r[0x50], 12)
                r[0x1CF] = 0
                r[0x50] = 14  # RC enabled with the wrong trim
                h.poll()
                self.assertEqual(r[0x1CA], 0x33)
                self.assertEqual(r[0x4FA:0x4FC], b"\x1a\x1b")
                self.assertEqual(r[0x62:0x67], b"\x1d\x1c\x00\x80\xbb")
                self.assertEqual(r[0x56] & 6, 4)
                h.poll()
                self.assertEqual(r[0x4C1], 0)
                r[0x1CA] = 0
                h.connect()
                self.assertEqual((r[0x44], r[0x60], r[0x4C0], r[0x4C1]), (3, 1, 193, 1))
                self.assertEqual(r[0x4C6:0x4C8], struct.pack("<H", BASE))
                for i in range(4):
                    self.assertEqual(struct.unpack_from("<BBHHH", r, BASE+8*i),
                                     (2 if i else 0, 0x43 if i < 2 else 0, 0, RX0+64*i, 0))
                self.assertEqual(h.setup(128, 8, length=1), b"\0")
                h.send(1, 1)
                self.assertFalse(h.packets)
                h.setup(0, 5, 19, ack=False)
                self.assertEqual(r[0x4C3], 0)
                h.ack()
                self.assertEqual(r[0x4C3], 19)
                for args in ((0, 5, 128), (0, 9, 2), (128, 6, 0x300+1), (128, 6, 0x900)):
                    self.assertIsNone(h.setup(*args))
                self.assertIsNone(h.setup(0, 9, 1, count=7))
                self.assertEqual(r[BASE+32], 0)
                for p in range(88, 103, 3):
                    code, index, size = data[p:p+3]
                    for n in (0, 8, size, 0x100):
                        kind = 129 if code in (33, 34) else 128
                        self.assertEqual(h.setup(kind, 6, code << 8, n), data[index:index+min(size, n)])
                self.assertEqual(h.setup(128, 0, length=2), b"\0\0")
                self.assertEqual(h.setup(0, 9, 1), b"")
                self.assertEqual(h.setup(128, 8, length=1), b"\1")
                self.assertEqual(h.setup(1, 11), b"")
                self.assertEqual(h.setup(129, 10, length=1), b"\0")
                h.setup(33, 10, 0x4200)
                self.assertEqual(h.setup(161, 2, length=1), b"\x42")
                self.assertEqual((r[BASE+17], r[BASE+25]), (0x83, 0x83))
                vectors = Path(__file__).resolve().parents[1] / "tests/vectors/usb_pong.csv"
                for toggle, row in enumerate(vectors.read_text().splitlines()):
                    flag, header = row.split(",")
                    on = int(flag)
                    expected = bytes.fromhex(header).ljust(64, b"\0")
                    h.send(5, on, 0, 0, 51, toggle=toggle)
                    self.assertEqual(r[TX1:TX1+64], expected)
                    self.assertEqual((r[BASE+24], r[BASE+26]), (toggle, 64))
                    h.send(5, 1-on)
                    self.assertEqual(r[TX1:TX1+64], expected)
                    r[BASE+24] = 34 | (1-toggle)
                self.assertEqual(h.setup(0, 9), b"")
                h.send(1, 2)
                self.assertFalse(h.packets)
                h.setup(0, 9, 1)
                for wake in (False, True):
                    r[RX1:RX1+64] = build_usb_packet(1, 2)
                    r[BASE+16], r[BASE+18] = 35, 64
                    if wake:
                        site = usb.SLEEP[did]
                        h.u.regs[24] = 255
                        saved = (h.u._sreg(), h.u.regs[:], h.u.sp)
                        self.assertTrue(h.u.run(site, sentinel=site+4))
                        self.assertEqual((h.u._sreg(), h.u.regs, h.u.sp), saved)
                        self.assertEqual((r[0x70], r[0x50], r[0x44], r[0x4C0], r[0x4C1]),
                                         (255, 12, 0, 0, 0))
                        r[0x70] = 0
                        h.connect()
                    else:
                        h.reset()
                    self.assertEqual((r[0x4C3], r[BASE+32]), (0, 0))
                    h.setup(0, 9, 1)
                    h.poll()
                    self.assertFalse(h.packets)
                h.send(1, 1)
                self.assertEqual(h.packets, [b"\xd5\x09"])

    def test_bad_reports_and_interlocks(self):
        for did, replay in product(INPUT, (False, True)):
            with self.subTest(device=did, replay=replay):
                h = Host(did, replay)
                for n in (*range(64), 65, 255):
                    h.send(1, 2, size=n)
                for i in range(7):
                    h.send(1, 2, corrupt=i)
                for args in ((2, 16, 188, 30), (2, 255, 188, 30), (2, 12, 188, 131),
                             (2, 12, 188, 253), (4, 32, 0), (4, 31, 100), (6, 1)):
                    h.send(*args)
                for address in INPUT[did][1:]:
                    h.r[address] = 1
                    for args in ((1, 2), (2, 10, 188, 50), (3, 137), (4, 19, 37)):
                        h.send(*args)
                    h.r[address] = 0
                self.assertEqual((h.events, h.packets), ([], []))
                h.send(1, 1)
                h.poll()
                self.assertEqual(h.packets, [b"\xd5\x09"])


    def test_frequency_sync_and_active_settings(self):
        for did, replay in product(INPUT, (False, True)):
            with self.subTest(device=did, replay=replay):
                h = Host(did, replay)
                channel = h.spec["ar_ext"]["ch_ram"]
                ident = INPUT[did][0]
                for i in (*range(100), 0):
                    index = (i*17) % 32
                    h.events.clear()
                    h.send(4, index, i)
                    self.assertEqual((h.r[channel], h.r[ident]), (index, i))
                    tune = [0x36, *enumerate(channel_to_regs(index+1), 13), 0x33]
                    sync = list(enumerate(sync_to_bytes(encode_public_sync(i)), 4))
                    again = [(8, 0), (19, 34), (6, 4), *tune] if replay else []
                    self.assertEqual(h.events, tune + sync + again, (did, i))
                self.assertFalse(h.packets)

    def test_transmit_and_receive(self):
        lamp = _image("ad200proii_mask")
        for did, replay in product(INPUT, (False, True)):
            with self.subTest(device=did, replay=replay):
                h = Host(did, replay)
                gr = h.spec["x1t_ext"]["gr_ram"]
                flags = x1t_avr.STATE[did]
                native = h.spec["settings_base"] + 5
                for offset, group in product(range(16), (*range(16), 80)):
                    h.r[gr] = offset
                    h.send(2, group, 188, 37)
                    self.assertEqual(h.packets.pop(), bytes((169, group, 188, 37)), (did, offset))
                for mask, mode in product((0, 2, 4, 6), (0, 1)):
                    h.r[flags] = mask
                    h.r[native] = mode
                    for v in (130, 254, 255):
                        h.send(2, 10, 188, v)
                    limit = 100 if mask & 2 else (80 if mode else 70)
                    want = (limit, 254 if mask & 4 else 0, 255)
                    self.assertEqual(h.packets, [bytes((169, 10, 188, v)) for v in want])
                    h.packets.clear()
                h.r[flags] = 1
                h.send(2, 10, 185, 66)
                self.assertEqual([p[:3] for p in h.packets], [b"\xa9\x50\xe0", b"\xa9\x0a\xb9", b"\xa9\x0a\xe5"])
                h.r[flags] = 0
                h.events.clear()
                h.packets.clear()
                h.send(2, 10, 188, 50)
                h.send(1, 2)
                self.assertEqual(h.packets, [b"\xa9\x0a\xbc\x32", b"\xd5\x09", b"\xd5\x09"])
                short = [0x35, 0x3B] if did == "x1tc" else [0x35, 0x3B, 0x36]
                self.assertEqual(h.events, [0x35, 0x3B, *short, *short])
                check_release(self, lamp, h.packets)
                h.packets.clear()
                h.send(3, 0x89)
                self.assertEqual(h.packets, [b"\xd5\x89"])
                h.packets.clear()
                for g, k, v in ((10, 211, 1), (10, 209, 55), (10, 216, 42), (11, 209, 99),
                                (11, 216, 60), (10, 216, 86), (10, 195, 48), (10, 211, 0)):
                    h.send(2, g, k, v)
                    self.assertEqual(h.packets[-1], bytes((169, g, k, v)))
                self.assertEqual(len(h.packets), 8)
                check_lighting(self, h.packets)


if __name__ == "__main__":
    unittest.main(verbosity=2)
