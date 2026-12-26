"""C.Fn to center input, local manual pulse and short RF command on 16 M0 boards."""
from __future__ import annotations

from itertools import product
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0
from families.speedlite_contact import CENTER, RECORDS
from families.shoot_speedlite import _fields
from families.speedlite_menu import BASE, FLAG, word
from speedlite_cm0_native_ttl import _dec_bl, _dec_ldr_pc
from verify_hss import _byte, ad
from verify_speedlite_menu import MODELS, board, call, cpu


# Native manual timing branch (offset of BL delay after LDRH). C and
# N precompute the pulse in the control loop before sampling the contact.
DELAYS = {
    "v860iiic": 0x118, "v860iiis": 0x11A, "v860iiin": 0x116, "v860iiif": 0x120, "v860iiio": 0x120,
    "v1c": 0xB2, "v1s": 0x134, "v1n": 0x130, "v1f": 0x13E, "v1o": 0x13E, "v1p": 0x13E,
    "v1proc": 0x122, "v1pros": 0x126, "v1pron": 0x122, "v1prof": 0x12C, "v1proo": 0x12C,
}


class Shoe:
    def __init__(self, did, image=None):
        raw, built, self.spec, self.dm, self.ext, _ = board(did)
        if image is None:
            image = built
        s = self.spec
        self.did, self.image = did, image
        self.u = u = cpu(image)
        for a, size in ((0x40000000, 0x40000), (0x48000000, 0x10000), (0xE000E000, 0x2000)):
            u.mem_map(a, size)
        self.irq = irq = word(image, BASE + 4 * 21) & ~1
        mount = did[-1]
        at = irq + dict(n=0x6C, s=0x6C, c=0x72, f=0xC8, o=0xFC, p=0xAA)[mount]
        self.busy = _dec_ldr_pc(raw, irq + (0x14 if mount in "fp" else 0x12))[1]
        self.cooldown = self.busy - 14
        self.digital = _dec_ldr_pc(raw, irq + (0x1C if mount in "fp" else 0x1A))[1]
        self.digital_entry = irq + (0x38 if mount == "c" else 0x2E)
        self.digital_calls = []
        self.contact = manual = _dec_bl(image, at)
        self.ready = _dec_ldr_pc(image, manual + (0x16 if mount in "csn" else 0x0C))[1]
        short = _dec_bl(image, manual + (0x52 if mount == "c" else 0x50 if mount in "sn" else 0x46))
        fifo = _dec_bl(image, short + 10)
        buf = _dec_ldr_pc(image, short + 2)[1]
        local = _dec_bl(image, manual + (0x96 if mount == "c" else 0x80 if mount in "sn" else 0x76))
        self.compute = {"v860iiic": 0x080041E8, "v1c": 0x08004214, "v1proc": 0x08004214}.get(did)
        if mount == "n":
            self.compute = self.dm["trig_info"]["addr"] - 0x24
        pro = self.ext["fs0f_kind"] == "pro"
        self.store = self.ext["fs0f_hook_site"] + (8 if pro else 6)
        self.restore = self.ext["fl_entry"] + 0x74
        fields, _ = _fields(raw, self.store, True, pro)
        self.active = fields[5]
        self.poll = self.ext["tx_diff_cmp_site"] - dict(c=0x15E, s=0x248, n=0x21E, f=0x244, o=0x244, p=0x24A)[mount]
        send = self.ext["rf_tx_a9"]
        driver, packet = _dec_bl(raw, send + 20), word(raw, send + 28)
        self.timer = local + DELAYS[did]
        timer_delay = _dec_bl(image, self.timer)
        debounce = _dec_bl(image, at - (0x28 if mount in "fp" else 0x2A))
        self.flags = s["settings_base"] + FLAG
        self.shoot = self.ext["opt_flag_addr"] + 1
        self.index = self.ext["opt_idx"] + 6
        self.role = s["cfn_idx_ram"] + 1
        self.mode = self.ext["sa_gmode"] - 1
        self.power = self.ext["sa_gpwr"]
        self.pulses, self.rf, self.contact_calls = [], [], []

        def capture(c, pc, size, _):
            if pc == self.digital_entry:
                self.digital_calls.append(pc)
                return
            if pc == manual:
                self.contact_calls.append(pc)
                return
            if pc == driver:
                self.rf.append(c.mem_read(packet, 4).hex())
            if pc == fifo:
                self.rf.append(c.mem_read(buf, 2).hex())
            if c.reg_read(LR) == self.timer + 5:
                self.pulses.append(c.reg_read(R0))
            c.reg_write(PC, c.reg_read(LR))

        # Stop only at actual peripheral I/O, display and hardware waits.
        for a in {*s["handler_stubs"], s["sync_fn"], s["delay_us"], timer_delay, debounce, fifo, driver, manual}:
            assert a and BASE <= a < BASE + len(image), (did, a, timer_delay, debounce, fifo)
            u.hook_add(UC_HOOK_CODE, capture, begin=a, end=a)
        u.hook_add(UC_HOOK_CODE, capture, begin=self.digital_entry, end=self.digital_entry)
        self.set(0x48000410, 0x100, 4)
        self.set(self.ready, 1)
        self.set(self.ready - 2, 495, 2)
        self.set(self.digital, 1)
        self.set(self.shoot, 1)

    def set(self, address, value, size=1):
        self.u.mem_write(address, value.to_bytes(size, "little"))

    def configure(self, role, power):
        self.set(self.role, role)
        self.u.mem_write(self.active, bytes((1, 1, 0, 0)))
        self.u.mem_write(self.mode, bytes((1, 1, 1, 2, 2)))
        self.u.mem_write(self.power, bytes((power, 45, 50, 55)))
        if self.compute:
            call(self.u, self.compute)

    def click(self, forward=True, shoot=False):
        s = self.spec
        item = self.ext["opt_idx"] + 1 if shoot else self.index
        self.set(s["cfn_open_ram"], 1)
        self.set(s["val_edit_ram"], 1)
        self.set(s["cfn_idx_ram"], item)
        call(self.u, s["inc_fn" if forward else "dec_fn"], s["settings_base"], item)
        self.set(s["cfn_open_ram"], 0)
        return _byte(self.u, self.flags)

    def edge(self, pending=1, level=0):
        self.rf.clear()
        self.pulses.clear()
        self.contact_calls.clear()
        self.set(0x40010414, pending, 4)
        self.set(0x48000810, level, 4)
        call(self.u, self.irq)
        return self.rf.copy(), self.pulses.copy()


