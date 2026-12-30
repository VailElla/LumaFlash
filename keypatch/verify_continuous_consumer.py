"""Replay real menu UART writes at an offline BE v2 notification boundary.

Set LUMAFLASH_BE_TRACE to a JSONL destination to retain the wire, decoded
events and resulting virtual lamp actions. No Bluetooth or USB device is used.
"""
from dataclasses import asdict, dataclass, replace
import json
import os
import unittest

import feature_catalog as catalog
from verify_button_continuous import DIM, HUE, MODE, POWER, SAT, TEMP, Lights
from verify_x3pro_link import Board, Panel, lp, open_lights, uart
from verify_hss import _original
from devices import load


@dataclass(frozen=True)
class Lamp:
    power: bool = False
    level: int = 0
    color: tuple = ("CCT", 5600)


class Receiver:
    """One parser and adjacent-event history per live connection, never per slot."""

    def __init__(self):
        self.connections = {}
        self.bindings = {}
        self.lamps = {}
        self.actions = []

    def connect(self, source, model):
        session = object()
        self.connections[source] = (session, model, uart.X3ProUartParser(), None)
        return session

    def disconnect(self, source):
        self.connections.pop(source, None)

    def bind(self, source, model, slot, lamp):
        self.bindings[source, model, slot] = lamp
        self.lamps[lamp] = Lamp()

    def notify(self, source, session, data):
        active = self.connections.get(source)
        if not active or active[0] is not session:
            return
        _, model, parser, last = active
        for frame in parser.feed(data):
            try:
                e = uart.decode_ext_payload(frame)
            except ValueError:
                continue
            if not isinstance(e, uart.BEContinuousChange) or e.model != model or e == last:
                continue
            last = e
            self.connections[source] = (session, model, parser, last)
            lamp = self.bindings.get((source, model, e.slot))
            if lamp is None:
                continue
            state = self.lamps[lamp]
            if e.changed & 2:
                state = replace(state, level=e.dim)
            if e.changed & 1 or not e.dim:
                state = replace(state, power=bool(e.power and e.dim))
            if e.mode == 1 and e.changed & (4 | 8):
                state = replace(state, color=("CCT", e.cct * 100))
            if e.mode == 2 and e.changed & (8 | 16 | 32):
                state = replace(state, color=("RGB", e.hue, e.sat))
            self.lamps[lamp] = state
            self.actions.append((lamp, e, state))


def button_stream(did):
    device = Lights(did)
    device.bind()

    def send():
        device.tick(1)
        raw = bytes(device.ack)
        device.ack.clear()
        return raw

    for field, count in ((DIM, 100), (DIM, -100), (DIM, 1), (POWER, -1), (TEMP, -38)):
        device.turn(field, count)
        yield send()
    device.turn(MODE)
    device.turn(HUE, 359)
    device.turn(SAT, -68)
    yield send()
    for i in range(251):
        device.turn(POWER, 1 if i % 2 == 0 else -1)
        yield send()


