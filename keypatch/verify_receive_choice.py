"""Switch receive scales on the running firmware without resetting it between shots."""

import unittest
from collections import Counter

import common
import feature_catalog as catalog
import verify_direct_ev as ev
import verify_hss as h
from families import (
    ad600_receive,
    avr_controls,
    cm4_proii,
    compact_preferences,
    g3_panel,
    it30pro_gr_hooks,
    it32_wz_panel,
    lux_receiver,
    proii_rx,
    segment_panel,
    speedlite_menu,
    strobe_segment,
)


def choice(d, gr):
    """RX selector and the two flag values. Keep unrelated bits fixed."""
    m = ev.load(d)
    if d in catalog.G1_RELAY:
        from families import avr_mode
        return avr_mode.RELAY_RX, 0, avr_mode.STANDARD
    if d in catalog.RELAY:
        from families import mode_relay
        return m.SPEC.flag_addr+1, 0, 1 if d in {"xr", "xrs"} else mode_relay.STANDARD
    if d in catalog.AVR:
        return avr_controls.settings(m.SPEC), 0, 2
    if d == "ad600":
        return ad600_receive.STATE, 0, 2
    if d == "v860iin_g3":
        return g3_panel.RAM, 0, 2
    if d in catalog.COMPACT:
        return segment_panel.RAM, 0, 2
    if d in catalog.DOT:
        return m.SPEC["settings_base"] + speedlite_menu.FLAG, 0, 2
    if d in catalog.IT30:
        return it30pro_gr_hooks.preference_address(gr), 0, 16
    if d in catalog.V480:
        return m.SPEC.ext_sl.ext_sram + compact_preferences.RX, 0, 1
    if d in catalog.V100:
        return 0x1000FE88, 3, 2
    if d == "it32":
        return 0x1000FA4C, 1, 0
    if d == "it32r":
        return 0x1000FC00, 0, 1
    if d == "it32_wz":
        return it32_wz_panel.STATE + 1, 10, 6
    if d == "luxmaster":
        return m.SPEC.ext_lm.ext_sram + lux_receiver.PREF, 0, 1
    if d == "ad100proii":
        return m._RX_PREF, 0, 1
    if d in catalog.PRO_II:
        ram = m.RAM_NTTL_STATE if d == "ad200proii_mask" else cm4_proii.EXT_RAM_NTTL
        return ram + proii_rx.OFFSET, 0, proii_rx.STANDARD
    if d in strobe_segment.BOARDS:
        return 0x20000000 + strobe_segment.BOARDS[d].state, 0, 1
    if d in ev._STUDIO:
        return 0x20000036, 0, 1
    raise ValueError(d)


def traces(d, orig, im, *, gr=True):
    """Drive one selector in a live CPU. Collection stops at the
    addressed radio register. Standard B9 must also recover its scale.
    """
    addr, auto, std = choice(d, gr)
    cpus = []
    avr = d in ev.avr_direct.RX
    handlers = (
        ev._avr(d, im, bind=cpus.append)
        if avr
        else ev._thumb(d, orig, im, bind=cpus.append)
    )
    for i, receive in enumerate(handlers):

        def setpref(v):
            if avr:
                cpus[i].sram[addr] = v
            else:
                h._put(cpus[i], addr, v)

        def radio(*payloads):
            for p in payloads:
                result = receive(*bytes.fromhex(p))
            return result

        for high in range(2):
            head = f"50b30{high}"
            hdr = f"50e02{high}"
            direct = (
                (ev.compact_direct._slot(d[-1], high, 156), None)
                if d in catalog.COMPACT
                else (156, 1)
            )
            for finish in ("50b400", "50b402", None):
                setpref(auto)
                current = radio("50c003", head, hdr, "0ab94d", "0ae59c", "0ab973")
                if finish:
                    radio(finish)
                setpref(std)
                standard = radio(head, hdr, "0ab94d", "0ae59c")
                radio("50b402")
                setpref(auto)
                restored = radio(head, "0ab94d")
                expected = (77, None if d in catalog.COMPACT else 3)
                yield dict(
                    device=d,
                    path=i,
                    gr=gr if d in catalog.IT30 | catalog.V100 else None,
                    high=high,
                    finish=finish,
                    current=current,
                    standard=standard,
                    restored=restored,
                    expected=expected,
                    direct=direct,
                    ok=current == direct and standard == restored == expected,
                )


class Choice(unittest.TestCase):
    def test_live_decoder(self):
        coverage = Counter()
        for d in sorted(catalog.RX):
            m = ev.load(d)
            orig = h._original(d)
            for gr in (True, False) if d in catalog.IT30 | catalog.V100 else (None,):
                with self.subTest(model=d, gr=gr):
                    opts = common.normalize_options(
                        m.DEVICE, {"tx_gr_scroll": gr} if gr is not None else {}
                    )
                    im = m.apply(orig, 0xD789, options=opts)[0]
                    for row in traces(d, orig, im, gr=gr):
                        self.assertTrue(row["ok"], row)
                        coverage[d, gr] += 1
        self.assertEqual(len(coverage), 87 + 11)
        self.assertEqual(sum(coverage.values()), (92 + 11) * 2 * 3)


if __name__ == "__main__":
    unittest.main()