def traces(did):
    for role in (0, 3):
        c = Shoe(did)
        c.configure(role, 40)
        assert c.click() == CENTER and _byte(c.u, c.shoot) == 0
        assert c.click(shoot=True) == CENTER and not _byte(c.u, c.shoot)
        assert not c.contact_calls and not c.rf and not c.pulses
        assert c.edge(pending=0) == c.edge(level=1) == ([], [])
        for address, invalid in ((c.ext["nttl_ttl_ram"] - 1, 8), (c.busy, 1), (c.ready, 0), (c.ready, 2), (c.mode, 2), (c.mode, 17),
                                 (c.mode + int(bool(role)), 0)):
            original = _byte(c.u, address)
            c.set(address, invalid)
            assert c.edge() == ([], []), (did, role, hex(address), invalid, c.rf, c.pulses)
            c.set(address, original)
        previous = None
        for power in (20, 50, 70):
            c.configure(role, power)
            c.set(c.cooldown, 0)
            c.set(c.ready, 1)
            radio, pulses = c.edge()
            assert len(c.contact_calls) == 1 and len(pulses) == 1 and pulses[0], (did, role, power, radio, pulses)
            assert radio == (["d509"] if role else []), (did, radio)
            assert previous is None or pulses[0] < previous, (did, role, previous, pulses)
            previous = pulses[0]
            assert c.edge() == ([], []), (did, "bounce")
            yield dict(device=did, role=role, power=power, duration=pulses[0], radio=radio)
        c.set(c.cooldown, 0)
        assert c.click(False) == 0 and not c.rf and not c.pulses
        assert _byte(c.u, c.digital) == 1 and not c.digital_calls
        c.set(c.ready, 0)
        assert c.edge() == ([], []) and len(c.digital_calls) == 1, (did, c.digital_calls)
        c.set(c.ready, 1)
        c.set(c.mode, 2)
        assert c.click() == 0


