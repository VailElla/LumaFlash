"""Trace USB commands to an emulated receiver and exercise the X3 battery views.

Use local images and virtual peripherals. The USB host is synthesized, radio
calls are bridged at the argument boundary, and no physical port is opened.
"""
from __future__ import annotations

import unittest

import feature_catalog as catalog
import trigger_usb_hid as hid
import verify_hss as hss
import verify_x3_usb_trigger as x3_usb
from devices import load
from families import trigger_cm0_m4, x3_family
from verify_model_operations import KEY, StudioSimManager, controller
from verify_panel_ui import _image
from verify_studio_cct import modeling_paths


class Ports(unittest.TestCase):
    def test_usb_and_module_are_distinct(self):
        from verify_x3pro_split_program import Engine, lp, timeline
        from verify_module_control import Module, PORTS

        fire = x3_usb.build_usb_packet(1, 1, 0, 0).ljust(64, b"\0")
        command = bytes.fromhex("f0a1060a012a37460217")
        for did in sorted(catalog.X3):
            with self.subTest(device=did):
                image, spec = _image(did), x3_usb.SPECS[did]
                # Non-HID bytes take the pre-existing service route. A
                # correctly formed USB fire report does reach the queue.
                self.assertEqual(x3_usb.run_out_hook(image, spec, command.ljust(64, b"\0"))[:3],
                                 (spec.hook_out + 6, 1, 0))
                self.assertEqual(x3_usb.run_out_hook(image, spec, fire)[:3], (spec.rearm_va, 0, 1))
        for did in sorted(catalog.X3_PRO):
            with self.subTest(device=did):
                spec = lp.SPECS[lp.resolve_ver_id(did)]
                engine = Engine(spec, _image(did, led_mgr=True))
                engine.native(fire)
                self.assertFalse(engine.out or engine.rf)
                for frame in timeline():
                    engine.native(frame)
                engine.tick(2)
                self.assertEqual([x.cmd for x in engine.out if x.is_ack], [0xBD] * 4)
                self.assertEqual(engine.colors(), [(0, 0xD8, 18), (0, 0xC3, 100),
                                                   (1, 0xD8, 19), (1, 0xC3, 99)])
        for did in PORTS:
            with self.subTest(device=did):
                module = Module(did)
                before = module.row(10)
                self.assertEqual(module.receive(fire), b"")
                self.assertEqual(module.row(10), before)
                self.assertEqual(module.receive(command), b"\xf0\xa1")
                self.assertIn(b"\xa9\x0a\xbc\x2a", module.poll())

    def test_x3_ep1_to_fifo_and_gate(self):
        studio = StudioSimManager(default_key=KEY)
        self.addCleanup(studio.close)
        lamp = _image("ad200proii_mask")
        for did in sorted(catalog.X3):
            settings = controller(did)
            tx = studio.add_node(settings)["node"]
            try:
                self.assertLess(tx["tier"], 3)
                node = studio._get_node("master")
                spec = x3_usb.SPECS[did]
                image = _image(did)
                for group, code, want in ((10, 50, 50), (10, 130, 100), (4, 30, 255)):
                    with self.subTest(device=did, group=group, code=code):
                        packets = []
                        for cmd, a, b, c in ((2, group, 188, code), (1, 2, 0, 0)):
                            report = x3_usb.build_usb_packet(cmd, a, b, c, seq=cmd)
                            pc, flag, pending, buf = x3_usb.run_out_hook(image, spec, report)
                            self.assertEqual((pc, flag, pending, buf), (spec.rearm_va, 0, 1, report[:8]))
                            calls, pending = x3_usb.run_poll_hook(image, spec, buf, pending)
                            self.assertEqual((calls[0][0], pending), ("orig_main", 0))
                            for name, x, y, z in calls[1:]:
                                self.assertIn(name, ("send_prop", "send_short"))
                                prop = name == "send_prop"
                                arg = bytes((0xA9, x, y, z)) if prop else bytes((0xD5, x, 0, 0))
                                frames = node.build_tx_burst(arg, kind="prop" if prop else "short")
                                self.assertEqual([f["uc_source"] for f in frames], [tx["exec_mode"]])
                                packets.append(frames[0]["payload"])
                        self.assertEqual(packets, [bytes((0xA9, group, 188, want)),
                                                   b"\xd5\x09\0\0", b"\xd5\x09\0\0"])
                        for ready in (1, 0):
                            unit = hss._Receiver(lamp, group=10, ready=ready, power=30,
                                                 trace_hss=True, trace_regular=True)
                            edges = [unit.feed(frame) for frame in packets]
                            self.assertEqual(hss._byte(unit.u, hss.ad.RAM_M_POWER), want if group == 10 else 30)
                            self.assertEqual(edges, [None, "REG" if ready else None, None])
                            self.assertEqual(unit.gates, [True, False] if ready else [])
            finally:
                studio.remove_node("master")

    def test_ep1_to_gate(self):
        lamp = _image("ad200proii_mask")
        receivers = list(modeling_paths())
        self.assertEqual(len(receivers), 9)
        for did in sorted(catalog.X2T | catalog.XPRO_II):
            spec = load(did).SPEC
            with self.subTest(device=did):
                for enabled in (False, True):
                    image = _image(did, usb_trigger=enabled)
                    if spec.container_builtin:
                        image = trigger_cm0_m4.split_container(image)["payload"]
                    self.assertEqual(hid.detect_usb_trigger(did, spec.base, image), enabled)
                trace = []
                checks = hid.verify_trigger_usb_hid(did, spec.base, image, shot_trace=trace)
                self.assertTrue(checks)
                self.assertEqual([msg for ok, msg in checks if not ok], [])
                self.assertEqual(trace[:3], [("a9", (10, 188, 50)), ("d5", (9,)), ("d5", (9,))])
                for group, ready in ((10, 1), (11, 1), (10, 0)):
                    unit = hss._Receiver(lamp, group=group, ready=ready, power=30,
                                         trace_hss=True, trace_regular=True)
                    edges = [unit.feed(bytes((int(tag, 16), *args))) for tag, args in trace[:3]]
                    self.assertEqual(hss._byte(unit.u, hss.ad.RAM_M_POWER), 50 if group == 10 else 30)
                    # A9 is group-specific. TEST is global, including an unchanged B.
                    self.assertEqual(edges, [None, "REG" if ready else None, None])
                    self.assertEqual(unit.gates, [True, False] if ready else [])
                self.assertEqual(trace[3:], [("a9", (10, 211, 1)), ("a9", (10, 209, 55)),
                                             ("a9", (10, 216, 42)), ("a9", (11, 209, 99)),
                                             ("a9", (11, 216, 60)), ("a9", (10, 216, 86)),
                                             ("a9", (10, 195, 48)), ("a9", (10, 211, 0))])
                for rx in receivers:
                    for i, (_, args) in enumerate(trace[3:]):
                        rx.send(*args)
                        if i >= 2:
                            dim, color = (5, 40) if rx.did == "ad300" else (55, 42)
                            self.assertEqual(rx.read(), (dim, int(i < 7), color if i < 5 else 60),
                                             (rx.did, rx.entry, i))

    def test_x3_battery_enabled_and_disabled(self):
        for did in sorted(catalog.X3):
            m = load(did)
            spec = m.UI_SPEC if did in ("x3s", "x3c") else m.SPEC
            source = hss._original(did)
            for enabled in (True, False):
                with self.subTest(device=did, enabled=enabled):
                    image = _image(did, devinfo_batt=enabled)
                    self.assertEqual(x3_family.detect_devinfo_batt_from_image(spec, image), enabled)
                    verify = (x3_family.verify_devinfo_batt_suite if enabled else
                              x3_family.verify_devinfo_batt_disabled)
                    checks = verify(spec, source, image)
                    self.assertTrue(checks)
                    self.assertEqual([msg for ok, msg in checks if not ok], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
