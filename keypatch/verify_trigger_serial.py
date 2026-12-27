"""Distinguish a UART camera port from a verified external module route.

Inventory the main application and the embedded X3 shoe separately. Feed
known, working module streams to all installed UART receive handlers. This
establishes the scope of this build, not what hardware a board might accept.
"""
from __future__ import annotations

import struct
import unittest

from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE, UC_MEM_READ,
)
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP

import feature_catalog as c
import fri
from families.g1_fri import AvrEmu
from verify_dial_usb import payload
from verify_module_control import Module
from verify_panel_ui import _image, _original
from verify_x3pro_split_program import Engine, lp, timeline

F, R = 0x08000000, 0x20000000
STACK, STOP = R+0x20000, R+0x20100
NO_MODULE = c.X1T | c.XPRO | c.X3
# AT32F435 USART1..3, UART4/5, USART6, UART7/8.
WIDE = {37: 0x40011000, 38: 0x40004400, 39: 0x40004800, 52: 0x40004C00,
        53: 0x40005000, 71: 0x40011400, 82: 0x40007800, 83: 0x40007C00}
# L0 IRQ29 includes LPUART1. F0 shares IRQ29 between USART3 and USART4.
SMALL = {27: 0x40013800, 28: 0x40004400, 29: 0x40004800}
# IRQ, handler, UART handle (or direct access), sliding byte window, length.
CAMERA = {
    "x1to":      (27, 0xC0E0, 0x0318, 0x015E, 4),
    "xproo":     (28, 0xC748, 0x0D38, 0x00A7, 4),
    "xprop":     (28, 0xCAC0, 0x0E94, 0x01A2, 3),
    "x3o/shoe":  (28, 0x4628, 0x0000, 0x0066, 4),
}


def apps(did, image):
    if did in c.X3:
        offset = 0xF8000 - 0x4800
        yield did, image[:offset], F+0x4800, WIDE
        yield did+"/shoe", image[offset:], F+0x2000, SMALL
    else:
        yield did, payload(did, image), F+0x3000, SMALL


def machine(data, base):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(F, 0x200000)
    u.mem_write(base, data)
    u.mem_map(R, 0x40000)
    for start in (0x40000000, 0x48000000, 0x50000000):
        u.mem_map(start, 0x20000)
    return u


class Serial:
    def __init__(self, name, data, base):
        irq, handler, handle, window, self.length = CAMERA[name]
        self.start, self.u = F+handler, machine(data, base)
        self.port = SMALL[irq]
        self.window = R+window
        if handle:
            self.u.mem_write(R+handle, struct.pack("<I", self.port))
        self.steps, self.writes, self.read = [], [], []
        self.u.hook_add(UC_HOOK_CODE, lambda u, pc, *args: self.steps.append(pc))
        self.u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access)

    def access(self, u, kind, address, size, value, _):
        if kind == UC_MEM_READ:
            if address == self.port+0x24:
                self.read.append(u.mem_read(address, 1)[0])
                u.mem_write(self.port+0x1C, struct.pack("<I", 0xC0))
        elif not (STACK-0x1000 <= address < STACK or self.window <= address < self.window+self.length):
            self.writes.append((address, size, value))

    def send(self, data):
        u = self.u
        for b in data:
            u.mem_write(self.port+0x1C, struct.pack("<I", 0xE0))
            u.mem_write(self.port+0x24, struct.pack("<I", b))
            u.reg_write(SP, STACK)
            u.reg_write(LR, STOP | 1)
            u.emu_start(self.start | 1, STOP, count=50000)
            if u.reg_read(SP) != STACK or u.reg_read(PC) != STOP:
                raise AssertionError((hex(self.start), hex(u.reg_read(PC))))
        return bytes(u.mem_read(self.window, self.length))


def module_packets():
    m = Module("x2tc")
    return [m.packet(0xA0, 0, 0, 1), m.packet(0xA1, 10, 1, 42, 55, 70, 2),
            m.packet(0xA1, 10, 1, 43, 65, 70, 2)]


