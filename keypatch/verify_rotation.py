"""Alternate two controllers on the same Studio bus, with two isolated controls."""

import unittest

import feature_catalog as catalog
import feature_config
from verify_settings import (
    FirmwareStore,
    ProtocolModelNode,
    act,
    protocol,
)
from verify_shooting import frames, settings, transmit

from studio.sim.rf_bus import VirtualRFBus


class Rotation:
    def __init__(self, d, paired):
        self.d = d
        self.bus = VirtualRFBus()
        store = FirmwareStore()
        self.slots = d != "it32r"

        def device(name, did, **cfg):
            return ProtocolModelNode(
                name,
                did,
                store,
                **dict(
                    dict(
                        key_enabled=paired, anti_replay=self.slots, channel=6, rf_id=35
                    ),
                    **cfg,
                ),
            )

        self.masters = [
            device(
                f"master-{i}", d, wireless_mode="TX", tx_id=(i + 1 if self.slots else 0)
            )
            for i in (0, 1)
        ]
        for i, n in enumerate(self.masters):
            n.configure(
                {
                    **settings(d),
                    "shoot_mode": "ALL",
                    "selected_groups": ["A", "B"],
                    "groups_state": {
                        "A": dict(mode="M", power="1/8" if i else "1/32"),
                        "B": dict(mode="M" if i else "OFF", power="1/2"),
                    },
                }
            )
        self.units = [
            device("A", "ad200proii_mask", group="A"),
            device("B", "ad200proii_mask", group="B"),
            device("other-channel", "ad200proii_mask", channel=7),
            device("other-id", "ad200proii_mask", rf_id=36),
        ]
        self.paired = paired
        self.active = paired and self.slots

    def send(self, i, event="shutter_fire", **params):
        n = self.masters[i]
        slot = i + 1 if self.slots else 0
        assert (n.channel, n.rf_id, n.tx_id) == (6, 35, slot)
        out = n.perform_action(event, params)
        frames = []
        for b in out["tx_burst"]:
            f = self.bus.broadcast(
                n,
                n.channel,
                b["sync"],
                b["payload"],
                self.units,
                burst_tag=b.get("burst_tag", "single"),
                uc_source=b.get("uc_source", n.exec_mode),
                tx_trace=b.get("trace"),
            )
            assert f["ar_tx_id"] == (slot if self.active else None), (
                self.d,
                event,
                f["ar_tx_id"],
            )
            assert all(v["status"] != "accepted" for v in f["deliveries"][2:]), self.d
            frames.append(b["payload"].hex())
        assert not any(n.flash_count for n in self.units[2:])
        return out["result"], frames

    def manual(self):
        a, b = self.units[:2]
        hits = 0
        for j, i in enumerate((0, 1, 0, 1), 1):
            out, frames = self.send(i)
            hits += i
            assert (a.mode, protocol.format_power(a.power_tenths), a.flash_count) == (
                "M",
                "1/8" if i else "1/32",
                j,
            ), (self.d, frames, a.last_event)
            assert (b.mode, b.flash_count) == ("M" if i else "OFF", hits), (
                self.d,
                frames,
                b.last_event,
            )
            if i:
                assert protocol.format_power(b.power_tenths) == "1/2"
            yield dict(
                device=self.d,
                paired=self.paired,
                slot=i + 1 if self.active else None,
                master=i,
                mode="M",
                level=protocol.encode_power_byte(a.power_tenths),
                b=b.mode,
                flashes=a.flash_count,
                echo="",
                fec="",
                applied="",
            )
        for mode in ("ONE", "APP"):
            if mode == "APP" and self.d not in catalog.APP_SHOOT:
                continue
            self.masters[0].configure({"shoot_mode": mode})
            out, frames = self.send(0, "app_fire" if mode == "APP" else "shutter_fire")
            if self.d == "it32_wz":
                # S sends the modes before preparation in ONE. Only A is
                # active here, so B keeps the previous controller's level.
                assert frames == ["a90ab101", "a90bb101", "a950b300", "a90abc32",
                                  "a950b402", "d5190000"], frames
                assert protocol.format_power(a.power_tenths) == "1/32"
                assert protocol.format_power(b.power_tenths) == "1/2"
                assert a.flash_count == 5
            else:
                assert set(frames) == {"d5190000"}
                assert protocol.format_power(a.power_tenths) == "1/8"
            assert b.flash_count == hits + 1, (self.d, frames, b.last_event)
            hits += 1

    def ttl(self):
        native = self.d in catalog.X5
        if native:
            for i, g in enumerate("AB"):
                lamp = ProtocolModelNode(
                    g,
                    "it32",
                    FirmwareStore(),
                    mode="TTL",
                    group=g,
                    channel=6,
                    rf_id=35,
                    key_enabled=self.paired,
                    anti_replay=self.slots,
                )
                lamp.configure({"local_fec": 0.7})
                self.units[i] = lamp
        a, b = self.units[:2]
        for i, n in enumerate(self.masters):
            n.configure(
                {
                    "shoot_mode": "ALL",
                    "ttl_protocol": "linear",
                    "groups_state": {
                        "A": dict(mode="TTL", ttl_comp=-1 if i else 2),
                        "B": dict(mode="TTL", ttl_comp=1 if i else -2),
                    },
                }
            )
        counts = [a.flash_count, b.flash_count]
        for j, i in enumerate((0, 1, 0, 1), 1):
            if native:
                _, sync = self.send(i, "sync_all_groups")
                assert sum(f[4:6] == "e6" for f in sync) >= 2
            out, frames = self.send(i, e5={"A": 152, "B": 144})
            assert not any(f[4:6] in ("e6", "d2") for f in frames)
            for idx, (g, lamp, level) in enumerate((("A", a, 152), ("B", b, 144))):
                sample = lamp.last_measurement
                fec = (-1 if i else 2) * (-1 if idx else 1)
                assert lamp.flash_count == counts[idx] + j and sample, (
                    self.d,
                    g,
                    frames,
                    lamp.last_event,
                )
                assert (
                    sample["value"],
                    sample["display_fec"],
                    sample["applied_fec"],
                ) == (level, fec if native else 0, 0), (self.d, sample)
                assert sample["display_source"] == ("E6" if native else "local")
                assert out["exposure"][g]["display_fec"] == str(fec)
                assert out["exposure"][g]["applied_fec"] == "0"
                if native:
                    assert lamp.local_fec == 0.7 and not lamp.meter.last
                assert self.masters[i].meter.last[g].command.linear_byte() == level
            yield dict(
                device=self.d,
                paired=self.paired,
                slot=i + 1 if self.active else None,
                master=i,
                mode="TTL",
                level=a.last_measurement["value"],
                b=b.mode,
                flashes=a.flash_count,
                echo=a.last_measurement["display_source"],
                fec=a.last_measurement["display_fec"],
                applied=0,
            )
        for n in self.masters:
            assert len(act(n, "tcm_convert")["converted"]) == 2
            n.configure({"key_enabled": False})
            assert not n.is_anti_replay_active()
            assert (n.channel, n.rf_id) == (6, 35)


