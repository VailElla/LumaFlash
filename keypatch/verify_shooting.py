"""Version-specific simulator actions and their application-visible results."""

from __future__ import annotations

import unittest

import feature_catalog as catalog
from verify_settings import act, node


def settings(d):
    return {"mount": "S"} if d in catalog.X5 else {}


def transmit(d, **extra):
    n = node(d, wireless_mode="TX", key_enabled=False)
    n.configure({**settings(d), **extra})
    return n


def frames(n, event, **kw):
    return [f["payload"].hex() for f in n.perform_action(event, kw)["tx_burst"]]


class Shooting(unittest.TestCase):
    def test_single_contact(self):
        for d in sorted(catalog.ALL):
            with self.subTest(device=d):
                if d not in catalog.TX:
                    with self.assertRaises(ValueError):
                        node(d).configure({"single_contact": True})
                    continue
                n = transmit(d, shoot_mode="ALL")
                n.configure({"single_contact": True})
                self.assertEqual(n.shoot_mode, "ONE")
                self.assertIn("contact_fire", n.supported_actions())
                self.assertNotIn("preflash", n.supported_actions())
                for conf in (
                    {"shoot_mode": "ALL"},
                    {"mode": "TTL"},
                    {"sync_mode": "HSS"},
                    {"mode": "MULTI"},
                ):
                    with self.assertRaises(ValueError):
                        n.configure(conf)
                if d in catalog.X5:
                    part = next(
                        c
                        for c in n.profile["identity"]["components"]
                        if c["mount"] == "S"
                    )
                    act(n, "x5_connect", sha256=part["sha256"])
                    self.assertFalse(frames(n, "contact_fire"))
                    self.assertTrue(act(n, "x5_sync")["dock"]["confirmed"])
                self.assertFalse(frames(n, "contact_fire", closed=False))
                self.assertFalse(frames(n, "contact_fire", ready=False, closed=True))
                self.assertFalse(frames(n, "contact_fire", closed=True))
                self.assertFalse(frames(n, "contact_fire", closed=False))
                self.assertEqual(frames(n, "contact_fire", closed=True), ["d5090000"])
                self.assertEqual(
                    act(n, "contact_fire", closed=True)["ignored"], "duplicate"
                )
                self.assertFalse(frames(n, "contact_fire", closed=False))
                self.assertFalse(n.meter.last)
                n.configure({"single_contact": False})
                digital = (["a90ab101", "a90bb101", "a90cb101", "a950b300", "a90abc28",
                            "a90bbc28", "a90cbc28", "a950b402", "d5190000"]
                           if d == "it32_wz" else ["d5190000"])
                self.assertEqual(frames(n, "shutter_fire"), digital)
                with self.assertRaises(ValueError):
                    act(n, "contact_fire")

    def test_deferred_edges(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                n = transmit(d, groups_state={"A": {"mode": "TTL"}})
                seq = act(n, "begin_exposure", now_ms=0xFFFFFFFE)["sequence"]
                self.assertEqual(
                    act(n, "shutter_fire", sequence=seq, now_ms=1)["phase"], "queued"
                )
                self.assertEqual(
                    act(n, "shutter_fire", sequence=seq, now_ms=2)["ignored"],
                    "duplicate",
                )
                self.assertFalse(n.meter.last)
                out = act(
                    n, "prepare_exposure", sequence=seq, meter_ev={"A": -4}, now_ms=248
                )
                self.assertEqual(out["metered"], ["A"])
                self.assertEqual(out["payload_hex"], "D5190000")
                self.assertFalse(frames(n, "shutter_fire", sequence=seq, now_ms=249))
                for failure in ("cancel", "timeout", "charge", "busy"):
                    seq = act(n, "begin_exposure", now_ms=1000)["sequence"]
                    self.assertFalse(
                        frames(n, "shutter_fire", sequence=seq, now_ms=1001)
                    )
                    if failure == "cancel":
                        self.assertTrue(
                            act(n, "cancel_exposure", sequence=seq)["cancelled"]
                        )
                    self.assertFalse(
                        frames(
                            n,
                            "prepare_exposure",
                            sequence=seq,
                            meter_ev={"A": -5},
                            now_ms=1251 if failure == "timeout" else 1050,
                            ready=failure != "charge",
                            busy=failure == "busy",
                        )
                    )
                    self.assertIsNone(n.meter.pending)
                    self.assertEqual(n.meter.last["A"].command.manual(), 40)
                self.assertEqual(
                    act(n, "tcm_convert", group="A")["converted"][0]["power"], "1/16"
                )

    def test_delayed_release_never_extends_preparation(self):
        for d in sorted(catalog.TX):
            for proto in ("standard", "linear"):
                with self.subTest(device=d, protocol=proto):
                    n = transmit(
                        d,
                        groups_state={"A": {"mode": "TTL"}},
                        sync_mode="REAR",
                        ttl_protocol=proto,
                    )
                    start = dict(now_ms=0xFFFFFFF0, rear_ms=800)
                    seq = act(n, "begin_exposure", **start)["sequence"]
                    act(n, "shutter_fire", sequence=seq, now_ms=0xFFFFFFFE)
                    stale = act(
                        n,
                        "prepare_exposure",
                        sequence=seq,
                        now_ms=235,
                        meter_ev={"A": -2},
                    )
                    self.assertEqual(stale["ignored"], "expired")
                    self.assertFalse(n.meter.last)
                    self.assertFalse(
                        frames(n, "shutter_fire", sequence=seq, now_ms=784)
                    )
                    seq = act(n, "prepare_exposure", meter_ev={"A": -4}, **start)[
                        "sequence"
                    ]
                    out = act(n, "shutter_fire", sequence=seq, now_ms=784)
                    self.assertEqual(out["remote_pulses_us"], [800000])
                    self.assertEqual(out["metered"], ["A"])
                    if d in {"v100f", "v100o"} and proto == "linear":
                        self.assertEqual(out["preparation"][1:3], ["A950E13D", "A950B300"])
                    self.assertEqual(
                        "A950E12D" in out["preparation"],
                        d in catalog.X3 | catalog.X3_PRO and proto == "linear",
                    )
                    seq = act(n, "prepare_exposure", meter_ev={"A": -2}, **start)[
                        "sequence"
                    ]
                    late = act(n, "shutter_fire", sequence=seq, now_ms=1035)
                    self.assertEqual(late["ignored"], "expired")
                    if d in catalog.X3 | catalog.X3_PRO | catalog.XPRO | catalog.XPRO_II | catalog.TCM_HEAD:
                        keep = d in catalog.X3 | catalog.X3_PRO and proto == "linear"
                        self.assertEqual(out["history_saved"], ["A"] if keep else [])
                        self.assertEqual("A" in n.meter.last, keep)
                    else:
                        self.assertEqual(n.meter.last["A"].command.manual(), 40)

    def test_local_and_remote(self):
        for d in sorted(catalog.DUAL):
            with self.subTest(device=d):
                n = transmit(
                    d,
                    mode="TTL",
                    local_fec=1,
                    selected_groups=["A", "B"],
                    groups_state={
                        "A": {"mode": "M"},
                        "B": {"mode": "TTL", "ttl_comp": -1},
                    },
                )
                act(n, "set_group_mode", group="A", mode="TTL")
                self.assertEqual(n.mode, "TTL")
                data = dict(
                    meter_ev={"A": -5, "B": -6}, local_ev=-4, fec_included=["B"]
                )
                out = act(n, "shutter_fire", **data)
                self.assertEqual(out["metered"], ["A", "B", "LOCAL"])
                self.assertEqual(out["exposure"]["B"]["applied_fec"], "0")
                self.assertEqual(out["exposure"]["B"]["display_fec"], "-1")
                self.assertEqual(out["local_pulses_us"], [0])
                self.assertEqual(out["remote_pulses_us"], [0])
                local = act(
                    n,
                    "shutter_fire",
                    local_ev=-5,
                    meter_ev={"A": -1},
                    radio_ready=False,
                )
                self.assertEqual(local["metered"], ["LOCAL"])
                self.assertFalse(local["remote_pulses_us"])
                remote = act(
                    n,
                    "shutter_fire",
                    local_ev=-2,
                    local_ready=False,
                    **{"meter_ev": {"A": -2}},
                )
                self.assertEqual(remote["metered"], ["A"])
                self.assertFalse(remote["local_pulses_us"])
                changed = act(n, "tcm_convert", scope="both")["converted"]
                self.assertEqual(
                    [(r["group"], r["power"]) for r in changed],
                    [("LOCAL", "1/16"), ("A", "1/4"), ("B", "1/64")],
                )
                self.assertFalse(n.meter.last)
                self.assertEqual(n.power_tenths, 50)
                n.configure({"wireless_mode": "ONCAM", "mode": "TTL", "local_fec": 0})
                self.assertFalse(frames(n, "shutter_fire", local_ev=-3))
                self.assertEqual(act(n, "tcm_convert")["converted"][0]["power"], "1/8")

    def test_sync_and_fec(self):
        n = transmit(
            "it30pros",
            groups_state={"B": {"mode": "TTL", "ttl_comp": 2}},
            selected_groups=["B"],
        )
        out = act(n, "shutter_fire", b9={"B": 67})
        self.assertEqual(out["exposure"]["B"]["manual_code"], 50)
        self.assertEqual(out["preparation"], ["A950B300", "A90BB943", "A950B402"])
        n.configure({"sync_mode": "REAR", "ttl_protocol": "linear"})
        seq = act(n, "prepare_exposure", e5={"B": 152}, rear_ms=800, now_ms=0)[
            "sequence"
        ]
        out = act(n, "shutter_fire", sequence=seq, now_ms=800)
        self.assertEqual(out["remote_pulses_us"], [800000])
        self.assertEqual(out["exposure"]["B"]["applied_fec"], "0")
        self.assertEqual(out["preparation"], ["A950B300", "A950E020", "A90BE598", "A950B402"])
        self.assertFalse(
            frames(n, "shutter_fire", rear_ms=800, cancel_us=799999, meter_ev={"B": -3})
        )
        self.assertFalse(n.meter.last)
        act(n, "shutter_fire", e5={"B": 152})
        self.assertEqual(n.meter.last["B"].command.manual(), 50)
        act(n, "preflash")
        act(n, "test_fire")
        multi = act(n, "multi_fire", times=7, hz=3, cancel_us=1500000)
        self.assertEqual(
            multi["remote_pulses_us"], [0, 333333, 666667, 1000000, 1333333]
        )
        self.assertEqual(multi["payload_hex"], "D5190000")
        self.assertEqual(
            multi["preparation"][-3:], ["A950BE05", "A950BF03", "A950B402"]
        )
        self.assertEqual(n.meter.last["B"].command.manual(), 50)
        n.configure({"tx_id": 1})
        self.assertFalse(n.meter.last)

    def test_mixed_lamps(self):
        from studio.sim.manager import StudioSimManager

        bus = StudioSimManager()
        self.addCleanup(bus.close)
        bus.add_node(
            dict(
                device_id="it30pros",
                node_id="master",
                key_enabled=False,
                wireless_mode="TX",
                ttl_protocol="linear",
                shoot_mode="ALL",
                selected_groups=["A", "B"],
                groups_state={
                    "A": {"mode": "OFF"},
                    "B": {"mode": "TTL", "ttl_comp": 1},
                },
            )
        )
        lamps = dict(
            auto={},
            standard=dict(ttl_receive="standard"),
            off=dict(group="A"),
            charging=dict(head_ready=False),
            protected=dict(protected=True),
        )
        for label, changes in lamps.items():
            lamp = dict(
                device_id="ad200proii_mask",
                node_id=label,
                group="B",
                key_enabled=False,
                mode="TTL",
            )
            bus.add_node({**lamp, **changes})
        bus.node_action("master", "send_raw", dict(hex="a90bd20a"))
        for i, (direct, ordinary) in enumerate(((152, 67), (128, 57)), 1):
            out = bus.node_action(
                "master", "shutter_fire", dict(e5={"B": direct}, b9={"B": ordinary})
            )
            self.assertEqual(
                [f["payload_hex"] for f in out["frames"]],
                [
                    "A90ABCFF",
                    "A90BB100",
                    "A950B300",
                    "A950E020",
                    f"A90BB9{ordinary:02X}",
                    f"A90BE5{direct:02X}",
                    "A950B402",
                    "D5190000",
                ],
            )
            by_id = {n["node_id"]: n for n in out["nodes"]}
            for label in lamps:
                n = by_id[label]
                if label in ("auto", "standard"):
                    report = n["last_measurement"]
                    self.assertEqual(n["flash_count"], i)
                    self.assertEqual(
                        (report["source"], report["value"]),
                        ("E5", direct) if label == "auto" else ("B9", ordinary),
                    )
                    self.assertEqual(
                        (
                            report["display_source"],
                            report["display_fec"],
                            report["applied_fec"],
                        ),
                        ("local", 0, 0),
                    )
                else:
                    self.assertEqual(n["flash_count"], 0)
                    self.assertIsNone(n["last_measurement"])
        # An E5-only transaction cannot reuse the previous B9.
        out = bus.node_action("master", "shutter_fire", dict(e5={"B": 168}))
        by_id = {n["node_id"]: n for n in out["nodes"]}
        self.assertEqual(by_id["auto"]["flash_count"], 3)
        self.assertEqual(by_id["standard"]["flash_count"], 2)
        out = bus.node_action("master", "multi_fire", dict(times=7, hz=6))
        by_id = {n["node_id"]: n for n in out["nodes"]}
        self.assertEqual(by_id["auto"]["flash_count"], 10)
        self.assertEqual(by_id["standard"]["flash_count"], 9)
        self.assertEqual(by_id["off"]["flash_count"], 0)
        self.assertEqual(by_id["charging"]["flash_count"], 0)

        out = bus.node_action(
            "master", "shutter_fire", dict(e5={"B": 152}, b9={"B": 67})
        )
        by_id = {n["node_id"]: n for n in out["nodes"]}
        self.assertEqual(by_id["auto"]["flash_count"], 11)
        self.assertEqual(by_id["standard"]["flash_count"], 10)
        out = bus.node_action("master", "preflash", {})
        by_id = {n["node_id"]: n for n in out["nodes"]}
        self.assertEqual(by_id["auto"]["flash_count"], 12)
        self.assertEqual(by_id["standard"]["flash_count"], 11)
        self.assertEqual(by_id["off"]["flash_count"], 0)
        self.assertEqual(by_id["auto"]["last_measurement"]["value"], 152)

    def test_multi_restores_one_and_requires_each_group(self):
        from studio.sim import protocol

        n = transmit(
            "v480s",
            selected_groups=["A", "B"],
            groups_state={"A": {"mode": "M", "power": "1/32"}, "B": {"mode": "OFF"}},
        )
        lamp = node("ad200proii_mask", group="A", key_enabled=False, mode="M")

        def send(raw, owner="one"):
            return lamp.on_rf_receive(
                dict(
                    payload_hex=raw,
                    tx_node_id=owner,
                    tx_label=owner,
                    sync_hex="",
                    seq=1,
                    decoded=protocol.decode_frame(raw),
                )
            )

        pending = act(n, "prepare_exposure")["sequence"]
        series = frames(n, "multi_fire", times=7, hz=10)
        self.assertEqual(
            series,
            [
                "a950b300",
                "a950b102",
                "a90abd32",
                "a90bbdff",
                "a950be07",
                "a950bf0a",
                "a950b402",
                "d5190000",
            ],
        )
        self.assertFalse(frames(n, "shutter_fire", sequence=pending))
        for raw in series[:-1]:
            send(raw)
        self.assertEqual(send("d519", "two")["effect"], "none")
        data = send(series[-1])
        self.assertEqual(data["detail"]["pulses_us"], list(range(0, 700000, 100000)))
        self.assertEqual(send("d519")["effect"], "none")
        for missing in (2, 4, 5, 6):
            for i, raw in enumerate(series[:-1]):
                if i != missing:
                    send(raw)
            self.assertEqual(send("d519")["effect"], "none")
        for raw in series[:-1]:
            send(raw)
        send("d521")
        self.assertEqual(send("d519")["effect"], "none")
        self.assertEqual(lamp.flash_count, 7)
        live = frames(n, "shutter_fire")
        self.assertEqual(live, ["a90ab101", "a90abc32", "a90bbcff", "d5190000"])
        for raw in live:
            send(raw)
        self.assertEqual(lamp.flash_count, 8)
        self.assertEqual(lamp.mode, "M")
        self.assertEqual(frames(n, "shutter_fire"), ["d5190000"])

    def test_all_profiles_use_distinct_preflash_and_multi(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                n = transmit(
                    d,
                    selected_groups=["A", "B"],
                    groups_state={
                        "A": {"mode": "TTL", "power": "1/32"},
                        "B": {"mode": "OFF"},
                    },
                )
                self.assertEqual(frames(n, "preflash"), ["a90ab100", "a90ab401"])
                self.assertFalse(n.meter.last)
                self.assertEqual(
                    frames(n, "multi_fire", times=5, hz=7),
                    [
                        "a950b300",
                        "a950b102",
                        "a90abd32",
                        "a90bbdff",
                        "a950be05",
                        "a950bf07",
                        "a950b402",
                        "d5190000",
                    ],
                )
                self.assertFalse(n.meter.last)
                high = frames(n, "hss_fire")
                if d == "it32_wz":
                    self.assertEqual(high, ["a90ab100", "a90bb101", "a950b301",
                                            "a90bbcff", "a950b402", "d5190000"])
                else:
                    self.assertEqual(high[-3:], ["a950b301", "a950b402", "d5190000"])

    def test_wz_recorded_standard(self):
        n = transmit("it32_wz", ttl_protocol="standard", mount="S", shoot_mode="ONE",
                     selected_groups=["A"], groups_state={"A": {"mode": "TTL", "ttl_comp": "1"}})
        final = {"meter_ev": {"A": -3}, "fec_included": ["A"]}
        for params in ({}, {"meter_ev": {"A": -3}}, {"fec_included": ["A"]},
                       {**final, "fec_included": ["B"]}, {**final, "b9": {"A": True}},
                       {**final, "b9": {"A": 256}}):
            with self.assertRaises(ValueError):
                frames(n, "shutter_fire", **{"b9": {"A": 67}, **params})
            self.assertIsNone(n.meter.pending)
            self.assertFalse(n.meter.last)
            self.assertEqual(n.tx_count, 0)
        for level in (67, 152):
            self.assertEqual(frames(n, "shutter_fire", b9={"A": level}, **final),
                             ["a90ab100", "a950b300", f"a90ab9{level:02x}", "a950b402", "d5190000"])
            target = n.meter.last["A"].command
            self.assertEqual((target.ev, target.standard_byte, target.compensation), (-3, level, 1))
            self.assertTrue(target.included)

    def test_rx_order_and_owner(self):
        from studio.sim import protocol

        n = node("ad200proii_mask", mode="TTL", group="B")

        def send(raw, owner="first"):
            return n.on_rf_receive(
                dict(
                    payload_hex=raw,
                    tx_node_id=owner,
                    tx_label=owner,
                    sync_hex="",
                    seq=1,
                    decoded=protocol.decode_frame(raw),
                )
            )

        for raw in ("a950b301", "a90be588", "a90bb941", "a90bd223", "a950e582"):
            response = send(raw)
            self.assertEqual(response["effect"], "none")
            if raw[4:6] == "d2":
                self.assertEqual(response["detail"]["requested_fec"], 0.5)
                self.assertEqual(n.snapshot()["fec_source"], "local")
        self.assertEqual(send("d519")["effect"], "none")
        send("a950b402")
        self.assertEqual(send("d519", "other")["effect"], "none")
        self.assertEqual(send("d519")["effect"], "flash")
        self.assertEqual(n.last_measurement["value"], 136)
        self.assertEqual(n.last_measurement["command_ev"], "-7")
        send("a950b300")
        send("a90be585")
        send("a950b400")
        self.assertEqual(send("d519")["effect"], "none")
        self.assertEqual(n.flash_count, 1)
        self.assertEqual(send("d5290028")["effect"], "none")

    def test_digital_copies_and_restore(self):
        from studio.sim import protocol

        for mode in ("TTL", "M"):
            lamp = node("ad200proii_mask", mode=mode, group="A")

            def send(raw, owner="one", now=10):
                return lamp.on_rf_receive(
                    dict(
                        payload_hex=raw,
                        seq=1,
                        pktlen=len(raw) // 2,
                        tx_label=owner,
                        now_ms=now,
                        sync_hex="",
                        decoded=protocol.decode_frame(raw),
                    )
                )["effect"]

            for high in (0, 1):
                start = f"a950b30{high}"
                send(start)
                send("a90ab944")
                self.assertEqual(send("d519"), "none")
                send("a950b400")
                self.assertEqual(send("d519"), "none")
                send(start, now=0xFFFFFFFE)
                send("a90ab955")
                send("a950b402", now=249)
                self.assertEqual(send("d519"), "none")
                send(start)
                send("a90ab100" if mode == "TTL" else "a90ab101")
                if mode == "TTL":
                    send("a90abcff")
                    send("a90ae598")
                send("a950b402")
                main = "d5" if high else "d519"
                self.assertEqual(send(main, "other"), "none")
                self.assertEqual(send(main), "flash")
                self.assertEqual(send("d519"), "none")
                if mode == "TTL":
                    self.assertEqual(lamp.last_measurement["value"], 152)
            send("a90abcff")
            send("a90ab101")
            send("a90abc30", "other")
            self.assertEqual(send("d519"), "none")
            send("a90abc30")
            self.assertEqual(send("d519"), "flash")

    def test_early_ttl_requires_same_controller_and_group(self):
        from studio.sim import protocol

        for event in ("valid", "header", "profile", "owner", "station", "late", "cancel", "group"):
            with self.subTest(event=event):
                lamp = node("ad200proii_mask", mode="M", group="A")

                def send(raw, now=0xFFFFFFF0, owner="one", station=0):
                    frame = dict(payload_hex=raw, seq=1, pktlen=len(raw) // 2, tx_label=owner,
                                 ar_tx_id=station, now_ms=now, sync_hex="", decoded=protocol.decode_frame(raw))
                    return lamp.on_rf_receive(frame)["effect"]

                if event != "header":
                    send("a950b408")
                if event != "profile":
                    send("a950c003")
                send("a90bb100" if event == "group" else "a90ab100")
                if event == "cancel":
                    send("a950b400")
                send("a90abcff", 234 if event == "late" else 233,
                     "two" if event == "owner" else "one", int(event == "station"))
                self.assertEqual(lamp.mode, "TTL" if event == "valid" else "OFF")
                # No valid main preparation yet, even with an orphan B4.
                send("a950b402", 233)
                self.assertEqual(send("d519", 233), "none")
                for raw in ("a950b300", "a90ae598", "a950b402"):
                    send(raw, 234)
                self.assertEqual(send("d519", 234), "flash" if event == "valid" else "none")
                self.assertEqual(send("d519", 234), "none")
                # An unrelated controller's real OFF must not be swallowed
                # inside this controller's open TTL bracket.
                send("a950b300", 250)
                send("a90ab100", 250)
                send("a90abcff", 250, owner="other")
                self.assertEqual(lamp.mode, "OFF")

    def test_early_setup_cannot_reuse_a_dropped_main_or_swallow_a_later_off(self):
        from studio.sim import protocol

        for event in ("header", "mode", "early", "late off", "other mode", "other ttl", "repeat"):
            with self.subTest(event=event):
                lamp = node("ad200proii_mask", mode="TTL", group="A")

                def send(raw, owner="one", now=10):
                    return lamp.on_rf_receive(dict(
                        payload_hex=raw, seq=1, pktlen=len(raw) // 2, tx_label=owner,
                        now_ms=now, sync_hex="", decoded=protocol.decode_frame(raw)))["effect"]

                send("a950b300")
                send("a90ae598")
                if event in ("other mode", "other ttl", "repeat"):
                    send("a950b402")
                    if event == "repeat":
                        self.assertEqual(send("d519"), "flash")
                    send("a90ab101" if event == "other mode" else "a90ab100", owner="two")
                else:
                    send("a950b408")
                    if event != "header":
                        send("a950c003")
                        send("a90ab100")
                    if event in ("early", "late off"):
                        send("a90abcff")
                    if event == "late off":
                        send("a90abcff", now=510)
                        self.assertEqual(lamp.mode, "OFF")
                        send("a950b300", now=511)
                        send("a90ae598", now=511)
                    send("a950b402", now=511 if event == "late off" else 11)
                self.assertEqual(send("d519", now=512 if event == "late off" else 12), "none")

    def test_n_preamble(self):
        from exposure import MeasurementWindow

        for omit in (
            "profile",
            "mode",
            "reading",
            "other",
            "changed",
            "cancel",
            "late",
            "none",
        ):
            w = MeasurementWindow()
            for k, b in (
                ("profile", "a950c002"),
                ("mode", "a90ab100"),
                ("extension", "a950e030"),
                ("reading", "a90ab958"),
                ("linear", "a90ae584"),
                ("cancel", "a950b400"),
                ("begin", "a950b301"),
                ("arm", "a950b402"),
            ):
                if (k == omit and omit != "cancel") or (
                    k == "cancel" and omit != "cancel"
                ):
                    continue
                owner = "foreign" if omit == "other" and k == "mode" else "A"
                if omit == "changed" and k == "begin":
                    owner = "foreign"
                w.feed(
                    bytes.fromhex(b),
                    address=10,
                    owner=owner,
                    standard_only=False,
                    now_ms=300 if omit == "late" and k in ("begin", "arm") else 1,
                )
            self.assertEqual(w.take(owner="A"), (0xE5, 132) if omit == "none" else None)

    def test_early_refresh_needs_main_only_for_ttl(self):
        from studio.sim import protocol, shooting

        lamp = node("ad200proii_mask", mode="TTL", group="A")

        def send(raw, now=10):
            return lamp.on_rf_receive(dict(
                payload_hex=raw, seq=1, pktlen=len(raw) // 2, tx_label="one",
                now_ms=now, sync_hex="", decoded=protocol.decode_frame(raw)))["effect"]

        early = ["a950b408", "a950c003", "a90ab100", "a90abcff"]
        tail = ["a90ae598", "a950b402"]
        self.assertIsNone(shooting.receive(lamp, early + tail))
        self.assertEqual(shooting.receive(lamp, early + ["a950b300"] + tail), (0xE5, 152))
        for raw in early + tail:
            send(raw)
        self.assertEqual(send("d519"), "none")
        # The same controller can switch to an older M packet sequence
        # without B3. An abandoned TTL draft cannot veto that release.
        for raw in ("a90ab101", "a90abc28", "a950b402"):
            send(raw, 510)
        self.assertEqual(send("d519", 510), "flash")
        for raw in ("a950b300", "a90ab100", "a90abcff"):
            send(raw, 511)
        self.assertEqual(lamp.mode, "TTL")
        send("a90abcff", 512)
        self.assertEqual(lamp.mode, "OFF")

    def test_app_rotation(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                n = transmit(
                    d,
                    selected_groups=["A", "B"],
                    groups_state={
                        "A": {"mode": "M", "power": "1/32"},
                        "B": {"mode": "OFF"},
                    },
                )
                if d in catalog.APP_SHOOT:
                    n.configure({"shoot_mode": "APP"})
                    self.assertEqual(frames(n, "app_fire"), ["d5190000"])
                else:
                    with self.assertRaises(ValueError):
                        n.configure({"shoot_mode": "APP"})
                n.configure({"shoot_mode": "ALL"})
                expected = ["a90ab101", "a90abc32", "a90bbcff", "d5190000"]
                if d == "it32_wz":
                    expected = ["a950b300", "a90ab101", "a90abc32", "a90bb101", "a90bbcff",
                                "a950b200", "a950b402", "d5190000"]
                self.assertEqual(
                    frames(n, "shutter_fire"),
                    expected,
                )
                n.configure({"shoot_mode": "ONE"})
                with self.assertRaises(ValueError):
                    act(n, "app_fire")
                one = (["a90ab101", "a90bb101", "a950b300", "a90abc32", "a950b402", "d5190000"]
                       if d == "it32_wz" else ["d5190000"])
                for _ in range(2):
                    self.assertEqual(frames(n, "shutter_fire"), one)


if __name__ == "__main__":
    unittest.main()