class TriggerSerial(unittest.TestCase):
    def test_positive_controls(self):
        self.assertEqual(c.TRIGGERS - c.BLUETOOTH, NO_MODULE)
        packets = module_packets()
        for d in sorted(c.BUTTON_MODULE):
            with self.subTest(device=d):
                m = Module(d)
                for p, value in zip(packets, (None, 55, 65)):
                    self.assertEqual(m.receive(p), p[:2])
                    if value is None:
                        m.poll()
                    else:
                        self.assertIn((10, 0xD1, value), m.lights())
        for d in sorted(c.X3_PRO):
            with self.subTest(device=d):
                spec = lp.SPECS[lp.resolve_ver_id(d)]
                engine = Engine(spec, _image(d, led_mgr=True))
                for p in timeline():
                    engine.native(p)
                engine.tick(2)
                self.assertEqual([x.cmd for x in engine.out if x.is_ack], [0xBD]*4)
                self.assertEqual(engine.colors(), [(0, 216, 18), (0, 195, 100), (1, 216, 19), (1, 195, 99)])

    def test_b1_receive_vectors(self):
        for d in sorted(c.NUMERIC_X1T):
            for raw in (_original(d), _image(d), _image(d, usb_trigger=True, led_mgr=True)):
                body = fri.unpack_fri(raw)["payload"]
                for vector, port in ((25, 0x08A0), (69, 0x0AA0)):
                    with self.subTest(device=d, rx=vector):
                        # Both RX vectors take the unhandled-interrupt path
                        # (RJMP handler, RJMP reset). Never execute reset.
                        u = AvrEmu(body, sram_size=0x4000)
                        u.sram[port:port+2] = b"\xf0\x80"
                        self.assertTrue(u.run(vector*4, sentinel=0, max_insns=4))
                        self.assertEqual((u.insns, u.pc), (2, 0))
                        self.assertEqual(u.sram[port:port+2], b"\xf0\x80")

    def test_receive_handlers(self):
        reports = b"".join([*module_packets(), *timeline()])
        self.assertEqual(len(reports), 83)
        for d in sorted(NO_MODULE - c.NUMERIC_X1T):
            for raw in (_original(d), _image(d, usb_trigger=False), _image(d, usb_trigger=True, led_mgr=True)):
                for name, data, base, ports in apps(d, raw):
                    active = CAMERA.get(name)
                    for irq, port in ports.items():
                        with self.subTest(device=name, irq=irq):
                            dest, = struct.unpack_from("<I", data, (16+irq)*4)
                            self.assertTrue(base < dest < base+len(data) and dest & 1)
                            if active and irq == active[0]:
                                self.assertEqual(dest, F+active[1]+1)
                                self.check_camera(name, data, base, reports)
                            else:
                                # An unassigned vector branches to itself.
                                u = machine(data, base)
                                self.assertEqual(u.mem_read(dest-1, 2), b"\xfe\xe7")
                                u.mem_write(port+0x24, b"\xf0")
                                u.emu_start(dest, STOP, count=4)
                                self.assertEqual(u.reg_read(PC), dest-1)

    def check_camera(self, name, data, base, reports):
        # Match all executed instruction addresses and all writes outside
        # the sliding receive window/stack against an idle byte stream.
        real, idle = Serial(name, data, base), Serial(name, data, base)
        self.assertEqual(real.send(reports), reports[-real.length:])
        self.assertEqual(bytes(real.read), reports)
        idle.send(bytes(len(reports)))
        self.assertEqual(real.steps, idle.steps)
        self.assertEqual(real.writes, idle.writes)
        if name == "xprop":
            real.send(b"\xd5")
            self.assertEqual(real.u.mem_read(R+0x1A7, 1), b"\1")
        else:
            real.send(b"\x55\x02")
            state, store = {"x1to": (0xC8, 0x16A), "xproo": (0xB0, 0xB5), "x3o/shoe": (0x63, 0x73)}[name]
            self.assertEqual(real.u.mem_read(R+state, 1), b"\x81")
            self.assertEqual(real.u.mem_read(R+store, 2), b"\x55\x02")


if __name__ == "__main__":
    unittest.main(verbosity=2)
