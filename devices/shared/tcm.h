/* One final radio sample per group. FEC is provenance, never an additional
 * offset. Zero is a valid reading and full power is a valid result. */
#pragma once
#include <stdint.h>
#include "scene_fields.h"

/* Only adapters with interrupt exclusion across the whole operation may
 * bind ordinary SRAM. Other boards publish through volatile slots. */
#ifndef LF_TCM_MEM
#define LF_TCM_MEM volatile
#endif

struct lf_tcm_profile {
    uint8_t units, normal, high;
};

static inline int lf_tcm_level(int value, unsigned linear, unsigned high,
                               unsigned units, int zero) {
    if (linear || units == 8) return value >= LF_TCM_FULL ? 0 : LF_E5_TENTHS(value);
    if (units == 12) {
        int delta = (high ? value ^ 128 : value) - zero;
        int n = LF_N_NUMERATOR(delta);
        /* Exact /12 on the bounded B9 domain, including Thumb-1 without DIV. */
#if defined(__AVR__) || defined(LF_TCM_AVR)
        volatile int q = 0;
        while (n >= 12) { n -= 12; ++q; }
        return q;
#else
        return n <= 0 ? 0 : (int)(((uint32_t)n * 0xaaab) >> 19);
#endif
    }
    int n = LF_10_TENTHS(value, zero);
    return n > 0 ? n : 0;
}

/* Compile-time mount projections leave no unused calibration branches in ROM. */
#define LF_TCM_SPEEDLITE(v, linear, high) \
    lf_tcm_level((v), (linear), (high), MOUNT_C ? 8 : MOUNT_N ? 12 : 10, \
                 MOUNT_N ? LF_B9_N(high) : MOUNT_S ? LF_B9_S(high) : \
                 MOUNT_O ? LF_B9_O(high) : MOUNT_F ? LF_B9_F(high) : LF_B9_L(high))

/* XPro's standard sample is an increasing, pre-corrected ROM index.
 * Its LUT is calibrated for whole tenths truncated before the lookup. */
static inline unsigned lf_tcm_lookup(int sample, const uint8_t *table, int units, int bias) {
    int n = (sample - bias) * 10;
    unsigned i = 0;
    while (n >= units && i < 80) { n -= units; ++i; }
    return table[i];
}

static inline unsigned lf_tcm_packed(int level) {
    return 1 + (level > 130 ? 130 : level);
}

static inline unsigned lf_tcm_grid(unsigned value, unsigned thirds, unsigned floor) {
    if (value > floor) value = floor;
    if (thirds) {
        unsigned rem = value;
        while (rem >= 10) rem -= 10;
        value = value - rem + LF_THIRD(rem);
    }
    return value > floor ? floor : value;
}

/* Six-tick panels have three even detents per stop. Input is snapped. */
static inline unsigned lf_tcm_ticks(unsigned n, unsigned unit) {
    unsigned ticks = 0;
    while (n >= 10) { n -= 10; ticks += unit; }
    return ticks + (n == 7 ? (unit == 8 ? 5 : 4) : n == 3 ? 2 : 0);
}

static inline unsigned lf_tcm_six(unsigned n) {
    return lf_tcm_ticks(n, 6);
}

/* Keep existing RAM layouts, including the independently addressed X3
 * flag bytes. The valid bit is always set after writing both payloads. */
static inline void lf_tcm_pair(LF_TCM_MEM uint8_t *value, LF_TCM_MEM uint8_t *fec,
                               unsigned raw, unsigned comp) {
    *value = raw;
    *fec = comp;
}
static inline void lf_tcm_store(LF_TCM_MEM uint8_t *values, LF_TCM_MEM uint8_t *fec,
                                LF_TCM_MEM uint8_t *mask, unsigned i, unsigned raw, unsigned comp) {
    lf_tcm_pair(values + i, fec + i, raw, comp);
    *mask |= 1u << i;
}
/* X3 panels keep the protocol and sync of each completed group separately.
 * Publish its valid bit last, even when replacing an older group. */
static inline void lf_tcm_store_group(LF_TCM_MEM uint8_t *values, LF_TCM_MEM uint8_t *fec,
                                      LF_TCM_MEM uint8_t *mask, LF_TCM_MEM uint8_t *protocol,
                                      LF_TCM_MEM uint8_t *sync, unsigned i, unsigned raw,
                                      unsigned comp, unsigned linear, unsigned high) {
    unsigned bit = 1u << i;
    *protocol = (*protocol & ~bit) | (linear << i);
    *sync = (*sync & ~bit) | (high << i);
    lf_tcm_store(values, fec, mask, i, raw, comp);
}
static inline unsigned lf_tcm_claim(LF_TCM_MEM uint8_t *mask, unsigned i) {
    unsigned bit = 1u << i, saved = *mask;
    *mask = saved & ~bit;
    return saved & bit;
}
static inline unsigned lf_tcm_pop(LF_TCM_MEM uint8_t *tag) {
    unsigned saved = *tag;
    *tag = 0;
    return saved;
}
static inline unsigned lf_tcm_key(unsigned linear) {
    return linear ? 0xe5u : 0xb9u;
}
static inline int lf_tcm_sealed(unsigned command, unsigned mask) {
    return command == 2 && mask;
}
/* Short circuit before reading a row. Some boards expose fewer than
 * five mode/FEC bytes, and disabled rows can alias live registers. */
