"""Keep manual CH and the hardware boundary of every scan path under test.

The short surveys already run the full tuner. The longer sweeps record its
arguments to keep SPI replay cheap. Exercise that same function below on all
32 channels, including its IDLE and calibration strobes around the writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import feature_catalog as c
from devices import load
from verify_panel_ui import F, R, R0, R1, R2, SP, _image
from verify_x1t_avr import Bench as AVR
from verify_x1t_panel import Controller
from verify_xpro_panel import Bench as XPro
from studio.sim.protocol import channel_to_regs

# Increment, decrement, edit cursor, channel, periodic apply.
DIAL = {
    "x1tf":    (0x7F94, 0x3B38, 0x002D, 0x0038, 0x9E40),
    "x1to":    (0x845C, 0x3F74, 0x0027, 0x0031, 0xA254),
    "xproc":   (0x9B14, 0x4C00, 0x0037, 0x002D, 0xB260),
    "xprof":   (0x9464, 0x46B8, 0x002E, 0x0023, 0xAB30),
    "xpron":   (0x9668, 0x45E8, 0x0027, 0x001D, 0xAD34),
    "xproo":   (0x9878, 0x4AE8, 0x0025, 0x001B, 0xAE90),
    "xprop":   (0x9878, 0x4710, 0x012A, 0x011F, 0xAF44),
    "xpros":   (0x95CC, 0x48A0, 0x0029, 0x001F, 0xACCC),
}
# CH branches of the button handler and the apply-on-change task.
SEGMENT = {
    "x1tc": (0x75AC, 0x8422, 0x6052),
    "x1tn": (0x8208, 0x8E88, 0x6C1C),
    "x1ts": (0x589E, 0x6470, 0x872E),
}


def turns():
    # The UI uses one-based labels. The setting is a zero-based index.
    for channel in range(32, 0, -1):
        yield False, channel
    for channel in (*range(2, 33), 1):
        yield True, channel


def radio(did):
    """Same entry points as the three native sweep benches."""
    from families import trigger_cm0_m4
    from trigger_usb_hid import USB_HID_SPECS
    from verify_x3_scan import spec_for

    image = _image(did)
    s = load(did).SPEC if did not in c.X3 else spec_for(did)
    if did in c.X3:
        return image, s.set_channel, s.write_cmd, s.write_reg, s.delay
    if did in c.X3_PRO:
        return image, s.extras.set_ch_fn, s.strobe, s.write_reg, s.delay_us
    if s.container_builtin:
        image = trigger_cm0_m4.split_container(image)["payload"]
    return image, F | USB_HID_SPECS[did].ch_fn, F | s.strobe, F | s.write_reg, F | s.delay_us


class ScanChannel(unittest.TestCase):
    def test_native_tuners(self):
        from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
        from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC
        from verify_button_scan import LAYOUT
        from verify_x3_scan import BOARDS
        from verify_x3pro_scan import SCANS

        targets = set(BOARDS) | {m.DEVICE["id"] for m in SCANS} | set(LAYOUT)
        self.assertEqual(targets, c.CHANNEL_SCAN - c.SHORT_SURVEY)
        self.assertEqual(targets | set(DIAL) | set(SEGMENT), c.TRIGGERS)
        end = R + 0x10000
        for did in sorted(targets):
            with self.subTest(device=did):
                image, tuner, cmd, reg, delay = radio(did)
                u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
                u.mem_map(F, 0x200000)
                u.mem_write(load(did).DEVICE["base"], image)
                u.mem_map(R, 0x80000)
                events = []

                def spi(cpu, pc, *_):
                    index, value = cpu.reg_read(R0), cpu.reg_read(R1)
                    if pc == cmd:
                        events.append(index)
                    elif pc == reg:
                        if did in c.X3_PRO:
                            self.assertEqual(cpu.reg_read(R2), 1)
                            value = cpu.mem_read(value, 1)[0]
                        events.append((index, value))
                    cpu.reg_write(PC, cpu.reg_read(LR))

                for address in (cmd, reg, delay):
                    u.hook_add(UC_HOOK_CODE, spi, begin=address, end=address)
                for channel in range(1, 33):
                    events.clear()
                    u.reg_write(SP, R + 0x7FFF0)
                    u.reg_write(LR, end | 1)
                    u.reg_write(R0, channel - 1)
                    u.emu_start(tuner | 1, end, count=10000)
                    self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (end, R + 0x7FFF0))
                    extra = [(6, 4), (8, 0), (19, 0x22)] if did in c.BUTTON_MODULE else []
                    self.assertEqual(
                        events, [0x36, *enumerate(channel_to_regs(channel), 13), *extra, 0x33],
                        (did, channel),
                    )


class ManualChannel(unittest.TestCase):
    def test_dial_and_apply(self):
        self.assertEqual(set(DIAL) | set(SEGMENT), c.X1T | c.XPRO)
        for did, (cw, ccw, cursor, setting, task) in DIAL.items():
            with self.subTest(device=did):
                board = Controller(did) if did in c.X1T else XPro(did)
                m = load(did)
                s = m.SPEC
                if did in c.X1T:
                    board.uc.mem_map(0x50000000, 0x10000)
                    # Startup copies the frequency table to SRAM.
                    board.uc.mem_write(m.AR_SPEC.freq_tbl_va, m.AR_SPEC.freq_tbl_data)
                writes = []

                def record(u, *_):
                    address = u.reg_read(R0)
                    if address in (13, 14, 15):
                        writes.append((address, u.reg_read(R1) & 255))
                    board.skip(u)

                def cmd(u, *_):
                    writes.append(u.reg_read(R0))
                    board.skip(u)

                board.hook(s.write_reg, record)
                board.hook(s.strobe if did == "xprop" else s.write_cmd, cmd)
                board.hook(s.delay_us, board.skip)
                board.set(R + cursor, 10)
                tail = [0x33, 0x3B] if did in c.XPRO else ([0x35, 0x3B, 0x36] if did == "x1to" else [])
                for up, channel in turns():
                    writes.clear()
                    board.call(cw if up else ccw)
                    self.assertEqual(board.byte(R + setting), channel - 1)
                    board.call(task)
                    self.assertEqual(board.uc.reg_read(SP), board.stack)
                    self.assertEqual(writes, [0x36, *enumerate(channel_to_regs(channel), 13), 0x33, *tail])
                    writes.clear()
                    board.call(task)
                    self.assertEqual(writes, [])

    def test_avr_ch_branches(self):
        for did, (cw, ccw, apply) in SEGMENT.items():
            with self.subTest(device=did):
                b = AVR(did)
                addr = b.s["ar_ext"]["ch_ram"]
                writes = []

                def record(u):
                    if u.regs[24] in (13, 14, 15):
                        writes.append((u.regs[24], u.regs[22]))

                b.u.stubs[b.s["write_reg_fn"]] = record
                b.u.stubs[b.s["delay_fn"]] = lambda _: None
                b.u.stubs[b.s["write_cmd_fn"]] = lambda u: writes.append(u.regs[24])
                for up, channel in turns():
                    writes.clear()
                    if up:
                        b.run(cw, cw + 20)
                    else:
                        b.run(ccw, ccw + 22)
                    self.assertEqual(b.u.sram[addr], channel - 1)
                    # Stop after the tuner, before waiting for the radio.
                    b.run(apply, apply + (14 if did == "x1ts" else 16))
                    self.assertEqual(writes, [0x36, *enumerate(channel_to_regs(channel), 13), 0x33])
                    # Resume after the peripheral wait and execute the
                    # native cache write as well.
                    cache = apply + (16 if did == "x1ts" else 24)
                    b.run(cache, cache + 8)
                    offset = int.from_bytes(b.image[apply + 6:apply + 8], "little")
                    self.assertEqual(b.u.sram[offset], channel - 1)


if __name__ == "__main__":
    unittest.main()
