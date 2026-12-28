"""Real iT32 ↔ X5 handoff, boot and detached radio, stopping at SPI."""
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

import antireplay
from devices import load
from families import cm0_flash as m0, cm4_proii as cm, x5_code, x5_radio
from families.it32_direct import _SLOTS
from verify_hss import _original
from verify_panel_ui import _image
from verify_shoot_x5 import F, R, _CHECKSUM, _Shoe, _run
from verify_x5_center import Rail, packet as center_packet
from verify_x5_chain import Body, STATUS, get, put

KEY = 0x5261
COUNTER = R + 0xE00


class Module(Rail):
    def __init__(self, d, i, image, page=None):
        sub = load(d).SPEC.x5_subs[i]
        super().__init__(i, image, sub, page)
        self.trace_radio = True
        self.regs, self.events, self.packets = {}, [], []
        self.labels = x5_code.SECURE[i, d == "it32_wz"][0]
        _, links = x5_radio.layout(i, sub)
        self.links = links

        def spi(u, pc, *_):
            a, b = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)
            if pc == links["wr"]:
                self.regs[a] = b
                self.events.append((a, b))
            if pc == links["send_fifo"]:
                self.packets.append(bytes(u.mem_read(a, b)))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        for name in ("wr", "send_fifo", "strobe"):
            addr = links[name]
            self.u.hook_add(UC_HOOK_CODE, spi, begin=addr, end=addr)

    def receive(self, data):
        result = _Shoe.receive(self, data + b"\xd3\xd4\xd2")
        for start in range(1, len(self.bus), 3):
            cmd, value, check = self.bus[start:start+3]
            assert (cmd + value + 1) & 255 == check
        return result

    def detached_tick(self):
        self.set_pins(True, False)
        site = F + self.b.sense_call
        _run(self.u, site, site+4, count=60000)


def setup(d, i, image, center=True, counter=0):
    b = Body(d, image, i)
    put(b.u, STATUS, 0x5A)  # Native reset initializes digital mode.
    if center:
        b.toggle()
    put(b.u, cm.EXT_RAM_KEY_MODE, 2)
    put(b.u, cm.EXT_RAM_AR_TX_CTR, counter, 4)
    if d == "it32r":
        s = load(d).SPEC
        put(b.u, s.settings_addr + get(b.u, s.dist_idx_addr), 1)
        put(b.u, cm.EXT_RAM_OPT_HIDE, 1)
    return b


