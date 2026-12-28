/* Shared 80-byte settings codec. Group bit zero belongs to the native panel. */
#ifndef LF_IT30_CHOICES_H
#define LF_IT30_CHOICES_H
enum { ALL_SHOOT = 1, SINGLE_PIN = 2, FLASH_CCT = 4, TX_LINEAR = 8, RX_STANDARD = 16,
       LOW_POWER = 32, OVERDRIVE = 64 };
enum { OPTIONS_MASK = 127, MENU_TAG = 0x20, LINK_BIT = 8, FLAGS_TAG = 0x49, LEGACY_TAG = 0x56 };
#define LINKED (*(volatile u8 *)K_LINK_STATE)
static unsigned clean_flags(unsigned v) {
    v &= OPTIONS_MASK;
    if (v & SINGLE_PIN) v &= ~ALL_SHOOT;
    return v;
}
/* Stock consumes only bit zero of the five enable bytes. V1 stored
 * sixteen group bits and V2 reused some of them for options. V3 keeps
 * the entire selector, with the seven options in the four unused high
 * bits plus three bits of the tag. CRC covers both mask and options. */
static u8 crc(unsigned bits, unsigned count) {
    u8 c = 0x63;
    while (count--) {
        unsigned mix = (c ^ bits) & 1;
        c = (c >> 1) ^ (mix ? 0x8c : 0);
        bits >>= 1;
    }
    return c;
}
static int decode_choices(const volatile u8 *p) {
    /* The last native byte holds the step and radio choices. Even with
     * every option set it cannot be FF. Do not accept a torn page. */
    if (p[79 - 41] == 0xff) return -1;
    unsigned word = 0, check = 0, tag = p[4] >> 1;
    unsigned flags = (tag & 7) << 4;
    for (unsigned i = 0; i < 4; ++i) {
        word |= ((p[i] >> 1) & 15) << (4 * i);
        check |= ((p[i] >> 5) & 3) << (2 * i);
        flags |= (p[i] >> 7) << i;
    }
    if ((tag & ~15u) == MENU_TAG) {
        /* Preserve v3 records verbatim while disabled. The new tag also
         * changes the high bit of the CRC input to detect torn toggles. */
        unsigned marker = tag & LINK_BIT ? 0 : 128;
        if (crc(word | ((flags | marker) << 16), 24) != check) return -1;
    } else {
        if (crc(word, 16) != check) return -1;
        if (tag == LEGACY_TAG) flags = 0;
        else if (tag == FLAGS_TAG && !(word & ~(AVAILABLE | (31 << 10))) && (word >> 10)) {
            /* Earlier records with a saved protocol bit used the opposite polarity. */
            flags = (word >> 10) ^ TX_LINEAR;
            word &= AVAILABLE;
        } else return -1;
    }
    if (flags != clean_flags(flags)) return -1;
    LINKED = (tag & ~7u) == (MENU_TAG | LINK_BIT);
    PREF->flags = STANDALONE ? flags : flags & ~FLASH_CCT;
    PREF->archived = word & ~AVAILABLE;
    return word & AVAILABLE;
}

/* The earlier native panel had no Gr tag. Its ONE/ALL choice lives in
 * the radio byte. Do not recover an older selector past a factory record. */
static int load_record_choices(void) {
    const volatile u8 *record = (const volatile u8 *)K_READ_RECORD;
    LINKED = 0;
    if (record[0] != 0x5a) return -1;
    if (!(record[0x2d] >> 1)) {
        for (unsigned i = 0x29; i <= 0x2d; ++i)
            if (record[i] > 1) return -1;
        unsigned tag = record[79];
#if K_NIBBLE
        tag >>= 4;
        if (tag >= 8 || !(tag & 3)) return -1;
#else
        if ((tag & 0xf8) != 0xa8 || (tag & 3) == 3) return -1;
#endif
        PREF->flags = ALL_SHOOT;
        PREF->archived = 0;
        return NATIVE_MASK;
    }
    int mask = decode_choices((const volatile u8 *)K_READ_FLAGS);
    if (mask < 0) {
        /* A torn final record can have a good native header but no valid
         * selector. Stop at that record. Never restore older preferences
         * across an explicit factory reset (unmarked native record). */
        unsigned last = *(const volatile u8 *)K_RECORD_INDEX;
        if (last < 25) {
            while (last && mask < 0) {
                const volatile u8 *prior = (const volatile u8 *)(0x0800b800u + (--last) * 80);
                if (prior[0] != 0x5a || !(prior[0x2d] >> 1)) break;
                mask = decode_choices(prior + 0x29);
            }
        }
    }
    return mask;
}

static inline __attribute__((always_inline)) void write_choices(u8 *record, u16 mask, unsigned flags) {
    unsigned link = LINKED == 1;
    unsigned check = crc(mask | ((flags | (link ? 0 : 128)) << 16), 24);
    for (unsigned i = 0; i < 4; i++) {
        unsigned v = (mask >> (4 * i)) & 15;
        record[0x29 + i] = (record[0x29 + i] & 1) | (v << 1) | (((check >> (2 * i)) & 3) << 5) |
                           (((flags >> i) & 1) << 7);
    }
    unsigned tag = MENU_TAG | (flags >> 4) | (link ? LINK_BIT : 0);
    record[0x2d] = (record[0x2d] & 1) | (tag << 1);
}
#endif
