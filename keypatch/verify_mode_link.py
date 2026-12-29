"""Mode requests through VirtualRFBus. No receiver is edited by the broadcaster."""

from itertools import product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import antireplay
import feature_catalog as catalog
import mode_link as link

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.sim.firmware_store import FirmwareStore
from studio.sim.rf_bus import VirtualRFBus
from studio.sim.tier3_model import ProtocolModelNode


def mode(n):
    return link.mode(n.key_enabled, n.is_anti_replay_active())


def transmit(bus, tx, receivers, packets, now=10):
    for frame in packets:
        sent = bus.broadcast(tx, tx.channel, frame["sync"], frame["payload"], receivers,
                             burst_tag=frame["burst_tag"], now_ms=now, uc_source=frame["uc_source"])
        for delivery in sent["deliveries"]:
            if delivery["effect"] != "none":
                raise AssertionError((tx.device_id, frame["burst_tag"], delivery))


def select(tx, target):
    return tx.perform_action("set_pairing_mode", {"mode": link.NAMES[target]})["tx_burst"]


def enable(tx, value=True):
    return tx.perform_action("set_mode_link", {"enabled": value})["tx_burst"]


def retained(node):
    return (node.channel, node.rf_id, node.tx_id, node.key, node.group, node.mode, node.power_tenths,
            node.ttl_receive, node.ttl_protocol, node.modeling_lamp, node.led_dim, node.beep_count,
            node.flash_count, node.tx_count, node.wireless_mode, node.muted, node.link.sequence)


