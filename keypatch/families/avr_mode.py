"""Board bindings for the shared A1U/B1 radio-control queue.

Use byte PCs in the builder. Only the bind record contains word PCs. The
chip starts with SP=3fff, leaves startup data in place and continues to
use the existing EEPROM and A9 routines. RX never calls a transmitter.
"""

from hashlib import sha256
import struct

import antireplay
import mode_link

from . import (
    avr_direct,
    avr_mode_dual_code,
    avr_mode_rx_code,
    avr_mode_tx_code,
    avr_shoe,
    g1_fri as v,
)

QUEUE, BINDING = 0x3C70, 0x3CD0
NOW, QUEUED, MAGIC, ZERO, MASTER = (QUEUE + n for n in (70, 76, 83, 84, 85))
RELAY_RX = MASTER + 1
STANDARD = 0xA5  # Unused/erased EEPROM selects automatic reception.
ENABLE = 64
# Service BL/target, busy and contact lifetimes, A9 entry to selector.
RX_ONLY = {
    "ad600": (0x8B3E, 0x48AE, 0x33B5, ZERO, 4),
    "ad600m": (0x830A, 0x4516, 0x3346, ZERO, 4),
    "x1rc_g1": (0x1E96, 0x045C, 0x227B, ZERO, 16),
    "x1rn_g1": (0x1DA8, 0x0520, 0x2158, ZERO, 20),
    "x1rs_g1": (0x19F2, 0x05A0, 0x2274, ZERO, 18),
}
# Scheduler busy, contact debounce and current camera command.
X1T = {
    "x1tc": (0x231D, 0x23B8, 0x2367),
    "x1tn": (0x25ED, 0x26B4, 0x2645),
    "x1ts": (0x2188, 0x2210, 0x21BC),
}


def startup(spec, rom):
    marker = b"\x11\x24\x1f\xbe"
    kind = spec["arch_flag"]
    pc = rom.index(marker)
    if rom[pc + 4 : pc + 12].hex() not in ("cfefdfe3debfcdbf", "cfefcdbfdfe3debf"):
        raise ValueError("Unexpected XMEGA stack")
    site = pc + (58 if kind == 1 else 68)
    if rom[site - 4 : site + 2] != bytes.fromhex("b207e1f70e94"):
        raise ValueError("Unexpected XMEGA startup")
    return site


def relocate(image, start):
    code = bytearray(image.CODE)
    if start & 1 or start + len(code) > 0x20000 or sha256(code).hexdigest() != image.SHA256:
        raise ValueError("Invalid XMEGA radio image")
    for pos in image.OFFSETS:
        op, target = struct.unpack_from("<HH", code, pos - 2)
        if op not in (0x940C, 0x940E) or target * 2 >= len(code):
            raise ValueError("Invalid XMEGA radio call")
        struct.pack_into("<H", code, pos, target + start // 2)
    return bytes(code)


def _pointer(pair, value):
    return v._avr_ldi(pair, value & 255) + v._avr_ldi(pair + 1, value >> 8)


def binding(spec, key, state, secure, station, block):
    d = spec["id"]
    ch = spec["ar_ext"]["ch_ram"]
    send = buf = flags = role = 0
    shot = ZERO
    page, slot = 1, 0
    if d in avr_direct.TX:
        sender = avr_direct.TX[d]
        send, buf, flags = sender.entry, sender.buf, state
    if d in X1T:
        busy, hold, shot = X1T[d]
        e = spec["x1t_ext"]
        send, role = e["send_a9_fn"], MASTER
    elif d in RX_ONLY:
        _, _, busy, hold, _ = RX_ONLY[d]
        e = spec.get("flash_ext")
        if e:
            role = e["wireless_ram"]
        else:
            page, slot = 0, spec["eep_slot"]
    else:
        e = spec["flash_ext"]
        board = avr_shoe.BOARDS[d]
        busy, hold = board.busy, state + avr_shoe.COOLDOWN
        role, shot = e["wireless_ram"], avr_shoe.SHOT[d]
    read = e["ee_rd_fn"] if e else spec["eep_read_fn"]
    write = e["ee_wr_fn"] if e else spec["eep_write_fn"]
    return struct.pack(
        "<H4I14H4B",
        block // 2,
        *antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN),
        spec["flag_addr"],
        ch,
        spec["id_addr"],
        role,
        flags,
        busy,
        hold,
        shot,
        buf,
        send // 2,
        spec["sync_fn"] // 2,
        read // 2,
        write // 2,
        int(spec["fri_sha256"][:4], 16),
        station if secure else 0,
        3 if secure else 2,
        page,
        slot,
    )


