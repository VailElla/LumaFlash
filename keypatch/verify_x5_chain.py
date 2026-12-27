"""Replay both processors and the iT32 receiver. Stop at peripheral boundaries.

The dock switch, SPI readiness, port levels and charge sample are inputs.
The X5 returns its own D2 byte stream. The host parser runs the checksum,
then follows the original PB15/PB5 release and manual timer paths.
"""

from __future__ import annotations

import unittest
from typing import NamedTuple

import target_identity
import x5_link
import verify_direct_ev as ev
import verify_hss as h
from families.it32_panel_code import MODULES
from families.it32_wz_code import ENTRIES
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R8,
    UC_ARM_REG_SP,
)
from verify_it32_panel import get, put
from verify_shoot_x5 import _CHECKSUM, F, R, _cpu, _run, load
from verify_x5_center import Rail, x5

STATUS = R + 0x1FDA0
PIN = 0x40020410


class Layout(NamedTuple):
    shift: int
    spi: int
    idle: int
    debounce: int
    power: int
    release: int
    output: int
    receiver: int
    rx_done: int
    rx_output: int


# Output addresses are the instruction *after* the timer load.
SITES = {
    "it32": Layout(
        0,
        0x1638,
        0x61D56,
        0x36B4C,
        0x18A20,
        0x17F24,
        0x1F458,
        0x22E94,
        0x23072,
        0x314D8,
    ),
    "it32r": Layout(
        -72,
        0x167C,
        0x61AEA,
        0x36B04,
        0x189C0,
        0x17D88,
        0x1F48A,
        0x22F58,
        0x23136,
        0x314CE,
    ),
    "it32_wz": Layout(
        148,
        0x1644,
        0x6217E,
        0x36D10,
        0x18A0C,
        0x17F10,
        0x1F48C,
        0x22F1C,
        0x230FA,
        0x3169C,
    ),
}