def rows(d):
    for paired in (False, True):
        r = Rotation(d, paired)
        yield from r.manual()
        yield from r.ttl()


def controller_settings(d):
    """Exercise the lighting fields in isolation from controller identity."""
    slots = d != "it32r"
    for slot in range(4 if slots else 1):
        options = {"tx_id": str(slot)} if slots else {}
        n = transmit(
            d,
            channel=17,
            rf_id=42,
            key_enabled=True,
            anti_replay=slots,
            options=options,
            selected_groups=["A", "B", "C"],
            groups_state={
                "A": dict(mode="TTL", ttl_comp=-1),
                "B": dict(mode="M", power="1/1024"),
                "C": dict(mode="OFF"),
            },
        )

        def check():
            assert (n.channel, n.rf_id, n.tx_id) == (17, 42, slot), d
            assert n.options.get("tx_id") == options.get("tx_id")
            assert n.radio_state()["effective"]["tx_id"] == (slot if slots else None)
            assert n.groups_state["A"]["mode"] == "TTL"
            assert n.groups_state["A"]["ttl_comp"] == -1
            assert n.groups_state["B"]["mode"] == "M"
            assert n.groups_state["C"]["mode"] == "OFF"

        check()
        # Same sparse option update used by the minimum-power picker.
        n.configure(
            {
                "options": feature_config.map_unified_options(
                    n._device_info, {"min_power": "stock"}
                )
            }
        )
        check()
        # A stock build with a 1/128 floor cannot select 1/256. Check
        # the failed edit, then re-enable LOW before narrowing its range.
        if d in catalog.AVR | catalog.COMPACT | {"v860iin_g3", "x1tf", "x1to"}:
            assert n.groups_state["B"]["power"] == "1/128", d
            try:
                frames(n, "set_power_bounds", min_power="1/256", max_power="1/1")
            except ValueError as exc:
                assert "功率范围" in str(exc), (d, exc)
            else:
                raise AssertionError((d, "accepted 1/256 below the stock floor"))
            assert n.groups_state["B"]["power"] == "1/128", d
            check()
            n.configure({
                "options": feature_config.map_unified_options(
                    n._device_info, {"min_power": "1024"}
                ),
                "groups_state": {"B": dict(mode="M", power="1/1024")},
            })
            assert n.groups_state["B"]["power"] == "1/1024", d
            check()
        assert not frames(n, "set_power_bounds", min_power="1/256", max_power="1/1")
        assert n.groups_state["B"]["power"] == "1/256"
        check()
        for mode in catalog.shoot_modes(d):
            n.configure({"shoot_mode": mode})
            check()
        n.configure({"shoot_mode": "ALL"})
        for protocol_name in ("linear", "standard", "linear"):
            n.configure({"ttl_protocol": protocol_name})
            check()
            packets = frames(n, "shutter_fire", meter_ev={"A": -4})
            active = any(p[4:6] == "e5" for p in packets)
            assert active == (protocol_name == "linear"), (d, protocol_name, packets)
            assert "a90bbc50" in packets and "a90cbcff" in packets, (d, packets)
        # Replay only the supported light fields. Native EEPROM and panel
        # operations are verified separately by the board-specific suites.
        saved = list(n.build_caps["preset_slots"])
        for i in saved:
            scene = {
                "A": dict(mode="TTL", ttl_comp=-1),
                "B": dict(mode="M", power=f"1/{2**i}"),
                "C": dict(mode="OFF"),
            }
            n.configure({"groups_state": scene})
            check()
            assert n.groups_state["B"]["power"] == scene["B"]["power"]
        assert not frames(n, "power_cycle")
        check()
        assert not n.meter.last
        yield dict(
            device=d,
            slot=slot if slots else None,
            channel=n.channel,
            wireless_id=n.rf_id,
            shoot_modes="/".join(catalog.shoot_modes(d)),
            lighting_edits=len(saved),
            protocol=n.ttl_protocol,
        )


