"""Run registered A9 receivers and their downstream color conversions offline."""
from pathlib import Path
import unittest

import common
import devices
import feature_catalog as catalog
from devices import ad200proii_mask as ad200
from families.cm4_proii import PROII_NTTL_SPECS
from verify_direct_ev import _arm, _prop, _selector_cpu
from verify_hss import _original
from verify_panel_ui import _image
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_SP

# Independent native field addresses and PWM argument loaders, pinned by image.
# Initial AD300: level (0..9), enable, temperature byte; other three store
# temperature one byte after the enable. AD600BM II is a different driver.
BOARDS = {
    "ad300":      (0x195, 0x196, 0x197, 0x08009A48, 0x08009A50),
    "ad300proii": (0x081, 0x07C, 0x07D, 0x080161C2, 0x080161CA),
    "ad400proii": (0x00E, 0x009, 0x00A, 0x0801769E, 0x080176A6),
    "ad600proii": (0x085, 0x080, 0x081, 0x0801709E, 0x080170A6),
}
RAM = 0x20000000


def expected(did, hundred, prior):
    if not 18 <= hundred <= 100:
        return prior
    steps = range(30, 61, 5) if did == "ad300" else range(28, 61)
    return min(steps, key=lambda value: abs(value - hundred))


class ModelingPath:
    """Group A, using the same native fields as the PWM argument checks."""
    def __init__(self, did, image, handler, memory):
        self.did = did
        self.entry = handler
        if did == "ad200proii_mask":
            self.cpu, self.end = ad200._make_uc(image)
            self.fields = (ad200.RAM_MOD_PCT, ad200.RAM_MOD_MODE, ad200.RAM_MOD_CCT)
            for addr, value in ((ad200.RAM_HEAD_TYPE, 1), (ad200.RAM_HEAD_SUB, 6),
                                (ad200.RAM_RF_GROUP, 10)):
                self.put(addr, value)
        else:
            module = devices.load(did)
            self.cpu = _selector_cpu(image, module.DEVICE["base"], memory)
            self.fields = tuple(RAM + v for v in BOARDS[did][:3])
            if did == "ad300":
                self.put(module.EXT_GRP_ADDR, 1)
                self.put(RAM + 0x1A9, 1)
            else:
                self.put(next(iter(memory)), 0)

    def put(self, addr, value):
        self.cpu.mem_write(addr, bytes([value]))

    def read(self):
        level, mode, color = (self.cpu.mem_read(addr, 1)[0] for addr in self.fields)
        return level, mode, color + (28 if self.did == "ad200proii_mask" else 0)

    def send(self, group, key, value):
        if self.did == "ad200proii_mask":
            ad200._call(self.cpu, self.end, self.entry, {0: group, 1: key, 2: value})
            if self.cpu.reg_read(UC_ARM_REG_PC) != self.end or self.cpu.reg_read(UC_ARM_REG_SP) != 0x1000E000:
                raise AssertionError((self.did, self.entry, group, key, value))
        else:
            _prop(self.cpu, self.entry, group, key, value, budget=5000)


def modeling_paths():
    for did in sorted(catalog.MODELING_CCT):
        image = _image(did)
        if did == "ad200proii_mask":
            entries, memory = (ad200.RF1_RX_FN, ad200.RF2_RX_FN), {}
        else:
            entries, _, _, memory = _arm(did, _original(did))
        for entry in entries:
            yield ModelingPath(did, image, entry, memory)


