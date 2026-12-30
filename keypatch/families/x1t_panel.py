"""X1T-F/O Fn pages, passive RSSI survey and final A9 policy."""

from __future__ import annotations

import struct
import tcm
from dataclasses import dataclass
from zlib import crc32

from common import normalize_options
from dfuse import unpack_dfu

from families import cm0_dfuse as thumb
from families import x1t_panel_code as asm
from families import dial_usb, mode_rotary
from families.panel_image import BASE, LIMIT, resize

RAM = 0x20000D80
PAGES = RAM + 32
TRAILER = 112
SIZE = len(asm.CODE) + 192 + TRAILER + dial_usb.SLOT + mode_rotary.SIZE
TAG = b"X1M2"
# 0..9, A..F, blank, n, -, U, S, t, Y, O, L, H, P, r.
SEGMENTS = bytes.fromhex(
    "af 06 6d 4f c6 cb eb 0e ef cf ee e3 a9 67 e9 e8 "
    "00 62 40 a7 cb e1 c7 af a1 e6 ec 60"
)


def flags(opts):
    return (
        1
        | (int(opts["unlock_1024"]) << 1)
        | (int(opts["overdrive_11"]) << 2)
        | (int(opts["anti_replay"]) << 3)
        | ((int(opts["tx_id"]) if opts["anti_replay"] else 0) << 4)
        | (int(opts.get("led_mgr", False)) << 6)
        | (int(opts.get("usb_trigger", False)) << 7)
    )


def detect(mask):
    return {
        "unlock_1024": bool(mask & 2),
        "overdrive_11": bool(mask & 4),
        "anti_replay": bool(mask & 8),
        "tx_id": str(mask >> 4 & 3),
        "led_mgr": bool(mask & 64),
        "usb_trigger": bool(mask & 128),
    }


def rows(mask):
    # Bit, label, two choices, padding. Seven-segment masks follow the
    # device ROM so the new t/L glyphs leave all old characters intact.
    choices = (
        (1, 0xE1, 0xA1, 0xCB, 0xE1, 0xA1, 0x06, 0),  # tL St/L1
        (2, 0xA1, 0x63, 0xAF, 0xE8, 0xAF, 0x62, 0),  # Lo OF/On
        (4, 0x63, 0x67, 0xAF, 0xE8, 0xAF, 0x62, 0),  # od OF/On
    )
    return b"".join(bytes(r) for r in choices if mask & r[0])


