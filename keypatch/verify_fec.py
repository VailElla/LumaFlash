"""The iT32 host's display channel is independent of local FEC and TTL energy."""

import unittest

import verify_it32_panel as it
import verify_it32_wz as wz
from verify_it32_panel import F, R, get, put

BODIES = ["it32", "it32r", "it32_wz"]


class Echo:
    def __init__(self, d, g=10, auto=True, image=None):
        r = d == "it32r"
        if d == "it32_wz":
            q = wz.cold(wz.Board(image))
            self.display = wz.panel.STATE + 40
            self.service = wz.ENTRIES["wz_service"]
            self.handler = F + 0x26990
            put(q.u, wz.panel.STATE + 1, 10 if auto else 6)
        else:
            q = it.cold(it.Board(d, image if image else it.pair(d)[1]))
            self.display = 0x2001FD90 if r else 0x1000FA28
            self.service = it.MODULES[d][0]["it_service"] if r else F + 0x8D8EC
            self.handler = F + (0x26900 if r else 0x268FC)
            if not r:
                q.stub(F + 0x533E0, lambda *_: 0)
            put(q.u, 0x1000FC00 if r else 0x1000FA4C, int(auto) ^ r)
        self.u = u = q.u
        self.q = q
        self.local = R + 0xB2C + 2 * r
        for a, v in (
            (0xAF9, 0),
            (0x828, 4),
            (0xB2C, 8),
            (0x82A, g),
            (0x843, 1),
            (0xA4, 4),
            (0xB87, 2),
        ):
            put(u, R + a + (2 * r if a >= 0xAF9 else 0), v)
        put(u, R + dict(it32=0xBE3, it32r=0xBE7, it32_wz=0xBE4)[d], 2)
        put(u, 0x1000FF48, 117)

    def send(self, *args):
        self.q.call(self.handler, *args)

    def poll(self):
        self.q.call(self.service)
        if get(self.u, self.display):
            return get(self.u, self.display + 1)
        return None


def transmit(d, image, thirds):
    value = -2 * thirds & 255
    if d == "it32_wz":
        q = wz.cold(wz.Board(image))
        f = wz.tx(q)
        u = q.u
        put(u, R + 0xB27, 0 if value else 2)
        for t in [200, 201, 235, 255, 330, 340]:
            put(u, R + 0x1110, t, 4)
            if t == 201:
                put(u, R + 0xB27, value)
            q.call(wz.ENTRIES["wz_service"])
        return bytes(f)
    return it.send_compensation(it.cold(it.Board(d, image)), after=value)


def checks(images):
    lamps = {d: Echo(d, image=im) for d, im in images.items()}
    for d, image in images.items():
        for thirds in range(-9, 10):
            raw = transmit(d, image, thirds)
            mode = bytes.fromhex("7fa90ab100353b")
            frame = bytes([127, 169, 10, 230, 169 + thirds, 53, 59])
            assert raw == (mode + frame) * 2, (d, thirds, raw.hex())
            for rx, unit in lamps.items():
                for offset in range(0, len(raw), 7):
                    unit.send(*raw[offset + 2 : offset + 5])
                display = unit.poll()
                assert display == (-2 * thirds & 255), (d, rx, thirds, display)
                assert get(unit.u, unit.local) == 8 and get(unit.u, 0x1000FF48) == 117
                yield d, rx, thirds, frame[4], display


class Compensation(unittest.TestCase):
    def test_pairs(self):
        from verify_panel_ui import _image

        self.assertEqual(len(list(checks({d: _image(d) for d in BODIES}))), 171)

    def test_priority(self):
        for d in BODIES:
            with self.subTest(device=d):
                q = Echo(d)
                q.send(10, 230, 173)
                put(q.u, q.local, 4)
                self.assertIsNone(q.poll())
                q.send(10, 230, 178)
                self.assertEqual(q.poll(), 238)
                q.send(10, 230, 173)
                put(q.u, q.local, 6)
                self.assertIsNone(q.poll())
                self.assertEqual(get(q.u, q.local), 6)
                for key, value in ((0xB1, 1), (0xBC, 255)):
                    q.send(10, 0xB1, 0)
                    q.send(10, 230, 173)
                    q.send(11, key, value)
                    self.assertEqual(q.poll(), 248)
                    q.send(10, 230, 178)
                    q.send(10, key, value)
                    self.assertIsNone(q.poll())


if __name__ == "__main__":
    unittest.main()
