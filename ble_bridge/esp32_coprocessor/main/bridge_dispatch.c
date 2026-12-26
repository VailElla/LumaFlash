#include "bridge_dispatch.h"

#include <string.h>

/* Demo networks shared with gateway.TriBrandConfig. */
X3P_API void x3p_bridge_init(x3p_bridge_t *b) {
    static const uint8_t godox_net[16] = {
        0xbc,0x6b,0xf9,0x9f,0x84,0x0f,0x9c,0xa3,0x79,0x56,0x24,0x68,0xa1,0x10,0xd2,0xa9
    };
    static const uint8_t godox_app[16] = {
        0x9f,0x36,0x0e,0x3d,0x7d,0x27,0xa7,0xe9,0xaa,0x56,0xab,0x73,0x42,0xf1,0xe3,0xe4
    };
    static const uint8_t amaran_net[16] = {
        0x7d,0xd7,0x36,0x4c,0xd8,0x42,0xad,0x18,0xc1,0x7c,0x2b,0x82,0x0c,0x84,0xc3,0xd6
    };
    static const uint8_t amaran_app[16] = {
        0x63,0x96,0x47,0x71,0x73,0x4f,0xbd,0x76,0xe3,0xb4,0x05,0x19,0xd1,0xd9,0x4a,0x48
    };
    memset(b, 0, sizeof(*b));
    godox_mesh_ctx_init(&b->godox, godox_net, godox_app, 0, 0x00f0, 0xc001, 10);
    godox_mesh_ctx_init(&b->amaran, amaran_net, amaran_app, 0, AMARAN_LOCAL_SRC, AMARAN_GROUP_ALL, 10);
    b->godox_seq = 0x100;
    b->amaran_seq = 0xc00000;
    b->zhiyun_seq = 1;
    b->inkee_seq = 1;
    b->godox_v3_flash = true;
}

X3P_API void x3p_bridge_reset_link(x3p_bridge_t *b) {
    memset(b->recent, 0, sizeof(b->recent));
    b->zhiyun_cct = 0;
}

