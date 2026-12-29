"""Extended address/initial-state combinations on Studio's virtual RF bus.

No firmware, USB transport or proprietary inputs are used here. Native panel
and FIFO regressions are separate. The default sweeps every ordered pair.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]

import feature_catalog as catalog
import mode_link as link
from verify_mode_link import Cases, enable, mode, retained, select, transmit
from studio.sim.rf_bus import VirtualRFBus

GROUPS = "ABCDEF0123456789"
ADDRESS = tuple(product((1, 32), (0, 1, 99)))
ALL_RX = sorted(catalog.RX | catalog.MANUAL)


def exercise(job):
    channel, ident, master_mode = job
    result = Counter()
    suite = Cases()
    suite.setUp()
    suite.bus = VirtualRFBus(50)
    for index, model in enumerate(sorted(catalog.TX)):
        group_shift = index + master_mode + ident + channel
        address = dict(channel=channel, rf_id=ident, key=0xD789)
        tx = suite.device(
            "control", model, master_mode, tx_id=index % 4, wireless_mode="TX", **address
        )
        # The switch is off until explicitly set, even in a protected initial state.
        suite.assertFalse(select(tx, master_mode))
        suite.assertTrue(enable(tx))  # these listeners were asleep for the first broadcast
        nodes = []
        cases = []
        radio = {"wireless_mode": "RX", **address}
        for i, d in enumerate(ALL_RX):
            group = GROUPS[(i + group_shift) % len(GROUPS)]
            for label, settings in (
                ("matched", {}),
                ("profile", {"key": 0x5261}),
                ("channel", {"channel": 33 - channel}),
                ("id", {"rf_id": (ident + 1) % 100}),
            ):
                starts = range(3) if label in ("matched", "profile") else [(index + i) % 3]
                for initial in starts:
                    name = f"{d}-{label}-{initial}"
                    rx = suite.device(name, d, initial, group=group, **(radio | settings))
                    nodes.append(rx)
                    cases.append((rx, label, initial))
        for target in (link.OFF, link.KEY, link.AR):
            # Restore each initial mode without manufacturing an air event.
            tx.configure(link.edit(master_mode))
            suite.assertEqual(mode(tx), master_mode)
            baseline = []
            for rx, label, initial in cases:
                if mode(rx) != initial:
                    rx.configure(link.edit(initial))
                baseline.append((retained(rx), rx.link.writes))
            transmit(suite.bus, tx, nodes, select(tx, target))
            for (rx, label, initial), (before, writes) in zip(cases, baseline, strict=True):
                wanted = target if label == "matched" else initial
                case = (job, model, rx.device_id, initial, target, label)
                suite.assertEqual(mode(rx), wanted, case)
                suite.assertEqual(retained(rx), before, case)
                suite.assertEqual(rx.link.writes - writes, int(initial != wanted), case)
                if label == "matched":
                    result["repeated" if initial == wanted else "changed"] += 1
                else:
                    result[label] += 1
        for node in (tx, *nodes):
            node.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 19), default=3)
    args = parser.parse_args()
    jobs = [(c, i, m) for c, i in ADDRESS for m in range(3)]
    totals = Counter()
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for spec, counts in zip(jobs, pool.map(exercise, jobs), strict=True):
            print(spec, dict(counts), flush=True)
            totals.update(counts)
    pairs = len(catalog.TX) * len(ALL_RX) * len(jobs)
    expected = Counter(
        changed=pairs * 6, repeated=pairs * 3, profile=pairs * 9, channel=pairs * 3, id=pairs * 3
    )
    if totals != expected:
        raise AssertionError((totals, expected))
    print("Validated", sum(totals.values()), "cases", dict(totals))


if __name__ == "__main__":
    main()