class DetachedRadio(unittest.TestCase):
    def test_boot_scripts(self):
        for d in _CHECKSUM:
            original = _original(d)
            image = _image(d)
            for i, sub in enumerate(load(d).SPEC.x5_subs):
                with self.subTest(host=d, i=i):
                    shoe = Module(d, i, image)
                    start = sub.file_off
                    entries = shoe.labels["x5_registers"]
                    _run(shoe.u, entries, shoe.links["resume"])
                    data = original[start:start+sub.sub_len]
                    reg = sub.write_reg_va - 0x230 - sub.sub_base
                    self.assertEqual(shoe.events, [(data[reg+n+2], data[reg+n]) for n in range(0, 376, 8)])
                    if i not in (3, 4):
                        continue
                    cfg = shoe.links
                    spec = m0.MxGpioCompactSpec(shoe.labels["x5_pins"], 0, 0,
                        cfg["pin_write"], cfg["pin_init"], cfg["priority"], cfg["enable"], (), (), ())
                    self.assertEqual(m0._trace_mx_gpio(spec, data, sub.sub_base),
                        m0._trace_mx_gpio(spec, image[start:start+sub.sub_len], sub.sub_base))

    def test_group_decode_and_lease_bits(self):
        for d in _CHECKSUM:
            original, image = _original(d), _image(d)
            for i, sub in enumerate(load(d).SPEC.x5_subs):
                with self.subTest(host=d, i=i):
                    for shift in range(4):
                        payload = bytearray(center_packet(i, (45, 55, 65, 75), tag=0x61))
                        for j in range(5):
                            payload[13+2*j] = (j+shift) % 4
                        payload[-1] = (209 + sum(payload[:-1])) & 255
                        pristine = _Shoe(i, original, sub)
                        self.assertEqual(pristine.receive(bytes(payload)), 0)
                        # On the new image the upper fields travel through the
                        # native D0 decoder before the separate X5 extension.
                        payload[2] |= 0xE4
                        payload[3] |= 0xFE
                        payload[5] |= 0x80
                        payload[-1] = (209 + sum(payload[:-1])) & 255
                        changed = Rail(i, image, sub)
                        self.assertEqual(changed.receive(bytes(payload)), 0)
                        from families.shoot_x5 import SHOES
                        base = R + SHOES[i].groups
                        self.assertEqual(pristine.u.mem_read(base, 18), changed.u.mem_read(base, 18))

    def test_all_build_slots(self):
        for d in _CHECKSUM:
            for station in range(4):
                image = _image(d, tx_id=str(station))
                for i, sub in enumerate(load(d).SPEC.x5_subs):
                    with self.subTest(host=d, i=i, station=station):
                        host = setup(d, i, image, False, 0x12D999)
                        shoe = Module(d, i, image)
                        self.assertEqual(shoe.receive(host.frame()), 0)
                        shoe.detached_tick()
                        self.assertEqual(len(shoe.packets), 1)
                        msg = antireplay.unpack_secure_frame(KEY, shoe.packets[0], channel=4, rf_id=15)
                        self.assertTrue(msg["ok"])
                        self.assertEqual((msg["tx_id"], msg["ctr"]), (station, 0x12E001))
                        table = shoe.links["frequencies"]
                        freq = [get(shoe.u, table+k+3) for k in (0, 32, 64)]
                        self.assertEqual(tuple(shoe.regs[n] for n in (13, 14, 15)),
                                         antireplay.apply_cc2500_freq_offset(*freq, KEY))
                        self.assertEqual(shoe.regs[6], 12)
                        for site in x5_radio.PRELOAD.get(i, ())[1:]:
                            _run(shoe.u, F+site, F+site+4)
                            self.assertEqual(len(shoe.packets), 1)
                        put(shoe.u, COUNTER, 0x12E888, 4)
                        shoe.detached_tick()
                        self.assertEqual(shoe.u.mem_read(shoe.work+6, 2), b"\x71\x2f")
                        for _ in range(2):
                            put(shoe.u, shoe.jr, 100)
                            _run(shoe.u, F+shoe.b.poll)
                        reboot = Module(d, i, image, shoe.page())
                        reboot.boot()
                        self.assertEqual(get(reboot.u, COUNTER, 4), 0x130000)

    def test_firmware(self):
        for d in _CHECKSUM:
            image = _image(d)
            for i, sub in enumerate(load(d).SPEC.x5_subs):
                for center in (True, False):
                    with self.subTest(host=d, i=i, center=center):
                        host = setup(d, i, image, center)
                        shoe = Module(d, i, image)
                        frame = host.frame()
                        self.assertEqual(frame[6:8], b"\x8f\x03")
                        self.assertEqual(frame[9] if center else frame[9] & 224, 0xB5 if center else 0x80)
                        self.assertEqual(shoe.receive(frame), 0)
                        self.assertEqual(shoe.bus[1::3], [0xD3, 0xD4, 0xD2])
                        host.parse(shoe.bus[1:])
                        self.assertEqual(get(host.u, STATUS+1), 4 if center else 2)
                        old = shoe.page()
                        self.assertEqual(shoe.receive(frame), 0)
                        self.assertEqual(shoe.page(), old)
                        shoe.detached_tick()
                        self.assertEqual(len(shoe.packets), 9 if center else 1)
                        if center:
                            shoe.edge()
                        else:
                            shoe.u.reg_write(UC_ARM_REG_R0, 0x19)
                            _run(shoe.u, F + _SLOTS[i][3] + 32)
                        self.assertEqual([shoe.regs[i] for i in (4, 5, 6, 8, 19)],
                                         [KEY >> 8, (KEY ^ 15) & 255, 12, 64, 66])
                        for j, packet in enumerate(shoe.packets):
                            msg = antireplay.unpack_secure_frame(KEY, packet, channel=4, rf_id=15)
                            self.assertTrue(msg["ok"], (packet.hex(), msg))
                            self.assertEqual(msg["ctr"], 4097+j)
                        if center:
                            self.assertEqual(msg["payload4"], bytes.fromhex("d5090000"))
                        boot = Module(d, i, image, old)
                        boot.boot()
                        self.assertEqual(get(boot.u, COUNTER, 4), 8192)
                        boot.detached_tick()
                        self.assertEqual(len(boot.packets), 9 if center else 1)
                        self.assertEqual(boot.receive(frame), 0)
                        host.parse(boot.bus[1:])
                        self.assertEqual(get(host.u, cm.EXT_RAM_AR_TX_CTR, 4), 12288)


if __name__ == "__main__":
    unittest.main()
