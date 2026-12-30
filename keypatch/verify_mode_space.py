"""Compare both compact M0 HAL paths against each supported input."""
from itertools import product
import struct
import unittest

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

from families.mode_space import BOARDS, BASE, F, R, banks, bus_region
from families import mode_bus_code
from verify_panel_ui import _Panel, R0, R4, SP, _original, dfuse

DMA, RCC, CTX = 0x40020000, 0x40021000, R + 0x4000
CB = F + 0x20000


def fixture(did):
    image = _original(did)
    if image.startswith(b"DfuSe"):
        return dfuse.unpack_dfu(image)["payload"]
    return image


class HAL(_Panel):
    def __init__(self, did, image):
        super().__init__(did, image)
        self.irq, self.osc, self.caller, tick = BOARDS[did]
        self.tick = R + tick
        self.f0 = did.endswith("p")
        self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.trace, begin=DMA, end=RCC+128)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.timer, begin=self.tick, end=self.tick+3)
        for i in range(3):
            self.hook(CB+4*i, self.callback)

    def put(self, addr, value):
        self.uc.mem_write(addr, struct.pack("<I", value & 0xffffffff))

    def timer(self, u, access, at, size, *_):
        self.log.append("tick")
        self.put(at, self.word(at) + 1)

    def trace(self, u, access, at, size, value, _):
        if access == UC_MEM_READ:
            if self.pll and at == RCC and self.pll != self.stuck:
                self.put(at, (self.word(at) & ~(1 << 25)) | ((self.pll == 2) << 25))
            self.log.append(("read", at, size, self.word(at)))
        else:
            self.log.append(("write", at, size, value))
            if at == RCC and self.f0 and self.word(RCC) & (1 << 24) != value & (1 << 24):
                self.pll += 1

    def callback(self, u, pc, *_):
        ptr = u.reg_read(R0)
        self.log.append((pc, ptr, bytes(u.mem_read(ptr, 60))))
        if self.rebind:
            # The next flag group and CCR must be sampled again.
            self.put(ptr, DMA+8+20*((self.ch+1) % 7))
        self.skip(u)

    def reset(self):
        self.log, self.pll = [], 0
        for i in range(8):
            self.uc.reg_write(R4 + i, 0x1234abcd + i)

    def abi(self):
        return [self.uc.reg_read(R4 + i) for i in range(8)] + [self.uc.reg_read(SP)]

    def clock(self, source, request, ready, stuck):
        self.reset()
        self.stuck = stuck
        self.put(self.tick, 0xfffffffe)
        self.put(RCC, (0xc3004080 if self.f0 else 0xc0004088) | (ready & 1) * (2 if self.f0 else 4))
        self.put(RCC+4, 0x040000c3)
        self.put(RCC+44, 0x12345678)
        self.put(RCC+(4 if self.f0 else 12), (source << 2) | (request << 15) | 0xc0000000)
        self.put(RCC+(36 if self.f0 else 80), 0x1000 | (ready & 2))
        # Execute the exact argument setup at the only oscillator call.
        arg = self.call(self.caller - (30 if self.f0 else 20), end=self.caller)
        assert arg == self.stack
        result = self.call(self.osc, arg)
        return self.log, self.abi(), result

    def transfer(self, ch, pending, enabled, callback, rebind):
        self.reset()
        self.ch, self.rebind = ch, rebind
        self.put(DMA, (pending << (ch*4)) | (0xeeeeeeee & ~(15 << (ch*4))))
        self.uc.mem_write(CTX, b"\x55" * 60)
        self.put(CTX, DMA+8+20*ch)
        for i in range(7):
            self.put(DMA+8+20*i, enabled | 0x4001)
        for i in range(3):
            self.put(CTX+(40 if self.f0 else 44)+4*i, CB+4*i+1 if callback & (1 << i) else 0)
        self.call(self.irq, CTX)
        return self.log, self.abi(), bytes(self.uc.mem_read(CTX, 60))


