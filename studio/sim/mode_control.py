"""Offline model of the sender menu and the receiver's local radio task."""
from __future__ import annotations

import zlib

import antireplay
import exposure
import mode_link as link

from . import protocol


ACTIONS = ("set_mode_link", "set_pairing_mode")
EDITS = ("toggle_key", "long_press_wheel", "touch_key_mode", "set_anti_replay", "toggle_anti_replay")
CARRIERS = ("mode_link_off", "mode_link_key", "mode_link_ar")


class Endpoint:
    def __init__(self, node):
        self.key = antireplay.derive_master_key_128(node.key, salt=link.DOMAIN)
        # Stand-in for a board identifier in the virtual studio. This is
        # only a sequence namespace. It never selects or authorizes a lamp.
        self.source = zlib.crc32(node.node_id.encode()) & 0xFFFF
        self.sequence = 0
        self.decoder = link.Decoder()
        self.writes = 0
        self.clock_offset = 0

    def burst(self, node):
        if not (node.mode_link and node.firmware_mode == "patched" and node.powered
                and not node.standby and node.wireless_mode == "TX"
                and node.build_caps["radio"].get("mode_link_tx")):
            return []
        target = link.mode(node.key_enabled, node.is_anti_replay_active())
        self.sequence += 1
        batch = link.encode(self.key, node.channel, node.rf_id, target, self.source,
                            self.sequence, node.tx_id)
        profiles = [link.KEY, link.OFF]
        if node.build_caps["radio"]["ar_selectable"]:
            # After a power loss an RX retires the remainder of its last
            # persisted epoch. Reserve a fresh epoch before the AR burst.
            if node._ar_tx.seq:
                node._ar_tx.reboot()
            profiles.insert(0, link.AR)
        frames = []
        for profile in profiles:
            sync = (protocol.encode_public_sync(node.rf_id) if profile == link.OFF
                    else protocol.encode_private_sync(node.key, node.rf_id))
            # An AR receiver beyond its window may need two consecutive
            # authenticated frames to reacquire. Repeating the first byte
            # restarts assembly and never repeats the completed operation.
            packets = (batch[0], *batch) if profile == link.AR else batch
            frames.extend(dict(sync=sync, payload=p, burst_tag=CARRIERS[profile],
                               uc_source="protocol_model") for p in packets)
        node.tx_count += len(frames)
        return frames

    def receive(self, node, raw, now):
        if not (node.firmware_mode == "patched" and node.build_caps["radio"].get("mode_link_rx")
                and node.wireless_mode == "RX" and node.powered and not node.standby):
            return
        request = self.decoder.feed(raw, self.key, node.channel, node.rf_id, now)
        if request is not None:
            self.clock_offset = now - exposure.tick()
            self.service(node, now)

    def service(self, node, now=None):
        if not self.decoder.pending:
            return
        if now is None:
            now = (exposure.tick() + self.clock_offset) & 0xFFFFFFFF
        if not node.powered or node.standby or node.wireless_mode != "RX":
            self.decoder.cancel()
            return
        measurement, multi = node.rx_window, node.rx_multi
        busy = (not node.head_ready or node.protected or node.contact_down or node.meter.pending is not None
                or (measurement.started is not None and not measurement.consumed
                    and not measurement.cancelled
                    and ((now - measurement.started) & 0xFFFFFFFF) <= exposure.MAX_PREPARATION_MS)
                or (multi.armed and ((now - multi.started) & 0xFFFFFFFF) <= exposure.MAX_PREPARATION_MS))
        request = self.decoder.take(now, busy=busy)
        if request is None:
            return
        if request.target == link.AR and not node.build_caps["radio"]["ar_selectable"]:
            return
        if request.target == link.mode(node.key_enabled, node.is_anti_replay_active()):
            return
        previous = node._radio_choices()
        try:
            node.configure(link.edit(request.target))
            if link.mode(node.key_enabled, node.is_anti_replay_active()) != request.target:
                raise ValueError("无线设置未生效")
        except (ValueError, OSError, RuntimeError):
            node._install_radio(previous)
            node.refresh_sync()
            return
        self.writes += 1


def commit(node, action, params):
    if action not in node.supported_actions():
        raise ValueError("当前角色或构建没有此无线设置")
    if action == "set_mode_link":
        enabled = params.get("enabled")
        if type(enabled) is not bool:
            raise ValueError("模式联动开关须为布尔值")
        previous = node.mode_link
        node.configure({"mode_link": enabled})
        changed = previous != node.mode_link
        return {"result": {"action": action, "changed": changed, "mode_link": node.mode_link},
                "tx_burst": node.link.burst(node) if changed else []}
    target = params.get("mode")
    if target not in link.NAMES:
        raise ValueError("请选择 OFF、KEY 或 AR")
    desired = link.NAMES.index(target)
    if desired == link.AR and not node.build_caps["radio"]["ar_selectable"]:
        raise ValueError("当前构建没有抗重放模式")
    before = link.mode(node.key_enabled, node.is_anti_replay_active())
    node.configure(link.edit(desired))
    return {"result": {"action": action, "changed": before != desired, "mode": target},
            "tx_burst": node.link.burst(node)}
