"""Replay full-speed OTG setup, interrupt reports and native X3 Pro TX.

Poll the installed application at the real foreground call. The virtual
peripheral supplies clock/power flags, W1C events, RX status and FIFOs.
USB timing, board routing and actual host pairing need a physical device.
"""
from __future__ import annotations

from collections import deque
import hashlib
from itertools import product
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
    UC_ARM_REG_R2 as R2, UC_ARM_REG_R4 as R4, UC_ARM_REG_SP as SP, UC_ARM_REG_PRIMASK as MASK,
)

import feature_catalog as catalog
from devices import load
from families import x3pro_usb as usb, x3pro_panel as panel
from families.shoot_x3 import _clock
from families.x3pro_usb_code import CODE, SOURCE_SHA256
from studio.sim.protocol import channel_to_regs, encode_private_sync, encode_public_sync, sync_to_bytes
from trigger_usb_hid import build_usb_data_block
from verify_dial_usb import check_lighting, check_release
from verify_hss import _Transmitter
from verify_panel_ui import _image, _original
from x3_usb_trigger import build_usb_packet

RCC, PWR, PHY, OTG = 0x46020C00, 0x46020800, 0x46000474, 0x42040000
INTS = (0x14, 0x908, 0x928, 0xB08, 0xB28)
RESET, ENUM, DISC = 1 << 12, 1 << 13, 1 << 29
SUSPEND, RESUME = 1 << 11, 1 << 31


class Host:
    def __init__(self, did, replay=False, image=None, *, power=True, mode=0):
        self.did = did
        self.spec = s = load(did).SPEC
        if image is None:
            image = _image(did, usb_trigger=True, anti_replay=replay, led_mgr=replay)
        self.tx = _Transmitter(did, image, mode=mode)
        self.u = u = self.tx.u
        self.site, self.ui = (usb.F+x for x in usb.POLL[did])
        self.calls = 0
        self.status = dict.fromkeys(INTS, 0)
        self.rx, self.words = deque(), deque()
        self.replies = [bytearray(), bytearray()]
        self.radio = []
        self.reset = 1 << 31
        self.time = 0xFFFFFFE0
        u.mem_map(0x46000000, 0x1000)
        u.mem_map(0x46020000, 0x1000)
        u.mem_map(OTG, 0x3000)
        u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.peripheral, begin=OTG, end=OTG+0x2FFF)
        u.hook_add(UC_HOOK_CODE, self.ui_tick, begin=self.ui, end=self.ui)
        for addr in (s.strobe, s.write_reg):
            u.hook_add(UC_HOOK_CODE, self.capture, begin=addr, end=addr)
        u.mem_write(usb.STATE-16, b"\xCB"*96)
        self.put(_clock(did), self.time)
        if power:
            self.connect()
            self.setup(0, 9, 1)

    def put(self, addr, val):
        self.u.mem_write(addr, struct.pack("<I", val))

    def get(self, addr):
        return int.from_bytes(self.u.mem_read(addr, 4), "little")

    def capture(self, u, pc, *_):
        a, b, n = u.reg_read(R0), u.reg_read(R1), u.reg_read(R2)
        if pc == self.spec.strobe:
            self.radio.append(a)
        elif a != 0x7F:
            self.radio.append((a, *u.mem_read(b, n)))

    def ui_tick(self, u, pc, *_):
        self.calls += 1
        u.reg_write(PC, u.reg_read(LR) | 1)

    def peripheral(self, u, op, addr, size, val, *_):
        reg = addr-OTG
        if size != 4:
            raise AssertionError(("USB access width", hex(addr), size))
        if op == UC_MEM_READ:
            if reg in INTS:
                self.put(addr, self.status[reg] | (16 if self.rx and reg == 0x14 else 0))
            elif reg == 0x20:
                self.put(addr, self.rx.popleft())
            elif reg == 0x1000:
                self.put(addr, self.words.popleft())
            elif reg == 0x10:
                self.put(addr, self.reset)
        elif reg in INTS:
            self.status[reg] &= ~val
        elif reg in (0x1000, 0x2000):
            self.replies[(reg >> 12)-1].extend(struct.pack("<I", val))
        elif reg in (0x910, 0x930):
            self.replies[int(reg == 0x930)].clear()
        elif reg == 0x10 and val & 16:
            self.words.clear()
            self.rx.clear()

    def poll(self, ms=1):
        u = self.u
        self.time = (self.time + ms) & 0xFFFFFFFF
        self.put(_clock(self.did), self.time)
        old = self.calls
        sp = 0x2003FE00
        u.reg_write(SP, sp)
        for i in range(8):
            u.reg_write(R4+i, 0x33660000+i)
        u.emu_start(self.site | 1, self.site+4, count=100000)
        if (self.calls, u.reg_read(SP), u.reg_read(PC), u.reg_read(MASK)) != (old+1, sp, self.site+4, 0):
            raise AssertionError((self.did, self.calls, hex(u.reg_read(PC)), u.reg_read(MASK)))
        if any(u.reg_read(R4+i) != 0x33660000+i for i in range(8)):
            raise AssertionError("application register clobber")
        if u.mem_read(usb.STATE-16, 16)+u.mem_read(usb.STATE+64, 16) != b"\xCB"*32:
            raise AssertionError("USB state overrun")

    def bus_reset(self):
        self.status[0x14] |= RESET
        self.poll()
        self.poll()
        self.status[0x14] |= ENUM
        self.poll()
        self.poll()

    def connect(self):
        self.put(RCC, 0x30000)
        self.put(PWR+0x3C, 0x1038000)
        self.put(PWR+0x0C, 0x3A000)
        for ms in (1, 1, 2, 1, 25, 3):
            self.poll(ms)
        self.bus_reset()

    def receive(self, ep, kind, raw):
        self.rx.append((kind << 17) | (len(raw) << 4) | ep)
        self.words.extend(v[0] for v in struct.iter_unpack("<I", raw + b"\0"*(-len(raw) % 4)))

    def setup(self, kind, op, value=0, size=0, *, count=8):
        raw = struct.pack("<BBHHH", kind, op, value, 0, size)[:count]
        self.receive(0, 6, raw)
        self.receive(0, 4, b"")
        self.status[0xB08] |= 8
        self.poll()
        if self.get(OTG+0x900) & (1 << 21):
            return None
        n = self.get(OTG+0x910) & 127
        data = bytes(self.replies[0][:n])
        self.ack(0)
        if kind & 128:
            self.receive(0, 2, b"")
            self.receive(0, 3, b"")
            self.status[0xB08] |= 1
            self.poll()
        return data

    def ack(self, ep):
        reg = OTG+0x900+32*ep
        self.put(reg, self.get(reg) & ~(1 << 31))
        self.status[0x908+32*ep] |= 1
        self.poll()

    def send(self, *args, size=64, corrupt=None, finish=True):
        packet = bytearray(build_usb_packet(*args))
        if corrupt is not None:
            packet[corrupt] ^= 1
        self.receive(1, 2, bytes(packet[:size]).ljust(size, b"\0"))
        if finish:
            self.receive(1, 3, b"")
            self.status[0xB28] |= 1
        self.poll()
        if self.words or self.rx:
            raise AssertionError("RX FIFO not drained")

