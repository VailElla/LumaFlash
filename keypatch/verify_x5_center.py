"""Execute the detached X5 from its D0 decoder, journal and actual EXTI vector."""

from __future__ import annotations

import unittest

import verify_hss as h
from families import shoot_x5 as x5
from families import x5_center as center
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
from verify_shoot_x5 import _CHECKSUM, F, R, _run, _Shoe, load

PAGE = F + 0xFC00
# Hardware boundary: page erase, 16-byte write, port debounce, EXTI ack,
# inhibit, camera detect and any other peripheral dependencies for EXTI11.
HW = (
    (0x30F4, 0x31F4, 0x8380, 0x3CBC, 0x184, 0x137),
    (0x3218, 0x3318, 0x849C, 0x3E98, 0x184, 0x138),
    (0x3264, 0x3364, 0x7F48, 0x3D80, 0x1CB, 0x17F),
    (0x373C, 0x383C, 0x9E7C, 0x4408, 0x19F, 0x156),
    (0x359C, 0x369C, 0x9F50, 0x418C, 0x16D, 0x11E),
    (0x3394, 0x3494, 0x84AC, 0x3FA4, 0x29B, 0x13A),
    (0x3744, 0x3844, 0xA354, 0x4410, 0x19F, 0x156),
)


def packet(i, levels, tag=0xA5, channel=3, radio_id=0x8A):
    data = bytearray([0x10, 0, 1, 0, 0, 0, radio_id, channel, 0, tag, 30, 5, 15])
    first = int(x5._SLOTS[i][0] != 1)
    data.extend([1, 51] * first)
    for v in levels:
        data.extend([1 if v != 255 else 2, v])
    data.extend([2, 255] * (1 - first))
    data.append((0xD1 + sum(data)) & 255)
    return bytes(data)


def fingerprint(tag, powers, ch, radio_id):
    value = tag + ch + radio_id
    for power in powers:
        value = (value * 5 + power) & 255
    return value


class Rail(_Shoe):
    def __init__(self, i, image, slot, page=None):
        super().__init__(i, image, slot)
        b = center.BOARDS[i]
        self.slot, self.i, self.b = slot, i, b
        u = self.u
        u.mem_map(0x40010000, 0x20000)
        u.mem_map(0x48000000, 0x10000)
        u.mem_write(PAGE, page if page is not None else b"\xff" * 1024)
        self.entry_irq = int.from_bytes(u.mem_read(slot.sub_base + 4 * 23, 4), "little")
        self.trigger = 0x48000810 if i == 2 else 0x48000010
        self.bit = 1 if i == 2 else 2048
        if i == 4:
            u.mem_write(R + 0x54C, (0x40013800).to_bytes(4, "little"))
        self.acks, self.pulses, self.writes = [], [], []
        self.digital = 0
        self.write_size = 16
        erase, write, gap, clear, self.inhibit, self.camera = HW[i]
        self.jr = R + b.journal
        self.work = R + b.record
        sender = x5._SLOTS[i][3]
        self.detached = False

        def action(cpu, pc, size, ctx):
            site = pc - F
            arg = cpu.reg_read(UC_ARM_REG_R0)
            if site == write:
                if not PAGE <= arg <= PAGE + 944 or arg % 16:
                    raise AssertionError(hex(arg))
                data = bytes(cpu.mem_read(self.work - 16, 16))
                cpu.mem_write(arg, data[: self.write_size])
                self.writes.append((arg, data))
            elif site == erase:
                cpu.mem_write(PAGE, b"\xff" * 1024)
            elif site == b.sense:
                h._put(cpu, R + b.docked, int(not self.detached))
            elif site == sender + 42:
                if getattr(self, "trace_radio", False):
                    return
                self.frames.append(bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), 2)))
                cpu.reg_write(UC_ARM_REG_PC, (pc + 4) | 1)
                return
            elif site == b.irq + 6:
                self.digital += 1
                return
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        stops = (0x9F2C, 0x507C, 0x6390, 0x50B4, 0x523C) if i == 4 else ()
        for address in (
            erase,
            write,
            gap,
            clear,
            b.sense,
            sender + 42,
            b.irq + 6,
            *stops,
        ):
            u.hook_add(UC_HOOK_CODE, action, begin=F + address, end=F + address)

        def observe(cpu, kind, address, size, value, ctx):
            if value == 128:
                self.pulses.append(int(address == 0x48000418))

        u.hook_add(UC_HOOK_MEM_WRITE, observe, begin=0x48000418, end=0x48000428)
        self.set_pins(False, False)

    def receive(self, data):
        result = super().receive(data + bytes([0xD2]))
        if len(self.bus) == 4:
            _, cmd, value, check = self.bus
            if cmd != 0xD2 or check != (cmd + value + 1) & 255:
                raise AssertionError(self.bus)
            self.acks.append((cmd, value))
        elif self.bus != [0xD0]:
            raise AssertionError(self.bus)
        return result

    def set_pins(self, detached, pressed):
        self.detached = detached
        self.u.mem_write(0x48000410, (256 * detached).to_bytes(4, "little"))
        self.u.mem_write(
            self.trigger, (0 if pressed else self.bit).to_bytes(4, "little")
        )

    def tick(self, detached, pressed=False):
        self.set_pins(detached, pressed)
        self.frames.clear()
        _run(self.u, F + self.b.sense_call, F + self.b.sense_call + 4)
        return self.frames[:]

    def edge(self, pressed=True, pending=2048):
        self.set_pins(self.detached, pressed)
        self.frames.clear()
        self.pulses.clear()
        self.u.mem_write(0x40010414, pending.to_bytes(4, "little"))
        _run(self.u, self.entry_irq)
        return self.frames[:], self.pulses[:]

    def page(self):
        return bytes(self.u.mem_read(PAGE, 1024))

    def boot(self):
        _run(self.u, F + self.b.restore - 60)


