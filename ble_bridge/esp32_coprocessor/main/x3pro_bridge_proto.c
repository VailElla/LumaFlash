/**
 * @file x3pro_bridge_proto.c
 * @brief Godox X3 Pro USART2 (0xF0) 权威扩展协议与全品牌校验算法实现 (纯 C99)
 */

#include "x3pro_bridge_proto.h"

#include <stdio.h>
#include <string.h>

/* 与 X3 Pro STM32U5 Flash 0x080B2074 (C_v1.22) 及 Godox Light APK 100% 一致的 CRC-8/MAXIM-DOW 表 */
static const uint8_t k_crc8_maxim_table[256] = {
    0x00, 0x5E, 0xBC, 0xE2, 0x61, 0x3F, 0xDD, 0x83, 0xC2, 0x9C, 0x7E, 0x20, 0xA3, 0xFD, 0x1F, 0x41,
    0x9D, 0xC3, 0x21, 0x7F, 0xFC, 0xA2, 0x40, 0x1E, 0x5F, 0x01, 0xE3, 0xBD, 0x3E, 0x60, 0x82, 0xDC,
    0x23, 0x7D, 0x9F, 0xC1, 0x42, 0x1C, 0xFE, 0xA0, 0xE1, 0xBF, 0x5D, 0x03, 0x80, 0xDE, 0x3C, 0x62,
    0xBE, 0xE0, 0x02, 0x5C, 0xDF, 0x81, 0x63, 0x3D, 0x7C, 0x22, 0xC0, 0x9E, 0x1D, 0x43, 0xA1, 0xFF,
    0x46, 0x18, 0xFA, 0xA4, 0x27, 0x79, 0x9B, 0xC5, 0x84, 0xDA, 0x38, 0x66, 0xE5, 0xBB, 0x59, 0x07,
    0xDB, 0x85, 0x67, 0x39, 0xBA, 0xE4, 0x06, 0x58, 0x19, 0x47, 0xA5, 0xFB, 0x78, 0x26, 0xC4, 0x9A,
    0x65, 0x3B, 0xD9, 0x87, 0x04, 0x5A, 0xB8, 0xE6, 0xA7, 0xF9, 0x1B, 0x45, 0xC6, 0x98, 0x7A, 0x24,
    0xF8, 0xA6, 0x44, 0x1A, 0x99, 0xC7, 0x25, 0x7B, 0x3A, 0x64, 0x86, 0xD8, 0x5B, 0x05, 0xE7, 0xB9,
    0x8C, 0xD2, 0x30, 0x6E, 0xED, 0xB3, 0x51, 0x0F, 0x4E, 0x10, 0xF2, 0xAC, 0x2F, 0x71, 0x93, 0xCD,
    0x11, 0x4F, 0xAD, 0xF3, 0x70, 0x2E, 0xCC, 0x92, 0xD3, 0x8D, 0x6F, 0x31, 0xB2, 0xEC, 0x0E, 0x50,
    0xAF, 0xF1, 0x13, 0x4D, 0xCE, 0x90, 0x72, 0x2C, 0x6D, 0x33, 0xD1, 0x8F, 0x0C, 0x52, 0xB0, 0xEE,
    0x32, 0x6C, 0x8E, 0xD0, 0x53, 0x0D, 0xEF, 0xB1, 0xF0, 0xAE, 0x4C, 0x12, 0x91, 0xCF, 0x2D, 0x73,
    0xCA, 0x94, 0x76, 0x28, 0xAB, 0xF5, 0x17, 0x49, 0x08, 0x56, 0xB4, 0xEA, 0x69, 0x37, 0xD5, 0x8B,
    0x57, 0x09, 0xEB, 0xB5, 0x36, 0x68, 0x8A, 0xD4, 0x95, 0xCB, 0x29, 0x77, 0xF4, 0xAA, 0x48, 0x16,
    0xE9, 0xB7, 0x55, 0x0B, 0x88, 0xD6, 0x34, 0x6A, 0x2B, 0x75, 0x97, 0xC9, 0x4A, 0x14, 0xF6, 0xA8,
    0x74, 0x2A, 0xC8, 0x96, 0x15, 0x4B, 0xA9, 0xF7, 0xB6, 0xE8, 0x0A, 0x54, 0xD7, 0x89, 0x6B, 0x35
};

/*
 * Godox 2.4G 0xBC 手动功率码 (0x00..0x82, 0.1 EV 步进) -> 常亮灯视觉感知亮度 (1..100%)
 * 公式: clamp(1, 100, round(100 * 2^(-raw / 20)))
 * 典型档位: 0x00(1/1)=100%, 0x0A(1/2)=71%, 0x14(1/4)=50%, 0x1E(1/8)=35%,
 *          0x28(1/16)=25%, 0x32(1/32)=18%, 0x3C(1/64)=12%, 0x46(1/128)=9%,
 *          0x50(1/256)=6%, 0x5A(1/512)=4%, 0x64(1/1024)=3%, 0x82(1/8192)=1%
 */