#define LF_TCM_COMMIT(mask, i, eligible, saved, current) \
    (((mask) & (1u << (i))) && (eligible) && (saved) == (current))

static inline int lf_tcm_matches(unsigned valid, unsigned saved, unsigned current) {
    return valid && saved == current;
}
/* Older panels tag each record independently. A zero packed level is
 * empty. Local shutters use a nonzero mount/sync tag and keep raw zero. */
static inline void lf_tcm_publish(LF_TCM_MEM uint8_t *value, LF_TCM_MEM uint8_t *fec,
                                  LF_TCM_MEM uint8_t *tag, unsigned raw, unsigned comp,
                                  unsigned profile) {
    lf_tcm_pair(value, fec, raw, comp);
    *tag = profile;
}
static inline unsigned lf_tcm_consume(LF_TCM_MEM uint8_t *tag, unsigned valid,
                                      unsigned saved, unsigned current) {
    unsigned sample = lf_tcm_pop(tag);
    return lf_tcm_matches(valid, saved, current) ? sample : 0;
}
static inline void lf_tcm_commit_packed(LF_TCM_MEM uint8_t *last, LF_TCM_MEM uint8_t *draft,
                                        LF_TCM_MEM uint8_t *fec, LF_TCM_MEM uint8_t *draft_fec,
                                        unsigned same) {
    for (unsigned i = 0; i < 5; ++i) {
        if (!same || draft[i]) {
            if (fec) fec[i] = draft_fec[i];
            last[i] = draft[i];
        }
        if (!fec) draft[i] = 0;
    }
}
static inline void lf_tcm_lock(LF_TCM_MEM uint8_t *mode, LF_TCM_MEM uint8_t *power,
                               unsigned manual, unsigned value) {
    *power = value;
    *mode = manual;
}

struct lf_tcm_reading {
    uint8_t value[5], fec[5], mask, high, linear, channel, id;
};
struct lf_tcm {
    struct lf_tcm_reading draft, last;
    uint8_t phase;
};
static inline int lf_tcm_current(const LF_TCM_MEM struct lf_tcm_reading *r,
                                 unsigned channel, unsigned id, unsigned linear) {
    return r->channel == channel && r->id == id && r->linear == !!linear;
}
static inline void lf_tcm_begin(LF_TCM_MEM struct lf_tcm *s) {
    s->phase = 1;
    s->draft.mask = 0;
}
static inline void lf_tcm_frame(LF_TCM_MEM struct lf_tcm *s, unsigned group, unsigned key,
                               unsigned value, unsigned channel, unsigned id, unsigned linear,
                               unsigned eligible, unsigned fec) {
    LF_TCM_MEM struct lf_tcm_reading *d = &s->draft;
    if (s->phase == 1 && group == 80 && key == 0xb3) {
        d->linear = !!linear;
        d->high = value;
        d->channel = channel;
        d->id = id;
        s->phase = value <= 1 ? 2 : 0;
    } else if (s->phase == 2) {
        /* Sony G1 closes individual A/B/C groups. Other boards close ALL. */
        if (key == 0xb4 && (group == 80 || (group >= 10 && group < 15))) {
            s->phase = lf_tcm_sealed(value, d->mask) ? 3 : 0;
        } else if (eligible && group >= 10 && group < 15 && key == lf_tcm_key(d->linear)) {
            lf_tcm_store(d->value, d->fec, &d->mask, group - 10, value, fec);
        }
    }
}
static inline void lf_tcm_main(LF_TCM_MEM struct lf_tcm *s, unsigned channel, unsigned id,
                              unsigned linear, LF_TCM_MEM uint8_t *modes, unsigned ttl,
                              LF_TCM_MEM uint8_t *fec) {
    LF_TCM_MEM struct lf_tcm_reading *d = &s->draft, *r = &s->last;
    if (lf_tcm_pop(&s->phase) != 3 || !lf_tcm_current(d, channel, id, linear)) return;
    if (!lf_tcm_current(r, channel, id, linear) || r->high != d->high) r->mask = 0;
    r->channel = channel;
    r->id = id;
    r->linear = !!linear;
    r->high = d->high;
    for (unsigned i = 0; i < 5; ++i)
        if (LF_TCM_COMMIT(d->mask, i, modes[i] == ttl, d->fec[i], fec[i]))
            lf_tcm_store(r->value, r->fec, &r->mask, i, d->value[i], d->fec[i]);
}
static inline int lf_tcm_take(LF_TCM_MEM struct lf_tcm *s, unsigned i, unsigned channel,
                              unsigned id, unsigned linear, unsigned fec,
                              const struct lf_tcm_profile *p, unsigned thirds, unsigned floor) {
    LF_TCM_MEM struct lf_tcm_reading *r = &s->last;
    if (i >= 5 || !lf_tcm_matches(lf_tcm_claim(&r->mask, i), r->fec[i], fec) ||
        !lf_tcm_current(r, channel, id, linear)) return -1;
    int value = lf_tcm_level(r->value[i], linear, r->high, p->units, r->high ? p->high : p->normal);
    return lf_tcm_grid(value, thirds, floor);
}
