"""Offline review only. Replay the application descriptor and shoe code at both profiles."""

import os
from pathlib import Path
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R6, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT / "scripts"), str(ROOT)]

import common
import devices
from identity_output import _SHOE, _USB, check_previous as check_image, DISPATCH
from flasher import local_patch
from firmware.neutral import TARGETS, review_build, transform
from flasher import pairing, inspect_firmware, local_patch
from flasher.usb_transport import _descriptor_vid_pid

RAM = 0x20000000


def ptr(value):
    return struct.pack("<I", value)


class Board:
    def __init__(self, firmware, base):
        self.u = cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.mem_map(0x08000000, 0x200000)
        cpu.mem_write(base, firmware)
        cpu.mem_map(RAM, 0x100000)
        cpu.reg_write(UC_ARM_REG_SP, RAM + 0xeff00)

    def rd(self, address, size):
        return bytes(self.u.mem_read(address, size))

    def word(self, address):
        return int.from_bytes(self.rd(address, 4), "little")

    def call(self, address, *args, end=0x081ff000):
        cpu = self.u
        cpu.reg_write(UC_ARM_REG_LR, end | 1)
        for i, arg in enumerate(args):
            cpu.reg_write(UC_ARM_REG_R0 + i, arg)
        cpu.emu_start(address | 1, end, count=5000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == end
        return cpu.reg_read(UC_ARM_REG_R0)


def compare_ram(before, after, replacements):
    """Compare all startup RAM, including later records that can use backreferences."""
    expected = bytearray(before.rd(RAM, 0x100000))
    for address, data in replacements:
        pos = address - RAM
        expected[pos:pos + len(data)] = data
    assert after.rd(RAM, len(expected)) == expected


def x3_request(board, data, dev, kind, index, length=255, *, removed=False):
    obj = RAM + 0x30000
    entry = 0x08004800 + data.index(DISPATCH)
    board.u.mem_write(obj + 8, ptr(dev - 40))
    board.u.mem_write(obj + 0x2ce, struct.pack("<HHH", kind * 256 + index, 0x409, length))
    # Stop at the native EP0 send or stall call, before the peripheral registers.
    sp = board.u.reg_read(UC_ARM_REG_SP)
    board.call(entry, obj, end=entry + (0xb4 if removed else 0xaa))
    arg, buf, count = [board.u.reg_read(UC_ARM_REG_R0 + j) for j in range(3)]
    board.u.reg_write(UC_ARM_REG_SP, sp)
    assert arg == obj
    if not removed:
        return board.rd(buf, count)


def verify_x3(name, old, new):
    dev = RAM + (0x1cc if name == "x3o" else 0x1d0)
    before, after = [Board(b, 0x08004800) for b in (old, new)]
    for board in (before, after):
        board.call(0x08004a0c, end=0x08004ad8)
    compare_ram(before, after, [(dev + 14, bytes(3)), (dev + 112, b"\2\3" + bytes(10)), (dev + 148, b"\2")])
    device = x3_request(after, new, dev, 1, 0)
    assert device == bytes.fromhex("120100020000004083042b57000200000001")
    assert _descriptor_vid_pid(device) == (0x0483, 0x572b)
    cfg = x3_request(before, old, dev, 2, 0)
    assert len(cfg) == 41 and cfg[6] == cfg[17] == 0
    for length in (1, 8, 18, 64, 255):
        assert x3_request(after, new, dev, 1, 0, length) == device[:length]
        assert x3_request(after, new, dev, 2, 0, length) == cfg[:length]
        for index in (0, 5):
            assert x3_request(after, new, dev, 3, index, length) == x3_request(before, old, dev, 3, index)[:length]
    for index, slot in enumerate((5, 6, 7, 9), 1):
        response = x3_request(before, old, dev, 3, index)
        assert response[0] == len(response) > 2 and response[1] == 3
        x3_request(after, new, dev, 3, index, removed=True)
        assert after.call(after.word(dev - 40 + slot * 4)) == 0


def lux_request(board, kind, index, length=255, *, reset=True):
    obj = RAM + 0x30000
    setup = obj + 0x500
    board.u.mem_write(obj + 0x428, ptr(RAM + 0x35c))
    if reset:
        board.u.mem_write(obj + 0xd4, ptr(64) + bytes(20))
    board.u.mem_write(setup, struct.pack("<BBHHH", 0x80, 6, kind * 256 + index, 0x409, length))
    if not board.call(0x080402bc, obj, setup):
        return board.rd(board.word(obj + 0xd8), board.word(obj + 0xe4))


def lux(data):
    board = Board(data, 0x08008000)
    board.call(0x08008188, end=0x0800825a)
    return board


def verify_lux(old, new):
    before, after = lux(old), lux(new)
    compare_ram(before, after, [(RAM + 0x25a, bytes(10))])
    device = lux_request(after, 1, 0)
    assert device == bytes.fromhex("120100020000004083042d67000200000301")
    assert _descriptor_vid_pid(device) == (0x0483, 0x672d)
    cfg = lux_request(before, 2, 0)
    assert len(cfg) == 41 and cfg[6] == cfg[17] == 0
    for length in (1, 8, 18, 64, 255):
        # Native code returns an eight-byte prefix for the initial 64-byte request.
        assert lux_request(after, 1, 0, length) == device[:8 if length == 64 else length]
        for kind in (2, 3):
            assert lux_request(after, kind, 0, length) == lux_request(before, kind, 0, length)
        for index in (1, 2):
            assert lux_request(after, 3, index, length) == b"\2\3"[:length]
        for index in (4, 5, 6, 255):
            assert lux_request(after, 3, index, length, reset=False) is None
            assert lux_request(after, 3, index, length) is None
    for num in (0, 0x2145a000, 0x1234ffff):
        before, after = lux(old), lux(new)
        for board in (before, after):
            board.u.mem_map(0x1fff7000, 0x1000)
            board.u.mem_write(0x1fff7a10, struct.pack("<III", num, 0xabcd0000, 0))
            board.call(0x08037190, board.word(board.word(RAM + 0x368) + 12))
        response = lux_request(after, 3, 3)
        if num:
            assert response == lux_request(before, 3, 3) == b"\x0c\3" + f"{num:08X}"[:5].encode("utf-16le")
        else:
            assert response == b"\2\3"


def shoe(name, data, *, reset=False):
    x5 = name.startswith("it32")
    pos = _SHOE[name] - (0x9cb4 if x5 else 0x751f)
    board = Board(data[pos:pos + (0xa000 if x5 else 0x8000)], 0x08002000)
    if not reset:
        offset = 4 if x5 else 0
        board.call(0x080020b0 + offset, end=0x08002118 + offset)
        return board

    # V480 applies a second model override after scatter loading. Model PLL ready
    # and skip only the board peripheral initialization, as in its device verifier.
    cpu = board.u
    for addr, size in ((0x40000000, 0x100000), (0x48000000, 0x100000), (0xe0000000, 0x10000)):
        cpu.mem_map(addr, size)
    cpu.mem_write(0x40021000, struct.pack("<II", 0x03030003, 8))
    cpu.reg_write(UC_ARM_REG_SP, board.word(0x08002000))
    seen = []

    def hook(uc, pc, *_):
        if pc == 0x080033f4:
            seen.append(pc)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

    cpu.hook_add(UC_HOOK_CODE, hook)
    board.call(board.word(0x08002004), end=0x08009020)
    assert seen == [0x080033f4]
    return board


def frames(board, address):
    result = []
    for off, size in ((-162, 81), (-81, 81), (0, 15), (15, 67)):
        frame = board.rd(address + off, size)
        assert (sum(frame[:-1]) * 4 + 2) % 256 == frame[-1] and frame[0] == size - 2
        result.append(frame)
    return result


def transmit(board, x5):
    # Present ready SPI and DMA handles. Stop before DMA submission and read
    # the actual (handle, source, peripheral, count) register arguments.
    obj = RAM + (0x54c if x5 else 0x478)
    board.u.mem_write(obj + 0x5d, b"\1")
    board.u.mem_write(obj, ptr(RAM + 0x40000))
    board.u.mem_write(obj + 0x54, ptr(RAM + 0x50000))
    board.u.reg_write(UC_ARM_REG_R6, RAM + 0x30000)
    board.call(0x0800792a if x5 else 0x08005f48, end=0x08005480 if x5 else 0x08004490)
    args = [board.u.reg_read(UC_ARM_REG_R0 + i) for i in range(4)]
    assert args == [RAM + 0x50000, RAM + (0x244 if x5 else 0x22e), RAM + 0x4000c, 15]
    assert board.rd(obj + 0x38, 8) == ptr(args[1]) + b"\x0f\0\x0f\0"
    return board.rd(args[1], args[3])


def verify_shoe(name, old, new):
    x5 = name.startswith("it32")
    address = RAM + (0x244 if x5 else 0x22e)
    before, after = shoe(name, old), shoe(name, new)
    compare_ram(before, after, [(address + 1, b"V100S      "), (address + 14, b"\x1e")])
    assert frames(after, address)[2] == b"\rV100S      \0\0\x1e"
    if name == "v480s":
        before, after = shoe(name, old, reset=True), shoe(name, new, reset=True)
    original, changed = frames(before, address), frames(after, address)
    assert original[:2] + original[3:] == changed[:2] + changed[3:]
    assert changed[2][1:6] == original[2][7:12] and changed[2][6:14] == b"      \0\0"
    assert changed[2][1:6] == (b"V480S" if name == "v480s" else b"V100S")
    assert transmit(before, x5) == original[2] and transmit(after, x5) == changed[2]


def verify(name, old, new):
    if name in _USB:
        verify_x3(name, old, new)
    elif name == "luxmaster":
        verify_lux(old, new)
    else:
        verify_shoe(name, old, new)


def check_rejection(name, mod, key, opts, data):
    """An intact outer container must never hide changed code or the wrong model."""
    import container

    wrapped = name in _SHOE and name != "v100s"

    def reject(position, *, repair=True):
        broken = bytearray(data)
        broken[position] ^= 1
        if wrapped and repair:
            parsed = container.verify(data)
            assert parsed["ok"]
            bad = container.build(bytes(broken[:parsed["payload"]]), parsed["name"])
            assert container.verify(bad)["ok"]
        else:
            bad = bytes(broken)
        checks = mod.verify(bad, key, options=opts)
        assert checks and not all(ok for ok, _ in checks), (name, position)

    reject(0x200)  # unrelated application byte, including a valid new outer checksum
    if name in _SHOE:
        reject(_SHOE[name] + 2)  # model digits
        reject(_SHOE[name] + 12)  # wire checksum
        if name == "v480s":
            reject(_SHOE[name] + 0xe3)  # model override destination
        if wrapped:
            reject(container.verify(data)["payload"], repair=False)
    elif name == "luxmaster":
        reject(0xcdfc)  # request dispatch
    else:
        reject(_USB[name] + 180)  # callback


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
    with common.local_input_dir(str(inputs)):
        for name in sorted(TARGETS):
            mod = devices.load(name)
            raw = (inputs / mod.DEVICE["image"]).read_bytes()
            opts = common.normalize_options(mod.DEVICE, {})
            for key in (pairing.PUBLIC, pairing.PROBE):
                old, _ = mod.apply.__wrapped__(raw, key, options=opts)
                new = review_build(name, raw, key)
                assert new == transform(name, old) and old != new
                assert new == mod.apply(raw, key, options=opts)[0]
                assert inspect_firmware(new, filename=name + ".bin").valid
                verify(name, old, new)
                for sample in (old, new):
                    checks = mod.verify(sample, key, options=opts)
                    assert checks and all(ok for ok, _ in checks), (name, checks)
                check_rejection(name, mod, key, opts, new)
                if name == "v480s":
                    stock = dict(opts, sony_oem_fix=False)
                    alternate = mod.apply(raw, key, options=stock)[0]
                    assert all(ok for ok, _ in mod.verify(alternate, key, options=stock))
                    assert not all(ok for ok, _ in mod.verify(alternate, key, options=opts))
                    assert not all(ok for ok, _ in mod.verify(new, key, options=stock))
                    check_rejection(name, mod, key, stock, alternate)
                # An XOR delta can independently expose a removed identifier.
                base = ((inputs / "baselines" / (name + ".bin")).read_bytes()
                        if name in {"v100s", "it32"} else raw)
                check_image("", local_patch.encode(base, new))
                if name in _SHOE:
                    base = (inputs / "baselines" / (name + ".bin")).read_bytes() if name in ("it32", "v100s") else raw
                    label = old[_SHOE[name]:_SHOE[name] + 5].lower()
                    assert label not in local_patch.encode(base, new).lower()
                for action in (lambda: check_image(name, new), lambda: transform(name, new),
                               lambda: review_build(name, raw[:-1], key)):
                    try:
                        action()
                    except ValueError:
                        continue
                    raise AssertionError("Unexpected image accepted")
            print(name, "both profiles verified")


if __name__ == "__main__":
    main()
