"""Exercise global modeling lamps through both radio receive routines.

Only the FIFO read, radio strobes and final output drivers are virtual.
Deliver the whole message, including D5 before A9. A global start can be
deferred by 100 lamp task invocations. Observing only the group property
handler or the initial state would miss a later, unwanted turn-on.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

import feature_catalog as c
from devices import load
from families.xpro2_panel import _LAMP_BANK
from verify_lamp_properties import LEVELS, MODE_SAVED, receivers
from verify_lamp_pulse import capture, pwm_calls
from verify_low_hss import FLASH, RAM, read, run
from verify_module_control import Module, PORTS

# Timer, then (entry, FIFO read, strobe) for each native dispatcher.
# None uses the MCU's native FIFO routine from the device profile. The
# generated receive wrapper can move when the menu glyphs change size.
RADIOS = {
    "ad100proii": (0x0DD, (0x14EA0, 0x15452, 0x15520), (0x15694, 0x1FCC4, 0x1FE5C)),
    "ad300proii": (0x00F, (0x17910, 0x180B2, 0x18188), (0x182F4, None, 0x2917C)),
    "ad400proii": (0x0BD, (0x18D98, 0x1930A, 0x193E0), (0x19770, None, 0x29970)),
    "ad600proii": (0x00C, (0x18840, 0x18DB2, 0x18E88), (0x19218, None, 0x29150)),
    "ad600bmii":  (0x19E, (0x16D50, 0x172C2, 0x17398), (0x17728, None, 0x26BB4)),
}
ON, OFF = b"\xd5\x89", b"\xd5\x88"
SET, DARK = b"\xa9\x0a\xd3\x01", b"\xa9\x0a\xd3\x00"


class LampRadio:
    def __init__(self, did):
        self.did = did
        self.u = u = next(receivers(did)).cpu
        timer, *radios = RADIOS[did]
        self.timer = RAM + timer
        self.pending = None
        self.inputs = {}

        def radio(cpu, addr, *_):
            if addr in self.inputs:
                n = cpu.reg_read(UC_ARM_REG_R1)
                if self.pending is None or n != self.inputs[addr] or n != len(self.pending):
                    raise AssertionError((did, hex(addr), n, self.pending))
                cpu.mem_write(cpu.reg_read(UC_ARM_REG_R0), self.pending)
                self.pending = None
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for index, (_, fifo, strobe) in enumerate(radios):
            read_fifo = FLASH + fifo if fifo is not None else load(did).SPEC.ext.rf2_read_rx_va
            self.inputs[read_fifo] = 5 - index
            for pc in (read_fifo, FLASH + strobe):
                u.hook_add(UC_HOOK_CODE, radio, begin=pc, end=pc)
        if did == "ad100proii":
            cfg = RAM + 0x9AC
            self.task = FLASH + 0x13568
            self.calls = capture(u, {FLASH + 0x10EF0: ("on", ()), FLASH + 0x10F34: ("off", ())})
            # Supply a timer register window and nonzero PWM table.
            # The table is a fixture, not a physical output calibration.
            u.mem_write(RAM + 0x86C, (RAM + 0x5000).to_bytes(4, "little"))
            u.mem_write(RAM + 0xE8, bytes([80] * 12))
        else:
            spec = load(did).SPEC
            cfg = spec.settings_addr
            self.task = spec.ext.mtask_fn_va
            self.calls = pwm_calls(u, spec.ext)
        self.enabled = cfg + (14 if did == "ad600bmii" else 15)
        u.mem_write(self.enabled, b"\x01")
        u.mem_write(self.enabled + 2, b"\x19")
        self.send(b"\xa9\x0a\xd8\x28")

    def send(self, frame, radio=0, *, channel=25):
        if (len(frame), frame[0]) not in ((2, 0xD5), (4, 0xA9)):
            raise ValueError(frame)
        data = frame.ljust(4, b"\0")
        self.pending = data if radio else bytes([channel]) + data
        run(self.u, FLASH + RADIOS[self.did][1 + radio][0])
        if self.pending is not None:
            raise AssertionError((self.did, radio, "no FIFO read"))

    def state(self):
        level, switch = LEVELS[self.did]
        return read(self.u, RAM + level), read(self.u, RAM + switch), read(self.u, self.timer)

    def tick(self, count=1, *, dark=False):
        for _ in range(count):
            self.calls.clear()
            run(self.u, self.task)
            if dark and (self.calls != [("off",)] or self.state()[1]):
                raise AssertionError((self.did, self.calls, self.state()))
        return self.calls.copy()


class MasterControl(unittest.TestCase):
    def test_edit_while_master_off(self):
        # AD100 Pro II restores its saved brightness after the global
        # start timer expires. Reapply the switch before the new level.
        for did in PORTS:
            for index in (0, 1):
                with self.subTest(device=did, radio=index):
                    m = Module(did)
                    q = LampRadio("ad100proii")
                    m.poll()

                    def apply():
                        calls = []
                        for frame in m.poll():
                            if frame[0] == 0xD5 or frame[2] in (0xD1, 0xD3, 0xD6):
                                q.send(frame, index)
                                if frame[0] == 0xD5 or frame[1] == 10:
                                    calls.append(frame)
                        return calls

                    m.group(10, 85, 2)
                    m.master(True)
                    self.assertEqual(apply(), [ON, SET, b"\xa9\x0a\xd6\0", b"\xa9\x0a\xd1\x55"])
                    q.tick(101)
                    self.assertEqual(q.state(), (8, 1, 0))
                    m.master(False)
                    self.assertEqual(apply(), [OFF])
                    q.tick(1, dark=True)
                    m.group(10, 35, 2)
                    self.assertEqual(apply(), [])
                    m.master(True)
                    refreshed = apply()
                    q.tick(101)
                    self.assertEqual(q.state(), (3, 1, 0), (did, refreshed))
                    self.assertEqual(refreshed, [ON, SET, b"\xa9\x0a\xd6\0", b"\xa9\x0a\xd1\x23"])
                    self.assertEqual(apply(), [])

    def test_second_generation_bank_refresh(self):
        for did in sorted(c.XPRO_II):
            for bank, rows in enumerate((range(10, 15), range(16))):
                with self.subTest(device=did, bank=bank):
                    m = Module(did)
                    m.set(RAM + (0x1C7 if did == "xpro2l" else 0x1BF), bank)
                    m.group(10, 35, 2)
                    m.group(11, 40, 1)
                    m.group(12, 80, 0)
                    m.poll()
                    shadow = RAM + _LAMP_BANK[did][1]
                    dormant = {g: 0x40 + g for g in range(16) if g not in rows}
                    for g, value in dormant.items():
                        m.set(shadow + g, value)
                    for _ in range(2):
                        m.master(True)
                        frames = m.lights()
                        for g in rows:
                            want = ([(0xD3, 1), (0xD6, 0), (0xD1, 35)] if g == 10 else
                                    [(0xD3, 1), (0xD6, 1)] if g == 11 else [(0xD3, 0)])
                            self.assertEqual([(k, v) for group, k, v in frames if group == g], want)
                        self.assertTrue(all(g in rows for g, k, v in frames))
                        self.assertEqual(m.lights(), [])
                        m.master(False)
                        self.assertEqual(m.lights(), [])
                        for g, value in dormant.items():
                            self.assertEqual(m.uc.mem_read(shadow + g, 1)[0], value)

    def test_cancel_before_and_after_start(self):
        for did in RADIOS:
            for index in (0, 1):
                with self.subTest(device=did, radio=index):
                    q = LampRadio(did)
                    q.send(SET, index)
                    q.send(b"\xa9\x0a\xd1\x3c", index)
                    level, active, _ = q.state()
                    self.assertEqual((level, active), (5 if did == "ad100proii" else 60, 1))
                    q.send(DARK, index)
                    q.tick(dark=True)
                    for delay in (0, 1, 50, 99):
                        q.send(ON, index)
                        self.assertEqual(q.state(), (level, 0, 100))
                        q.tick(delay, dark=True)
                        self.assertEqual(q.state(), (level, 0, 100 - delay))
                        q.send(OFF, index)
                        self.assertEqual(q.state(), (level, 0, 0))
                        q.tick(101, dark=True)
                    q.send(ON, index)
                    q.tick(99, dark=True)
                    self.assertNotEqual(q.tick(), [("off",)])
                    self.assertEqual(q.state(), (level, 1, 0))
                    q.send(OFF, index)
                    q.tick(101, dark=True)
                    q.send(SET, index)
                    self.assertEqual(q.state(), (level, 1, 0))

    def test_pending_start_and_live_group(self):
        for did in RADIOS:
            for index in (0, 1):
                with self.subTest(device=did, radio=index):
                    q = LampRadio(did)
                    # PROP derives its output from the active flash
                    # mode and power. Do not leave the mode uninitialized.
                    q.send(b"\xa9\x0a\xb1\x01", index)
                    q.send(b"\xa9\x0a\xbc\x23", index)
                    q.send(ON, index)
                    q.send(SET, index)
                    q.send(b"\xa9\x0a\xd1\x49", index)
                    level = q.state()[0]
                    if did in MODE_SAVED:
                        q.send(b"\xa9\x0a\xd6\x01", index)
                    output = q.tick()
                    self.assertTrue(output)
                    if did in ("ad300proii", "ad400proii", "ad600proii"):
                        self.assertEqual(output[-1], ("set", 40 if did == "ad300proii" else 50, 12))
                    self.assertEqual(q.state(), (level, 2 if did in MODE_SAVED else 1, 99))
                    q.send(OFF, index)
                    self.assertEqual(q.state(), (level, 0, 0))
                    q.tick(101, dark=True)
                    q.send(SET, index)
                    self.assertEqual(q.state(), (level, 2 if did in MODE_SAVED else 1, 0))
                    q.send(OFF, index)
                    q.send(ON, index)
                    q.send(OFF, 0, channel=24)
                    self.assertEqual(q.state()[2], 100)
                    q.send(DARK, 1 - index)
                    q.tick(101, dark=True)

    def test_external_controller_through_both_radios(self):
        for did in PORTS:
            for index in (0, 1):
                with self.subTest(device=did, radio=index):
                    m = Module(did)
                    q = LampRadio("ad300proii")

                    def sync():
                        for frame in m.poll():
                            q.send(frame, index)

                    m.group(11, 45, 2)
                    m.master(True)
                    sync()
                    q.tick(101, dark=True)
                    m.group(10, 55, 2)
                    sync()
                    self.assertEqual(q.tick(), [("gpio", 1), ("set", 55, 12)])
                    m.group(10, 85, 2)
                    sync()
                    self.assertEqual(q.tick(), [("gpio", 1), ("set", 85, 12)])
                    m.master(False)
                    sync()
                    q.tick(101, dark=True)
                    m.master(True)
                    sync()
                    m.master(False)
                    sync()
                    q.tick(101, dark=True)


if __name__ == "__main__":
    unittest.main()