static const uint8_t k_godox_pwr_to_dim[131] = {
    100,  97,  93,  90,  87,  84,  81,  78,  76,  73,  71,  68,  66,  64,  62,  59,
     57,  55,  54,  52,  50,  48,  47,  45,  44,  42,  41,  39,  38,  37,  35,  34,
     33,  32,  31,  30,  29,  28,  27,  26,  25,  24,  23,  23,  22,  21,  20,  20,
     19,  18,  18,  17,  16,  16,  15,  15,  14,  14,  13,  13,  12,  12,  12,  11,
     11,  11,  10,  10,   9,   9,   9,   9,   8,   8,   8,   7,   7,   7,   7,   6,
      6,   6,   6,   6,   5,   5,   5,   5,   5,   5,   4,   4,   4,   4,   4,   4,
      4,   3,   3,   3,   3,   3,   3,   3,   3,   3,   3,   2,   2,   2,   2,   2,
      2,   2,   2,   2,   2,   2,   2,   2,   2,   2,   1,   1,   1,   1,   1,   1,
      1,   1,   1
};

static bool is_ext_cmd(uint8_t cmd) {
    return (cmd >= 0xB0U && cmd <= 0xBFU);
}

static bool is_u5_ack_cmd(uint8_t cmd) {
    return (cmd == X3P_CMD_GLOBAL_CTRL) ||
           (cmd == X3P_CMD_GROUP_CTRL) ||
           (cmd == X3P_CMD_DEVICE_NAME) || (cmd == X3P_CMD_SPLIT_LIGHTING) ||
           (cmd >= X3P_CMD_GLOBAL_ENABLE_MODE && cmd <= X3P_CMD_QUERY_STATUS);
}

X3P_API uint8_t x3p_crc8_maxim(const uint8_t *data, size_t len) {
    uint8_t crc = 0x00U;
    if (!data) {
        return 0U;
    }
    for (size_t i = 0; i < len; ++i) {
        crc = k_crc8_maxim_table[crc ^ data[i]];
    }
    return crc;
}

X3P_API uint16_t x3p_crc16_xmodem(const uint8_t *data, size_t len) {
    uint16_t crc = 0x0000U;
    if (!data) {
        return 0U;
    }
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000U) {
                crc = (uint16_t)((crc << 1) ^ 0x1021U);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

X3P_API uint16_t x3p_crc16_modbus(const uint8_t *data, size_t len) {
    uint16_t crc = 0xFFFFU;
    if (!data) {
        return 0xFFFFU;
    }
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)data[i];
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x0001U) {
                crc = (uint16_t)((crc >> 1) ^ 0xA001U);
            } else {
                crc = (uint16_t)(crc >> 1);
            }
        }
    }
    return crc;
}

X3P_API uint8_t x3p_xor8(const uint8_t *data, size_t len) {
    uint8_t acc = 0x00U;
    if (!data) {
        return 0U;
    }
    for (size_t i = 0; i < len; ++i) {
        acc ^= data[i];
    }
    return acc;
}

X3P_API size_t x3p_uart_encode_frame(
    uint8_t cmd,
    const uint8_t *payload,
    uint8_t payload_len,
    uint8_t *out_buf,
    size_t out_cap
) {
    if (!out_buf) {
        return 0;
    }
    if (is_ext_cmd(cmd) && payload_len > X3P_EXT_MAX_PAYLOAD_LEN) {
        return 0; /* 红雷 #4 硬限：扩展帧严禁超 LEN=16 */
    }
    if (payload_len > 0 && !payload) {
        return 0;
    }
    size_t total = (size_t)payload_len + 4U;
    if (out_cap < total) {
        return 0;
    }
    out_buf[0] = X3P_FRAME_HEADER;
    out_buf[1] = cmd;
    out_buf[2] = payload_len;
    if (payload_len > 0) {
        memcpy(&out_buf[3], payload, payload_len);
    }
    out_buf[3U + payload_len] = x3p_crc8_maxim(out_buf, 3U + payload_len);
    return total;
}

X3P_API size_t x3p_uart_encode_ack(uint8_t cmd, uint8_t *out_buf, size_t out_cap) {
    if (!out_buf || out_cap < 2U) {
        return 0;
    }
    out_buf[0] = X3P_FRAME_HEADER;
    out_buf[1] = cmd;
    return 2U;
}

