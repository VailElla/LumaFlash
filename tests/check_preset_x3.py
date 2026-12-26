"""Run python tests/check_preset_x3.py -v with Unicorn from requirements-firmware.txt.

Exercise the compiled X3 reader and title renderer on the B06 sample. No
vendor image, flash driver hooks, slot load or slot save are involved.
"""

from __future__ import annotations

import binascii
import json
import struct
import sys
import unittest
from pathlib import Path

from unicorn import (
    UC_ARCH_ARM,
    UC_MODE_MCLASS,
    UC_MODE_THUMB,
    UC_PROT_EXEC,
    UC_PROT_READ,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "keypatch"))
import x3_preset as abi
from families import x3_scene_code as reader

RAM = 0x20000000
STOP = abi.PRESET_INJ_BASE


class X3ReadOnly(unittest.TestCase):
    def setUp(self):
        case = json.loads((HERE / "vectors/preset_preview.json").read_text(encoding="utf-8"))[
            "four_to_four"
        ]
        self.record = bytes.fromhex(case["source"]["x3_record"])
        self.slot = case["source"]["slot"] - 1
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        self.uc.mem_map(STOP, abi.PRESET_INJ_SIZE)
        self.uc.mem_write(reader.START, reader.CODE)
        self.uc.mem_protect(STOP, abi.PRESET_INJ_SIZE, UC_PROT_READ | UC_PROT_EXEC)
        self.uc.mem_map(abi.PRESET_SECTOR_A, 0x1000)
        self.uc.mem_map(RAM, 0x1000)

    def call(self, name, arg=0, other=0):
        self.uc.reg_write(UC_ARM_REG_R0, arg)
        self.uc.reg_write(UC_ARM_REG_R1, other)
        self.uc.reg_write(UC_ARM_REG_SP, RAM + 0x1000)
        self.uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.uc.emu_start(reader.ENTRIES[name] | 1, STOP, count=150000)
        self.assertEqual(self.uc.reg_read(UC_ARM_REG_PC), STOP, name)
        return self.uc.reg_read(UC_ARM_REG_R0)

    def page(self, generation):
        body = bytearray(abi.PRESET_RECORD_SIZE * abi.PRESET_SLOTS)
        start = self.slot * abi.PRESET_RECORD_SIZE
        body[start : start + abi.PRESET_RECORD_SIZE] = self.record
        body += struct.pack("<IIBB", 0x34525350, generation, 1 << self.slot, self.slot)
        body += struct.pack("<HI", binascii.crc_hqx(body, 0xFFFF), 0x5AA55A5A)
        self.assertEqual(len(body), abi.PRESET_PAGE_SIZE)
        return bytes(body)

    def test_preview_preserves_off_and_numeric_groups(self):
        self.uc.mem_write(abi.PRESET_SECTOR_A, self.page(7))
        self.uc.mem_protect(abi.PRESET_SECTOR_A, 0x1000, UC_PROT_READ)
        address = abi.PRESET_SECTOR_A + self.slot * abi.PRESET_RECORD_SIZE
        crc = self.call("preset_crc16", address + 8, len(self.record) - 8)
        self.assertEqual(crc, int.from_bytes(self.record[6:8], "little"))
        self.uc.mem_write(RAM, b"P4" + b"?" * 14)
        self.call("preset_title", address, RAM)
        self.assertEqual(self.uc.mem_read(RAM, 16), b"P4\nABF\n13\0" + b"?" * 6)

    def test_interrupted_or_corrupt_page_cannot_replace_last_preview(self):
        older, newer = self.page(7), self.page(8)
        self.uc.mem_write(abi.PRESET_SECTOR_A, older)
        for page, valid in (
            (newer, True),
            (newer[:-4] + b"\xff" * 4, False),
            (newer[:1] + b"\x01" + newer[2:], False),
        ):
            with self.subTest(valid=valid, footer=page[-4:]):
                self.uc.mem_write(abi.PRESET_SECTOR_B, page)
                self.uc.mem_protect(abi.PRESET_SECTOR_A, 0x1000, UC_PROT_READ)
                self.assertEqual(
                    self.call("preset_check_sector", abi.PRESET_SECTOR_B), 8 if valid else 0
                )
                self.assertEqual(
                    self.call("preset_active"),
                    abi.PRESET_SECTOR_B if valid else abi.PRESET_SECTOR_A,
                )


if __name__ == "__main__":
    unittest.main()