class Body:
    def __init__(self, d, im, i, role=3, level=30, *, booted=None):
        self.s = s = SITES[d]
        self.d = d
        self.slot = i
        r = d == "it32r"
        wz = d == "it32_wz"
        self.wz = wz
        self.first = first = int(x5._SLOTS[i][0] != 1)
        m = load(d)
        if booted is None:
            self.u = u = _cpu(m.DEVICE["base"], im)
            u.mem_map(0x40000000, 0x30000)
        else:
            assert booted.d == d
            self.u = u = booted.u
        u.mem_map(0xE0000000, 0x100000)
        spi = 0x40013000 if r else 0x40003800
        put(u, R + s.spi, spi, 4)
        put(u, spi + 8, 2, 4)
        for addr, v in (
            (0xBC, x5._SLOTS[i][0]),
            (0xC9, first),
            (0x828, role),
            (0xA2F, int(i == 6)),
            (0xA4, 4),
            (0xCF, 4 - int(wz and first)),
            (0x829, 3),
            (0x82B, 15),
            (0xB44 + 2 * r, 1),
            (0xB30 + 2 * r, 1),
            (0xBE7 if r else 0xBE3, 1),
            (0xDB0 if r else 0xDB4, 1),
        ):
            if booted is not None and addr in (0x828, 0x829, 0x82B):
                continue  # use the saved radio configuration
            put(u, R + addr, v)
        self.mode = R + 0xAF9 + 2 * r
        self.levels = R + 0xB05 if wz else 0x1000FF20
        self.ready = R + 0xB44 + 2 * r
        self.duration = R + 0xB5C + 2 * r
        self.digital = R + 0x9F2
        self.all = R + 0x1FF94 if wz else 0x1000FF84
        put(u, self.ready - 2, 495, 2)
        if booted is None:
            u.mem_write(self.mode, bytes([1] + [1] * first + [1, 1, 2, 1]))
            u.mem_write(self.levels, bytes([level] * first + [level, 55, 42, 66]))
        u.mem_write(0x1000FFA0, bytes([2, 45]) * 12)
        self.choose = ENTRIES["wz_choose"] if wz else MODULES[d][0]["it_choose"]
        self.tx = []
        self.outputs = []
        self.incoming = b""
        self.updates = []
        self.step = ENTRIES["wz_x5_step"] if wz else MODULES[d][0]["it_x5_step"]
        self.radio_boundary = 0x30B40 if r else 0x30D0C if wz else 0x30B48

        def hook(cpu, pc, size, ctx):
            site = pc - F
            if site == self.radio_boundary:
                self.updates.append(bytes(cpu.mem_read(R + 0x863, 4)))
                if getattr(self, "trace_spi", False):
                    return
            if site in (s.output, s.rx_output):
                self.outputs.append(get(cpu, 0xE000E014, 4))
                cpu.emu_stop()
                return
            if site == s.receiver + 0x82:
                # FIFO data after the native RX, ready and inhibit checks.
                cpu.mem_write(R + 0x863, self.incoming.ljust(4, b"\0"))
                return
            if site == s.rx_done:
                cpu.emu_stop()
                return
            if site == (0x231BC if r else 0x23180 if wz else 0x230F8):
                self.tx.append(cpu.reg_read(UC_ARM_REG_R0))
                return
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        for address in (
            self.radio_boundary,
            0xAA314 if r else 0x4E398,
            s.idle,
            s.debounce,
            m.SPEC.delay_us - F,
            s.output,
            s.rx_output,
            s.receiver + 0x82,
            s.rx_done,
            0x231BC if r else 0x23180 if wz else 0x230F8,
        ):
            u.hook_add(UC_HOOK_CODE, hook, begin=F + address, end=F + address)

    def toggle(self):
        self.u.reg_write(UC_ARM_REG_R0, 7)
        _run(self.u, self.choose)

    def prepare(self):
        self.updates.clear()
        for _ in range(8):
            _run(self.u, self.step)
        return self.updates[:]

    def frame(self):
        _run(self.u, F + 0x28528 + self.s.shift, F + _CHECKSUM[self.d] + 30)
        return bytes(self.u.mem_read(self.u.reg_read(UC_ARM_REG_R8), 24))

    def parse(self, data):
        for v in data:
            self.u.reg_write(UC_ARM_REG_R0, v)
            _run(self.u, F + 0x289B8 + self.s.shift)

    def dispatch(self, rx=False):
        u = self.u
        stop = R + 0x10000
        u.reg_write(UC_ARM_REG_SP, R + 0xF000)
        u.reg_write(UC_ARM_REG_LR, stop | 1)
        u.emu_start(
            (F + (self.s.receiver if rx else self.s.release)) | 1, stop, count=30000
        )
        pc = u.reg_read(UC_ARM_REG_PC)
        if pc not in (
            stop,
            F + self.s.rx_done,
            F + self.s.output,
            F + self.s.rx_output,
        ):
            raise AssertionError(f"Unfinished {self.d} at {pc:#x}")

    def pulse(self):
        self.tx.clear()
        self.outputs.clear()
        # Native foreground pre-computation, also used by C and N.
        _run(self.u, F + self.s.power)
        self.dispatch()
        return self.tx[:], self.outputs[:]

    def receive(self, packets):
        self.outputs.clear()
        for p in packets:
            self.incoming = p
            self.dispatch(True)
        return self.outputs[:]


def combined(d, i, im, role=3, level=30):
    body = Body(d, im, i, role, level)
    shoe = Rail(i, im, load(d).SPEC.x5_subs[i])
    body.toggle()
    frame = body.frame()
    assert (
        len(frame) == 24
        and frame[9] == 0xA5
        and (sum(frame[:-1]) + 209) & 255 == frame[-1]
    ), (d, i, role, frame.hex())
    assert shoe.receive(frame) == 0 and shoe.bus[:2] == [0xD0, 0xD2]
    assert get(body.u, STATUS + 1) == 1
    assert body.pulse() == ([], [])
    body.parse(shoe.bus[1:])
    if role == 3:
        assert get(body.u, STATUS + 1) == 4
        assert body.pulse() == ([], [])
    aired = body.prepare()
    assert len(aired) == (8 if role == 3 else 0), (d, i, aired)
    assert get(body.u, STATUS + 1) == 2
    assert shoe.tick(False) == []
    assert shoe.edge() == ([], [0, 1])
    tx, outputs = body.pulse()
    assert tx == ([9] if role == 3 else []), (d, i, role, tx)
    assert outputs == [{30: 106, 50: 49, 70: 29}[level] * 168], (
        d,
        i,
        role,
        level,
        outputs,
        get(body.u, body.duration, 2),
    )
    return body, shoe, frame, outputs[0]