X3P_API size_t x3p_uart_encode_c1_name(const char *name9, uint8_t *out_buf, size_t out_cap) {
    if (!name9 || strlen(name9) != 9U) {
        return 0;
    }
    return x3p_uart_encode_frame(X3P_CMD_DEVICE_NAME, (const uint8_t *)name9, 9U, out_buf, out_cap);
}

X3P_API void x3p_uart_parser_init(x3p_uart_parser_t *parser, x3p_parser_role_t role) {
    if (!parser) {
        return;
    }
    memset(parser, 0, sizeof(*parser));
    parser->role = (uint8_t)role;
}

static void discard_bytes(x3p_uart_parser_t *p, uint8_t n) {
    p->pos -= n;
    if (p->pos) memmove(p->raw_buf, p->raw_buf + n, p->pos);
    p->state = p->pos < 3U ? p->pos : 3U;
}

X3P_API bool x3p_uart_parser_feed_byte(x3p_uart_parser_t *p, uint8_t byte, x3p_frame_t *out) {
    if (!p || !out) return false;
    /* Retain a possible following header when a short frame consumes part of
       the next frame. Never resync inside the payload of a valid frame. */
    if (p->pos >= sizeof(p->raw_buf)) p->pos = 0;
    p->raw_buf[p->pos++] = byte;
    return x3p_uart_parser_drain(p, out);
}

X3P_API bool x3p_uart_parser_drain(x3p_uart_parser_t *p, x3p_frame_t *out) {
    if (!p || !out) return false;
    uint8_t *b = p->raw_buf;
    while (p->pos) {
        p->state = p->pos < 3U ? p->pos : 3U;
        if (b[0] != X3P_FRAME_HEADER || (p->pos > 1U && b[1] == X3P_FRAME_HEADER)) {
            ++p->invalid_bytes;
            discard_bytes(p, 1U);
            continue;
        }
        if (p->pos < 2U) return false;
        p->cmd = b[1];
        if ((p->role == X3P_ROLE_MCU && p->cmd == X3P_CMD_MODULE_CTRL) ||
            (p->role == X3P_ROLE_COPROCESSOR && is_u5_ack_cmd(p->cmd))) {
            memset(out, 0, sizeof(*out));
            out->cmd = p->cmd;
            out->is_ack = 1U;
            discard_bytes(p, 2U);
            return true;
        }
        if (p->pos < 3U) return false;
        p->expected_len = b[2];
        uint8_t max = is_ext_cmd(p->cmd) ? X3P_EXT_MAX_PAYLOAD_LEN : X3P_PARSER_MAX_PAYLOAD;
        if (p->expected_len > max) {
            ++p->invalid_bytes;
            discard_bytes(p, 1U);
            continue;
        }
        uint8_t total = p->expected_len + 4U;
        if (p->pos < total) return false;
        if (x3p_crc8_maxim(b, total - 1U) != b[total - 1U]) {
            ++p->crc_errors;
            ++p->invalid_bytes;
            discard_bytes(p, 1U);
            continue;
        }
        memset(out, 0, sizeof(*out));
        out->cmd = p->cmd;
        out->len = p->expected_len;
        out->crc = b[total - 1U];
        memcpy(out->payload, b + 3U, out->len);
        discard_bytes(p, total);
        return true;
    }
    return false;
}