static uint16_t clamp(uint16_t v, uint16_t lo, uint16_t hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

static void emit(x3p_batch_t *out, uint8_t brand, uint8_t transport, const uint8_t *p, size_t n) {
    if (!n || n > sizeof(out->packets[0].bytes) || out->count >= X3P_MAX_PACKETS) return;
    x3p_packet_t *packet = &out->packets[out->count++];
    packet->brand = brand;
    packet->transport = transport;
    packet->len = (uint8_t)n;
    memcpy(packet->bytes, p, n);
}

/* Normalise B8 and BA only after the respective decoders validated the wire. */
typedef struct {
    bool pulse, rising;
    uint8_t mask, mode, dim, sat, group, sub;
    uint16_t kelvin, hue;
} light_event_t;

static void mesh(x3p_bridge_t *b, const light_event_t *e, x3p_batch_t *out, uint8_t brand) {
    uint8_t app[32], pdus[4][30], lengths[4], adv[31];
    size_t n, count;
    if (brand == X3P_BRAND_MASK_AMARAN_MESH) {
        uint16_t intensity = e->dim * 10U;
        if (!e->pulse && e->mode == X3P_MODE_OFF) {
            n = amaran_encode_power(false, app, sizeof(app));
        } else if (!e->dim) {
            n = amaran_encode_brightness(0, app, sizeof(app));
        } else if (e->mode == X3P_MODE_HSI) {
            n = amaran_encode_hsi(intensity, e->hue, e->sat, app, sizeof(app));
        } else {
            /* The supported Telink profile has no native FX command. */
            n = amaran_encode_cct(intensity, clamp(e->kelvin, 2300, 10000), 0, app, sizeof(app));
        }
        if (!n) return;
        lengths[0] = (uint8_t)amaran_mesh_pack_proxy_pdu(&b->amaran, app, b->amaran_seq, pdus[0], 30);
        if (!lengths[0]) return;
        ++b->amaran_seq;
        count = 1;
    } else {
        if (e->rising && e->dim && b->godox_v3_flash) {
            n = godox_encode_fx_v3_flash(e->dim, 0, 100, GODOX_FX_TRIG_FIRE_ONCE,
                                         1, 0, e->kelvin / 100U, 50, app, sizeof(app));
        } else if (!e->pulse && (e->mode == X3P_MODE_OFF || !e->dim)) {
            n = godox_encode_power(false, app, sizeof(app));
        } else if (e->pulse || e->mode == X3P_MODE_CCT) {
            n = godox_encode_cct(e->dim, 0, e->kelvin, 0, false, 0, app, sizeof(app));
        } else if (e->mode == X3P_MODE_HSI) {
            n = godox_encode_hsi(e->dim, 0, e->hue, e->sat, 0, app, sizeof(app));
        } else if (e->group == 4U) {
            n = godox_encode_rgb_chase(e->dim, e->sub ? clamp(e->sub * 5U, 1, 100) : 50, app, sizeof(app));
        } else {
            uint8_t speed = e->sub ? clamp(e->sub * 10U, 1, 100) : 50;
            n = godox_encode_fx_v3_flash(e->dim, 0, speed, GODOX_FX_TRIG_AUTO,
                                         1, 0, e->kelvin / 100U, 50, app, sizeof(app));
        }
        count = godox_mesh_pack_proxy_pdus(&b->godox, app, n, b->godox_seq, pdus, lengths, 4);
        b->godox_seq += (uint32_t)count;
    }
    for (size_t i = 0; i < count; ++i) emit(out, brand, X3P_PROXY, pdus[i], lengths[i]);
    for (size_t i = 0; i < count; ++i) {
        n = godox_mesh_proxy_to_adv_bearer(pdus[i], lengths[i], adv, sizeof(adv));
        emit(out, brand, X3P_ADV, adv, n);
    }
}

static void zhiyun(x3p_bridge_t *b, const light_event_t *e, x3p_batch_t *out) {
    uint8_t buf[32];
    size_t n;
    if (!e->pulse && e->dim && e->mode == X3P_MODE_HSI) {
        b->zhiyun_cct = 0;
        n = zybl_encode_hsi(e->hue, e->sat, e->dim, b->zhiyun_seq++, 0, 1, buf, sizeof(buf));
    } else if (!e->pulse && e->dim && e->mode == X3P_MODE_FX) {
        b->zhiyun_cct = 0;
        const uint8_t play = 0;
        n = zybl_encode_frame(ZYBL_CMD_NATIVE_FX_MODE, b->zhiyun_seq++, &play, 1, buf, sizeof(buf));
    } else {
        uint16_t k = clamp(e->kelvin, 2500, 10000);
        if (e->dim && (!e->pulse || b->zhiyun_cct != k)) {
            n = zybl_encode_cct(k, b->zhiyun_seq++, 0, 1, buf, sizeof(buf));
            emit(out, X3P_BRAND_MASK_ZHIYUN_ZYBL, X3P_GATT, buf, n);
            b->zhiyun_cct = k;
        }
        n = zybl_encode_brightness(e->dim, b->zhiyun_seq++, 0, 1, buf, sizeof(buf));
    }
    emit(out, X3P_BRAND_MASK_ZHIYUN_ZYBL, X3P_GATT, buf, n);
}

static void sidande(const light_event_t *e, x3p_batch_t *out, bool lcp) {
    uint8_t buf[32];
    size_t n;
    if (!e->dim || e->mode <= X3P_MODE_CCT) {
        n = sis_encode_cct(e->dim, clamp(e->kelvin, 2500, 9900), 0, lcp, buf, sizeof(buf));
    } else if (e->mode == X3P_MODE_HSI) {
        n = sis_encode_hsi(e->dim, e->hue, e->sat, lcp, buf, sizeof(buf));
    } else if (lcp && e->group == 4U && e->sub >= 1U && e->sub <= 10U) {
        const uint8_t rb[] = {0, 2};
        n = sis_encode_custom_flow(e->dim, rb, 2, 3, e->sub, 0, buf, sizeof(buf));
    } else {
        n = sis_encode_fx(e->dim, clamp(e->group, 1, 9), clamp(e->sub, 1, 4), lcp, buf, sizeof(buf));
    }
    emit(out, X3P_BRAND_MASK_SIDANDE_SIS, lcp ? X3P_GATT_LCP : X3P_GATT, buf, n);
}

static void nor(x3p_batch_t *out, uint8_t cmd, uint16_t value) {
    uint8_t raw[6];
    size_t n = nor_encode_frame(cmd, value, raw, sizeof(raw));
    emit(out, X3P_BRAND_MASK_SIDANDE_NOR, X3P_GATT, raw, n);
}

static void nor_photo(const light_event_t *e, x3p_batch_t *out) {
    nor(out, 5, e->dim);
    nor(out, 1, e->dim ? e->mode - 1U : 0U);
    if (!e->dim) return;
    if (e->mode == X3P_MODE_CCT) {
        nor(out, 2, 1);
        nor(out, 3, clamp(e->kelvin, 2500, 9900));
    } else if (e->mode == X3P_MODE_HSI) {
        nor(out, 2, 1);
        nor(out, 3, e->hue);
        nor(out, 2, 2);
        nor(out, 3, e->sat);
    } else {
        nor(out, 2, clamp(e->group, 1, 5));
        nor(out, 3, clamp(e->sub, 1, 3));
    }
}

static void inkee(x3p_bridge_t *b, const light_event_t *e, x3p_batch_t *out) {
    uint8_t ad[INKEE_AD_PDU_LEN];
    size_t n;
    if (!e->pulse && (e->mode == X3P_MODE_OFF || e->dim)) {
        n = inkee_encode_power(e->mode != X3P_MODE_OFF, NULL, 1, b->inkee_seq++, ad, sizeof(ad));
        emit(out, X3P_BRAND_MASK_INKEE_GC, X3P_ADV, ad, n);
        if (e->mode == X3P_MODE_OFF) return;
    }
    if (e->dim && e->mode == X3P_MODE_HSI) {
        n = inkee_encode_hsi(e->hue, e->sat, e->dim, NULL, 1, b->inkee_seq++, ad, sizeof(ad));
    } else if (e->dim && e->mode == X3P_MODE_FX) {
        n = inkee_encode_fx(e->group ? e->group : 1, clamp(e->sub * 10U, 1, 100), e->dim,
                            NULL, 1, b->inkee_seq++, ad, sizeof(ad));
    } else {
        if (e->dim) {
            n = inkee_encode_cct(e->kelvin, NULL, 1, b->inkee_seq++, ad, sizeof(ad));
            emit(out, X3P_BRAND_MASK_INKEE_GC, X3P_ADV, ad, n);
        }
        n = inkee_encode_brightness(e->dim, NULL, 1, b->inkee_seq++, ad, sizeof(ad));
    }
    emit(out, X3P_BRAND_MASK_INKEE_GC, X3P_ADV, ad, n);
}

X3P_API int x3p_bridge_route(x3p_bridge_t *b, const x3p_frame_t *f, uint32_t arrival_ms, x3p_batch_t *out) {
    if (!out) return X3P_INVALID;
    out->count = 0;
    if (!b) return X3P_INVALID;
    x3p_uplink_t decoded;
    int result = x3p_filter_uplink(b->recent, f, arrival_ms, &decoded);
    if (result != X3P_ACCEPTED || f->is_ack) return result;

    light_event_t e = {0};
    if (f->cmd == X3P_CMD_EVENT_FLASH_PULSE) {
        const x3p_evt_flash_pulse_t *p = &decoded.flash;
        e.pulse = true;
        e.rising = p->phase == 1U;
        e.mask = p->brand_mask;
        e.mode = X3P_MODE_CCT;
        e.dim = p->mode == X3P_MODE_OFF ? 0 : p->dim;
        e.kelvin = p->cct_100k ? p->cct_100k * 100U : 5600U;
    } else if (f->cmd == X3P_CMD_EVENT_TIMELINE_DRIVE) {
        const x3p_evt_timeline_drive_t *d = &decoded.drive;
        e.mask = d->brand_mask;
        e.mode = d->mode;
        e.dim = d->mode == X3P_MODE_OFF ? 0 : d->dim;
        e.kelvin = d->cct_100k ? d->cct_100k * 100U : 5600U;
        e.hue = d->hue;
        e.sat = d->sat;
        e.group = d->fx_grp;
        e.sub = d->fx_sub;
    }

    if (e.mask & X3P_BRAND_MASK_GODOX_MESH) mesh(b, &e, out, X3P_BRAND_MASK_GODOX_MESH);
    if (e.mask & X3P_BRAND_MASK_ZHIYUN_ZYBL) zhiyun(b, &e, out);
    if (e.mask & X3P_BRAND_MASK_SIDANDE_SIS) {
        sidande(&e, out, false);
        sidande(&e, out, true);
    }
    if (e.mask & X3P_BRAND_MASK_SIDANDE_NOR) nor_photo(&e, out);
    if (e.mask & X3P_BRAND_MASK_AMARAN_MESH) mesh(b, &e, out, X3P_BRAND_MASK_AMARAN_MESH);
    if (e.mask & X3P_BRAND_MASK_INKEE_GC) inkee(b, &e, out);
    return X3P_ACCEPTED;
}