class Consumer(unittest.TestCase):
    def touch_stream(self, did):
        self.spec = next(s for s in lp.SPECS.values() if s.device_dir == did)
        image = load(did).apply(_original(did), 0xD789)[0]
        self.board = Board(self.spec, image)
        q, drain = Panel.touch_uart(self, image)
        self.assertEqual(drain(), b"")
        q.tick()
        q.frame()
        open_lights(q)
        self.assertEqual(drain(), b"")
        q.swipe(40, 460, 400)
        yield drain()
        q.tap(220, 460)
        q.swipe(440, 235, -400)
        yield drain()
        q.tap(400, 92)
        yield drain()
        q.tap(400, 92)
        yield drain()
        q.swipe(240, 350, -200)
        yield drain()
        q.tap(340, 570)
        q.swipe(40, 350, 400)
        q.swipe(440, 480, -272)
        yield drain()
        for _ in range(251):
            q.tap(400, 92)
            yield drain()

    def test_published_vectors_and_binding_boundaries(self):
        receiver = Receiver()
        session = receiver.connect("A", 2)
        on, rgb, off = map(bytes.fromhex, (
            "F0BE0C02020101016438010000640362", "F0BE0C020202010164380267012038E4",
            "F0BE0C0202030100003802670120032B"))
        button = bytes.fromhex("F0BE0C02110101010138010000640300")
        receiver.notify("A", session, on)
        self.assertFalse(receiver.actions)
        receiver.bind("A", 2, 1, "first")
        receiver.notify("A", session, button)
        self.assertFalse(receiver.actions)
        session = receiver.connect("A", 2)
        receiver.notify("A", session, on + rgb + off)
        self.assertEqual([state for _, _, state in receiver.actions], [
            Lamp(True, 100), Lamp(True, 100, ("RGB", 359, 32)), Lamp(False, 0, ("RGB", 359, 32))])
        receiver.bind("B", 0x11, 1, "second")
        receiver.notify("B", receiver.connect("B", 0x11), button)
        self.assertEqual(receiver.lamps["second"], Lamp(True, 1))
        self.assertFalse(receiver.lamps["first"].power)

    def test_six_independent_x3pro_lamps(self):
        for spec in lp.SPECS.values():
            model = spec.ver_code
            receiver = Receiver()
            session = receiver.connect("tx", model)
            b = Board(spec, None)
            for slot in range(1, 7):
                receiver.bind("tx", model, slot, slot)
                b.enqueue(slot - 1, 1, slot * 10, 3)
            b.tick(24)
            receiver.notify("tx", session, bytes(b.wire))
            self.assertEqual(receiver.lamps, {slot: Lamp(True, slot * 10) for slot in range(1, 7)})

    def test_menu_to_bound_lamp(self):
        targets = catalog.X3_PRO | catalog.BUTTON_MODULE
        self.assertEqual(len(targets), 21)
        self.assertEqual(targets, set(uart.CONTINUOUS_MODELS.values()))
        trace = os.environ.get("LUMAFLASH_BE_TRACE")
        log = self.enterContext(open(trace, "w", encoding="utf-8")) if trace else None
        receiver = Receiver()
        completed = set()
        for model, did in uart.CONTINUOUS_MODELS.items():
            with self.subTest(target=did):
                raw = list(self.touch_stream(did) if did in catalog.X3_PRO else button_stream(did))
                self.assertEqual([len(x) for x in raw], [16] * 257)
                # Interleave two identical models, both L1, including a split notification.
                peer = did + "-other"
                for source in (did, peer):
                    receiver.bind(source, model, 1, source)
                    receiver.bind(source, model, 2, source + "-L2")
                a = receiver.connect(did, model)
                b = receiver.connect(peer, model)
                start = len(receiver.actions)
                receiver.notify(peer, b, raw[0][:7])
                receiver.notify(did, a, raw[0])
                receiver.notify(peer, b, raw[0][7:])
                self.assertEqual(len(receiver.actions), start + 2)
                self.assertEqual(receiver.lamps[peer], Lamp(True, 100))
                others = dict(receiver.lamps)
                del others[did]
                receiver.notify(did, a, raw[0])  # immediate duplicate
                receiver.notify(did, a, raw[1][:5])
                self.assertEqual(len(receiver.actions), start + 2)
                receiver.notify(did, a, raw[1][5:] + raw[2] + raw[3])
                receiver.notify(did, a, b"".join(raw[4:]))
                actions = [item for item in receiver.actions[start:] if item[0] == did]
                self.assertEqual([e.seq for _, e, _ in actions], [i % 256 for i in range(1, 258)])
                self.assertEqual([state for _, _, state in actions[:7]], [
                    Lamp(True, 100), Lamp(), Lamp(True, 1), Lamp(False, 1),
                    Lamp(False, 1, ("CCT", 1800)), Lamp(False, 1, ("RGB", 359, 32)),
                    Lamp(True, 1, ("RGB", 359, 32))])
                for i, (wire, (_, event, state)) in enumerate(zip(raw, actions, strict=True)):
                    self.assertEqual(event.encode(), wire)
                    self.assertEqual((event.model, event.slot), (model, 1))
                    if i >= 6:
                        self.assertEqual(state, Lamp(i % 2 == 0, 1, ("RGB", 359, 32)))
                    if log:
                        print(json.dumps(dict(source=did, wire=wire.hex(), event=asdict(event),
                                              lamp=asdict(state))), file=log)
                self.assertEqual({k: v for k, v in receiver.lamps.items() if k != did}, others)
                for split in range(1, 16):
                    count = len(receiver.actions)
                    receiver.notify(did, a, raw[1][:split])
                    receiver.disconnect(did)
                    receiver.notify(did, a, raw[1][split:])
                    stale = a
                    a = receiver.connect(did, model)
                    receiver.notify(did, stale, raw[0])
                    receiver.notify(did, a, raw[1][split:])
                    receiver.notify(did, a, raw[1][:-1] + bytes([raw[1][-1] ^ 1]))
                    self.assertEqual(len(receiver.actions), count)
                    receiver.notify(did, a, raw[1][:split])
                    self.assertEqual(len(receiver.actions), count)
                    receiver.notify(did, a, raw[1][split:] + raw[1])
                    self.assertEqual(len(receiver.actions), count + 1)
                    self.assertFalse(receiver.lamps[did].power)
                completed.add(did)
        if trace:
            self.assertEqual(completed, targets, "A requested trace needs all 21 pinned inputs")


if __name__ == "__main__":
    unittest.main()