class Tests(unittest.TestCase):
    def test_slot_preservation(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                self.assertEqual(
                    len(list(controller_settings(d))), 1 if d == "it32r" else 4
                )

    def test_joint_reboot_and_role_change(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                r = Rotation(d, True)
                a, b = r.units[:2]
                for i in (0, 1):
                    r.send(i)
                self.assertEqual((a.flash_count, b.flash_count), (2, 1))
                for n in r.masters:
                    if r.active:
                        self.assertGreater(n.ar_ctr, 0)
                        prior = n.ar_epoch
                    if d in catalog.DUAL:
                        n.configure({"wireless_mode": "RX"})
                        self.assertEqual(n.ar_ctr, 0)
                    act(n, "power_cycle")
                    if d in catalog.DUAL:
                        n.configure({"wireless_mode": "TX"})
                    if r.active:
                        self.assertEqual(n.ar_epoch, prior + 1)
                        self.assertEqual(n.snapshot()["ar_flash_writes"], 1)
                for lamp in (a, b):
                    act(lamp, "power_cycle")
                for i in (0, 1):
                    r.send(i)
                self.assertEqual((a.flash_count, b.flash_count), (4, 2))

    def test_echo_scope(self):
        for d in sorted(catalog.X5):
            n = transmit(
                d,
                ttl_protocol="linear",
                selected_groups=["A"],
                groups_state={"A": {"mode": "TTL"}},
            )
            lamp = ProtocolModelNode("light", d, FirmwareStore(), mode="TTL", group="A")

            def send(raw, owner="one"):
                return lamp.on_rf_receive(
                    dict(
                        payload_hex=raw,
                        seq=0,
                        tx_label=owner,
                        sync_hex="",
                        decoded=protocol.decode_frame(raw),
                    )
                )

            lamp.configure({"local_fec": 0.7})
            for raw in range(256):
                result = send(f"a90ae6{raw:02x}")
                self.assertEqual(result["effect"] == "display", 160 <= raw <= 178)
            for step in range(-9, 10):
                value = round(step / 3, 1)
                packets = frames(n, "set_group_ev", group="A", ev=value)
                self.assertEqual(packets, ["a90ab100", f"a90ae6{169 + step:02x}"])
                for raw in packets:
                    send(raw)
                snap = lamp.snapshot()
                self.assertEqual(
                    (snap["ttl_comp"], snap["local_fec"], snap["fec_echo"]),
                    (value, 0.7, "E6"),
                )
                self.assertFalse(lamp.rx_window.sample)
                self.assertEqual(lamp.flash_count, 0)
            for raw in ("a950e6a1", "a90be6a1", "a90ad228"):
                self.assertEqual(send(raw)["effect"], "none")
                self.assertEqual(lamp.snapshot()["ttl_comp"], 3)
            for change in (
                {"local_fec": 0},
                {"channel": 2},
                {"rf_id": 2},
                {"group": "B"},
                {"mode": "M"},
                {"ttl_receive": "standard"},
            ):
                send("a90ae6a0")
                self.assertIsNotNone(lamp.rx_echo)
                lamp.configure(change)
                self.assertIsNone(lamp.rx_echo)
                if change.get("ttl_receive") or change.get("mode"):
                    self.assertEqual(send("a90ae6a1")["effect"], "none")
                lamp.configure({"ttl_receive": "auto", "mode": "TTL", "group": "A"})
            for raw in ("a90abcff", "a90ab101", "a950b102", "a950b300"):
                send("a90ab100")
                send("a90ae6a0")
                self.assertIsNotNone(lamp.rx_echo)
                send(raw, "two" if raw.endswith("b300") else "one")
                self.assertIsNone(lamp.rx_echo)
            for action in ("set_group_power", "all_power_step"):
                ctrl = (
                    dict(group="A", ttl_delta=-1)
                    if action.startswith("set")
                    else dict(step=-10)
                )
                self.assertTrue(
                    any(f.startswith("a90ae6") for f in frames(n, action, **ctrl))
                )
            n.configure({"ttl_protocol": "standard"})
            self.assertFalse(
                any(
                    f.startswith("a90ae6")
                    for f in frames(n, "set_group_ev", group="A", ev=-1)
                )
            )

    def test_all_versions(self):
        for d in sorted(catalog.TX):
            with self.subTest(device=d):
                self.assertEqual(len(list(rows(d))), 16)


if __name__ == "__main__":
    unittest.main()