class USB(unittest.TestCase):
    def test_android_pong_vectors(self):
        from types import SimpleNamespace
        from studio.sim.usb import dispatch

        vectors = Path(__file__).resolve().parents[1] / "tests/vectors/usb_pong.csv"
        hosts = [Host(did) for did in sorted(catalog.X3_PRO)]
        for host in hosts:
            host.connect()
            self.assertEqual(host.setup(0, 9, 1), b"")
        for line in vectors.read_text().splitlines():
            flag, header = line.split(",")
            expected = bytes.fromhex(header).ljust(64, b"\0")
            for host in hosts:
                host.send(5, int(flag), 0, 0, 51)
                self.assertEqual(host.replies[1], expected)
                host.ack(1)
            for did in catalog.BUTTON_MODULE | catalog.USB_OPTIONAL | catalog.X3:
                node = SimpleNamespace(device_id=did, firmware_mode="patched", wireless_mode="TX",
                                       build_caps={"usb_trigger": True})
                report = build_usb_packet(5, int(flag), 0, 0, 51)
                result, frames = dispatch(node, {"report_hex": report.hex()})
                self.assertFalse(frames)
                if did in catalog.X3:
                    self.assertEqual(result["ignored"], "command")
                else:
                    self.assertEqual(bytes.fromhex(result["reply_hex"]), expected)

    def test_image_and_restore(self):
        source = Path(__file__).resolve().parents[1]/"devices/x3pros/usb/usb.c"
        sources = ("usb.c", "../../shared/runtime_hid.h", "../../shared/hid_dispatch.h")
        digest = hashlib.sha256(b"".join((source.parent / f).read_bytes() for f in sources)).hexdigest()
        self.assertEqual(digest, SOURCE_SHA256)
        self.assertEqual(set(usb.POLL), catalog.X3_PRO)
        self.assertEqual(catalog.USB_TRIGGER, catalog.TRIGGERS)
        for did, enabled in product(sorted(catalog.X3_PRO), (False, True)):
            with self.subTest(device=did, led=enabled):
                mod = load(did)
                opts = dict(anti_replay=enabled, led_mgr=enabled, native_ttl=enabled, devinfo_batt=enabled,
                            group_controls=enabled)
                base = _image(did, **opts)
                self.assertEqual(base, _image(did, usb_trigger=False, **opts))
                opts["usb_trigger"] = True
                b = _image(did, **opts)
                self.assertEqual(len(base), len(b))
                self.assertEqual(b[:0x400], _original(did)[:0x400])
                self.assertEqual(b[0x1CC000:], base[0x1CC000:])
                restored, checks = usb.restore(mod.SPEC, b, True)
                self.assertTrue(all(ok for ok, _ in checks))
                self.assertEqual(base, restored)
                for selection in (opts, None):
                    bad = [why for ok, why in mod.verify(b, 0x5261, options=selection) if not ok]
                    self.assertFalse(bad, bad[:1])
                call = usb.F+usb.POLL[did][0]
                for pc in (call-24, call, usb.PROFILE, usb.PROFILE+64, usb.START+len(CODE)-1):
                    wrong = bytearray(b)
                    wrong[pc-mod.SPEC.base] ^= 1
                    self.assertTrue(any(not ok for ok, _ in mod.verify(bytes(wrong), 0x5261, options=opts)))
                self.assertTrue(any(not ok for ok, _ in mod.verify(base, 0x5261, options=opts)))

    def test_clocks_and_descriptors(self):
        desc, _ = build_usb_data_block()
        for did in sorted(catalog.X3_PRO):
            with self.subTest(device=did):
                h = Host(did, power=False)
                h.poll()
                self.assertEqual(h.get(RCC+0x8C), 0)
                h.put(RCC, 0x30000)
                h.poll()
                self.assertEqual(h.get(PWR+0x10), 1 << 24)
                h.put(PWR+0x3C, 0x1018000)
                h.poll()
                self.assertEqual(h.get(PWR+0x0C), 0)
                h.put(PWR+0x3C, 0x1038000)
                h.poll()
                h.poll()
                self.assertEqual(h.get(PWR+0x0C), 3 << 19)
                self.assertEqual(h.get(RCC+0x8C), 0)
                h.put(PWR+0x0C, 0x1BA000)
                h.put(RCC+0xE4, 0xC0051234)
                h.put(RCC+0x8C, 0xABA50017)
                h.reset = 0
                h.poll()
                h.poll(5)
                self.assertEqual((h.get(RCC+0xE4), h.get(RCC+0x8C), h.get(PHY)), (0x51234, 0xABA5C017, 13))
                self.assertEqual(h.get(OTG+0x0C), 0)
                h.reset = (1 << 31)
                h.poll()
                h.reset |= 1
                h.poll()
                self.assertEqual(h.get(OTG+0x0C), 0)
                h.reset &= ~1
                h.poll()
                self.assertEqual(h.get(OTG+0x0C), 0x40001800)
                h.poll(24)
                self.assertEqual(h.get(OTG+0x800), 0)
                h.poll()
                self.assertEqual(h.get(OTG+0x804) & 2, 2)
                h.poll(3)
                self.assertEqual((h.get(OTG+0x804) & 2, h.get(OTG+0x800)), (0, 1))
                self.assertEqual([h.get(OTG+i) for i in (0x24, 0x28, 0x104)], [128, 0x200080, 0x2000A0])
                h.bus_reset()
                self.assertEqual(h.setup(128, 8, size=1), b"\0")
                h.send(1, 2)
                self.assertEqual(h.tx.fifo, [])
                self.assertEqual(h.setup(0, 5, 27), b"")
                self.assertEqual(h.get(OTG+0x800), 1+27*16)
                for args in ((0, 5, 128), (0, 9, 2), (128, 6, 0x301), (128, 6, 0x900)):
                    self.assertIsNone(h.setup(*args))
                self.assertIsNone(h.setup(0, 9, 1, count=7))
                for p in range(88, 103, 3):
                    code, offset, length = desc[p:p+3]
                    for n in (8, length, 256):
                        kind = 129 if code in (33, 34) else 128
                        reply = h.setup(kind, 6, code << 8, n)
                        self.assertEqual(reply, desc[offset:offset+min(n, length)])
                self.assertEqual(h.setup(0, 9, 1), b"")
                self.assertEqual(h.get(OTG+0xB20), 0x840C8040)
                self.assertEqual(h.get(OTG+0xB30), 0x80040)
                self.assertEqual(h.setup(128, 8, size=1), b"\1")
                self.assertEqual(h.setup(129, 0, size=2), b"\0\0")
                self.assertEqual(h.setup(1, 11), b"")
                self.assertEqual(h.setup(129, 10, size=1), b"\0")
                self.assertEqual(h.setup(33, 10, 0x3700), b"")
                self.assertEqual(h.setup(161, 2, size=1), b"\x37")
                for seq, flag in ((47, 1), (89, 0)):
                    h.send(5, flag, 0, 0, seq)
                    h.send(5, 1-flag)
                    self.assertEqual(h.replies[1], build_usb_packet(133, flag, 2, 0, seq))
                    h.ack(1)
                self.assertEqual(h.tx.fifo, [])

    def test_reset_disconnect_and_bad_data(self):
        for did in sorted(catalog.X3_PRO):
            with self.subTest(device=did):
                h = Host(did)
                for n in (*range(64), 65, 255):
                    h.send(1, 2, size=n)
                for i in range(7):
                    h.send(1, 2, corrupt=i)
                for args in ((2, 16, 188, 30), (2, 255, 188, 30), (2, 10, 188, 131),
                             (2, 10, 188, 253), (4, 32, 2), (4, 0, 100), (6, 1)):
                    h.send(*args)
                h.receive(2, 2, build_usb_packet(1, 1))
                h.poll()
                for i in (-3, 0, 2, 3):
                    h.u.mem_write(h.spec.busy_flag+i, b"\1")
                    for args in ((1, 2), (3, 137), (2, 10, 188, 30), (4, 12, 34)):
                        h.send(*args)
                    h.u.mem_write(h.spec.busy_flag+i, b"\0")
                h.put(panel.STATE, 0x33504F57)
                h.put(panel.STATE+4, h.time)
                h.u.mem_write(panel.STATE+15, b"\2")
                h.send(1, 1)
                h.u.mem_write(panel.STATE+15, b"\0")
                h.send(1, 2, finish=False)
                h.status[0x14] |= SUSPEND
                h.status[0xB28] |= 1
                h.poll()
                h.status[0x14] |= RESUME
                h.poll()
                h.setup(0, 9)
                h.send(1, 1)
                h.setup(0, 9, 1)
                for event in (RESET, DISC):
                    h.send(1, 2, finish=False)
                    h.status[0x14] |= event
                    h.status[0xB28] |= 1
                    h.poll()
                    h.bus_reset()
                    self.assertEqual(h.setup(128, 8, size=1), b"\0")
                    h.send(1, 1)
                    h.setup(0, 9, 1)
                self.assertEqual((h.radio, h.tx.fifo), ([], []))
                h.send(1, 1)
                h.poll()
                self.assertEqual(h.tx.fifo, [b"\xd5\x09"])


    def test_warm_restart_with_retained_usb(self):
        for did in sorted(catalog.X3_PRO):
            with self.subTest(device=did):
                h = Host(did)
                h.send(1, 2, finish=False)
                h.status[0xB28] |= 1
                seen = []

                def previous(u, pc, *_):
                    seen.append(tuple(u.reg_read(R0+i) for i in range(4)))
                    u.reg_write(R0, 0x12345678)
                    u.reg_write(PC, u.reg_read(LR) | 1)

                old = usb.F + usb.INIT[did]
                h.u.hook_add(UC_HOOK_CODE, previous, begin=old, end=old)
                for i in range(4):
                    h.u.reg_write(R0+i, 18+i)
                h.u.emu_start((h.site-24)|1, h.site-20, count=500)
                self.assertEqual(seen, [(18, 19, 20, 21)])
                self.assertEqual(h.u.reg_read(R0), 0x12345678)
                self.assertEqual(h.get(usb.STATE), 0)
                h.connect()
                self.assertEqual(h.setup(128, 8, size=1), b"\0")
                h.setup(0, 9, 1)
                h.poll()
                self.assertEqual(h.tx.fifo, [])
                h.send(3, 137)
                self.assertEqual(h.tx.fifo, [b"\xd5\x89"])

    def test_reports_to_radio_and_receivers(self):
        lamp = _image("ad200proii_mask")
        for did, replay in product(sorted(catalog.X3_PRO), (False, True)):
            with self.subTest(device=did, replay=replay):
                h = Host(did, replay)
                s = h.spec
                self.assertEqual(s.settings, h.tx.native.g_sys_cfg+36)
                for i in (*range(100), 0):
                    index = (i*17) % 32
                    h.radio.clear()
                    h.send(4, index, i)
                    self.assertEqual(h.u.mem_read(s.settings, 2), bytes((index, i)))
                    self.assertEqual(h.u.mem_read(s.busy_flag+5, 2), bytes((i, index)))
                    tune = [0x36, *enumerate(channel_to_regs(index+1), 13), 0x33]
                    sync = list(enumerate(sync_to_bytes(encode_public_sync(i)), 4))
                    self.assertEqual(h.radio, [*tune, *sync, 0x33, 0x36], (did, i))
                packets = h.tx.fifo
                self.assertEqual(packets, [])
                h.u.mem_write(h.tx.native.g_sys_cfg+1, b"\x64")
                for low, high in product((False, True), repeat=2):
                    h.u.mem_write(panel.SAVED, bytes((0x96 if low else 0x69, 0x4B if high else 0xB4)))
                    for group in (*range(16), 80):
                        for value in (130, 254, 255):
                            h.send(2, group, 188, value)
                        want = (100 if low else 90, 254 if high else 0, 255)
                        self.assertEqual(packets, [bytes((169, group, 188, n)) for n in want])
                        packets.clear()
                h.send(2, 10, 188, 50)
                h.send(1, 2)
                self.assertEqual(packets, [b"\xa9\x0a\xbc\x32", b"\xd5\x09", b"\xd5\x09"])
                check_release(self, lamp, packets)
                packets.clear()
                h.send(3, 137)
                self.assertEqual(packets, [b"\xd5\x89"])
                packets.clear()
                for group, key, value in ((10, 211, 1), (10, 209, 55), (10, 216, 42), (11, 209, 99),
                                          (11, 216, 60), (10, 216, 86), (10, 195, 48), (10, 211, 0)):
                    h.send(2, group, key, value)
                    self.assertEqual(packets[-1], bytes((169, group, key, value)))
                self.assertEqual(len(packets), 8)
                check_lighting(self, packets)

    def test_existing_tx_profiles(self):
        for did, mode in product(sorted(catalog.X3_PRO), (0, 1, 2)):
            with self.subTest(device=did, profile=mode):
                h = Host(did, True, mode=mode)
                h.send(2, 10, 188, 50)
                h.send(1, 2)
                h.send(3, 137)
                normal = [b"\xa9\x0a\xbc\x32", b"\xd5\x09", b"\xd5\x09", b"\xd5\x89"]
                if mode in (0, 1):
                    # The independent KEY profile sends only the paired copy (#87).
                    # Payloads alone cannot distinguish it from ordinary transmission.
                    sync = encode_private_sync(0x5261, 5) if mode else encode_public_sync(5)
                    self.assertEqual(h.tx.fifo, normal)
                    self.assertEqual(h.tx.radio_writes, [
                        write for packet in normal
                        for write in ((0x44, bytes(sync_to_bytes(sync))), (0x7F, packet))
                    ])
                else:
                    self.assertEqual(list(map(len, h.tx.fifo)), [12]*4)

    def test_serial_traffic_in_combined_build(self):
        from verify_x3pro_split_program import Engine, lp, timeline

        for did in sorted(catalog.X3_PRO):
            with self.subTest(device=did):
                image = _image(did, usb_trigger=True, led_mgr=True)
                h = Host(did, image=image)
                engine = Engine(lp.SPECS[lp.resolve_ver_id(did)], image)
                engine.native(build_usb_packet(1, 1))
                self.assertFalse(engine.out or engine.rf)
                for frame in timeline():
                    h.receive(1, 2, frame.ljust(64, b"\0"))
                    h.status[0xB28] |= 1
                    h.poll()
                    engine.native(frame)
                self.assertEqual(h.tx.fifo, [])
                engine.tick(2)
                self.assertEqual([x.cmd for x in engine.out if x.is_ack], [0xBD]*4)
                self.assertEqual(engine.colors(), [(0, 216, 18), (0, 195, 100), (1, 216, 19), (1, 195, 99)])
                h.send(1, 1)
                self.assertEqual(h.tx.fifo, [b"\xd5\x09"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
