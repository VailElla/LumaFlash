"""Independent C.Fn preferences for TT350 / V350.

Keep the family builder and verifier authoritative for the original region.
The extension stores displaced instructions. The C layouts additionally
use the local reference for their compact LCD and settings rows.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from zlib import crc32

from cm0_dfuse_native_ttl import _MODEL_SPECS, NTTL_RAM_ADDR
from common import normalize_options
from dfuse import unpack_dfu

from families import cm0_dfuse as thumb
from families import segment_panel_code as asm
from families import head_segment, mode_segment, segment_dial, segment_space, segment_tcm, shoot_compact
from families.panel_image import BASE, LIMIT, resize

RAM = 0x20000F80
SIZE = 844
TRAILER = 76
TAG = b"SG04"
LED_TAG = b"SG05"
FEATURES = {
    "native_ttl": 1,
    "unlock_1024": 4,
    "overdrive_11": 8,
    "anti_replay": 16,
    "ui_redesign": 32,
}


def flags(opts):
    # One build option supplies both codecs. Their runtime preferences are independent.
    return (
        (2 if opts["native_ttl"] else 0)
        | sum(bit for name, bit in FEATURES.items() if opts[name])
        | (int(opts["tx_id"]) if opts["anti_replay"] else 0) << 6
        | (segment_dial.PROGRAM if opts.get("led_mgr") else 0)
    )


def detect(value):
    return {name: bool(value & bit) for name, bit in FEATURES.items()} | {
        "tx_id": str((value >> 6) & 3)
    } | ({"led_mgr": True} if value & segment_dial.PROGRAM else {})


def rows(value, p):
    # mask / name / off value / on value / padding. No holes for omitted features.
    entries = (
        (1, 21, 27, 5, 21, 27, 1, 0),  # tL St/L1
        (2, 31 if p else 30, 27, 10, 0, 5, 21, 0),  # rL A0/St
        (4, 27, 25, 0, 15, 0, 26, 0),  # Lo OF/On
        (8, 25, 13, 0, 15, 0, 26, 0),  # od OF/On
    )
    # Ct (center contact) is available even without a radio extension.
    return b"".join(bytes(row) for row in entries if row[0] & value) + bytes(
        (16, 12, 21, 0, 15, 0, 26, 0)
    )


# EXTI0 admission, native PC0 recheck, confirmed pulse call, M discharge,
# D5 sender, tick, ready and inhibit. SRAM addresses are offsets from R.
F, R = 0x08000000, 0x20000000
SHOE = {
    "tt350c": (0x5D16, 0x5D4C, 0x5D78, 0x97F4, 0xA7F8, 0x114, 0x90, 0x4A),
    "tt350n": (0x5316, 0x5344, 0x5370, 0x8D28, 0x9CF0, 0x4, 0x8C, 0x4F),
    "tt350s": (0x59F6, 0x5A34, 0x5A60, 0x9494, 0xA3C4, 0x0, 0x94, 0x4F),
    "tt350o": (0x59AE, 0x5A6C, 0x5A98, 0x961C, 0xA578, 0x4, 0x96, 0x51),
    "tt350f": (0x5758, 0x57E0, 0x580A, 0x92E8, 0xA260, 0x0, 0xA4, 0x60),
    "tt350p": (0x56CC, 0x5738, 0x5762, 0x974C, 0xA69C, 0x230, 0x190, 0x151),
    "v350c": (0x5D92, 0x5DC8, 0x5DF4, 0x98F0, 0xA960, 0x120, 0xAC, 0x68),
    "v350n": (0x5382, 0x53B0, 0x53DC, 0x8E20, 0x9E70, 0x4, 0x8E, 0x51),
    "v350s": (0x5A9A, 0x5AD8, 0x5B04, 0x95C0, 0xA57C, 0x12C, 0x8E, 0x49),
    "v350o": (0x59FA, 0x5AB8, 0x5AE4, 0x96F0, 0xA6E4, 0x4, 0x96, 0x51),
    "v350f": (0x57A8, 0x5830, 0x585A, 0x93B0, 0xA3A0, 0x22C, 0x19E, 0x15C),
}


# Exact preparation callers. The C entry depends on the command type,
# the other boards select the ordinary or high-speed entry.
PREP = {
    "tt350c": (
        (0xBE60, 0xDE76),
        (0xBFB4, 0xDD44, 0xDF16),
        (0xBE1C, 0xDD66, 0xDF2E),
        (0xBEF8, 0xDD88, 0xDEBC),
    ),
    "tt350n": ((0xB15C, 0xCBA0), (0xB308, 0xCBA6)),
    "tt350s": ((0xB7C0, 0x3C92, 0xCFDE), (0xB9EC, 0xCFEE)),
    "tt350o": ((0xB620, 0x5A62, 0xD398, 0xD44C, 0xD4A2), (0xB7C0, 0xD3BC, 0xD4AE)),
    "tt350f": ((0xB884, 0x57D6, 0xCFA4), (0xBA24, 0xCFAA)),
    "tt350p": ((0xB9B4, 0xC9DE, 0xD6FC), (0xBB54, 0xD706)),
    "v350c": (
        (0xBFD4, 0xDFE6),
        (0xC128, 0xDEB4, 0xE086),
        (0xBF90, 0xDED6, 0xE09E),
        (0xC06C, 0xDEF8, 0xE02C),
    ),
    "v350n": ((0xB2EC, 0xCD62), (0xB494, 0xCD68)),
    "v350s": ((0xB978, 0x3D72, 0xD1AE), (0xBBA4, 0xD1BE)),
    "v350o": ((0xB798, 0x5AAE, 0xD55C, 0xD610, 0xD666), (0xB938, 0xD580, 0xD672)),
    "v350f": ((0xB9D0, 0x5826, 0xD140), (0xBB70, 0xD146)),
}
PAIR = {
    "tt350o": (0x5A66, 0x4448),
    "tt350f": (0x57DA, 0x41B8),
    "tt350p": (0x5732, 0x411C),
    "v350o": (0x5AB2, 0x44B8),
    "v350f": (0x582A, 0x422C),
}


def prep_sites(did):
    for i, (entry, *sites) in enumerate(PREP[did]):
        for site in sites:
            yield f"prep{i}", F + site, F + entry
    if did in PAIR:
        site, entry = PAIR[did]
        yield "pair", F + site, F + entry
        if did.endswith(("f", "o")):
            if (
                shoot_compact._PREP[did][3][0] != site - 8
                or PREP[did][0][1] != site - 4
            ):
                raise ValueError("Unexpected Multi edge calls")
            yield "multi_edge", F + site - 12, None


def place_calls(body, did, second, report=None):
    for name, site, entry in prep_sites(did):
        position = site - BASE
        original = (
            bytes.fromhex("032803d1") if entry is None else thumb.t_bl(site, entry)
        )
        if second is None:
            body[position : position + 4] = original
            continue
        target = second + asm.OFFSETS[name] - asm.OFFSETS["dispatch"]
        if body[position : position + 4] != original:
            raise ValueError(f"Unknown {did} digital preparation at {site:#x}")
        branch = thumb.t_bl(site, target)
        body[position : position + 4] = branch
        if report is not None:
            report.append(
                dict(
                    addr=site,
                    offset=position,
                    before=original.hex(" "),
                    after=branch.hex(" "),
                    desc="Shoe " + name,
                )
            )


@dataclass(frozen=True)
class Panel:
    spec: object
    controls: object

    @property
    def did(self):
        return self.spec.device["id"]

    @property
    def p(self):
        return self.did == "tt350p"

    @property
    def size(self):
        return self.spec.image_size if self.p else self.spec.dfu_size

    @property
    def extra(self):
        radio = mode_segment.size(self.did) + segment_tcm.size(self.did) + head_segment.size(self.did)
        if self.did.endswith("c"):
            return radio
        return radio + segment_dial.size(self.did) + 2 * segment_space.FREE + (
            len(asm.CODE) - asm.OFFSETS["pair"] if self.did in PAIR else 0
        )

    @property
    def out_size(self):
        return self.size + SIZE + self.extra

    def payload(self, data):
        return data if self.p else unpack_dfu(data)["payload"]

    def emit(self, data, image):
        return bytes(image) if self.p else resize(data, bytes(image))

    def sites(self, value):
        """Return logical hook sites in the same order for installation and undo."""
        e, p = self.controls, self.p
        o, c = self.did.endswith("o"), self.did.endswith("c")
        tx = _MODEL_SPECS[self.did]["send_prop"]
        dec, inc = (0x080096A0, 0x08008BAC) if p else (e.dec_wrap, e.inc_wrap)
        ops = {
            "dec_wrap": dec,
            "inc_wrap": inc,
            "render": (e._CFN_DISP_ENTRY if p else e.cfn_disp_entry) + 14,
            "dec": 0x080046DA if p else dec - (44 if o else 36),
            "inc": inc - 36,
            "wire": tx + 20,
            "receive": (e._RF_A9_ENTRY if p else e.a9_entry) + 2,
        }
        if p:
            # The P variant serializes a pending OD request one call later
            # than the DfuSe variants. Guard the actual radio call.
            if value & 8:
                ops["wire"] = e._CAVE_KUL_START + 36
            ops.update(
                save_p=e._FLASH_SAVE_CALL1,
                save_p2=e._FLASH_SAVE_CALL2,
                load_p=0x0800AB4E,
                reset=e._FACTORY_RST_HOOK,
            )
        else:
            ops.update(
                ee_load=e.ee_loop_addrs[1] - 14,
                ee_store=e.ee_save_va + (34 if e.ee_save_extra_bne else 28),
                reset=e.ee_loop_addrs[0] - 8,
            )
        if value & 12:
            ops.update(
                down=e._KD_M if p else e.kd_m,
                up=e._KU_M if p else e.ku_m + (0 if c else 2),
            )
        gate, _, fire, *_ = SHOE[self.did]
        ops.update(pin_check=F + gate, dispatch=F + fire)
        return ops

    def install(self, data, value, key, report=None, *, rom=None):
        body = bytearray(self.payload(data))
        start = BASE + len(body) + self.extra
        if (
            len(data) != self.size
            or start % 4
            or start + SIZE > LIMIT
            or asm.OFFSETS["pin_check"] > SIZE - TRAILER
        ):
            raise ValueError("Segment panel would exceed the application window")
        ops = self.sites(value)
        e, p = self.controls, self.p
        first = 7 if p else len(self.spec.cfn_max_table) + 3
        c, n = self.did.endswith("c"), self.did.endswith("n")
        table = rows(value, p)
        code = bytearray(asm.CODE)
        names = asm.OFFSETS
        if p:
            code[names["save_p"]:names["reset"]] = asm.FLASH_STORE

        def put(name, data):
            ix = names[name]
            code[ix : ix + len(data)] = data

        def old(name):
            pos = ops[name] - BASE
            return bytes(body[pos : pos + 4])

        def call(name):
            site = ops[name]
            target = thumb._xpro_decode_bl(old(name), site)
            if thumb.t_bl(site, target) != old(name) or not BASE <= target < start:
                raise ValueError(f"{self.did} unexpected {name} call at {site:#x}")
            return target | 1

        def expect(name, expected):
            if old(name)[: len(expected)] != expected:
                raise ValueError(f"{self.did} unexpected {name} instruction")

        tx = _MODEL_SPECS[self.did]["send_prop"]
        if body[tx + 4 - BASE : tx + 6 - BASE] != b"\x05\x4b":
            raise ValueError("Unknown A9 buffer setup")
        buffer = struct.unpack_from("<I", body, ((tx + 8) & ~3) + 20 - BASE)[0]
        segment = e._SEG_SET_ADDR if p else e.seg_set
        if call("render") != segment | 1:
            raise ValueError("Unexpected segment renderer")
        cfg = {
            "segment": segment | 1,
            "digit": (e._DIGIT_DRAW_ADDR if p else e.digit_draw) | 1,
            "index": 0x2000014C if p else e.cfn_idx_addr,
            "blink": 0x20000118 if p else e.cfn_blink_addr,
            "policy": RAM,
            "telemetry": NTTL_RAM_ADDR,
            "buffer": buffer,
            "radio": call("wire"),
            "slave": e._SLAVE_GRP_ADDR if p else e.slave_grp_addr,
            "reset": call("reset"),
        }
        # These literal bytes fit in MOVS. Use the twelve bytes saved
        # for the extended receive interval on the smallest C board.
        for literal_name, immediate, regs in (
            ("first", first, (1, 2)),
            ("count", len(table) // 8, (1, 1)),
            ("available", value & 15, (2, 3, 3)),
        ):
            for j, reg in enumerate(regs):
                put(f"op_{literal_name}{j}", struct.pack("<H", 0x2000 | reg << 8 | immediate))
        put("op_n", struct.pack("<H", 0x2300 | int(n)))
        for name in ("dec", "inc"):
            expect(name + "_wrap", bytes([first - 1]))
            put("op_" + name + "1", old(name))
        if p:
            if cfg["radio"] != e._RF_SEND_HW | 1:
                raise ValueError("Unexpected P A9 radio submission")
            cfg.update(save=call("save_p"), settings=self.spec.settings_base)
            if call("save_p2") != cfg["save"] or cfg["save"] != e._FLASH_SAVE_FN | 1:
                raise ValueError("Unexpected P settings serializer")
            expect("load_p", bytes.fromhex("2c4a0020"))
        else:
            expect("ee_store", bytes.fromhex("31788842"))
            expect("ee_load", bytes.fromhex("a854b15c" if c else "e054f15c"))
            put("op_load_index", struct.pack("<H", 0x2A00 if c else 0x2B00))
            put("op_load1", old("ee_load"))
        if value & 12:
            cfg.update(
                down=call("down"),
                up=call("up"),
                power=e._UI_MP_ADDR if p else e.ui_mp,
                od=0x20000FF0,
            )
            for name, hw in (
                ("modes_offset", 0x3C05 if c else 0x3C04),
                ("last_remote", 0x2102 if c else 0x2103),
                ("first_group", 0x2000 if c else 0x2001),
                ("limit", 0x2400 | (56 if c else 42)),
                ("p", 0x2200 | int(p)),
                ("down_slot", 0x9900 if c else 0x9901),
                ("down_limit", 0x25FF if c else 0x2500),
                ("up_slot", 0x9900 if c else 0x9904),
                ("stride", 0x3005 if c else 0x3004),
            ):
                put("op_" + name, struct.pack("<H", hw))

        def literal(loc):
            hw = struct.unpack_from("<H", body, loc - BASE)[0]
            if hw >> 11 != 9:
                raise ValueError(f"Expected a PC-relative load at {loc:#x}")
            return struct.unpack_from(
                "<I", body, ((loc + 4) & ~3) + 4 * (hw & 255) - BASE
            )[0]

        gate, resume, _, head, send, tick, ready, block = SHOE[self.did]
        full = F + shoot_compact._PREP[self.did][0]
        modes = literal(full + (16 if c else 22))
        mode = literal(full + 10)
        if (
            literal(F + gate) != R + block
            or old("pin_check")[2:] != thumb.t_ldrb_imm(0, 0)
            or literal(full + 2) != mode + 15
            or mode + 15 != cfg["index"] + 1
            or modes + (5 if c else 4) != (e._UI_MP_ADDR if p else e.ui_mp)
            or (not c and literal(full + 16) != modes + 20)
        ):
            raise ValueError("Unexpected 350 shoe or group layout")
        rejoin = self.did[-1] in "sno"
        cfg.update(
            block=R + block,
            meter=_MODEL_SPECS[self.did]["rx"]["ttl_ram"] - 1,
            pin_state=RAM,
            head_enable=R + (0x2E if self.did == "tt350c" else 0x4C) if c else 0,
            head_power=e._UI_MP_ADDR if p else e.ui_mp,
            shoot=self.spec.settings_base + first - 1,
            mode=mode,
            groups=modes,
            resume=F + resume + 1,
            rejoin_ptr=literal(F + gate + 10) if rejoin else 0,
            dispatch_state=RAM,
            original=call("dispatch"),
            ready=R + ready,
            inhibit=R + {"tt350n": 0xB6, "v350n": 0xBB}.get(self.did, block),
            tick=R + tick,
        )
        put("op_variant", thumb.t_movs_imm(3, int(not c)))
        op = names["op_rejoin_reg"]
        put(
            "op_rejoin_reg",
            thumb.t_ldr_lit(7, op, names["cfg_rejoin_ptr"])
            if rejoin
            else thumb.t_nop(),
        )
        for i, (entry, *_) in enumerate(PREP[self.did]):
            if i == 3:
                if not c or F + entry + 1 != cfg["entry2"] + 220:
                    raise ValueError("Unexpected C Multi serializer offset")
            else:
                cfg[f"entry{i}"] = F + entry + 1
        cfg["icer"] = 0xE000E180
        if self.did in PAIR:
            cfg.update(
                pair_tick=R + tick,
                pair_state=RAM,
                release=F + PAIR[self.did][1] + 1,
                pair_shot=_MODEL_SPECS[self.did]["rx"]["ttl_ram"] - 1,
            )
        for name, word in cfg.items():
            put("cfg_" + name, struct.pack("<I", word))
        put("cfg_rows", table)
        tag = LED_TAG if value & segment_dial.PROGRAM else TAG
        low = value & 255
        saved = bytearray(tag + bytes((low, low ^ 255)) + struct.pack("<I", crc32(body)))
        if c:
            regions = segment_space.reserve(body, self.did, value)
            body.extend(bytes(self.extra))
        else:
            regions = (BASE + len(body), BASE + len(body) + segment_space.FREE)
            body.extend(bytes(self.extra))
        locations = dict(zip(("pin_check", "dispatch"), regions))
        split, second = names["pin_check"], names["dispatch"]
        put("cfg_row_ptr", struct.pack("<I", regions[1] + names["cfg_rows"] - second))
        # Both targets are firmware code on the same Thumb image. A
        # relocated BL leaves their former literal words available.
        for label, target in (("op_head_call", head), ("op_send_call", send)):
            put(label, thumb.t_bl(regions[1] + names[label] - second, F + target))
        place_calls(body, self.did, regions[1], report)
        if self.did not in PAIR:
            code = code[: names["pair"]]
        for address, chunk in zip(regions, (code[split:second], code[second:])):
            if len(chunk) > segment_space.FREE and (
                c or address == regions[0] or address + len(chunk) > start - segment_dial.size(self.did)
            ):
                raise ValueError("Segment shoe helper overflow")
            body[address - BASE : address - BASE + len(chunk)] = chunk
        code = code[:split]
        end = first + len(table) // 8
        if self.did in segment_dial.BOARDS:
            segment_dial.install(self, body, start, cfg, value, end, tx, names, locations, report)
        for name, addr in ops.items():
            off = addr - BASE
            if name.endswith("_wrap"):
                replacement = bytes([end + segment_dial.rows(self.did, value) - 1])
            else:
                target = "save_p" if name == "save_p2" else name
                replacement = thumb.t_bl(
                    addr, locations.get(target, start + names[target])
                )
            original = old(name)[: len(replacement)]
            saved.extend(original)
            body[off : off + len(replacement)] = replacement
            if report is not None:
                report.append(
                    {
                        "addr": addr,
                        "offset": off,
                        "before": original.hex(" "),
                        "after": replacement.hex(" "),
                        "desc": "C.Fn " + name,
                    }
                )
        mode_segment.place(self, body, start, ops, end + segment_dial.rows(self.did, value),
                           value, key, report, rom=rom)
        if len(saved) > TRAILER:
            raise ValueError("Segment settings backup overflow")
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": len(body),
                    "before": "",
                    "after": f"+{SIZE} B",
                    "desc": "C.Fn 主控和接收偏好、扩展功率、单档 OD",
                }
            )
        image = body + code.ljust(SIZE - TRAILER, b"\xff") + saved.ljust(TRAILER, b"\xff")
        if value & 1:
            if self.did.endswith(("c", "f")) and len(saved) > TRAILER - 16:
                raise ValueError("Segment settings overlap the head wrapper")
            self.head(image, report)
        return self.emit(data, image)

    def head(self, image, report=None, *, undo=False):
        def edit(addr, old, new):
            if undo:
                old, new = new, old
            pos = addr - BASE
            if image[pos:pos + len(old)] != old:
                raise ValueError(f"{self.did}: unexpected head bytes at {addr:#x}")
            image[pos:pos + len(old)] = new
            if report is not None:
                report.append(dict(addr=addr, offset=pos, before=old.hex(" "), after=new.hex(" "),
                                   desc="Head Direct EV"))

        role = 0x2000014D if self.p else self.controls.cfn_idx_addr + 1
        head_segment.place(self.did, image, BASE + len(image) - SIZE, RAM, role, edit)

    def restore(self, data):
        if len(data) != self.out_size:
            raise ValueError("Unexpected output length")
        payload = self.payload(data)
        undo = payload[-TRAILER:]
        value = undo[4]
        led = undo[:4] == LED_TAG and self.did in segment_dial.BOARDS
        if (not led and undo[:4] != TAG) or value ^ undo[5] != 255 or value & 3 not in (0, 3):
            raise ValueError("Damaged segment settings header")
        if led:
            value |= segment_dial.PROGRAM
        image = bytearray(payload)
        if value & 1:
            self.head(image, undo=True)
        body = image[:-SIZE]
        ops = self.sites(value)
        mode_segment.place(self, body, BASE + len(body), ops,
                           body[ops["inc_wrap"]-BASE], value, undo=True)
        pos = 10
        for name, addr in ops.items():
            n = 1 if name.endswith("_wrap") else 4
            body[addr - BASE : addr - BASE + n] = undo[pos : pos + n]
            pos += n
        place_calls(body, self.did, None)
        segment_dial.calls(self.did, body, BASE + len(body), undo=True)
        if self.did.endswith("c"):
            segment_dial.segment_c.place(self, body, value, undo=True)
            segment_space.reserve(body, self.did, value, undo=True)
        if self.extra:
            del body[-self.extra :]
        if crc32(body) != struct.unpack_from("<I", undo, 6)[0]:
            raise ValueError("Damaged segment settings base image")
        return self.emit(data, body), value

    def apply(self, builder, data, key, options):
        opts = normalize_options(self.spec.device, options)
        patched, report = builder(data, key, options=opts)
        return self.install(patched, flags(opts), key, report, rom=self.payload(data)), report

    def verify(self, verifier, patched, key, options):
        if len(patched) == self.size:
            return verifier(patched, key, options=options)
        try:
            data, value = self.restore(patched)
            opts = normalize_options(
                self.spec.device, detect(value) | dict(options or {})
            )
            if flags(opts) != value or self.install(data, value, key) != patched:
                raise ValueError("C.Fn panel, hooks, or build options differ")
        except (ValueError, AssertionError, IndexError, OSError, struct.error) as exc:
            return [(False, f"C.Fn {exc}")]
        return verifier(data, key, options=opts) + [
            (True, "C.Fn TX, RX, LOW, OD and Ct profile")
        ]