def lamp(d, i, im, group, packets):
    body = Body(d, im, i, 4)
    _, _, profile, mem = ev._arm(d, h._original(d))
    for addr, value in mem.items():
        put(body.u, addr, value)
    put(body.u, R + 0x82A, 10 + group)
    put(body.u, profile, 1)
    put(body.u, body.levels + 1, 53)
    pulses = body.receive(packets)
    return get(body.u, body.levels + 1), pulses


class DockChain(unittest.TestCase):
    def test_mounted_and_detached(self):
        for d in SITES:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i in range(7):
                for role in (0, 3):
                    for p in (30, 50, 70):
                        with self.subTest(d=d, i=i, role=role, p=p):
                            body, shoe, frame, timer = combined(d, i, im, role, p)
                            part = target_identity.identify(m.DEVICE)["components"][i]
                            request = x5_link.Request(part["sha256"], frame[9], frame[7], frame[6],
                                                      tuple(body.u.mem_read(STATUS + 8, 4)))
                            self.assertTrue(request.accepts(bytes(shoe.bus[1:])))
                            updates = shoe.tick(True)
                            short, local = shoe.edge()
                            self.assertEqual(local, [])
                            if not role:
                                self.assertEqual(short, [])
                                continue
                            self.assertEqual(short, [b"\xd5\x09"])
                            self.assertEqual(body.updates, updates)
                            levels = body.u.mem_read(STATUS + 8, 4)
                            for g, v in enumerate(levels):
                                actual, flashes = lamp(d, i, im, g, updates + short)
                                self.assertEqual(actual, v)
                                if v == 255:
                                    self.assertFalse(flashes)
                                else:
                                    self.assertEqual(len(flashes), 1)
                                    if not g:
                                        self.assertEqual(flashes[0], timer)

    def test_lost_exchange_reconnect_and_digital_restore(self):
        for d in SITES:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                with self.subTest(d=d, i=i):
                    body, rail, old, _ = combined(d, i, im)
                    # The output harness stops at the first timer load. Reset
                    # its charge inputs for a new connection and new rail.
                    body = Body(d, im, i, 3, 50)
                    body.toggle()
                    u = body.u
                    frame = body.frame()
                    corrupt = bytearray(frame)
                    corrupt[9] ^= 16
                    saved = rail.page()
                    self.assertEqual(rail.receive(bytes(corrupt)), 1)
                    self.assertEqual(rail.page(), saved)
                    self.assertEqual(rail.bus, [0xD0])
                    self.assertFalse(rail.tick(False))
                    self.assertEqual(rail.edge(), ([], []))
                    self.assertEqual(body.pulse(), ([], []))
                    # A valid packet with a torn write must not be acknowledged.
                    rail.write_size = 8
                    self.assertEqual(rail.receive(frame), 0)
                    self.assertEqual(rail.bus, [0xD0])
                    self.assertFalse(rail.tick(True))
                    self.assertEqual(rail.edge(), ([], []))
                    cold = Rail(i, im, slot, rail.page())
                    cold.boot()
                    self.assertFalse(cold.tick(True))
                    self.assertEqual(cold.edge(), ([], []))
                    rail.write_size = 16
                    self.assertEqual(rail.receive(frame), 0)
                    reply = rail.bus[1:]
                    self.assertEqual(len(reply), 3)
                    self.assertEqual(reply[0], 0xD2)
                    # A dropped or damaged receipt must leave the host pending.
                    body.parse([*reply[:2], reply[2] ^ 1])
                    self.assertNotEqual(get(u, STATUS + 1), 2)
                    self.assertEqual(body.pulse(), ([], []))
                    body.parse([reply[0], (reply[1] + 1) & 255, (reply[2] + 1) & 255])
                    self.assertNotEqual(get(u, STATUS + 1), 2)
                    self.assertEqual(body.frame(), frame)
                    body.parse(reply)
                    body.prepare()
                    self.assertEqual(get(u, STATUS + 1), 2)
                    # Another mount, channel, group edit or handshake revokes
                    # the previous receipt. Do not re-use another body's power.
                    for addr in (
                        R + 0x829,
                        R + 0x82B,
                        R + 0xA2F,
                        body.levels + body.first,
                    ):
                        prev = get(u, addr)
                        put(u, addr, prev ^ 1)
                        self.assertEqual(body.pulse(), ([], []))
                        put(u, addr, prev)
                    body.parse([0xC7, 1, 0xC9])
                    self.assertEqual(get(u, STATUS + 1), 0)
                    self.assertEqual(body.pulse(), ([], []))
                    # An explicit OFF has its own readback, including a reboot.
                    body.toggle()
                    off = body.frame()
                    self.assertEqual(off[9] >> 5, 3)
                    self.assertEqual(rail.receive(off), 0)
                    body.parse(rail.bus[1:])
                    self.assertEqual(get(u, STATUS + 1), 2)
                    for a in (rail, Rail(i, im, slot, rail.page())):
                        if a is not rail:
                            a.boot()
                        self.assertEqual(a.tick(True), [])
                        self.assertEqual(a.edge(), ([], []))
                        # Verify the actual return to the digital selector,
                        # without treating a digital edge as a center shot.
                        put(a.u, R + a.camera, 1)
                        a.set_pins(True, True)
                        put(a.u, 0x40010414, 2048, 4)
                        _run(a.u, a.entry_irq, F + a.b.irq + 6)

    def test_steady_polls_and_ready_guards(self):
        for d in SITES:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                with self.subTest(d=d, i=i):
                    a = Body(d, im, i)
                    a.toggle()
                    shoe = Rail(i, im, slot)
                    for n in range(9):
                        frame = a.frame()
                        self.assertEqual(shoe.receive(frame), 0)
                        a.parse(shoe.bus[1:])
                        _run(a.u, a.step)
                    self.assertEqual(get(a.u, STATUS + 1), 2)
                    self.assertEqual(len(a.updates), 8)
                    self.assertEqual(len(shoe.writes), 1)
                    put(a.u, a.ready, 0)
                    put(a.u, PIN, 0xFFFF, 4)
                    self.assertEqual(a.pulse(), ([], []))
                    put(a.u, PIN, 0, 4)
                    # The native host still allows already-ready remote
                    # lamps while its own head is charging.
                    self.assertEqual(a.pulse(), ([9], []))

    def test_inhibit_and_no_group(self):
        for d in SITES:
            m = load(d)
            im = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                body = Body(d, im, i)
                u = body.u
                body.toggle()
                rail = Rail(i, im, slot)
                for addr, value in (
                    (body.all, 1 if body.wz else 0xA5),
                    (body.mode, 0),
                    (body.mode, 2),
                    (body.mode, 0x11),
                    (body.mode + body.first + 1, 0),
                    (R + 0x828, 4),
                ):
                    with self.subTest(d=d, i=i, addr=addr, value=value):
                        prev = get(u, addr)
                        put(u, addr, value)
                        frame = body.frame()
                        self.assertEqual(frame[9], 0xC3)
                        self.assertEqual(rail.receive(frame), 0)
                        body.parse(rail.bus[1:])
                        self.assertNotEqual(get(u, STATUS + 1), 2)
                        self.assertEqual(rail.tick(True), [])
                        self.assertEqual(rail.edge(), ([], []))
                        put(u, addr, prev)
                u.mem_write(body.mode + 1 + body.first, b"\x02" * 4)
                self.assertEqual(rail.receive(body.frame()), 0)
                self.assertEqual([f[3] for f in rail.tick(True)[1::2]], [255] * 4)
                self.assertEqual(rail.edge(), ([], []))

    def test_eeprom_and_reset(self):
        import verify_it32_panel as regular
        import verify_it32_wz as wz

        for d in SITES:
            special = d == "it32_wz"
            api = wz if special else regular

            def reboot(page=None, api=api, special=special, d=d):
                b = api.Board() if special else api.Board(d, api.pair(d)[1])
                return api.cold(b) if page is None else api.cold(b, page)

            select = ENTRIES["wz_choose"] if special else MODULES[d][0]["it_choose"]
            for low in (False, True):
                q = reboot()
                if low:
                    q.call(select, 5)
                for on in (True, False):
                    q.call(select, 7)
                    put(q.u, R + 0x820, 1)
                    q.call(
                        F + {"it32": 0x1FEBC, "it32r": 0x1FEDC, "it32_wz": 0x1FEF0}[d]
                    )
                    q = reboot(api.sector(q))
                    self.assertEqual(get(q.u, STATUS), 0xA5 if on else 0x5A)
                    self.assertEqual(get(q.u, STATUS + 1), 0)
                    self.assertEqual(
                        get(q.u, R + (0x1FD00 if special else 0x1FD80)),
                        (0x96 if low else 0x68)
                        if not special
                        else (0x9A if low else 0x6A),
                    )


if __name__ == "__main__":
    unittest.main()
