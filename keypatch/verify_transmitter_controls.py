"""Trace addressed commands through native senders and matching receivers.

When a panel has no verified editor, call only the serializer. Report its
scope separately. An injected command cannot establish a menu or a timer.
The WZ broadcast test starts at the digital shoe and uses the real release.
"""
from __future__ import annotations

import unittest
from itertools import product

import feature_catalog as c
from devices import load
from dfuse import unpack_dfu
from families import avr_direct
from verify_avr_controls import Bench as AvrPanel
from verify_it32_sync import Camera, put, _run
from verify_lamp_master import LampRadio
from verify_manual_receive import paths
from verify_panel_ui import F, R, R0, SP, _image, _original, _Panel
from verify_segment_shoe import RADIO, native
from verify_shooting import frames as studio_frames, transmit
from verify_speedlite_groups import engine, family
from verify_studio_cct import modeling_paths
from verify_x1t_avr import Bench as AvrTrigger
from verify_x1t_panel import Controller as ArmTrigger
from verify_x5_chain import Body
from verify_xpro_panel import Bench as Pro
from verify_zoom import checked, read_targets

DUAL = c.AVR | c.COMPACT | c.DOT | {"it32_wz", "v860iin_g3"}
SENDERS = DUAL | c.X1T | c.XPRO | c.IT32
DOCK = {"it32": 0x22DBC, "it32r": 0x22E80, "it32_wz": 0x22E44}


def layout(did):
    if did in c.DOT:
        spec = load(did).SPEC
        raw = _original(did)
        dm = family._discover_dotmatrix_sites(raw)
        ext = family._discover_extended_sites(raw, spec, dm)
        data = engine.discover_native_ttl_sites(raw, spec, dm, ext)
        return data["send_prop"], data["rf_tx_4b"], data["tx_buf_ram"]
    if did in c.COMPACT:
        fifo, buf = RADIO[did]
        return native._MODEL_SPECS[did]["send_prop"], F + fifo, R + buf
    if did == "v860iin_g3":
        return F + 0xE5B0, F + 0x121A4, R + 0x501
    raise AssertionError(did)


class Sender:
    def __init__(self, did):
        self.did = did
        self.first = 0
        if did in c.AVR:
            self.b = AvrPanel(did)
        elif did in avr_direct.TX:
            self.b = AvrTrigger(did)
        elif did in c.X1T:
            self.b = ArmTrigger(did)
            self.entry = self.b.tx
        elif did in c.XPRO:
            self.b = Pro(did)
            self.entry = self.b.prop
            self.first = 10
        elif did in DOCK:
            self.b = Body(did, _image(did), 4)
            self.first = self.b.first
        else:
            self.entry, fifo, buf = layout(did)
            image = _image(did)
            if image.startswith(b"DfuSe"):
                image = unpack_dfu(image)["payload"]
            self.b = panel = _Panel(did, image)
            self.first = int(did in c.DOT and not did.endswith("c"))
            panel.frames = []

            def radio(u, *_):
                panel.frames.append(tuple(u.mem_read(buf, 4)))
                panel.skip(u)

            panel.hook(fifo, radio)

    def packet(self, address, key, value):
        if address not in (10, 11, 80):
            raise ValueError(address)
        row = 80 if address == 80 else self.first + address - 10
        b = self.b
        if self.did in c.AVR:
            sent = b.send(row, key, value)
        elif self.did in avr_direct.TX:
            sent = b.tx_send(key, value, row)
        elif self.did in DOCK:
            b.updates.clear()
            for i, arg in enumerate((row, key, value)):
                b.u.reg_write(R0 + i, arg)
            _run(b.u, F + DOCK[self.did])
            if b.u.reg_read(SP) != R + 0xF000:
                raise AssertionError((self.did, "dock stack"))
            sent = b.updates
        else:
            b.frames.clear()
            b.call(self.entry, row, key, value)
            if b.uc.reg_read(SP) != b.stack:
                raise AssertionError((self.did, "panel stack"))
            sent = b.frames
        if [tuple(f) for f in sent] != [(0xA9, address, key, value)]:
            raise AssertionError((self.did, row, key, value, sent))
        return tuple(sent[0])