class ModelingTemperature(unittest.TestCase):
    def test_brightness_slots(self):
        for rx in modeling_paths():
            with self.subTest(receiver=rx.did, entry=hex(rx.entry)):
                initial = 3 if rx.did == "ad300" else 65
                for on in (0, 1):
                    for dim in range(101):
                        rx.put(rx.fields[0], initial)
                        rx.put(rx.fields[1], on)
                        rx.send(10, 0xD1, dim)
                        if rx.did == "ad300":
                            target = max(0, dim - 1) // 10, on
                        else:
                            if rx.did == "ad200proii_mask":
                                enabled = int(dim != 0)
                            else:
                                # On these three boards only RF1 enables a
                                # dark lamp on a bare valid brightness byte.
                                rf1 = rx.entry == PROII_NTTL_SPECS[rx.did]["p1_fn"]
                                enabled = int(on or (rf1 and dim >= 10))
                            target = (dim if dim >= 10 else initial), enabled
                        self.assertEqual(rx.read()[:2], target, (on, dim))

    def test_uart_to_light(self):
        """Start at the original MCU's BLE byte parser. No Bluetooth stack or lamp hardware."""
        from verify_x3pro_split_program import Engine, lp, uart

        receivers = list(modeling_paths())
        self.assertEqual(len(receivers), 9)
        for tx in sorted(catalog.X3_PRO):
            engine = Engine(lp.SPECS[lp.resolve_ver_id(tx)], _image(tx, led_mgr=True))
            # A damaged command must not change the output or consume the
            # following valid command. Observe both ACK and status report.
            corrupt = bytearray(uart.B1RealtimeLightCtrl(1, 10, 1, 70, 50).encode())
            corrupt[-1] ^= 1
            engine.native(corrupt)
            self.assertFalse(engine.out or engine.rf, tx)
            for group, on, dim, color, legacy, pro in (
                (10, 1, 42, 48, (4, 1, 50), (42, 1, 48)),
                (11, 1, 99, 60, (4, 1, 50), (42, 1, 48)),
                (10, 1, 28, 33, (2, 1, 35), (28, 1, 33)),
                (10, 0, 18, 28, (0, 0, 35), (28, 0, 33)),
                (10, 1, 45, 77, (4, 1, 60), (45, 1, 60)),
            ):
                engine.rf.clear()
                engine.out.clear()
                engine.native(uart.B1RealtimeLightCtrl(1, group, on, dim, color).encode())
                self.assertEqual([(m.is_ack, m.cmd) for m in engine.out], [(True, 0xB1), (False, 0xBA)])
                self.assertEqual(engine.out[1].payload[2:6], bytes([group, on, dim, color]))
                want = [(0xD3, on), (0xD1, dim if on else 0)]
                if on:
                    want.extend(((0xD8, color), (0xC3, color)))
                self.assertEqual(engine.rf, [(0xA9, group, k, v) for k, v in want], tx)
                for rx in receivers:
                    for _, g, k, v in engine.rf:
                        rx.send(g, k, v)
                    self.assertEqual(rx.read(), legacy if rx.did == "ad300" else pro,
                                     (tx, rx.did, hex(rx.entry), group, on, color))

    def test_ad300_uses_local_steps(self):
        self.assertEqual([expected("ad300", i, 45) for i in (0, 18, 30, 32, 33, 47, 48, 59, 100, 255)],
                         [45, 30, 30, 30, 35, 45, 50, 60, 60, 45])
        self.assertEqual(expected("ad400proii", 47, 30), 47)
        self.assertEqual(expected("ad600proii", 22, 50), 28)

    def check_receiver(self, did, module, original, options):
        dim, on, ct, start, stop = BOARDS[did]
        image, _ = module.apply(original, 0x6B21, options=options)
        handlers, energy, _, memory = _arm(did, original)
        self.assertEqual(len(handlers), 1 if did == "ad300" else 2)
        for handler in handlers:
            cpu = _selector_cpu(image, module.DEVICE["base"], memory)
            for group in range(16):
                index = (group + 6) % 16
                if did == "ad300":
                    cpu.mem_write(module.EXT_GRP_ADDR, bytes([index + 1]))
                    cpu.mem_write(RAM + 0x1A9, bytes([min(index + 1, 5)]))
                else:
                    cpu.mem_write(next(iter(memory)), bytes([index]))
                cpu.mem_write(RAM + dim, b"\x03")
                _prop(cpu, handler, group, 0xD1, 45)
                self.assertEqual(cpu.mem_read(RAM + dim, 1)[0], 4 if did == "ad300" else 45)
                for v in range(256):
                    old = 35 if v > 45 else 55
                    cpu.mem_write(RAM + ct, bytes([old]))
                    cpu.mem_write(RAM + on, bytes([v % 2]))
                    cpu.mem_write(energy, b"\x77")
                    before = cpu.mem_read(RAM, 0xA00)
                    _prop(cpu, handler, (group + 1) % 16, 0xD8, v)
                    self.assertEqual(cpu.mem_read(RAM, len(before)), before)
                    _prop(cpu, handler, group, 0xD8, v)
                    color = expected(did, v, old)
                    before[ct] = color
                    self.assertEqual(cpu.mem_read(RAM, len(before)), before, (did, handler, group, v))
                    # Execute the native load through the argument of its own
                    # PWM path; first generation then divides by 5 in ROM.
                    cpu.emu_start(start | 1, stop, count=10)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                    if did == "ad300":
                        self.assertEqual((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)),
                                         (color - 30, 5))
                    else:
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), color - 28)
                _prop(cpu, handler, 0x50, 0xD8, 40)
                self.assertEqual(cpu.mem_read(RAM + ct, 1)[0], 40)

    def test_local_receivers(self):
        tested = 0
        for did in BOARDS:
            module = devices.load(did)
            path = Path(common.resolve_repo_path(module.DEVICE["image"]))
            if not path.is_file():
                continue
            original = path.read_bytes()
            self.assertEqual(common.sha256_hex(original), module.DEVICE["sha256"])
            for opts in ({}, {o["id"]: False for o in module.DEVICE["options"] if o.get("type", "bool") == "bool"}):
                with self.subTest(did=did, options=opts):
                    self.check_receiver(did, module, original, opts)
            tested += 1
        if not tested:
            self.skipTest("Local images required for both receiver entries")


if __name__ == "__main__":
    unittest.main()