@dataclass(frozen=True)
class Panel:
    spec: object
    e: object

    def hooks(self):
        e = self.e
        return {
            "render": e.cfn_disp_va + 14,
            "dec": e.kd_wrap_va - 56,
            "inc": e.ku_max_va - 10,
            "load": e.ee_load_max_va,
            "save": e.ee_save_lim_va - 16,
            "reset": e.fr_lim_va - 8,
            "wire": e.send_a9_va + 20,
            "step": e.step_up_va + 20,
            "single": e.step_up_va + 42,
            "all_down": e.all_dn_vas[0] - 4,
            "all_limit": e.all_dn_vas[2] - 4,
            "all_up_first": e.all_up_vas[0] - 2,
            "all_up_other": e.all_up_vas[1] - 2,
            "poll": 0x0800D190 if self.spec.device["id"] == "x1tf" else 0x0800CCF4,
        }

    def camera(self, start):
        from .trigger_contact import dispatch
        from .trigger_sync import F, _T1Asm, bracket

        d = self.spec.device["id"]
        f = d == "x1tf"
        routines = (
            ((0xB04C, 0xBFAE), (0xB178, 0xC02E))
            if f
            else ((0xADE0, 0xC324, 0xC3CC), (0xAF00, 0xC32A, 0xC3D6))
        )
        a = _T1Asm(start + len(asm.CODE))
        patches = []
        dispatch(
            a,
            patches,
            d,
            start + asm.OFFSETS["shoe"],
            *((0x5222, 0x5248, 0x53FA) if f else (0x567C, 0x5698, 0x582E)),
        )
        bracket(
            a,
            patches,
            d,
            self.spec.settings_base + 1,
            layout=(7, routines),
            preload=0xBB70 if f else None,
        )
        if f:
            pc = F + 0xC032
            patches.append(
                (
                    pc,
                    thumb.t_bl(pc, F + 0xBB70),
                    thumb.t_nop() * 2,
                    "X1T F preload before unmask",
                )
            )
        for site, dest in (((0xB006, 0x9DBC), (0xAFFE, 0xBB34)) if f else ((0xAD9E, 0xA1D4),)):
            tcm.bind_main(a, patches, [F + site], F + dest, thumb.t_bl, start + asm.OFFSETS["meter_commit"])
        return a.finish()[0], patches

    def replacements(self, start, mask):
        e = self.e
        last = e.cfn_count_orig + len(rows(mask)) // 8 + (20 if mask & 64 else 12)
        ops = {
            addr: thumb.t_bl(
                addr, start + asm.OFFSETS["step" if name == "single" else name]
            )
            for name, addr in self.hooks().items()
        }
        ops.update(
            {
                e.kd_wrap_va: bytes([last]),
                e.ku_wrap_va: bytes([last]),
                e.all_dn_vas[0]: thumb.t_nop(),
                e.all_dn_vas[2]: thumb.t_nop(),
            }
        )
        # C.Fn-05 always shows the two native minima, including in a
        # build that also supports 1/1024. Lo temporarily extends both.
        for off, digit in ((10, 2), (18, 5), (26, 6)):
            ops[e.cfn_disp_05_va + off] = bytes([digit])
        for addr, _, new, _ in self.camera(start)[1]:
            ops[addr] = new
        return ops

    def install(self, data, mask, report=None, *, key):
        body = bytearray(unpack_dfu(data)["payload"])
        start = BASE + len(body)
        if (
            len(data) != self.spec.dfu_size
            or start % 4
            or start + SIZE > LIMIT
            or len(asm.CODE) > SIZE - TRAILER
        ):
            raise ValueError("X1T extension exceeds the application range")
        hooks = self.hooks()
        e = self.e

        def original(addr, n=4):
            return bytes(body[addr - BASE : addr - BASE + n])

        def call(name):
            site = hooks[name]
            target = thumb._xpro_decode_bl(original(site), site)
            if not BASE <= target < start or thumb.t_bl(site, target) != original(site):
                raise ValueError(f"Unexpected X1T {name} branch")
            return target | 1

        for name, expected in {
            "dec": "ab7dc45c",
            "inc": "cc5c5e37",
            "save": "295d8842",
            "all_down": "525c0bd0",
            "all_limit": "012806d0",
            "all_up_first": "095c",
            "all_up_other": "1a5c",
        }.items():
            if original(hooks[name], len(expected) // 2) != bytes.fromhex(expected):
                raise ValueError(f"Unexpected X1T {name} site")
        if (
            call("render") != e.lcd_draw_char | 1
            or call("step") != call("single")
            or call("step") != (e.step_up_va + 52) | 1
        ):
            raise ValueError("X1T renderer or step engine changed")

        def literal(site, opcode):
            n, op = original(site, 2)
            if op != opcode:
                raise ValueError("Unknown X1T literal load")
            return int.from_bytes(original(((site + 4) & ~3) + 4 * n), "little")

        camera, sites = self.camera(start)
        for addr, expected, _, _ in sites:
            if original(addr) != expected:
                raise ValueError(f"Unexpected X1T camera call {addr:#x}")
        f = self.spec.device["id"] == "x1tf"
        if call("poll") != (0x0800ADC1 if f else 0x0800ABB1):
            raise ValueError("X1T settings service changed")
        meter = tcm.COMPACT["F" if f else "O"]
        profile = {
            "scale": int.from_bytes(bytes((meter.units, *meter.offsets)), "little"),
            "group_idx": e.grp_cfn_idx,
            "group": self.spec.settings_base + e.grp_cfn_idx,
            "external": 0x20000059 if f else 0x20000053,
            "spare": RAM + 8,
            "early_state": RAM,
            "early_width": 0x20000037 if f else 0x20000030,
            "early_modes": 0x20000058 if f else 0x20000052,
            "read": 0x0800509D if f else 0x08005511,
            "shot": 0x200000B6 if f else 0x200000AA,
            "width": 0x20000037 if f else 0x20000030,
            "modes": 0x20000058 if f else 0x20000052,
            "shoot": self.spec.settings_base + (9 if f else 8),
            "draw": call("render"),
            "set": e.lcd_set_seg | 1,
            "index": e.cfn_cur_item_va,
            "blink": literal(e.cfn_disp_va + 54, 0x48),
            "low": 0x200000C0 if f else 0x200000B4,
            "first": e.cfn_count_orig + 1,
            "count": len(rows(mask)) // 8,
            "state": RAM,
            "max": call("load"),
            "reset": call("reset"),
            "features": mask & 7,
            "settings": self.spec.settings_base,
            "step": call("step"),
            "buffer": literal(e.send_a9_va + 4, 0x4B),
            "cache": literal(e.send_a9_va + 4, 0x4B) - 11,
            "radio": call("wire"),
            "tick": call("poll"),
            "link": (start + SIZE - TRAILER - mode_rotary.SIZE) | 1,
        }
        code = bytearray(asm.CODE + camera)
        limit = SIZE - TRAILER - dial_usb.SLOT - mode_rotary.SIZE
        if len(code) > limit:
            raise ValueError(f"X1T code overflow {len(code)}")
        for name, value in profile.items():
            struct.pack_into("<I", code, asm.OFFSETS["cfg_" + name], value)
        pos = asm.OFFSETS["cfg_rows"]
        code[pos : pos + len(rows(mask))] = rows(mask)
        ar = self.spec.ar_spec
        struct.pack_into(
            "<24I4B28s", code, asm.OFFSETS["cfg_pages"],
            PAGES, profile["index"], profile["blink"], self.spec.settings_base,
            RAM, profile["modes"], profile["spare"], profile["group"], profile["width"],
            0x200000C4 if f else 0x200000B8, profile["buffer"] - 5,
            ar.cc_init_ch_va, self.spec.settings_base + self.spec.id_idx, profile["shot"],
            0x200000BE if f else 0x200000B2, profile["shoot"] + 1,
            start + asm.OFFSETS["glyph"] + 1, e.send_a9_va + 1,
            profile["read"], profile["reset"], ar.set_ch_va + 1, self.spec.write_cmd + 1,
            self.spec.delay_us + 1, ar.spi_rd_va + 1,
            profile["first"] + profile["count"], 6 | ((mask & 64) << 1),
            profile["features"], 0x52 if f else 0x53, SEGMENTS,
        )
        saved = bytearray(
            TAG + bytes([mask, mask ^ 255]) + struct.pack("<I", crc32(body))
        )
        if mask & 128:
            usb, (addr, old, new, why) = dial_usb.appended(self.spec.device["id"], self.spec, start + limit, e)
            if original(addr) != old:
                raise ValueError("Unexpected X1T USB foreground site")
            body[addr - BASE:addr - BASE + 4] = new
            code = code.ljust(limit, b"\xff") + usb
            if report is not None:
                report.append(dict(addr=addr, offset=addr - BASE, desc=why,
                                   before=old.hex(" "), after=new.hex(" ")))
        linked = mode_rotary.driver(
            profile["link"] - 1, key, mask & 8, mask >> 4 & 3, self.spec,
            state=mode_rotary.Q, flags=RAM, channel=ar.cc_init_ch_va,
            busy=0x200000BE if f else 0x200000B2, shot=profile["shot"],
            fifo=profile["buffer"], tick=0x20000000, a9=e.send_a9_va,
        )
        code = code.ljust(limit + dial_usb.SLOT, b"\xff") + linked
        for addr, new in self.replacements(start, mask).items():
            old = original(addr, len(new))
            saved.extend(old)
            body[addr - BASE : addr - BASE + len(new)] = new
            if report is not None:
                report.append(
                    {
                        "addr": addr,
                        "offset": addr - BASE,
                        "desc": "X1T C.Fn / A9",
                        "before": old.hex(" "),
                        "after": new.hex(" "),
                    }
                )
        if len(saved) > TRAILER:
            raise ValueError("X1T rollback metadata overflow")
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": len(body),
                    "desc": "C.Fn TTL TX / LOW / OD",
                    "before": "",
                    "after": f"+{SIZE} B",
                }
            )
        return resize(
            data,
            bytes(
                body
                + code.ljust(SIZE - TRAILER, b"\xff")
                + saved.ljust(TRAILER, b"\xff")
            ),
        )

    def restore(self, data):
        if len(data) != self.spec.dfu_size + SIZE:
            raise ValueError("X1T image length changed")
        payload = unpack_dfu(data)["payload"]
        body = bytearray(payload[:-SIZE])
        saved = payload[-TRAILER:]
        mask = saved[4]
        if saved[:4] != TAG or mask ^ saved[5] != 255 or not mask & 1:
            raise ValueError("Invalid X1T menu header")
        if mask & 128:
            _, board = dial_usb.profile(self.spec.device["id"], self.spec, self.e)
            off = board.hook_va - BASE
            body[off:off + 4] = bytes.fromhex(board.hook_orig_hex)
        pos = 10
        for addr, new in self.replacements(BASE + len(body), mask).items():
            body[addr - BASE : addr - BASE + len(new)] = saved[pos : pos + len(new)]
            pos += len(new)
        if crc32(body) != struct.unpack_from("<I", saved, 6)[0]:
            raise ValueError("Invalid X1T menu backup")
        return resize(data, bytes(body)), mask

    def apply(self, data, key, options):
        opts = normalize_options(self.spec.device, options)
        raw, report = thumb.apply_model(self.spec, data, key, options=opts)
        return self.install(raw, flags(opts), report, key=key), report

    def verify(self, patched, key, options):
        if len(patched) == self.spec.dfu_size:
            return thumb.verify_model(self.spec, patched, key, options=options)
        try:
            data, mask = self.restore(patched)
            opts = normalize_options(
                self.spec.device, detect(mask) | dict(options or {})
            )
            if flags(opts) != mask or self.install(data, mask, key=key) != patched:
                raise ValueError("X1T menu, hooks or selected options differ")
        except (ValueError, IndexError, AssertionError, struct.error) as exc:
            return [(False, str(exc))]
        return thumb.verify_model(self.spec, data, key, options=opts) + [
            (True, "X1T C.Fn TX / LOW / OD")
        ]
