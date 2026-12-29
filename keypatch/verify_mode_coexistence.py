"""Replay the reserved A9 properties on original and pre-link receivers.

By default this runs on the hash-checked factory inputs. Add a checked
historical manifest and image tree with --previous to replay that release
too. No host firmware file or physical radio is modified.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from itertools import product
from pathlib import Path
import unittest

from unicorn import UC_HOOK_MEM_WRITE

import antireplay
import feature_catalog as catalog
import mode_link as link
import verify_dual_manual as pack
import verify_manual_receive as ingress
from devices import load
from verify_hss import _original

RECEIVERS = catalog.RX | catalog.MANUAL


def old_images(root):
    manifest = json.loads((root / "manifest.json").read_text())
    records = {row["id"]: row for row in manifest["targets"]}
    if (
        len(records) != manifest["count"]
        or len(records) != len(manifest["targets"])
        or not RECEIVERS.issubset(records)
    ):
        raise ValueError("Incomplete historical receiver manifest")
    for name in sorted(RECEIVERS):
        row = records[name]
        file = (root / row["path"]).resolve()
        if not file.is_relative_to(root.resolve()):
            raise ValueError("Invalid image path")
        image = file.read_bytes()
        if (
            len(image) != row["size"]
            or sha256(image).hexdigest() != row["sha256"]
            or row["input_sha256"] != load(name).DEVICE["sha256"]
        ):
            raise ValueError(f"{name}: historical target mismatch")
        yield name, image


def routes(model, data):
    if model == "p2400":
        board = pack.Pack(data)
        yield ingress.Path(model, pack.RX, board.u, pack.POWER[0])
    else:
        yield from ingress.paths(model, data)


def replay(route, cases):
    # Several radios update a generic "activity" timer on every A9.
    # Compare the complete non-stack write trace against an unassigned
    # adjacent property on this same receiver, including relay RAM and
    # the two energy banks of P2400. Peripheral access is unmapped.
    cpu = route.cpu
    writes = []
    if route.device in ingress.AVR:

        class Ram(bytearray):
            def __setitem__(self, pos, value):
                if isinstance(pos, slice) or pos < len(self) - 96:
                    writes.append((pos, value))
                return super().__setitem__(pos, value)

        cpu.sram = Ram(cpu.sram)
    else:

        def record(_, kind, addr, width, value, context):
            if not 0x20003F80 <= addr < 0x20004000:
                writes.append((addr, width, value))

        cpu.hook_add(UC_HOOK_MEM_WRITE, record)

    def event(key, value):
        writes.clear()
        route.send(0x50, key, value)
        return tuple(writes)

    event(link.FIRST - 1, 0)  # initialize one-shot activity markers
    before = route.read(route.power)
    for key, value in cases:
        reference = event(link.FIRST - 1, value)
        actual = event(key, value)
        if actual != reference or route.read(route.power) != before:
            raise AssertionError((route.device, hex(route.entry), key, value, actual, reference))


def verify(images, exhaustive=False):
    master = antireplay.derive_master_key_128(0xD789, salt=link.DOMAIN)
    cases = [
        (p[2], p[3])
        for goal in range(3)
        for p in link.encode(master, 18, 5, goal, 777, 1 + goal, 0)
    ]
    cases.extend(
        product(
            range(link.FIRST, link.FIRST + link.LENGTH),
            range(256) if exhaustive else (0, 1, 0x50, 0xA9, 0xD5, 0xFE, 0xFF),
        )
    )
    count = 0
    covered = set()
    for name, data in images:
        for route in routes(name, data):
            replay(route, cases)
            count += 1
            covered.add(name)
    if covered != RECEIVERS:
        raise AssertionError(RECEIVERS - covered)
    print(
        f"Coexistence: {len(covered)} receivers, {count} A9 paths, {len(cases) * count} fragments"
    )


class Compatibility(unittest.TestCase):
    def test_factory_receivers(self):
        verify((d, _original(d)) for d in sorted(RECEIVERS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--exhaustive", action="store_true")
    args, remaining = parser.parse_known_args()
    if args.previous or args.exhaustive:
        if remaining:
            parser.error("Unexpected options for full replay")
        verify(((d, _original(d)) for d in sorted(RECEIVERS)), args.exhaustive)
        if args.previous:
            verify(old_images(args.previous), args.exhaustive)
    else:
        unittest.main()
