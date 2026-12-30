"""Apply the reviewed USB and camera model layouts before pairing and hashing."""
from functools import wraps
import hashlib
import struct
import re

# Absolute offsets in the delivered file, not in a parsed application segment.
_SHOE = {"it30pros": 0xA751F, "it32": 0xCACB4, "it32_wz": 0xCACB4, "it32r": 0xCACB4,
         "v100s": 0xF751F, "v1mids": 0xB751F, "v480s": 0xB751F}
_USB = {"x3c": 0x1D810, "x3f": 0x1D6F8, "x3l": 0x1D74C, "x3n": 0x1D6F8,
        "x3o": 0x1D6B4, "x3s": 0x1D6F8}


def check_previous(name, data):
    expected = {}
    if name in _SHOE:
        expected[_SHOE[name]] = b"GODOX V100S\x14"
    if name in _USB:
        start = _USB[name]
        expected.update({start: b"Godox\0", start + 0x74: b"Godox\0", start + 0xA0: b"Godox_IAP\0"})
    found = {match.start() for match in re.finditer(rb"godox", data, re.I)}
    if found != expected.keys() or any(not data.startswith(s, offset) for offset, s in expected.items()):
        raise ValueError(f"Unreviewed device identifier or changed identity block in {name}")
    wide = {}
    if name == "luxmaster":
        # USB string descriptors include a byte count and descriptor type.
        wide = {0x392D1: b"\x0c\x03" + "Godox".encode("utf-16le"),
                0x393D3: b"\x14\x03" + "Godox_IAP".encode("utf-16le")}
    offsets = {m.start() for m in re.finditer(rb"g\0o\0d\0o\0x", data, re.I)}
    if offsets != wide.keys() or any(not data.startswith(s, offset - 2) for offset, s in wide.items()):
        raise ValueError(f"Unexpected USB descriptor in {name}")


# Fixed file offsets for the three callbacks, request table and initialization data.
_X3 = {
    "x3c": (0x1D810, 0x36A0F, 0xE85D0),
    "x3f": (0x1D6F8, 0x368EF, 0xE84B0),
    "x3l": (0x1D74C, 0x3694F, 0xE8511),
    "x3n": (0x1D6F8, 0x368EF, 0xE84B0),
    "x3o": (0x1D6B4, 0x368AB, 0xE846F),
    "x3s": (0x1D6F8, 0x368EF, 0xE84B0),
}
_FRAME = _SHOE


def fields(name, *, sony_oem_fix=True):
    if name in _X3:
        start, dispatch, init = _X3[name]
        for delta, length in ((0, 6), (116, 6), (160, 10)):
            yield start + delta - 28, bytes.fromhex("00207047") + b"\xff" * (24 + length)
        yield start + 180, bytes.fromhex("00207047") + b"\xff" * 8
        yield dispatch, b"\x3b" * 4
        yield init, bytes(3)
        yield init + 82, bytes.fromhex("02030012001a0004120032")
        yield init + 111, b"\x02"
    elif name == "luxmaster":
        yield 0x3927E, bytes(2)
        yield 0xCDFC, bytes.fromhex("04292ed2")
        yield 0x394DC, struct.pack("<I", 0x80412CF)
        yield 0x392CF, b"\x02\x03" + b"\xff" * 10
        yield 0x393D1, b"\xff" * 20
        yield 0x2F1A8, bytes.fromhex("02d10221017030e0")
        yield 0xA3CF7, bytes.fromhex("160c0300000005fa00000000")
    else:
        pos = _FRAME[name]
        yield pos, b"V100S      \x14\x1e"
        if name == "v480s":
            if not sony_oem_fix:
                yield pos + 0xDF, b"\xff" * 16
                return
            yield pos + 0xE3, bytes.fromhex("8170")
            yield pos + 0xE7, bytes.fromhex("c170")


TARGETS = frozenset((*_USB, *_SHOE, "luxmaster"))
DISPATCH = bytes.fromhex("70b5044600260025b4f8ce02010a0829")
X3_DEVICE = bytes.fromhex("12013202164083042b571d02")
X3_SERIAL = bytes.fromhex("0c0347126f1a6404127832")
LUX_SERIAL = bytes.fromhex("140c03471a6fb6126f02f978")


def _replace(buf, offset, old, new):
    if len(old) != len(new) or offset < 0 or buf[offset:offset + len(old)] != old:
        raise ValueError("Unexpected application layout")
    buf[offset:offset + len(old)] = new


def _unique(buf, block):
    if buf.count(block) != 1:
        raise ValueError("Expected exactly one descriptor block")
    return buf.index(block)


def _guard(buf, start, size, digest):
    if hashlib.sha256(buf[start:start + size]).hexdigest() != digest:
        raise ValueError("Unreviewed device code or callback table")