class ManualShoe(unittest.TestCase):
    def test_roundtrip(self):
        from verify_panel_ui import _image

        receiver = _image("ad200proii_mask")
        for d in _CHECKSUM:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                with self.subTest(model=d, slot=i):
                    a = Rail(i, im, slot)
                    levels = [20, 55, 255, 70]
                    data = packet(i, levels)
                    self.assertEqual(a.receive(data), 0)
                    self.assertEqual(
                        a.acks, [(0xD2, fingerprint(0xA5, levels, 3, 0x8A))]
                    )
                    self.assertEqual(len(a.writes), 1)
                    self.assertEqual(a.receive(data), 0)
                    self.assertEqual(len(a.writes), 1)
                    h._put(a.u, R + a.camera, 1)
                    self.assertEqual(a.tick(False, True), [])
                    self.assertEqual(a.edge(), ([], []))
                    self.assertEqual(a.tick(False), [])
                    self.assertEqual(a.edge(False), ([], []))
                    self.assertEqual(a.edge(), ([], [0, 1]))
                    self.assertEqual(a.edge(), ([], []))
                    self.assertEqual(a.tick(False, True), [])
                    self.assertEqual(a.edge(), ([], []))
                    self.assertEqual(a.tick(False), [])
                    self.assertEqual(a.edge(), ([], [0, 1]))
                    page = a.page()
                    for fresh in (False, True):
                        if fresh:
                            a = Rail(i, im, slot, page)
                            a.boot()
                        send = a.tick(True)
                        self.assertEqual(len(send), 8)
                        self.assertEqual([p[-1] for p in send[1::2]], levels)
                        self.assertEqual(a.edge(False), ([], []))
                        h._put(a.u, R + a.inhibit, 1)
                        self.assertEqual(a.edge(), ([], []))
                        h._put(a.u, R + a.inhibit, 0)
                        trigger, pulse = a.edge()
                        self.assertEqual(trigger, [bytes.fromhex("d509")])
                        self.assertEqual(pulse, [])
                        self.assertEqual(a.edge(), ([], []))
                        self.assertEqual(a.digital, 0)
                        for g, level in enumerate(levels):
                            lamp = h._Receiver(receiver, group=g + 10)
                            for p in send:
                                self.assertIsNone(lamp.feed(p))
                            self.assertEqual(h._byte(lamp.u, h.ad.RAM_M_POWER), level)
                            self.assertEqual(
                                lamp.feed(trigger[0]), None if level == 255 else "REG"
                            )

    def test_journal_rotation_and_bad_profiles(self):
        for d in _CHECKSUM:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                with self.subTest(model=d, slot=i):
                    a = Rail(i, im, slot)
                    for n in range(62):
                        levels = [n, 45, 255, 51]
                        data = packet(i, levels)
                        self.assertEqual(a.receive(data), 0)
                        self.assertEqual(
                            a.acks[-1], (0xD2, fingerprint(0xA5, levels, 3, 0x8A))
                        )
                    self.assertEqual(len(a.writes), 62)
                    last = a.writes[-1][0] - PAGE
                    self.assertEqual(last, 32)
                    for offset in (2, 3, *range(6, 16)):
                        page = bytearray(a.page())
                        page[last + offset] ^= 1
                        b = Rail(i, im, slot, bytes(page))
                        b.boot()
                        self.assertEqual(b.tick(True), [])
                        self.assertEqual(b.edge(), ([], []))


if __name__ == "__main__":
    unittest.main()