def pair(did):
    original = fixture(did)
    patched = bytearray(original)
    for block in banks(did, original):
        patched[block.span()] = block.image()
    return HAL(did, original), HAL(did, bytes(patched))


class CompactHAL(unittest.TestCase):
    def test_clock(self):
        for did in BOARDS:
            stock, new = pair(did)
            results = set()
            for case in product(range(4), range(4), range(4), (0, 1, 2) if stock.f0 else (0,)):
                a, b = stock.clock(*case), new.clock(*case)
                self.assertEqual(a, b, (did, case))
                results.add(a[2])
            self.assertEqual(results, {0, 1, 3} if stock.f0 else {0, 3})

    def test_dma(self):
        for did in BOARDS:
            stock, new = pair(did)
            broad = did in ("xproc", "xprop")
            for ch, pending, mask, circular in product(
                range(7), range(0, 16, 2), range(0, 16, 2) if broad else (14,), (0, 32)
            ):
                for cb in (range(8) if broad else (0, 7)):
                    args = ch, pending, mask | circular, cb, bool(cb & 2)
                    self.assertEqual(stock.transfer(*args), new.transfer(*args), (did, args))

    def test_boot_bus(self):
        from families.mode_space import BUS
        for did, (speed, *_) in BUS.items():
            self.compare_bus(did, speed)

    def compare_bus(self, did, speed):
        original = fixture(did)
        block, (site, before, after) = bus_region(original, did)
        patched = bytearray(original)
        patched[block.span()] = block.image()
        self.assertEqual(bytes(patched[site-BASE:site-BASE+4]), before)
        patched[site-BASE:site-BASE+4] = after

        class Bus(HAL):
            def __init__(self, image, relocated):
                super().__init__(did, image)
                self.entry = block.address + (mode_bus_code.OFFSETS["bus"] if relocated else 352)
                for addr in (0x40007000, 0x40022000):
                    self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.trace,
                                     begin=addr, end=addr+3)
                self.hook(self.osc - 0x414, self.systick)
                self.hook(self.osc - 0x84, self.frequency)

            def timer(self, *args):
                self.put(self.tick, self.word(self.tick)+5000)
                super().timer(*args)

            def frequency(self, u, *_):
                self.log.append("frequency")
                u.reg_write(R0, 16_000_000)
                self.skip(u)

            def systick(self, u, *_):
                self.log.append(("systick", u.reg_read(R0)))
                self.skip(u)

            def trace(self, u, access, at, size, value, _):
                if access == UC_MEM_READ and at == self.stuck:
                    self.put(at, 1 if at == 0x40022000 else 0)
                super().trace(u, access, at, size, value, _)

            def exercise(self, peripheral, source, ready, stuck):
                self.reset()
                self.pll = 0
                self.stuck = stuck
                self.put(self.tick, 0xfffffff0)
                self.put(0x40007000, 0x4000)
                self.put(0x40022000, 0x10001)
                self.put(RCC, 0x300008 | (ready << 2))
                self.put(RCC+12, 0xffff3ff0 | (source << 2))
                self.put(RCC+56, 0x200000)
                self.put(RCC+80, 0xc0000400 | (source << 16) | (ready << 9))
                self.put(R+speed, 0)
                values = (32,0,0,0,0,0x20000) if peripheral else (15,1,0,0,0)
                self.uc.mem_write(CTX, struct.pack("<%dI" % len(values), *values))
                result = self.call(block.address if peripheral else self.entry, CTX, 0)
                return result, self.word(R+speed), self.log, self.abi()

        stock, updated = Bus(original, False), Bus(bytes(patched), True)
        for args in product((True, False), range(4), range(2), (0, 0x40007000, 0x40022000)):
            self.assertEqual(stock.exercise(*args), updated.exercise(*args), args)

    def test_reject_changed_abi(self):
        for did, sites in BOARDS.items():
            for addr in (sites[0], sites[1], sites[2]-6, sites[2]+1):
                x = bytearray(fixture(did))
                x[addr + F - BASE] ^= 2
                with self.assertRaises(ValueError):
                    banks(did, x)


if __name__ == "__main__":
    unittest.main()