def _x3(buf, start):
    # Pin the entire callback block, including the two adjacent live callbacks.
    variant = {
        0x1d810: "87d4de1f2ef2b22d39097dcec9a942abeb3d670e332145970aa9c180c90d7745",
        0x1d6f8: "dbd314db675820ecb07e8c15179bae72b7077708fb6d1fba6f77dfb8f0ba8225",
        0x1d74c: "b3b247e1d101a4d08c3bae91e0b98ec756cad370f4aa942002d825268b5429d5",
        0x1d6b4: "6f3543664e840055d9e68df07590b7d078b7bc61239ef477177d41527114ca2d",
    }
    _guard(buf, start - 28, 224, variant[start])
    # Device and serial are packed startup data. The second 'o' uses a backreference.
    device = _unique(buf, X3_DEVICE)
    _replace(buf, device + 12, b"\1\2\3", bytes(3))
    _replace(buf, device + 94, X3_SERIAL, bytes.fromhex("02030012001a0004120032"))
    _replace(buf, device + 123, b"\x0c", b"\x02")  # serial response cache length
    # Redirect retired indices to the existing unsupported-request handler.
    dispatch = _unique(buf, DISPATCH)
    _guard(buf, dispatch, 192, "210127118576b6b22547f2c28c0c37c91bda93d34dd207c611237f6e31181fd7")
    _replace(buf, dispatch + 60, bytes.fromhex("03080d12171c"), bytes.fromhex("033b3b3b3b1c"))
    # Leave valid null callbacks even for callers using the original vtable.
    for delta, size in ((0, 6), (0x74, 6), (0xa0, 10)):
        pos = start + delta
        _replace(buf, pos - 28, bytes.fromhex("10b5054905a0"), bytes.fromhex("00207047ffff"))
        buf[pos - 22:pos + size] = b"\xff" * (22 + size)
    _replace(buf, start + 180, bytes.fromhex("10b500f07dfb014810bd0000"),
             bytes.fromhex("00207047") + b"\xff" * 8)


def _lux(buf):
    _guard(buf, 0x39270, 0x274, "a2d64fc8ddd9860cdf6127c1cb87cc94879f47c962ac09cf6949a8e69af4961c")
    _guard(buf, 0x2f190, 0xa2, "5a13c68bf280ee638a1de14fefd23ac59d4f636d0d7266a0611d594f4b29f6aa")
    _guard(buf, 0xcd84, 0xe0, "985643b46a9279ee3132a5146277b2656ada5cb84e5dd82650c0d58301eab402")
    # Keep iSerialNumber: this target builds it from the MCU unique ID.
    _replace(buf, 0x39270 + 14, b"\1\2\3", b"\0\0\3")
    # Direct legacy queries share a valid empty descriptor. Only four slots exist.
    # Reject out-of-range indices directly, independent of any prior EP0 length.
    _replace(buf, 0xcdfc, bytes.fromhex("062919d2"), bytes.fromhex("04292ed2"))
    _replace(buf, 0x394dc, struct.pack("<I", 0x80413d1), struct.pack("<I", 0x80412cf))
    buf[0x392cf:0x392db] = b"\2\3" + b"\xff" * 10
    buf[0x393d1:0x393e5] = b"\xff" * 20
    # Re-encode the 260-byte initialization span without its old backreference.
    _replace(buf, _unique(buf, LUX_SERIAL), LUX_SERIAL, bytes.fromhex("160c0300000005fa00000000"))
    # UID sum == 0: return a two-byte empty string via the existing epilogue.
    # Nonzero UID: preserve the existing five exposed UTF-16 digits and length.
    _replace(buf, 0x2f1a8, bytes.fromhex("04bfbde8f0037047"), bytes.fromhex("02d10221017030e0"))


def _sony(buf, pos, *, model_override):
    # Frame2 is 0x0d data bytes between the length and the wire checksum.
    # Keep 11 printable columns and two NULs. Space-only replacement of the
    # leading field reproduces the removed text in the XOR delta. Left-align
    # the model and move the V480 override to the new digit positions.
    # The packing token 0x14 must stay in place for the adjacent data.
    if buf[pos - 2:pos] != b"\x32\x0d" or buf[pos + 13:pos + 16] != b"\x41\xb4\x17":
        raise ValueError("Unexpected neighboring frames")
    frame = b"\x0dV100S      \0\0"
    _replace(buf, pos + 5, b" V100S\x14\xa2", frame[6:12] + b"\x14" + bytes([(sum(frame) * 4 + 2) & 255]))
    buf[pos:pos + 5] = frame[1:6]
    if model_override:
        # STRB offsets +8/+9 become +2/+3. The native checksum call is unchanged.
        _replace(buf, pos + 0xdf, bytes.fromhex("604834210172382141720e2100f012f8"),
                 bytes.fromhex("6048342181703821c1700e2100f012f8"))


def transform(name, data, *, sony_oem_fix=True):
    """Return a new immutable image. Reject layout drift and invalid containers."""
    check_previous(name, data)
    if name not in TARGETS:
        return data
    buf = bytearray(data)
    if name in _USB:
        _x3(buf, _USB[name])
    elif name == "luxmaster":
        _lux(buf)
    else:
        _sony(buf, _SHOE[name], model_override=name == "v480s" and sony_oem_fix)
        if name != "v100s":
            import container
            info = container.verify(data)
            if not info["ok"]:
                raise ValueError("Invalid input container")
            buf = container.build(bytes(buf[:info["payload"]]), info["name"])
            if not container.verify(buf)["ok"]:
                raise ValueError("Invalid output container")
    if len(buf) != len(data):
        raise ValueError("Unexpected output size")
    check_output(name, buf, sony_oem_fix=sony_oem_fix)
    return bytes(buf)


def check_output(name, data, *, sony_oem_fix=True):
    check_previous("", data)
    if name in TARGETS:
        for offset, expected in fields(name, sony_oem_fix=sony_oem_fix):
            if not data.startswith(expected, offset):
                raise ValueError(f"Unexpected USB or model field in {name}")


def neutral_output(info):
    def decorate(apply):
        @wraps(apply)
        def build(data, key, *args, **kwargs):
            import common
            source = common.checked_source(info, data)
            image, changes = apply(source, key, *args, **kwargs)
            options = kwargs.get("options", args[-1] if args and isinstance(args[-1], dict) else None)
            common.validate_patch_output(info, source, image, options=options)
            override = common.normalize_options(info, options).get("sony_oem_fix", True)
            output = transform(info["id"], image, sony_oem_fix=override)
            common.validate_patch_output(info, source, output, options=options)
            return output, changes
        return build
    return decorate
