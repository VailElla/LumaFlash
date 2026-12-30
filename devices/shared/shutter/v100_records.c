/* Translate the common application's RAM settings at the record boundary.
 * The native flash scanner, erase policy, slot validation and writer remain
 * in charge. The adapter never writes flash, or any calibration address. */
#include <stdint.h>
#include "layout.h"

typedef uint8_t u8;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile uint32_t *)(a))
#define LOAD() ((void (*)(void))(K_LOAD | 1u))()
#define PACK(p) ((void (*)(u8 *))(K_PACK | 1u))(p)
#define MEMO B(K_GROUPS + 207)
#define TX 3
#define RX 4
#define TTL 0
#define MANUAL 1
#define OFF 2

/* Record bytes that have a different purpose on the donor. Keep the
 * native sixth receiver slot distinct from Gr E on all five models. */
struct preserved {
    u8 valid, spare, ext_m, ext_multi, e_fec, e_power, local, option;
};
#define SAVED ((volatile struct preserved *)K_SAVED)

static unsigned mount(void) {
    if (B(K_VALID) != 0x7b) return 0;
    return W(K_IDENTITY);
}

static void copy_low(u8 *to, u8 from) {
    *to = (*to & 0xfe) | (from & 1);
}

/* The existing Gr selection extension uses a 20-bit value and its CRC8
 * in the high bits of the enable flags. On C the E row is native, so its
 * spare 7-bit field can remember independent local M power. Older C
 * readers already ignore this field. No marker means use C's coupled A. */
static unsigned check(unsigned v) {
    u8 crc = 0x71;
    for (unsigned i = 0; i != 20; ++i)
        crc = (crc >> 1) ^ (((crc ^ (v >> i)) & 1) ? 0x8c : 0);
    return crc;
}
static unsigned selection(u8 *p, int local) {
    unsigned packed = 0;
    for (unsigned i = 0; i != 4; ++i)
        packed |= (unsigned)(p[41 + i] >> 1) << (i * 7);
    unsigned v = packed & 0xfffff;
    if ((p[45] & 0xfe) != 0xb2 || check(v) != (packed >> 20)) return 127;
    unsigned code = ((v >> 14) << 1) | ((v >> 6) & 1);
    if (local >= 0) {
        v = (v & 0x3fbf) | ((local & 1u) << 6) | ((local >> 1) << 14);
        packed = v | (check(v) << 20);
        for (unsigned i = 0; i != 4; ++i)
            p[41 + i] = (p[41 + i] & 1) | (u8)((packed >> (i * 7)) << 1);
    }
    return code;
}

/* Convert C A..E to local, A..D plus the existing deferred Gr E row.
 * Only the low enable bits move. The upper bits belong to Gr settings. */
static unsigned from_c(u8 *p) {
    unsigned m = selection(p, -1);
    unsigned e = 0;
    int fec = (int8_t)p[40];
    if (p[45] & 1) {
        if (p[35] == MANUAL && p[20] <= 100) e = p[20] + 1;
        if (p[35] == TTL && fec >= -18 && fec <= 18 && !(fec & 1)) e = 111 + fec / 2;
    }
    SAVED->ext_m = p[21];
    SAVED->ext_multi = p[25];
    SAVED->e_fec = p[40];
    SAVED->e_power = p[20];
    /* C stores the master's switch independently of group A. Remember
     * A's latent mode while disabled, without allocating more live RAM. */
    SAVED->local = (p[8] == 1) | ((p[41] & 1) << 1) | ((p[31] & 3) << 2);
    p[9] = p[9] <= 5 ? p[9] + 1 : 1;
    p[21] = p[24];
    p[24] = p[20];
    p[25] = p[30];
    for (unsigned i = 4; i; --i) {
        p[16+i] = p[15+i];
        p[26+i] = p[25+i];
        p[31+i] = p[30+i];
        p[36+i] = p[35+i];
        copy_low(p + 41+i, p[40+i]);
    }
    if (m <= 100) p[16] = m;
    /* Native C requires both the sender's own permission and group A.
     * An absent or malformed record must never enable the head. */
    unsigned on = p[8] == 1 && (p[42] & 1) && p[32] == MANUAL && p[16] <= 100;
    p[31] = on ? MANUAL : OFF;
    copy_low(p + 41, on);
    return e;
}