static uint16_t read_le16(const uint8_t *p) {
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

static bool valid_cct(uint8_t v, bool allow_hold) {
    return (allow_hold && v == 0U) || (v >= 18U && v <= 100U);
}

static bool valid_live(const uint8_t *p) {
    return p[0] <= 127U && x3p_is_target(p[1]) && p[2] <= 1U &&
           p[3] <= 100U && valid_cct(p[4], false) && p[5] <= X3P_MODE_FX;
}

static bool valid_drive(const uint8_t *p) {
    return p[1] <= 127U && x3p_is_target(p[2]) && p[3] <= X3P_MODE_FX &&
           p[4] <= 100U && valid_cct(p[5], p[3] != X3P_MODE_CCT) &&
           read_le16(p + 6) <= 360U && p[8] <= 100U && p[11] <= 3U;
}

static bool valid_step(const uint8_t *p) {
    return p[0] <= 15U && valid_drive(p) && read_le16(p + 9) != 0U;
}

static bool valid_sync(const uint8_t *p) {
    return read_le16(p) != 0U && p[2] <= 100U && valid_cct(p[3], false) &&
           p[4] <= 100U && valid_cct(p[5], false) && p[6] <= 1U;
}

static bool valid_split(const uint8_t *p, uint8_t len) {
    if (!len) return false;
    switch (p[0]) {
        case 0x11:
            return len == 8U && valid_live(p + 1) && p[2] <= 15U && valid_cct(p[7], true);
        case 0x13:
            return len == 16U && valid_step(p + 1) && p[3] <= 15U && p[6] != 0U &&
                   (p[15] == 0xffU || valid_cct(p[15], true)); /* FF links C3 to each D8 sample */
        case 0x14:
            return len == 4U && p[1] <= 2U && p[2] >= 1U && p[2] <= 16U && p[3] != 0U;
        case 0x15:
            return len == 11U && valid_sync(p + 1) && p[8] <= 15U &&
                   valid_cct(p[9], true) && valid_cct(p[10], true);
        default:
            return false;
    }
}

static bool valid_downlink_payload(uint8_t cmd, const uint8_t *p, uint8_t len) {
    switch (cmd) {
        case X3P_CMD_GLOBAL_CTRL: return len == 10U || len == 12U;
        case X3P_CMD_GROUP_CTRL: return (len == 7U || len == 10U) && p[0] <= 15U;
        case X3P_CMD_DEVICE_NAME: return len == 9U;
        case X3P_CMD_GLOBAL_ENABLE_MODE:
            return len >= 2U && len <= 4U && p[0] <= 15U && p[1] <= 127U &&
                   (len < 3U || p[2] <= 2U) && (len < 4U || p[3] <= 1U || p[3] == 255U);
        case X3P_CMD_REALTIME_LIGHT_CTRL: return len == 6U && valid_live(p);
        case X3P_CMD_REALTIME_HSI_FX_FLASH: return len == 6U && read_le16(p) <= 360U && p[2] <= 100U;
        case X3P_CMD_TIMELINE_WRITE_STEP: return len >= 12U && len <= 14U && valid_step(p);
        case X3P_CMD_TIMELINE_CTRL:
            return len >= 1U && len <= 4U && p[0] <= X3P_TL_OP_LOAD_PRESET_PLAY &&
                   (len < 2U || p[1] <= 3U || p[1] == 255U) && (len < 4U || p[3] <= 16U);
        case X3P_CMD_FLASH_SYNC_CFG:
            return (len == 7U || (len == 8U && x3p_is_target(p[7]))) && valid_sync(p);
        case X3P_CMD_QUERY_STATUS: return len <= 1U;
        case X3P_CMD_SPLIT_LIGHTING: return valid_split(p, len);
        default: return false;
    }
}

static bool valid_write(const uint8_t *raw, size_t length) {
    return raw && length >= 4U && length <= X3P_EXT_MAX_PAYLOAD_LEN + 4U &&
           raw[0] == X3P_FRAME_HEADER && raw[2] + 4U == length &&
           x3p_crc8_maxim(raw, length - 1U) == raw[length - 1U];
}

X3P_API bool x3p_valid_downlink(const uint8_t *raw, size_t length) {
    return valid_write(raw, length) && valid_downlink_payload(raw[1], raw + 3, raw[2]);
}

X3P_API bool x3p_decode_host_write(const uint8_t *raw, size_t length, x3p_frame_t *out) {
    if (!out || !valid_write(raw, length)) return false;
    memset(out, 0, sizeof(*out));
    out->cmd = raw[1];
    out->len = raw[2];
    out->crc = raw[length - 1U];
    memcpy(out->payload, raw + 3, out->len);
    return x3p_host_route(out, true) != X3P_REJECT;
}

X3P_API int x3p_host_route(const x3p_frame_t *f, bool forward_to_x3) {
    if (!f || f->is_ack || f->len > X3P_EXT_MAX_PAYLOAD_LEN) return X3P_REJECT;
    if (f->cmd == X3P_CMD_GROUP_PROP_MIRROR) {
        x3p_evt_group_prop_mirror_t prop;
        return x3p_decode_bb_group_prop(f->payload, f->len, &prop) ? X3P_LOCAL : X3P_REJECT;
    }
    if (f->cmd == X3P_CMD_GROUP_BIND_SYNC) {
        x3p_cmd_group_bind_sync_t bind;
        if (!x3p_decode_bc_group_bind(f->payload, f->len, &bind)) return X3P_REJECT;
        /* A slot response (QUERY with extension) must never start another query. */
        return bind.op == X3P_BIND_OP_QUERY && bind.has_ext ? X3P_REJECT : X3P_LOCAL;
    }
    if (!valid_downlink_payload(f->cmd, f->payload, f->len)) return X3P_REJECT;
    if (forward_to_x3) return X3P_FORWARD;
    return f->cmd >= X3P_CMD_GLOBAL_ENABLE_MODE && f->cmd <= X3P_CMD_QUERY_STATUS
           ? X3P_LOCAL : X3P_REJECT;
}

X3P_API int x3p_filter_uplink(x3p_recent_t recent[5], const x3p_frame_t *f,
                              uint32_t arrival_ms, x3p_uplink_t *d) {
    if (!recent || !f || !d || f->len > X3P_PARSER_MAX_PAYLOAD) return X3P_INVALID;
    if (f->is_ack) {
        if (f->cmd == X3P_CMD_QUERY_STATUS) recent[1].len = 0;
        return X3P_ACCEPTED;
    }
    uint32_t window = 100U;
    switch (f->cmd) {
        case X3P_CMD_EVENT_FLASH_PULSE:
            if (!x3p_decode_b8_flash_pulse(f->payload, f->len, &d->flash)) return X3P_INVALID;
            window = 20U; /* same debounce interval as the U5 */
            break;
        case X3P_CMD_EVENT_TIMELINE_DRIVE:
            if (!x3p_decode_ba_timeline_drive(f->payload, f->len, &d->drive)) return X3P_INVALID;
            window = 5U; /* a one-step loop can repeat on the next tick */
            break;
        case X3P_CMD_TELEMETRY_STATUS:
            if (!x3p_decode_b9_telemetry(f->payload, f->len, &d->status)) return X3P_INVALID;
            break;
        case X3P_CMD_GROUP_PROP_MIRROR:
            if (!x3p_decode_bb_group_prop(f->payload, f->len, &d->prop)) return X3P_INVALID;
            break;
        case X3P_CMD_GROUP_BIND_SYNC:
            if (!x3p_decode_bc_group_bind(f->payload, f->len, &d->bind)) return X3P_INVALID;
            if (d->bind.op == X3P_BIND_OP_QUERY && !d->bind.has_ext) return X3P_ACCEPTED;
            break;
        default:
            if (f->cmd == X3P_CMD_MODULE_CTRL && f->len == 1U &&
                (f->payload[0] == 5U || f->payload[0] == 6U)) memset(recent, 0, 5 * sizeof(*recent));
            return X3P_ACCEPTED;
    }
    x3p_recent_t *last = &recent[f->cmd - X3P_CMD_EVENT_FLASH_PULSE];
    if (last->len == f->len && arrival_ms - last->at_ms < window &&
        memcmp(last->payload, f->payload, f->len) == 0) return X3P_DUPLICATE;
    last->len = f->len;
    last->at_ms = arrival_ms;
    memcpy(last->payload, f->payload, f->len);
    return X3P_ACCEPTED;
}

/* ========================================================================= */
/* 上行事件解码 (0xB8 / 0xB9 / 0xBA / 0xBB / 0xBC)                           */
/* ========================================================================= */

X3P_API bool x3p_decode_b8_flash_pulse(const uint8_t *payload, uint8_t len, x3p_evt_flash_pulse_t *out_evt) {
    if (!payload || !out_evt || len != 9U) {
        return false;
    }
    if (!x3p_is_target(payload[3]) || payload[1] > 1U || payload[2] > 127U ||
        payload[4] > 100U || !valid_cct(payload[5], true) ||
        read_le16(payload + 6) == 0U || payload[8] > X3P_MODE_CCT) {
        return false;
    }
    out_evt->fire_cmd = payload[0];
    out_evt->phase = payload[1];
    out_evt->brand_mask = payload[2];
    out_evt->gid = payload[3];
    out_evt->dim = payload[4];
    out_evt->cct_100k = payload[5];
    out_evt->pulse_ticks = (uint16_t)payload[6] | ((uint16_t)payload[7] << 8);
    out_evt->mode = payload[8];
    return true;
}

X3P_API bool x3p_decode_b9_telemetry(const uint8_t *payload, uint8_t len, x3p_telemetry_status_t *out_st) {
    if (!payload || !out_st || len != 12U) {
        return false;
    }
    out_st->ver_code = payload[0];
    out_st->enable = payload[1];
    out_st->brand_mask = payload[2];
    out_st->sync_mode = payload[3];
    out_st->tl_state = payload[4];
    out_st->preset_id = payload[5];
    out_st->cur_step = payload[6];
    out_st->total_steps = payload[7];
    out_st->fl_mode = payload[8];
    out_st->focus_grp = payload[9];
    out_st->fire_count = payload[10];
    out_st->tx_seq = payload[11];
    return true;
}

X3P_API bool x3p_decode_ba_timeline_drive(const uint8_t *payload, uint8_t len, x3p_evt_timeline_drive_t *out_evt) {
    if (!payload || !out_evt || len != 12U) {
        return false;
    }
    if ((payload[0] > 15U && payload[0] != 255U) || !valid_drive(payload)) {
        return false;
    }
    out_evt->step_idx = payload[0];
    out_evt->brand_mask = payload[1];
    out_evt->gid = payload[2];
    out_evt->mode = payload[3];
    out_evt->dim = payload[4];
    out_evt->cct_100k = payload[5];
    out_evt->hue = (uint16_t)payload[6] | ((uint16_t)payload[7] << 8);
    out_evt->sat = payload[8];
    out_evt->fx_grp = payload[9];
    out_evt->fx_sub = payload[10];
    out_evt->flags = payload[11];
    return true;
}

static bool valid_prop(uint8_t gid, uint8_t key, uint8_t value, uint8_t flags) {
    if (flags == X3P_GPM_FLAG_SHORT_D5) return key == X3P_SHORT_LIGHTS_OFF || key == X3P_SHORT_LIGHTS_ON;
    if (flags != 0U) return false;
    if (!x3p_is_target(gid)) return false;
    switch (key) {
        case X3P_PROP_GRP_MODE_B1:
        case X3P_PROP_GRP_MODE_B2: return true;
        case X3P_PROP_GRP_POWER: return x3p_valid_power(value);
        case X3P_PROP_MODEL_DIM: return value <= 100U;
        case X3P_PROP_MODEL_ON: return value <= 1U;
        case X3P_PROP_LED_CCT:
        case X3P_PROP_MODEL_CCT: return valid_cct(value, false);
        default: return false;
    }
}

X3P_API bool x3p_decode_bb_group_prop(const uint8_t *payload, uint8_t len, x3p_evt_group_prop_mirror_t *out_evt) {
    if (!payload || !out_evt || len != 4U || !valid_prop(payload[0], payload[1], payload[2], payload[3])) {
        return false;
    }
    out_evt->gid      = payload[0];
    out_evt->prop_key = payload[1];
    out_evt->prop_val = payload[2];
    out_evt->flags    = payload[3];
    return true;
}

static bool valid_binding(uint8_t op, uint8_t gid, uint8_t slot, uint8_t policy) {
    return op <= X3P_BIND_OP_UNBIND && policy <= X3P_BIND_POLICY_HYBRID &&
           (gid <= 15U || gid == X3P_GID_NONE) &&
           (slot <= 7U || (slot == 255U && op == X3P_BIND_OP_QUERY));
}

X3P_API bool x3p_decode_bc_group_bind(const uint8_t *payload, uint8_t len, x3p_cmd_group_bind_sync_t *out_cmd) {
    if (!payload || !out_cmd || len < 4U || len == 6U || len > 8U) {
        return false;
    }
    if (!valid_binding(payload[0], payload[1], payload[2], payload[3]) ||
        (len >= 5U && payload[4] > 127U) || (len == 8U && payload[7] > 3U)) {
        return false;
    }
    memset(out_cmd, 0, sizeof(*out_cmd));
    out_cmd->op          = payload[0];
    out_cmd->gid         = payload[1];
    out_cmd->slot_idx    = payload[2];
    out_cmd->sync_policy = payload[3];
    if (len >= 5U) {
        out_cmd->brand_mask = payload[4];
        out_cmd->has_ext = 1U;
        out_cmd->wire_len = len;
    }
    if (len >= 7U) {
        out_cmd->mesh_dst = (uint16_t)payload[5] | ((uint16_t)payload[6] << 8);
    }
    if (len >= 8U) {
        out_cmd->flags = payload[7];
    }
    return true;
}

/* ========================================================================= */
/* 下行/双向命令编码 (0xB0 .. 0xB6, 0xBB, 0xBC)                               */
/* ========================================================================= */

X3P_API size_t x3p_encode_b0_global(const x3p_cmd_b0_global_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd || cmd->sync_mode > 2U || cmd->enable > 15U || cmd->brand_mask > 127U ||
        (cmd->fl_mode > 1U && cmd->fl_mode != 255U)) {
        return 0;
    }
    uint8_t p[4] = {cmd->enable, cmd->brand_mask, cmd->sync_mode, cmd->fl_mode};
    return x3p_uart_encode_frame(X3P_CMD_GLOBAL_ENABLE_MODE, p, 4U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b1_realtime(const x3p_cmd_b1_realtime_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd) {
        return 0;
    }
    uint8_t p[6] = {cmd->brand_mask, cmd->ch_grp, cmd->power_on, cmd->dim, cmd->cct_100k, cmd->mode};
    if (!valid_live(p)) return 0;
    return x3p_uart_encode_frame(X3P_CMD_REALTIME_LIGHT_CTRL, p, 6U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b2_hsi_fx(const x3p_cmd_b2_hsi_fx_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd || cmd->hue > 360U || cmd->sat > 100U) {
        return 0;
    }
    uint8_t p[6];
    p[0] = (uint8_t)(cmd->hue & 0xFFU);
    p[1] = (uint8_t)((cmd->hue >> 8) & 0xFFU);
    p[2] = cmd->sat;
    p[3] = cmd->fx_grp;
    p[4] = cmd->fx_sub;
    p[5] = cmd->single_flash_trig;
    return x3p_uart_encode_frame(X3P_CMD_REALTIME_HSI_FX_FLASH, p, 6U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b3_step(const x3p_cmd_b3_step_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd) {
        return 0;
    }
    uint8_t p[14];
    p[0] = cmd->step_idx;
    p[1] = cmd->brand_mask;
    p[2] = cmd->gid;
    p[3] = cmd->mode;
    p[4] = cmd->dim;
    p[5] = cmd->cct_100k;
    p[6] = (uint8_t)(cmd->hue & 0xFFU);
    p[7] = (uint8_t)((cmd->hue >> 8) & 0xFFU);
    p[8] = cmd->sat;
    p[9] = (uint8_t)(cmd->dur_ticks & 0xFFU);
    p[10] = (uint8_t)((cmd->dur_ticks >> 8) & 0xFFU);
    p[11] = cmd->flags;
    p[12] = cmd->fx_grp;
    p[13] = cmd->fx_sub;
    if (!valid_step(p)) return 0;
    return x3p_uart_encode_frame(X3P_CMD_TIMELINE_WRITE_STEP, p, 14U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b4_ctrl(
    uint8_t op,
    uint8_t preset_id,
    uint8_t loop_cnt,
    uint8_t total_steps,
    uint8_t *out_buf,
    size_t out_cap
) {
    if (op > X3P_TL_OP_LOAD_PRESET_PLAY || (preset_id > 3U && preset_id != 255U) || total_steps > 16U) {
        return 0;
    }
    uint8_t p[4] = {op, preset_id, loop_cnt, total_steps};
    return x3p_uart_encode_frame(X3P_CMD_TIMELINE_CTRL, p, 4U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b5_sync_cfg(const x3p_cmd_b5_sync_cfg_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd || !x3p_is_target(cmd->sync_gid)) {
        return 0;
    }
    uint8_t p[8];
    p[0] = (uint8_t)(cmd->pulse_ticks & 0xFFU);
    p[1] = (uint8_t)((cmd->pulse_ticks >> 8) & 0xFFU);
    p[2] = cmd->peak_dim;
    p[3] = cmd->peak_cct_100k;
    p[4] = cmd->base_dim;
    p[5] = cmd->base_cct_100k;
    p[6] = cmd->flags;
    p[7] = cmd->sync_gid;
    if (!valid_sync(p)) return 0;
    return x3p_uart_encode_frame(X3P_CMD_FLASH_SYNC_CFG, p, 8U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_b6_query(uint8_t query_type, uint8_t *out_buf, size_t out_cap) {
    return x3p_uart_encode_frame(X3P_CMD_QUERY_STATUS, &query_type, 1U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_bb_group_prop(const x3p_evt_group_prop_mirror_t *evt, uint8_t *out_buf, size_t out_cap) {
    if (!evt || !valid_prop(evt->gid, evt->prop_key, evt->prop_val, evt->flags)) {
        return 0;
    }
    uint8_t p[4] = {evt->gid, evt->prop_key, evt->prop_val, evt->flags};
    return x3p_uart_encode_frame(X3P_CMD_GROUP_PROP_MIRROR, p, 4U, out_buf, out_cap);
}

X3P_API size_t x3p_encode_bc_group_bind(const x3p_cmd_group_bind_sync_t *cmd, uint8_t *out_buf, size_t out_cap) {
    if (!cmd || !valid_binding(cmd->op, cmd->gid, cmd->slot_idx, cmd->sync_policy) ||
        (cmd->has_ext && (cmd->brand_mask > 127U || cmd->flags > 3U))) {
        return 0;
    }
    uint8_t p[8];
    p[0] = cmd->op;
    p[1] = cmd->gid;
    p[2] = cmd->slot_idx;
    p[3] = cmd->sync_policy;
    if (cmd->has_ext) {
        p[4] = cmd->brand_mask;
        p[5] = (uint8_t)(cmd->mesh_dst & 0xFFU);
        p[6] = (uint8_t)((cmd->mesh_dst >> 8) & 0xFFU);
        p[7] = cmd->flags;
        /* Omitted flags are unknown, not an explicit unbound/offline reply. */
        uint8_t n = cmd->wire_len ? cmd->wire_len : 8U;
        if ((n != 5U && n != 7U && n != 8U) || (n == 5U && cmd->mesh_dst) ||
            (n < 8U && cmd->flags)) return 0;
        return x3p_uart_encode_frame(X3P_CMD_GROUP_BIND_SYNC, p, n, out_buf, out_cap);
    }
    return x3p_uart_encode_frame(X3P_CMD_GROUP_BIND_SYNC, p, 4U, out_buf, out_cap);
}

/* ========================================================================= */
/* Godox 2.4G 组号 & 0xBC 功率码编解码工具                                     */
/* ========================================================================= */

X3P_API bool x3p_is_target(uint8_t gid) {
    return gid <= 15U || gid == X3P_GID_ALL;
}

X3P_API bool x3p_selects(uint8_t target, uint8_t binding) {
    return binding <= 15U && (target == X3P_GID_ALL || target == binding);
}

X3P_API bool x3p_valid_power(uint8_t raw) {
    return raw <= 130U || raw == 0xFEU || raw == 0xFFU;
}

X3P_API int x3p_gid_to_idx(uint8_t gid) {
    if (gid >= 0x0AU && gid <= 0x0FU) {
        return (int)(gid - 0x0AU); /* 0..5 -> A..F */
    }
    if (gid <= 0x09U) {
        return (int)(gid + 6U);    /* 6..15 -> 0..9 */
    }
    if (gid == X3P_GID_ALL) return X3P_INDEX_ALL;
    return gid == X3P_GID_NONE ? X3P_INDEX_UNBOUND : X3P_INDEX_INVALID;
}

X3P_API uint8_t x3p_idx_to_gid(int idx) {
    if (idx >= 0 && idx < 6) {
        return (uint8_t)(0x0AU + idx);
    }
    if (idx >= 6 && idx < 16) {
        return (uint8_t)(idx - 6);
    }
    if (idx == X3P_INDEX_ALL) return X3P_GID_ALL;
    return idx == X3P_INDEX_UNBOUND ? X3P_GID_NONE : X3P_GID_INVALID;
}

X3P_API const char *x3p_gid_label(uint8_t gid) {
    static const char *const k_af[6] = {"A", "B", "C", "D", "E", "F"};
    static const char *const k_09[10] = {"0", "1", "2", "3", "4", "5", "6", "7", "8", "9"};
    if (gid >= 0x0AU && gid <= 0x0FU) {
        return k_af[gid - 0x0AU];
    }
    if (gid <= 0x09U) {
        return k_09[gid];
    }
    if (gid == X3P_GID_ALL) {
        return "ALL";
    }
    return gid == X3P_GID_NONE ? "NONE" : "?";
}

X3P_API uint8_t x3p_godox_power_to_dim(uint8_t power_raw) {
    if (power_raw == 0xFFU) {
        return 0U;
    }
    if (power_raw == 0xFEU) {
        return 100U; /* 1.1/1 超频满放 */
    }
    if (power_raw <= 0x82U) {
        return k_godox_pwr_to_dim[power_raw];
    }
    return X3P_DIM_INVALID;
}

X3P_API uint8_t x3p_dim_to_godox_power(uint8_t dim) {
    if (dim == 0U) {
        return 0xFFU;
    }
    if (dim >= 100U) {
        return 0x00U;
    }
    uint8_t best_idx = 0U;
    uint8_t best_diff = 255U;
    for (uint8_t i = 0U; i <= 0x82U; ++i) {
        uint8_t v = k_godox_pwr_to_dim[i];
        uint8_t diff = (v > dim) ? (uint8_t)(v - dim) : (uint8_t)(dim - v);
        if (diff < best_diff) {
            best_diff = diff;
            best_idx = i;
            if (diff == 0U) {
                break;
            }
        }
    }
    return best_idx;
}

X3P_API size_t x3p_format_godox_power(uint8_t power_raw, char *out, size_t cap) {
    if (!out || cap == 0U) {
        return 0U;
    }
    int n = 0;
    if (power_raw == 0xFFU) {
        n = snprintf(out, cap, "OFF");
    } else if (power_raw == 0xFEU) {
        n = snprintf(out, cap, "1.1/1");
    } else if (power_raw > 0x82U) {
        n = snprintf(out, cap, "?");
    } else {
        unsigned int q = (unsigned int)(power_raw / 10U);
        unsigned int rem = (unsigned int)(power_raw % 10U);
        if (rem == 0U) {
            unsigned int denom = 1U << q;
            n = snprintf(out, cap, "1/%u", denom);
        } else {
            unsigned int denom = 1U << (q + 1U);
            unsigned int plus = 10U - rem;
            n = snprintf(out, cap, "1/%u+0.%u", denom, plus);
        }
    }
    if (n < 0) {
        out[0] = '\0';
        return 0U;
    }
    return ((size_t)n < cap) ? (size_t)n : (cap - 1U);
}