def _chain(a, ops, rom, site, target=None):
    original = ops.get(site, rom[site : site + 4])
    if original[:2] != b"\x0e\x94" or (target and original != v._avr_call(target)):
        raise ValueError(f"Unexpected XMEGA radio scheduler at {site:#x}")
    ops[site] = v._avr_call(a.pc)
    return original


def _save(a):
    a.emit(v._avr_push(0) + v._avr_in(0, 0x3F) + v._avr_push(0))
    for reg in (*range(18, 28), 30, 31):
        a.emit(v._avr_push(reg))


def _restore(a):
    for reg in (31, 30, *range(27, 17, -1)):
        a.emit(v._avr_pop(reg))
    a.emit(v._avr_pop(0) + v._avr_out(0x3F, 0) + v._avr_pop(0))


def _receive(a, ops, rom, spec):
    d = spec["id"]
    if d in X1T:
        return
    e = spec.get("flash_ext") or spec["x1r_ext"]
    addr = e["rf_entry"] - (RX_ONLY[d][-1] if d in RX_ONLY else 4)
    saved = rom[addr : addr + 4]
    if addr in ops or any(w & 0xFE0F != 0x920F for w in struct.unpack("<HH", saved)):
        raise ValueError(f"{d}: unexpected A9 call frame")
    ops[addr] = v._avr_jmp(a.pc)
    if spec.get("x1r_ext"):
        a.emit(v._avr_cpi(22, 0xE5))
        a.brne("classify")
        a.emit(v._avr_cpi(24, 0x50))
        a.breq("native")
        a.emit(v._avr_lds(18, RELAY_RX) + v._avr_cpi(18, STANDARD))
        a.brne("native")
        a.emit(v._avr_ret())
        a.label("classify")
    a.emit(v._avr_cpi(24, 0x50))
    a.brne("native")
    a.emit(v._avr_cpi(22, mode_link.FIRST))
    a.brcs("native")
    a.emit(v._avr_cpi(22, mode_link.FIRST + mode_link.LENGTH))
    a.brcc("native")
    a.emit(v._avr_ldi(18, 1))
    a.rjmp("bound")
    a.label("native")
    a.emit(saved + v._avr_jmp(addr + 4))


def _relay_keys(a, spec, rom, ops, secure):
    """X1R B1 uses bit 1 for TEST, 2 for GR and 3 for CH."""
    _, boot, combo = v.build_x1r_cave(spec, use_ar=secure)
    reset = spec["orig_reset"]
    if (rom[boot:boot+4] != v._avr_ldi(22, 6) + v._avr_ldi(24, 0)
            or rom[reset:reset+4] != v._avr_ldi(20, 60) + v._avr_ldi(22, 0)
            or rom[combo:combo+2] != v._avr_cpi(28, 12)):
        raise ValueError("Unexpected X1R button or settings hook")

    ops[boot] = v._avr_jmp(a.pc)
    a.emit(v._avr_ldi(22, 7) + v._avr_ldi(24, 0) + v._avr_call(spec["eep_read_fn"]))
    a.emit(v._avr_sts(RELAY_RX, 24) + rom[boot:boot+4] + v._avr_jmp(boot+4))

    ops[reset] = v._avr_jmp(a.pc)
    a.emit(v._avr_ldi(20, 0))
    a.rcall("save_rx")
    a.emit(rom[reset:reset+4] + v._avr_jmp(reset+4))

    ops[combo] = v._avr_jmp(a.pc)
    a.emit(v._avr_cpi(28, 12))
    a.brne("test_gr")
    a.emit(v._avr_jmp(combo+4))
    a.label("test_gr")
    a.emit(v._avr_cpi(28, 6))
    a.brne("leave_keys")
    a.emit(v._avr_lds(20, RELAY_RX) + v._avr_cpi(20, STANDARD))
    a.emit(v._avr_ldi(20, 0))
    a.breq("changed")
    a.emit(v._avr_ldi(20, STANDARD))
    a.label("changed")
    a.rcall("save_rx")
    a.emit(v._avr_lds(24, RELAY_RX) + v._avr_cpi(24, STANDARD))
    a.brne("leave_keys")
    a.emit(v._avr_call(spec["bl_on_fn"]) + v._avr_ldi(24, 1) + v._avr_sts(spec["bl_flag_addr"], 24))
    a.label("leave_keys")
    a.emit(v._avr_jmp(spec["btn_exit"]))
    a.label("save_rx")
    a.emit(v._avr_sts(RELAY_RX, 20) + v._avr_ldi(22, 7) + v._avr_ldi(24, 0))
    a.emit(v._avr_jmp(spec["eep_write_fn"]))


