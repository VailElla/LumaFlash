"""Replay external module commands from the USART IRQ to the lamp driver.

The external module is represented by bytes on its serial port. The MCU
parser, reply, periodic sync, property encoder and receiving lamp are native.
Pairing, RF transport, optical output and clock accuracy stay outside the test.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP

import feature_catalog as c
from devices import load
from families import trigger_cm0_m4
from verify_lamp_properties import LEVELS, MODE_SAVED, receivers
from verify_lamp_pulse import pwm_calls
from verify_low_hss import read, run
from verify_panel_ui import F, R, _Panel, _image

USART = 0x40013800

# UART handle (zero for direct I/O), link state, RX buffer, parser,
# checksum, sync, radio buffer, long and short serializer offsets.
PORTS = {
    "x2tc":        (0x0CA8, 0x00C4, 0x0A7C, 0x16788, 0x6120, 0xF868, 0x015C, 0x14438, 0x144F0),
    "x2tc_v1":     (0x03E4, 0x01C8, 0x0C8C, 0x12EC4, 0x4018, 0xC8C8, 0x025A, 0x111F4, 0x112AC),
    "x2tc_z01":    (0x0000, 0x200A4, 0x204A0, 0x121F0, 0x40EC, 0xB488, 0x20136, 0x102AC, 0x1035C),
    "x2tf":        (0x0444, 0x01C6, 0x0DE8, 0x11000, 0x3D10, 0xC2E4, 0x0246, 0xE840, 0xE930),
    "x2tn":        (0x0448, 0x01C8, 0x0EB6, 0x11DF8, 0x3C30, 0xC1C0, 0x027E, 0xF7A8, 0xF8A4),
    "x2tn_z01":    (0x0000, 0x200AC, 0x206CE, 0x114DC, 0x3D24, 0xAD24, 0x2015E, 0xE974, 0xEA94),
    "x2to":        (0x0378, 0x01C1, 0x0CE8, 0xF440, 0x3D8C, 0xBC7C, 0x023E, 0xD560, 0xD58C),
    "x2tp":        (0x0330, 0x01C1, 0x0CDC, 0xFAF0, 0x3BF4, 0xBEF4, 0x0238, 0xDD20, 0xDD4C),
    "x2ts":        (0x0000, 0x200A4, 0x204CC, 0xF5F8, 0x4090, 0xAD8C, 0x20130, 0xD384, 0xD3B4),
    "x2ts_v1":     (0x0334, 0x01C0, 0x0CD8, 0x1060C, 0x3ED0, 0xC3B4, 0x0244, 0xE520, 0xE54C),
    "xpro2c":      (0x0378, 0x01E9, 0x15D8, 0x15F10, 0x3F34, 0xFCA0, 0x0286, 0x13EF8, 0x13FB0),
    "xpro2f":      (0x0490, 0x01EA, 0x1708, 0x14BF8, 0x3C48, 0xF6D0, 0x0278, 0x1208C, 0x1210C),
    "xpro2l":      (0x0398, 0x01F0, 0x15FA, 0x14380, 0x3DCC, 0xF604, 0x02AC, 0x11DC0, 0x11F0C),
    "xpro2n":      (0x04C4, 0x01E8, 0x179F, 0x14834, 0x3B80, 0xF7B8, 0x0282, 0x121D0, 0x122F4),
    "xpro2o":      (0x0340, 0x01EA, 0x1600, 0x133DC, 0x3CE8, 0xF218, 0x026E, 0x10FD0, 0x10FFC),
    "xpro2s":      (0x0380, 0x01E9, 0x15F8, 0x144E8, 0x3E5C, 0xF964, 0x0278, 0x12028, 0x12054),
}


class Module(_Panel):
    def __init__(self, did, *, capture_radio=True, **options):
        self.did = did
        spec = load(did).SPEC
        image = _image(did, **options)
        if spec.container_builtin:
            image = trigger_cm0_m4.split_container(image)["payload"]
        super().__init__(did, image)
        u = self.uc
        u.mem_map(0x48000000, 0x20000)
        u.mem_map(0x50000000, 0x20000)
        handle, link, buf, self.parser, self.checksum, self.sync, packet, long, short = PORTS[did]
        self.link, self.buf = R + link, R + buf
        self.direct = not handle
        self.irq = self.word(spec.base + 4 * (53 if self.direct else 43))
        self.ack = bytearray()
        self.sent = []

        def record(cpu, address, *_):
            n = 4 if address == F + long else 2
            self.sent.append(bytes(cpu.mem_read(R + packet, n)))
            self.skip(cpu)

        if capture_radio:
            self.hook(long, record)
            self.hook(short, record)
        tx = USART + (4 if self.direct else 0x28)
        u.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, t, a, s, v, ctx: self.ack.append(v),
                   begin=tx, end=tx)
        if self.direct:
            # Reading DR clears RXNE. Leave transmission ready.
            u.hook_add(UC_HOOK_MEM_READ, lambda *_: self.set(USART, 0xC0),
                       begin=USART + 4, end=USART + 4)
        else:
            u.mem_write(R + handle, USART.to_bytes(4, "little"))
            for off in (0x69, 0x6A, 0x88, 0x8C):
                self.set(R + handle + off, 32)  # HAL ready for RX and TX

        self.x2 = did in c.X2T
        self.cfg = spec.id_addr - 6 if self.x2 else spec.xpro_settings_base
        self.mode = self.cfg - 64
        self.lamp = self.mode - (64 if self.x2 else 48)
        self.set(self.cfg + (11 if self.x2 else 4), 3)
        u.mem_write(self.mode, bytes([1] * 16 + [50] * 16))
        u.mem_write(self.lamp + 32, bytes([25] * 16))
        self.set(self.link, 2)
        self.call(self.parser)

    def call(self, addr, *args):
        result = super().call(addr, *args)
        if self.uc.reg_read(UC_ARM_REG_SP) != self.stack:
            raise AssertionError((self.did, hex(addr), "unbalanced stack"))
        return result

    def row(self, group):
        return tuple(read(self.uc, base + group) for base in
                     (self.mode, self.mode + 16, self.lamp, self.lamp + 16, self.lamp + 32))

    def packet(self, command, *args):
        data = bytes((0xF0, command, len(args), *args))
        ptr = R + 0x30000
        self.uc.mem_write(ptr, data)
        return data + bytes([self.call(self.checksum, ptr, len(data))])

    def receive(self, data):
        self.ack.clear()
        for b in data:
            self.set(USART + (0 if self.direct else 0x1C), 0xE0)
            self.set(USART + (4 if self.direct else 0x24), b)
            self.call(self.irq)
        self.call(self.parser)
        return bytes(self.ack)

    def send(self, command, *args):
        if self.receive(self.packet(command, *args)) != bytes([0xF0, command]):
            raise AssertionError((self.did, command, self.ack))

    def master(self, on):
        self.send(0xA0, 0, 0, int(on))

    def group(self, group, level, lamp, power=42):
        self.send(0xA1, group, 1, power, level, 70, lamp)

    def poll(self):
        self.sent.clear()
        self.call(self.sync)
        return self.sent.copy()

    def lights(self):
        frames = self.poll()
        return [tuple(p[1:]) for p in frames if p[0] == 0xA9 and p[2] in (0xD1, 0xD3, 0xD6)]


class ModuleControl(unittest.TestCase):
    def test_irq_and_reply(self):
        self.assertEqual(set(PORTS), c.X2T | c.XPRO_II)
        for did in PORTS:
            with self.subTest(device=did):
                m = Module(did)
                packet = m.packet(0xA1, 10, 1, 42, 55, 70, 2)
                self.assertEqual(packet, bytes.fromhex("f0a1060a012a37460217"))
                before = m.row(10)
                m.set(m.link, 0)
                self.assertEqual(m.receive(packet), b"")
                self.assertEqual(m.row(10), before)
                m.set(m.link, 2)
                m.call(m.parser)
                self.assertEqual(m.receive(packet[:-1] + b"\x00"), b"")
                self.assertEqual(m.row(10), before)
                self.assertEqual(m.receive(packet[:5]), b"")
                self.assertEqual(m.row(10), before)
                self.assertEqual(m.receive(packet[5:]), b"\xf0\xa1")
                self.assertEqual(m.uc.mem_read(m.buf, len(packet)), packet)
                self.assertEqual(m.row(10), (1, 42, 1, int(m.x2), 55))
                self.assertEqual(m.row(11), before)
                frames = m.poll()
                self.assertIn(b"\xa9\x0a\xbc\x2a", frames)
                self.assertFalse(any(p[0] == 0xA9 and p[2] in (0xD1, 0xD3, 0xD6) for p in frames))
                m.master(True)
                self.assertIn(b"\xd5\x89", m.poll())
                m.master(False)
                self.assertIn(b"\xd5\x88", m.poll())
                m.group(10, 85, 2)
                self.assertEqual(m.lights(), [])
                m.master(True)
                self.assertIn((10, 0xD1, 85), m.lights())

    def test_active_rows(self):
        for did in PORTS:
            for usb in (False, True):
                with self.subTest(device=did, usb=usb):
                    m = Module(did, usb_trigger=usb)
                    m.master(True)
                    self.assertTrue(all((k, v) == (0xD3, 0) for _, k, v in m.lights()))
                    for g in (10, 11, 14):
                        m.group(g, 55, 2)
                        self.assertEqual(m.lights(), [(g, 0xD3, 1), (g, 0xD6, 0), (g, 0xD1, 55)])
                    for g in (14, 10, 11):
                        for level, led, expected in (
                            (85, 2, [(0xD1, 85)]), (25, 2, [(0xD1, 25)]),
                            (25, 1, [(0xD6, 1)]), (64, 1, []),
                            (25, 2, [(0xD6, 0), (0xD1, 25)]),
                            (25, 0, [(0xD3, 0)]), (80, 0, []),
                            (3, 2, [(0xD3, 1), (0xD6, 0), (0xD1, 10)]),
                            (105, 2, [(0xD1, 100)]), (80, 0, [(0xD3, 0)]),
                        ):
                            m.group(g, level, led)
                            self.assertEqual(m.lights(), [(g, k, v) for k, v in expected])
                            m.group(g, level, led)
                            self.assertEqual(m.lights(), [])
                            self.assertEqual(m.row(g)[:2], (1, 42))

    def test_module_bank_and_standalone_broadcast(self):
        for did in sorted(c.X2T):
            for bank, groups in enumerate((range(10, 16), range(10, 13), range(16))):
                with self.subTest(device=did, bank=bank):
                    m = Module(did)
                    m.set(m.cfg + 12, bank)
                    m.group(11, 45, 2)
                    for _ in range(2):
                        m.master(True)
                        rows = m.lights()
                        self.assertEqual([(g, v) for g, k, v in rows if k == 0xD3],
                                         [(g, int(g == 11)) for g in groups])
                        self.assertEqual([(g, v) for g, k, v in rows if k == 0xD1], [(11, 45)])
                        self.assertEqual(m.lights(), [])
                        m.master(False)
                        self.assertIn(b"\xd5\x88", m.poll())
                    # Same master edge with no module: the native MENU
                    # operation must still send just a global ON.
                    m.master(True)
                    m.set(m.link, 0)
                    frames = m.poll()
                    self.assertIn(b"\xd5\x89", frames)
                    self.assertFalse(any(p[0] == 0xA9 and p[2] in (0xD1, 0xD3, 0xD6)
                                         for p in frames))

    def test_addressed_receiver_to_pwm(self):
        did = "ad300proii"
        ext = load(did).SPEC.ext
        level, switch = LEVELS[did]
        for tx in PORTS:
            with self.subTest(device=tx):
                m = Module(tx)
                q = next(receivers(did))
                q.send(10, 0xD8, 40)  # Local fixture is already at 4000 K.
                calls = pwm_calls(q.cpu, ext)

                def output(want):
                    for frame in m.lights():
                        q.send(*frame)
                    calls.clear()
                    run(q.cpu, ext.mtask_fn_va)
                    if want:
                        self.assertEqual(q.read(R + level), want)
                        self.assertEqual(q.read(R + switch), 1)
                        self.assertEqual(calls, [("gpio", 1), ("set", want, 12)])
                    else:
                        self.assertEqual(q.read(R + switch), 0)
                        self.assertEqual(calls, [("off",)])

                # D1 turns this receiver on even after D3 OFF. A group
                # with a dormant nonzero level must stay dark at startup.
                m.master(True)
                output(0)
                for g, v, on, want in ((11, 30, 2, 0), (10, 55, 2, 55), (10, 85, 2, 85),
                                       (11, 90, 2, 85), (10, 25, 2, 25), (11, 90, 0, 25)):
                    m.group(g, v, on)
                    output(want)
                m.group(10, 25, 1)
                for frame in m.lights():
                    q.send(*frame)
                self.assertEqual(q.read(R + MODE_SAVED[did]), 2)
                m.group(10, 25, 2)
                output(25)
                self.assertEqual(q.read(R + MODE_SAVED[did]), 1)
                m.group(10, 25, 0)
                output(0)
                m.group(11, 85, 2)
                output(0)


if __name__ == "__main__":
    unittest.main()
