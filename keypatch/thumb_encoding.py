"""Thumb branch and immediate encodings shared by board assemblers."""
import struct


def wide_branch(off, opcode):
    sign = int(off < 0)
    j1 = 1 ^ ((off >> 23) & 1) ^ sign
    j2 = 1 ^ ((off >> 22) & 1) ^ sign
    return struct.pack("<HH", 0xF000 | (sign << 10) | ((off >> 12) & 1023),
                       opcode | (j1 << 13) | (j2 << 11) | ((off >> 1) & 2047))


def bl(addr, target):
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    return wide_branch(off, 0xD000)


def enc_bl(off):
    return wide_branch(off, 0xD000)


def enc_bw(off):
    return wide_branch(off, 0x9000)


def decode_bl(rom: bytes, addr: int, base: int) -> int | None:
    """解码 Thumb-1 32 位 BL 指令目标地址（偶数地址）；非 BL 返回 None。"""
    o = addr - base
    if o < 0 or o + 4 > len(rom):
        return None
    hw1, hw2 = struct.unpack_from("<HH", rom, o)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0xD000:
        return None
    s = (hw1 >> 10) & 1
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = j1 if s else ((~j1) & 1)
    i2 = j2 if s else ((~j2) & 1)
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return (addr + 4 + off) & ~1


def ldr_literal(rt: int, instr_addr: int, target: int) -> bytes:
    pc = (instr_addr + 4) & ~3
    imm8, remainder = divmod(target - pc, 4)
    assert not remainder and 0 <= imm8 <= 0xFF, (hex(target), hex(pc), imm8)
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | imm8)


def _narrow_access(asm, opcode, rt, rn, byte_off, stride, message):
    """X3 always uses a narrow instruction, even if a wide form could fit."""
    imm5, remainder = divmod(byte_off, stride)
    if remainder or not 0 <= imm5 <= 31:
        raise ValueError(message)
    asm.emit(struct.pack("<H", opcode | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))


def ldrh(self, rt: int, rn: int, byte_off: int) -> None:
    _narrow_access(self, 0x8800, rt, rn, byte_off, 2, "ldrh 偏移需为 0..62 的偶数")


def strh(self, rt: int, rn: int, byte_off: int) -> None:
    _narrow_access(self, 0x8000, rt, rn, byte_off, 2, "strh 偏移需为 0..62 的偶数")


def ldr(self, rt: int, rn: int, byte_off: int) -> None:
    _narrow_access(self, 0x6800, rt, rn, byte_off, 4, "ldr 偏移需为 0..124 的 4 的倍数")


def str_word(self, rt: int, rn: int, byte_off: int) -> None:
    _narrow_access(self, 0x6000, rt, rn, byte_off, 4, "str 偏移需为 0..124 的 4 的倍数")


def movw(self, rd: int, imm16: int) -> None:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    self.emit(struct.pack("<HH", 0xF240 | (i << 10) | imm4,
                          (imm3 << 12) | ((rd & 0xF) << 8) | imm8))


def movt(self, rd: int, imm16: int) -> None:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    self.emit(struct.pack("<HH", 0xF2C0 | (i << 10) | imm4,
                          (imm3 << 12) | ((rd & 0xF) << 8) | imm8))


def resolve(self, target) -> int:
    if isinstance(target, str):
        if target not in self.labels:
            raise ValueError("未定义标签 %s" % target)
        return self.labels[target]
    return int(target)


def branch_offset(addr: int, target: int) -> int:
    off = target - (addr + 4)
    if off % 2:
        raise ValueError("分支目标未按 2 字节对齐: 0x%08X -> 0x%08X" % (addr, target))
    if not (-(1 << 24) <= off < (1 << 24)):
        raise ValueError("分支超出 ±16MB: 0x%08X -> 0x%08X" % (addr, target))
    return off


def far_cond(self, cond, target) -> None:
    inv = {"beq": "bne", "bne": "beq", "bcs": "bcc", "bcc": "bcs"}[cond]
    lbl = "__far_%d" % len(self.buf)
    getattr(self, inv)(lbl)
    self.b_w(target)
    self.label(lbl)


def cstr(self, name: str, s: str) -> None:
    self.label(name)
    b = s.encode("utf-8") + b"\x00"
    if len(b) & 1:
        b += b"\x00"
    self.raw(b)


def ldrh_i(self, rt: int, rn: int, off: int = 0) -> None:
    assert (off & 1) == 0
    if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
        self.raw(struct.pack("<H", 0x8800 | ((off >> 1) << 6) | (rn << 3) | rt))
    else:
        assert 0 <= off <= 4095
        self.raw(struct.pack("<HH", 0xF8B0 | rn, (rt << 12) | off))


def strh_i(self, rt: int, rn: int, off: int = 0) -> None:
    assert (off & 1) == 0
    if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
        self.raw(struct.pack("<H", 0x8000 | ((off >> 1) << 6) | (rn << 3) | rt))
    else:
        assert 0 <= off <= 4095
        self.raw(struct.pack("<HH", 0xF8A0 | rn, (rt << 12) | off))


def ldr_i(self, rt: int, rn: int, off: int = 0) -> None:
    assert (off & 3) == 0
    if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
        self.raw(struct.pack("<H", 0x6800 | ((off >> 2) << 6) | (rn << 3) | rt))
    else:
        assert 0 <= off <= 4095
        self.raw(struct.pack("<HH", 0xF8D0 | rn, (rt << 12) | off))


def str_i(self, rt: int, rn: int, off: int = 0) -> None:
    assert (off & 3) == 0
    if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
        self.raw(struct.pack("<H", 0x6000 | ((off >> 2) << 6) | (rn << 3) | rt))
    else:
        assert 0 <= off <= 4095
        self.raw(struct.pack("<HH", 0xF8C0 | rn, (rt << 12) | off))


def finish(self, literal, branch, conditions, halfword) -> bytes:
    out = bytearray(self.code)
    for off, kind, label, reg in self.fixups:
        addr = self.base + off
        target = self.labels[label]
        if kind == "bl":
            out[off:off + 4] = bl(addr, target)
        elif kind == "ldr":
            pc = (addr + 4) & ~3
            assert (target - pc) % 4 == 0 and 0 <= (target - pc) // 4 <= 0xFF, (label, hex(addr), hex(target))
            out[off:off + 2] = literal(reg, (target - pc) // 4)
        elif kind == "adr":
            pc = (addr + 4) & ~3
            assert (target - pc) % 4 == 0 and 0 <= (target - pc) // 4 <= 0xFF, (label, hex(addr), hex(target))
            out[off:off + 2] = halfword(0xA000 | ((reg & 7) << 8) | ((target - pc) // 4))
        elif kind == "b":
            out[off:off + 2] = branch(target - (addr + 4))
        elif kind in conditions:
            delta = target - (addr + 4)
            assert delta % 2 == 0 and -128 <= delta // 2 <= 127, (kind, label, delta)
            out[off:off + 2] = halfword(conditions[kind] | ((delta // 2) & 0xFF))
        else:
            raise AssertionError("unsupported branch kind %r" % kind)
    return bytes(out)
