"""Compare bytes at the X5 dock interface before and after factoring the S transport."""

import random
import unittest

import verify_hss as h
import verify_shoot_x5 as x
from families import x5_code
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0


class Bus:
    def __init__(self, image, slot):
        self.u = u = x._cpu(
            slot.sub_base, image[slot.file_off : slot.file_off + slot.sub_len]
        )
        self.calls = []

        def hook(cpu, pc, size, tag):
            value = cpu.reg_read(UC_ARM_REG_R0)
            if tag == "read":
                cpu.reg_write(UC_ARM_REG_R0, self.reply)
            self.calls.append((tag, value if tag in ("gap", "write") else None))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        for addr, name in (
            (0x89D2, "start"),
            (0x8A10, "stop"),
            (0x8198, "write"),
            (0x80C8, "read"),
            (0x827E, "gap"),
            (0x8258, "gap"),
        ):
            pc = x.F + addr
            u.hook_add(UC_HOOK_CODE, hook, name, pc, pc)

    def run(self, pc, fields, reply, count):
        self.calls.clear()
        self.reply = reply
        u = self.u
        for a, value in zip((0x10E, 0x113, 0x114, 0x10F, 0x135, 0x136), fields):
            h._put(u, x.R + a, value)
        u.mem_write(x.R + 0x128, bytes([count, 5]))
        x._run(u, pc)
        return (
            self.calls[:],
            bytes(u.mem_read(x.R + 0x128, 2)),
            u.reg_read(UC_ARM_REG_R0),
        )


class DockTransport(unittest.TestCase):
    def test_status_and_hello(self):
        rng = random.Random(7219)
        for d in x._CHECKSUM:
            m = x.load(d)
            slot = m.SPEC.x5_subs[4]
            raw = h._original(d)
            original, rebuilt = (Bus(im, slot) for im in (raw, m.apply(raw, 0x5261)[0]))
            for name, pc in x5_code.TRANSPORT[0].items():
                for i in range(256):
                    fields = bytearray(rng.randbytes(6))
                    mask = (
                        (0, 0),
                        (1, 3),
                        (1, 7),
                        (2, 1),
                        (3, 6),
                        (4, 2),
                        (4, 5),
                        (5, 3),
                    )
                    for j, (which, bit) in enumerate(mask):
                        fields[which] = (
                            fields[which] & ~(1 << bit) | (i >> j & 1) << bit
                        )
                    expected = (
                        0xC7
                        if name == "x5_hello"
                        else (sum(fields) + 0xE0) & 255 ^ (255 - i)
                    )
                    for answer in (expected, expected ^ 1):
                        args = (pc, fields, answer, i % 4)
                        self.assertEqual(
                            original.run(*args), rebuilt.run(*args), (name, i, answer)
                        )


if __name__ == "__main__":
    unittest.main()
