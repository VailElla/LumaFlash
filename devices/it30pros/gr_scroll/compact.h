/* The original TX page retains all sixteen addresses. The strip operates
 * on the current native slots, never on a stale copy in the page cache. */
#define BIT(i) (1u << (i))
#define SLOTS (4 - FIRST)
#define MODE(j) B(K_MODE + (j))
#define POWER_AT(j) B(K_POWER + (j))
#define FEC(j) B(K_FEC + (j))
#define LINEAR (B(0x080a8000) != 255 && (B(0x2001ff9c) & 8))
#define FEC_LIMIT (FIRST ? 18 : 24)
enum { TTL, MANUAL, OFF, AVAILABLE = 0x3bf, FIXED = 2, BOOST = 254 };
#define OD_ALLOWED 0
static unsigned lock(void) {
    unsigned p;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(p)::"memory");
    return p;
}
static void unlock(unsigned p) {
    __asm__ volatile("msr primask,%0" ::"r"(p) : "memory");
}
static unsigned grid_index(unsigned k) { return k < 6 ? k : k + 1; }
static int ttl_group(unsigned i) { return i < 5; }
static unsigned floor_code(void) { return B(K_MAX_LEVEL) == 101 ? 100 : 70; }
static int allowed(unsigned value) { return value <= floor_code(); }
static unsigned slot(unsigned i) {
    unsigned j = (i - B(0x2001fea0) * SLOTS) & 15;
    return j < SLOTS ? j + FIRST : 4;
}
#include "presets.h"

/* Preserve the native sender's ABI and page mapping. Capture only a
 * directed reading while the camera parser holds the current round. */
__attribute__((used, noinline)) static void meter(unsigned j, unsigned cmd, unsigned val) {
    if (j - FIRST >= SLOTS || MODE(j) != TTL || !B(K_TCM) ||
        cmd != lf_tcm_key(LINEAR) || B(K_ROLE) != 3) return;
    unsigned phase = B(0x2001ff2c);
    if (phase != 1 && phase != 2) return;
    unsigned i = (B(0x2001fea0) * SLOTS + j - FIRST) & 15;
    if (i >= 5) return;
    CM->draft.fec[i] = FEC(j);
    CM->draft.value[i] = compact_level(val, LINEAR, B(K_SHOT) == 26);
}
__attribute__((naked)) void lamp_wire(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl meter\n pop {r0-r3,r12,lr}\n"
                     "ldr pc,=0x51ab0007\n .ltorg");
}
__attribute__((naked)) void lamp_fixed(void) {
    __asm__ volatile("cmp r0,#80\n it ne\n"
#if FIRST
                     "addne r0,#9\n"
#else
                     "addne r0,#10\n"
#endif
                     "strb r0,[r3,#1]\n ldr pc,=" STR(K_SEND) "+31\n .ltorg");
}
static void set_slot(unsigned j, unsigned mode, unsigned value, unsigned fec) {
    lf_tcm_lock(&MODE(j), &POWER_AT(j), mode, value);
    FEC(j) = fec;
    B(K_ENABLED + j) = mode != OFF;
#if MOUNT_S || MOUNT_C || MOUNT_N
    if (mode == TTL) B(K_METERED + 6 * j) |= 0x80;
#endif
    if (mode != OFF) B(K_ACTIVE_MASK) |= BIT(j);
    else B(K_ACTIVE_MASK) &= ~BIT(j);
    B(K_LAST_MODE + j) = 0xfe;
    B(K_LAST_POWER + j) = 0xfd;
}
static int use_tool(unsigned page, unsigned op, unsigned g) {
    if (!page || page > 5 || B(K_SHOT) || (B(0x20000079) & 128) || S->pending) return 0;
    if (page == 1) {
        unsigned i = grid_index(g), j = slot(i);
        if (j >= 4 || MODE(j) != TTL || !B(K_TCM)) return 0;
        int v = compact_convert(i, B(K_CHANNEL), B(K_ID), LINEAR, FEC(j), B(K_THIRDS), floor_code());
        if (v < 0) return 0;
        set_slot(j, MANUAL, v, FEC(j));
        return 1;
    }
    struct index book;
    unsigned n = page - 2;
    if (!read_index(&book)) return 0;
    const Scene *old = book.slot[n];
    if (op == 0) {
        if (!old || !scene_valid(old)) return 0;
        for (unsigned k = 0; k < NROWS; ++k)
            if ((old->mask & BIT(grid_index(k))) && slot(grid_index(k)) >= 4) return 0;
        unsigned irq = lock();
        for (unsigned k = 0; k < NROWS; ++k) {
            unsigned i = grid_index(k), j = slot(i);
            if (j >= 4) continue;
            const struct saved_row *v = &old->rows[k];
            set_slot(j, old->mask & BIT(i) ? v->flags & 3 : OFF, v->power, saved_fec(v));
            if (i < 5) CM->last.value[i] = 0;
            if (((v->flags >> 2) & 3) >= FIXED) S->on |= BIT(k);
            else S->on &= ~BIT(k);
            if (independent_lamps() && flash_code(v)) S->level[k][2] = flash_code(v);
            if (saved_pct(v)) S->level[k][0] = saved_pct(v);
            if (v->cct) S->level[k][1] = v->cct;
        }
        unlock(irq);
        return 1;
    }
    if (op == 2 && !old) return 0;
    Scene draft;
    for (unsigned i = 0; i < NWORDS; ++i) draft.words[i] = 0;
    draft.tag = SCENE_V1 | n | (op == 2 ? TOMBSTONE : 0);
    if (op == 1) {
        for (unsigned k = 0; k < NROWS; ++k) {
            unsigned i = grid_index(k), j = slot(i);
            if (j >= 4) continue;
            draft.mask |= BIT(i);
            struct saved_row *v = draft.rows + k;
            v->flags = MODE(j) | ((S->on & BIT(k) ? FIXED : 1) << 2);
            unsigned power = POWER_AT(j);
            v->power = lf_scene_power(power, (v->flags & 3) == MANUAL, allowed(power), floor_code());
            v->fec = FEC(j);
            v->pct = S->level[k][0];
            v->cct = S->level[k][1];
            if (independent_lamps()) {
                unsigned flash = S->level[k][2];
                draft.reserved[0] = 0xc3;
                v->flags |= (flash >> 3) << 4;
                v->pct |= (flash & 4) << 5;
                v->fec = (v->fec & 63) | ((flash & 3) << 6);
            }
        }
        if (!draft.mask) return 0;
    }
    draft.crc32 = scene_crc(&draft);
    draft.commit = COMPLETE;
    if (op == 1 && !scene_valid(&draft)) return 0;
    return (old && equal_scene(&draft, old)) || append_scene(book.next, &draft);
}