def _dual_wrap(a, ops, rom, e, last):
    # Let the normal CW wrap skip LINK and TCM outside TX. The down path writes
    # the role-dependent last row and rejoins at its original return.
    cursor, role = e["cfn_sel_ram"], e["wireless_ram"]
    up, down = e["cfn_up_wrap"], e["cfn_dn_wrap"]
    if (
        ops[up] != v._avr_cpi(24, last)
        or ops[down] != v._avr_ldi(24, last - 1)
        or rom[up - 6 : up] != v._avr_lds(24, cursor) + v._avr_subi(24, 255)
        or rom[down + 2 : down + 6] != v._avr_sts(cursor, 24)
    ):
        raise ValueError("Invalid G1 mode row")
    ops[up] = v._avr_cpi(24, last + 2)
    ops[up - 6] = v._avr_call(a.pc)
    a.emit(v._avr_lds(24, cursor) + v._avr_cpi(24, last - 1))
    a.brne("up_end")
    a.rcall("wrap")
    # SUBI r24,255 is still executed after this call.
    a.emit(v._avr_ldi(24, last - 1))
    a.breq("up_end")
    a.emit(v._avr_ldi(24, last + 1))
    a.label("up_end")
    a.emit(v._avr_ret())
    ops[down] = v._avr_call(a.pc) + v._avr_nop()
    a.rcall("wrap")
    a.emit(v._avr_ldi(24, last - 1))
    a.brne("dn_end")
    a.emit(v._avr_ldi(24, last + 1))
    a.label("dn_end")
    a.emit(v._avr_sts(cursor, 24) + v._avr_ret())
    a.label("wrap")
    a.emit(v._avr_lds(24, role) + v._avr_cpi(24, 3) + v._avr_ret())


def _local(a, ops, rom, spec, last, state):
    d = spec["id"]
    x1t = d in X1T
    e = spec["x1t_ext" if x1t else "flash_ext"]
    if x1t:
        up, dn = e["cfn_up_wrap"], e["cfn_dn_wrap"]
        if ops[up] != v._avr_cpi(24, last) or ops[dn] != v._avr_ldi(24, last - 1):
            raise ValueError("X1T LINK changed the previous Fn numbers")
        ops[up], ops[dn] = v._avr_cpi(24, last + 2), v._avr_ldi(24, last + 1)
        for ver in ("v1", "v2"):
            name = "cfn_disp_" + ver
            if name not in e:
                continue
            original = ops[e[name]]
            ops[e[name]] = v._avr_jmp(a.pc)
            a.emit(v._avr_cpi(30, last + 1))
            a.brne("link_" + ver)
            a.emit(v._avr_lds(24, 0x3D30 + 25) + v._avr_and(24, 24))
            a.breq("empty_" + ver)
            a.emit(v._avr_ldi(24, 1))
            a.label("empty_" + ver)
            a.emit(v._avr_jmp(e[name + "_bool"]))
            a.label("link_" + ver)
            a.emit(v._avr_cpi(30, last))
            a.breq(ver)
            a.emit(original)
            a.label(ver)
            a.emit(v._avr_lds(24, state) + v._avr_sbrs(24, 6) + v._avr_ldi(24, 0))
            a.emit(v._avr_sbrc(24, 6) + v._avr_ldi(24, 1) + v._avr_jmp(e[name + "_bool"]))
    else:
        _dual_wrap(a, ops, rom, e, last)
    for direction in ("up", "dn"):
        name = "cfn_val_" + direction
        site = e[name] + 2 * x1t
        original = ops[site]
        ops[site] = v._avr_jmp(a.pc)
        a.emit(v._avr_lds(24, e["cfn_sel_ram"]) + v._avr_cpi(24, last + 1))
        a.brne("not_meter" + direction)
        if direction == "up":
            a.rcall("meter_apply")
        a.emit(v._avr_jmp(e[name + "_exit"]))
        a.label("not_meter" + direction)
        a.emit(v._avr_cpi(24, last))
        a.brne("not_link" + direction)
        a.emit(v._avr_ldi(18, 3))
        a.rcall("bound")
        a.emit(v._avr_jmp(e[name + "_exit"]))
        a.label("not_link" + direction)
        a.emit(v._avr_cpi(24, spec["flag_idx"]))
        a.brne("normal" + direction)
        # Native KEY paths use both r25 (direction) and the original
        # register file on the way back to the sync-word update.
        a.rcall("local")
        a.label("normal" + direction)
        a.emit(original)
    a.label("local")
    _save(a)
    a.emit(v._avr_ldi(18, 2))
    a.rcall("bound")
    _restore(a)
    a.emit(v._avr_ret())