void record_load(void) {
    u8 *p = (u8 *)K_READ;
    unsigned id = mount();
    if (p[0] != 0x5a || !id || id == K_O) {
        LOAD();
        return;
    }
    u8 original[80];
    for (unsigned i = 0; i < sizeof original; ++i) original[i] = p[i];
    SAVED->valid = 1;
    SAVED->spare = p[76];
    SAVED->option = p[59];  /* Fixed to one only on the O layout. */
    unsigned e = 0;
    if (id == K_C) e = from_c(p);
    if (id == K_N || id == K_C) p[76] = 0;
    if (id == K_S) {
        /* S has the TCM selector and LumaFlash flags together in byte 78.
         * Its RC9 byte is 79. The common layout uses 77, 79 and 78. */
        p[76] = original[77];
        p[77] = original[78] & 31;
        p[78] = original[79];
        p[79] = original[78] == 255 ? 255 : original[78] & 0xe0;
    }
    LOAD();
    if (id == K_C) {
        B(K_MULTI + 6) = SAVED->ext_multi;
        MEMO = (B(K_GROUPS) & 16) ? e : 0;
    }
    for (unsigned i = 0; i < sizeof original; ++i) p[i] = original[i];
}

static void to_c(u8 *p) {
    unsigned m = p[16] <= 100 ? p[16] : 127;
    unsigned e = selection(p, m);
    unsigned ext = p[21];
    unsigned head = (p[41] & 1) && p[31] == MANUAL;
    unsigned local_multi = p[26];
    for (unsigned i = 0; i != 4; ++i) {
        p[16+i] = p[17+i];
        p[26+i] = p[27+i];
        p[31+i] = p[32+i];
        p[36+i] = p[37+i];
        copy_low(p + 41+i, p[42+i]);
    }
    if (p[6] != TX && p[6] != RX) {
        /* Restoring the C firmware in on-camera M uses slot A. */
        if (m <= 100) p[16] = m;
        p[26] = local_multi;
    }
    unsigned saved = SAVED->valid ? SAVED->local : 0;
    unsigned previous_mode = saved >> 2;
    unsigned previous_enable = (saved >> 1) & 1;
    /* The common loader normalizes disabled rows to OFF. A dormant C
     * switch may survive a round trip, but may never turn on a newly
     * enabled manual row or override a user turning local output off. */
    if (SAVED->valid && !previous_enable && !(p[41] & 1) &&
        p[31] == OFF && previous_mode < OFF) p[31] = previous_mode;
    unsigned dormant = (previous_enable == (p[41] & 1)) && previous_mode == p[31] &&
        (!previous_enable || previous_mode != MANUAL);
    p[8] = p[6] != TX ? (saved & 1) : head || (dormant && (saved & 1));
    p[9] = p[9] >= 1 && p[9] <= 6 ? p[9] - 1 : 0;
    p[20] = p[24];
    p[30] = p[25];
    p[21] = SAVED->valid ? SAVED->ext_m : 80;
    p[24] = ext;
    p[25] = B(K_MULTI + 6);
    p[35] = e <= 100 ? MANUAL : e <= 119 ? TTL : OFF;
    if (e <= 100) p[20] = e;
    else if (SAVED->valid && p[6] == TX) p[20] = SAVED->e_power;
    p[40] = p[35] == TTL ? (int)(e - 101) * 2 - 18 : SAVED->valid ? SAVED->e_fec : 0;
    copy_low(p + 45, p[35] != OFF);
}

void record_pack(u8 *p) {
    unsigned id = mount();
    PACK(p);
    if ((unsigned)p != K_WRITE || p[0] != 0x5a) return;
    if (id == K_C) to_c(p);
    if (id == K_S) {
        u8 rc9 = p[78];
        p[78] = (p[79] & 0xe0) | (p[77] & 31);
        p[79] = rc9;
        p[77] = p[76];
    }
    if (id == K_S || id == K_C || id == K_N) p[76] = SAVED->valid ? SAVED->spare : 0;
    if (id && id != K_O) p[59] = SAVED->valid ? SAVED->option : 0;
}