class CenterInput(unittest.TestCase):
    def test_edges(self):
        for did in MODELS:
            with self.subTest(device=did):
                self.assertEqual(len(list(traces(did))), 6)

    def test_storage(self):
        self.assertEqual(len(set(RECORDS)), 32)
        for did in MODELS:
            c = Shoe(did)
            s, e = c.spec, c.ext
            base, record = s["settings_base"], 0x20003000
            byte = 46 + e["opt_idx"]
            for options, opt in product(range(16), range(2)):
                with self.subTest(device=did, flags=options, optical=opt):
                    expected = bytearray(16)
                    expected[e["key_idx"]:e["key_idx"] + 2] = bytes([2, opt])
                    expected[FLAG] = options | CENTER
                    c.u.mem_write(base, bytes(expected))
                    call(c.u, c.store, record, record + 80, end=c.store + 234)
                    code = _byte(c.u, record + byte)
                    self.assertEqual(code, RECORDS[options * 2 + opt])
                    c.u.mem_write(base, bytes(16))
                    call(c.u, c.restore, record + 80, record, end=c.restore + 230)
                    self.assertEqual(c.u.mem_read(base, 16), expected)
                    for bit in range(8):
                        c.set(record + byte, code ^ (1 << bit))
                        call(c.u, c.restore, record + 80, record, end=c.restore + 230)
                        self.assertEqual(_byte(c.u, c.flags), 0)

    def test_screen(self):
        for did in MODELS:
            with self.subTest(device=did):
                c = Shoe(did)
                c.configure(0, 20)
                fb = c.dm["fb_addr"]
                samples = []
                for enabled in (False, True, False):
                    c.u.mem_write(fb, bytes(2016))
                    c.set(c.spec["cfn_idx_ram"], c.index)
                    c.set(c.spec["val_edit_ram"], 1)
                    call(c.u, c.ext["cfn_entry"])
                    self.assertEqual(bool(_byte(c.u, c.flags) & CENTER), enabled)
                    samples.append(bytes(c.u.mem_read(fb + 4 * 336, 336)))
                    self.assertTrue(any(samples[-1]))
                    c.click()
                self.assertEqual(samples[0], samples[2])
                self.assertNotEqual(samples[0], samples[1])

    def test_remote_lamps(self):
        from verify_hss import _Receiver
        from verify_panel_ui import _image

        image = _image("ad200proii_mask")
        for did in MODELS:
            with self.subTest(device=did):
                c = Shoe(did)
                c.configure(3, 50)
                first = int(did[-1] != "c")
                c.u.mem_write(c.active, bytes((1, 1, 0, 1)))
                # The same disabled row retains a stale TTL mode on
                # non-C mounts. It must not block ordinary manual rows.
                c.u.mem_write(c.mode + 1, bytes((1, 1, 0 if first else 2, 1)))
                self.assertEqual(c.click(), CENTER)
                self.assertFalse(c.rf)
                for _ in range(260):
                    call(c.u, c.poll)
                packets = [bytes.fromhex(p) for p in c.rf]
                levels = [50, 45, 255, 55][first:]
                self.assertEqual([p[3] for p in packets if p[2] == 0xBC], levels)
                self.assertTrue(all(p[0] == 0xA9 for p in packets))
                command, pulse = c.edge()
                self.assertEqual(command, ["d509"])
                self.assertEqual(len(pulse), 1)
                for index, level in enumerate(levels):
                    light = _Receiver(image, group=index + 10)
                    for packet in packets:
                        self.assertIsNone(light.feed(packet))
                    self.assertEqual(_byte(light.u, ad.RAM_M_POWER), level)
                    self.assertEqual(light.feed(bytes.fromhex(command[0])), None if level == 255 else "REG")


if __name__ == "__main__":
    unittest.main()