def attach(spec, rom, code, ops, key, *, secure, station=0, state=0, last=0):
    from . import avr_dial, avr_tcm, x1t_numeric

    did = spec["id"]
    rx = did in RX_ONLY
    module = avr_mode_rx_code if rx else avr_mode_tx_code if did in X1T else avr_mode_dual_code
    start = len(rom) + len(code)
    a = v._AvrAsm(start)
    site = startup(spec, rom)
    previous = _chain(a, ops, rom, site)
    a.rcall("init")
    a.emit(v._avr_jmp(struct.unpack_from("<H", previous, 2)[0] * 2))

    if rx:
        poll, old = RX_ONLY[did][:2]
        previous = _chain(a, ops, rom, poll, old)
    else:
        poll = (x1t_numeric.TICKS if did in X1T else avr_dial.BOARDS)[did][0]
        previous = _chain(a, ops, rom, poll)
    a.emit(previous)
    _save(a)
    # The existing idle task owns one time quantum. Do no radio work
    # when both the assembler and the transmitter are idle.
    a.emit(v._avr_lds(24, NOW) + v._avr_lds(25, NOW + 1) + v._avr_adiw(24, 5))
    a.emit(v._avr_sts(NOW, 24) + v._avr_sts(NOW + 1, 25))
    a.emit(v._avr_lds(24, QUEUE + 44) + v._avr_lds(25, QUEUE + 45) + v._avr_or(24, 25))
    a.emit(v._avr_lds(25, QUEUED) + v._avr_or(24, 25))
    a.breq("empty")
    a.emit(v._avr_ldi(18, 0))
    a.rcall("bound")
    a.label("empty")
    _restore(a)
    a.emit(v._avr_ret())

    _receive(a, ops, rom, spec)
    if spec.get("x1r_ext"):
        _relay_keys(a, spec, rom, ops, secure)
    if not rx:
        _local(a, ops, rom, spec, last, state)
    block = a.pc
    a.emit(v._avr_movw(26, 24) + v._avr_movw(30, 22))
    a.emit(v._build_avr_speck64_128(a.pc, key_in_ram=True))
    params = binding(spec, key, state, secure, station, block)
    from .head_avr import SAMPLE
    if len(params) != 50 or BINDING + len(params) > SAMPLE:
        raise ValueError("Invalid radio binding")

    a.label("init")
    a.emit(_pointer(26, QUEUE) + v._avr_ldi(19, BINDING - QUEUE))
    a.label("clear")
    a.emit(v._avr_st_x_inc(1) + v._avr_dec(19))
    a.brne("clear")
    for value in params:
        a.emit(v._avr_ldi(19, value) + v._avr_st_x_inc(19))
    if not rx:
        avr_tcm.init(a, spec, state)
    a.emit(v._avr_ldi(19, 3) + v._avr_sts(MASTER, 19))
    a.emit(v._avr_ldi(19, 0xBA) + v._avr_sts(MAGIC, 19) + v._avr_ret())
    a.label("bound")
    a.emit(v._avr_lds(19, MAGIC) + v._avr_cpi(19, 0xBA))
    a.breq("ready")
    a.rcall("init")
    a.label("ready")
    if not rx:
        a.rjmp("launch")
        avr_tcm.install(a, ops, rom, spec, state, module)
    a.label("launch")
    radio = relocate(module, a.pc)
    extra = b"" if rx else avr_tcm.body(a.pc + len(radio))
    return code + a.link() + radio + extra, ops