class Transmit(unittest.TestCase):
    def test_group_and_broadcast_lighting(self):
        self.assertEqual(SENDERS, c.TX - c.MODELING_REMOTE - c.BUTTON_MODULE)
        self.assertEqual(set(DOCK), c.X5)
        sinks = list(modeling_paths())
        self.assertEqual(len(sinks), 9)
        lamps = {did: LampRadio(did) for did in ("ad300proii", "ad400proii", "ad600proii")}
        for did in sorted(SENDERS):
            with self.subTest(device=did):
                sender = Sender(did)
                # A deliberate order: OFF last, as D1 on the primary radio
                # of several boards can activate an otherwise dark light.
                for edits, legacy, pro in (
                    (((10, 0xD3, 1), (10, 0xD1, 45), (10, 0xD8, 33)), (4, 1, 35), (45, 1, 33)),
                    (((11, 0xD1, 99), (11, 0xD8, 59), (11, 0xD3, 0)), (4, 1, 35), (45, 1, 33)),
                    (((80, 0xD1, 80), (80, 0xD8, 77)), (7, 1, 60), (80, 1, 60)),
                    (((10, 0xD8, 17), (10, 0xD8, 101)), (7, 1, 60), (80, 1, 60)),
                    (((10, 0xD3, 0),), (7, 0, 60), (80, 0, 60)),
                ):
                    packets = [sender.packet(*edit) for edit in edits]
                    for rx in sinks:
                        for packet in packets:
                            rx.send(*packet[1:])
                        self.assertEqual(rx.read(), legacy if rx.did == "ad300" else pro,
                                         (did, rx.did, rx.entry, edits))
                    for lamp in lamps.values():
                        for radio in (0, 1):
                            for packet in packets:
                                lamp.send(bytes(packet), radio)
                            level, on, color = pro
                            self.assertEqual(lamp.state(), (level, on, 0))
                            output = [("gpio", 1), ("set", level, color - 28)] if on else [("off",)]
                            self.assertEqual(lamp.tick(), output)

    def test_zoom_bytes(self):
        self.assertEqual(DUAL, c.DUAL - c.IT32 - c.V100 - c.IT30 - c.V480)
        reference = _image("tt350s")
        for did in sorted(DUAL):
            with self.subTest(device=did):
                tx = Sender(did)
                # In addition to the board's RX role, include a motor target
                # even for the two modular lights without a zoom target.
                for other in (did, "tt350s"):
                    for rx in paths(other, reference if other == "tt350s" else _image(other)):
                        rx.send(*tx.packet(10, 0xB1, 1)[1:])
                        rx.send(*tx.packet(10, 0xBC, 30)[1:])
                        before = rx.read(rx.power)
                        self.assertGreater(before, 0)
                        for mm in c.ZOOM_STOPS:
                            rx.send(*tx.packet(10, 0xB2, mm)[1:])
                            target = checked(rx, mm)
                            self.assertEqual(bool(target), other in c.ZOOM_INDEXED)
                            rx.send(*tx.packet(11, 0xB2, 200 if mm < 80 else 24)[1:])
                            self.assertEqual(read_targets(rx), target)
                            rx.send(*tx.packet(80, 0xB2, 105)[1:])
                            checked(rx, 105)
                            self.assertEqual(rx.read(rx.power), before)

    def test_wz_digital_groups(self):
        """Replay native readings and compare the entire Studio group train."""
        did = "it32_wz"
        image = _image(did)
        for slot, profile in enumerate((2, 5, 4, 1, 3, 7, 1)):
            keys = list("ABCD" if profile == 1 else "ABC")
            identity = [f"a950c0{profile:02x}"]
            if profile in (1, 2):
                identity.append("a950b600")
            for a, b, high, full, linear in product((0, 1), (0, 1, 2), (0, 1), (0, 1), (0, 1)):
                with self.subTest(slot=slot, a=a, b=b, high=high, full=full, linear=linear):
                    camera = Camera(did, image, slot)
                    camera.configure(a, b, linear, high)
                    put(camera.u, camera.all, full)
                    put(camera.u, R + 0x9F7, 105)
                    shot = camera.shutter(high, "late")
                    self.assertEqual(shot["dispatch"], 1)
                    raw = shot["frames"]
                    # Identification and the fast strobe are native-only.
                    self.assertEqual([f for f in raw if f[4:6] in ("c0", "b6")], identity)
                    self.assertEqual(raw[-1], "d5" if high and slot in (0, 1, 2, 5) else "d519")
                    group_frames = [f for f in raw[:-1] if f not in identity]
                    values = {}
                    for frame in group_frames:
                        _, address, command, value = bytes.fromhex(frame)
                        if command in (0xB9, 0xE5):
                            values.setdefault(f"{command:02x}", {})[keys[address - 10]] = value
                    rows = {k: {"mode": "OFF"} for k in keys}
                    rows["A"] = {"mode": ("TTL", "M")[a], "power": "1/8"}
                    rows["B"] = {"mode": ("TTL", "M", "OFF")[b], "power": "1/32-0.4"}
                    if not linear and "b9" in values:
                        # EV is supplied independently. Check byte replay,
                        # not a conversion from this camera's B9 to EV.
                        values["meter_ev"] = {g: -3 for g in values["b9"]}
                        values["fec_included"] = list(values["b9"])
                    node = transmit(did, ttl_protocol="linear" if linear else "standard",
                                    mount=camera.mount_label.upper(),
                                    selected_groups=keys, groups_state=rows, zoom_mm=105,
                                    shoot_mode="ALL" if full else "ONE")
                    action = "hss_fire" if high else "shutter_fire"
                    self.assertEqual(studio_frames(node, action, **values), [*group_frames, "d5190000"])

    def test_wz_shoe_broadcast(self):
        did = "it32_wz"
        image = _image(did)
        receiver = _image("v1c")
        for mount in range(7):
            for all_shoot, mm, high in (
                (False, 35, 0), (True, 0, 0), (True, 35, 0), (True, 105, 0),
                (False, 35, 1), (True, 105, 1),
            ):
                with self.subTest(mount=mount, all_shoot=all_shoot, mm=mm, high=high):
                    camera = Camera(did, image, mount)
                    camera.configure(1 - high, 1, high, high)
                    put(camera.u, camera.all, int(all_shoot))
                    put(camera.u, R + 0x9F7, mm)  # lens report is an input
                    shot = camera.shutter(high, "late")
                    self.assertEqual(shot["dispatch"], 1)
                    frames = shot["frames"]
                    self.assertEqual(frames[-1], "d5" if high and mount in (0, 1, 2, 5) else "d519")
                    zoom = [f for f in frames if f[4:6] == "b2"]
                    self.assertEqual(zoom, [f"a950b2{mm:02x}"] if all_shoot else [])
                    if zoom:
                        self.assertLess(frames.index(zoom[0]), frames.index("a950b402"))
                        rx = next(paths("v1c", receiver))
                        rx.send(*bytes.fromhex(zoom[0])[1:])
                        checked(rx, mm)


if __name__ == "__main__":
    unittest.main()