class Cases(unittest.TestCase):
    def setUp(self):
        self.store = FirmwareStore()
        self.bus = VirtualRFBus()

    def device(self, name, model, start=link.OFF, **settings):
        return ProtocolModelNode(name, model, self.store, key_enabled=start != link.OFF,
                                 anti_replay=start == link.AR, **settings)

    def test_x3pro_s_id99_keeps_pairing_menu_and_mode_link(self):
        tx = self.device("tx", "x3pros", rf_id=99, options={"mode": "id99", "touch_ui": False})
        rx = self.device("rx", "ad100", rf_id=99)
        self.assertFalse(select(tx, link.AR))
        transmit(self.bus, tx, [rx], enable(tx))
        self.assertEqual(mode(rx), link.AR)
        for target in (link.KEY, link.OFF, link.AR):
            transmit(self.bus, tx, [rx], select(tx, target))
            self.assertEqual(mode(rx), target)
            self.assertEqual(tx.snapshot()["dual_send"], target == link.OFF)

    def test_sender_lifetime_and_no_implicit_transmission(self):
        for model in sorted(catalog.TX):
            with self.subTest(master=model):
                tx = self.device("master", model, wireless_mode="TX")
                self.assertFalse(tx.mode_link)
                self.assertFalse(select(tx, link.KEY))
                self.assertTrue(enable(tx))
                prefs = tx.snapshot()["radio_record"]
                self.assertTrue(prefs["values"]["mode_link"])
                self.assertFalse(tx.perform_action("power_cycle")["tx_burst"])
                self.assertTrue(tx.mode_link)
                tx.configure({"rf_id": 99, "channel": 32})
                tx.configure({"radio_record": prefs})
                if model in catalog.DUAL:
                    tx.configure({"wireless_mode": "RX"})
                    self.assertNotIn("set_mode_link", tx.supported_actions())
                    self.assertFalse(tx.mode_link)
                    with self.assertRaises(ValueError):
                        enable(tx)
                    self.assertFalse(select(tx, link.OFF))
                    tx.configure({"wireless_mode": "TX"})
                    self.assertTrue(tx.mode_link)
                self.assertEqual(tx.link.sequence, 1)
                self.assertFalse(enable(tx, False))
                self.assertFalse(select(tx, link.AR))
                self.assertFalse(tx.perform_action("reset")["tx_burst"])
                self.assertFalse(tx.mode_link)
                old = dict(prefs["values"])
                del old["mode_link"]
                tx.configure({"radio_record": dict(prefs, values=old)})
                self.assertFalse(tx.mode_link)

    def test_neighbors_roles_groups_and_reselect(self):
        tx = self.device("master", "it30pros", link.AR, wireless_mode="TX", channel=18, rf_id=5)
        def lamp(i, group="A", **cfg):
            spec = dict(wireless_mode="RX", channel=18, rf_id=5, group=group)
            return self.device(str(i), "it30proc", **(spec | cfg))

        eligible = [lamp(i, g, start=i % 3) for i, g in enumerate("AABCDEF0123456789")]
        others = [lamp("ch", channel=17), lamp("id", rf_id=6), lamp("off", rf_id=0),
                  lamp("stock", firmware_mode="original"), lamp("pair", key=0x5261),
                  lamp("muted", muted=True), lamp("sleep"), lamp("powered"),
                  lamp("ar-disabled", options={"anti_replay": False})]
        others[-3].standby = True
        others[-2].switch_power(False)
        others += [lamp(role, wireless_mode=role) for role in ("TX", "ONCAM", "OPT_TX", "OPT_RX")]
        others += [self.device("local", "luxmaster", channel=18, rf_id=5)]
        others[-1].configure({"wireless_mode": "ONCAM"})
        for g in ("A", "B"):
            tx.configure({"groups_state": {g: {"mode": "OFF"}}})
        all_nodes = eligible + others
        baseline = [retained(n) for n in all_nodes]
        transmit(self.bus, tx, all_nodes, enable(tx))
        self.assertEqual([mode(n) for n in eligible], [link.AR] * len(eligible))
        self.assertEqual([mode(n) for n in others], [link.OFF] * len(others))
        self.assertEqual([retained(n) for n in all_nodes], baseline)
        for n in eligible:
            self.assertFalse(n.perform_action("power_cycle")["tx_burst"])
            self.assertEqual(mode(n), link.AR)
        others[6].standby = False
        others[7].switch_power(True)
        writes = [n.link.writes for n in eligible]
        transmit(self.bus, tx, all_nodes, select(tx, link.AR))
        self.assertEqual([n.link.writes for n in eligible], writes)
        self.assertEqual([mode(n) for n in others[6:9]], [link.AR, link.AR, link.OFF])

    def test_drops_expiry_brownout_and_final_choice(self):
        tx = self.device("tx", "x3s", wireless_mode="TX")
        n = self.device("rx", "ad100proii")
        enable(tx)
        older, newer = select(tx, link.KEY), select(tx, link.AR)
        # Remove one ordinary fragment, reorder two and inject a late suffix.
        for packets in (newer[:-3] + newer[-2:], newer[:-3] + newer[-3:][::-1]):
            transmit(self.bus, tx, [n], packets)
            self.assertEqual(mode(n), link.OFF)
        transmit(self.bus, tx, [n], newer[:-1], now=200)
        transmit(self.bus, tx, [n], newer[-1:], now=321)
        self.assertEqual(mode(n), link.OFF)
        n.configure({"head_ready": False})
        transmit(self.bus, tx, [n], older)
        transmit(self.bus, tx, [n], newer)
        transmit(self.bus, tx, [n], older)
        self.assertEqual(n.link.writes, 0)
        n.configure({"head_ready": True})
        self.assertEqual((mode(n), n.link.writes), (link.AR, 1))
        n.configure({"head_ready": False})
        transmit(self.bus, tx, [n], select(tx, link.KEY))
        n.head_ready = True
        n.link.service(n, 800)
        self.assertEqual((mode(n), n.link.writes), (link.AR, 1))
        n.configure({"protected": True})
        transmit(self.bus, tx, [n], select(tx, link.OFF))
        n.perform_action("power_cycle")
        n.configure({"protected": False})
        n.link.service(n, 100)
        self.assertEqual(mode(n), link.AR)
        with patch.object(n, "configure", side_effect=OSError("simulated write failure")):
            transmit(self.bus, tx, [n], select(tx, link.OFF))
        self.assertEqual((mode(n), n.link.writes), (link.AR, 1))
        transmit(self.bus, tx, [n], select(tx, link.OFF))
        self.assertEqual((mode(n), n.link.writes), (link.OFF, 2))
        self.assertTrue(n.anti_replay)
        transmit(self.bus, tx, [n], select(tx, link.KEY))
        self.assertFalse(n.anti_replay)

    def test_both_transmitters_and_address_bound_payload(self):
        for ch, ident in product((1, 32), (0, 1, 99)):
            address = dict(channel=ch, rf_id=ident)
            a = self.device("a", "x3pro", link.OFF, wireless_mode="TX", **address)
            b = self.device("b", "x1tc", link.KEY, wireless_mode="TX", tx_id=2, **address)
            rx = self.device("rx", "p2400", link.AR, **address)
            targets = [a, b, rx]
            for master in (a, b):
                transmit(self.bus, master, targets, enable(master))
                self.assertEqual(mode(rx), mode(master))
            for master, goal in ((b, link.AR), (a, link.KEY), (b, link.OFF)):
                transmit(self.bus, master, targets, select(master, goal))
                self.assertEqual(mode(rx), goal)
            self.assertEqual((mode(a), mode(b)), (link.KEY, link.OFF))
            self.assertFalse(rx.flash_count or rx.beep_count or rx.tx_count)
            key = antireplay.derive_master_key_128(a.key, salt=link.DOMAIN)
            frames = link.encode(key, ch, ident, link.AR, 123, 1, 2)
            for wrong in ((ch, (ident+1)%100), (33-ch, ident)):
                decoder = link.Decoder()
                for packet in frames:
                    self.assertIsNone(decoder.feed(packet, key, *wrong, 1))
                self.assertIsNone(decoder.pending)

    def test_registry_matrix(self):
        """Each sender broadcasts to three real model instances per RX target."""
        totals = [0, 0]
        for j, model in enumerate(sorted(catalog.TX)):
            tx = self.device("tx", model, j % 3, wireless_mode="TX")
            receivers = [(self.device(f"r_{name}_{initial}", name, initial), initial)
                         for name, initial in product(sorted(catalog.RX | catalog.MANUAL), range(3))]
            nodes = [n for n, _ in receivers]
            enable(tx)
            for target in (link.KEY, link.OFF, link.AR):
                before = []
                for n, initial in receivers:
                    if mode(n) != initial:
                        n.configure(link.edit(initial))
                    before.append((retained(n), n.link.writes))
                transmit(self.bus, tx, nodes, select(tx, target))
                for (n, initial), (unchanged, writes) in zip(receivers, before, strict=True):
                    description = (model, n.device_id, initial, target)
                    self.assertEqual(mode(n), target, description)
                    self.assertEqual(retained(n), unchanged, description)
                    self.assertEqual(n.link.writes - writes, int(initial != target), description)
                    totals[int(initial != target)] += 1
        pairs = len(catalog.TX) * len(catalog.RX | catalog.MANUAL)
        self.assertEqual(totals, [3 * pairs, 6 * pairs])
        print(f"Mode link model: {pairs} ordered pairs, {totals[1]} changes, {totals[0]} repeats")


if __name__ == "__main__":
    unittest.main(verbosity=2)
