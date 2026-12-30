/* The verified 350-C startup requests are constant. Keep HAL status
 * transitions, registration callbacks, MMIO access order and failures. */
typedef unsigned Word;
typedef volatile Word *Port;
typedef unsigned char Byte;
#define CALL(x) ((Word (*)(Word *))(x))
#define COMMON (*(volatile Word *)0x40012708u)

Word adc(Word *h) {
    if (!h) return 1;
    if (!h[22]) {
        h[23] = 0;
        ((Byte *)h)[84] = 0;
        CALL(0x0800abc1)(h);
    }
    Port p = (Port)*h;
    if ((h[22] & 16) || (p[2] & 4)) {
        h[22] |= 16;
        ((Byte *)h)[84] = 0;
        return 1;
    }
    h[22] = (h[22] & ~256u) | 2;
    if ((p[2] & 3) != 1 || !(p[0] & 1)) {
        p[4] &= 0x3fffffffu;
        p[4] |= 0x40000000u;
        p[3] &= ~24u;
        p[3] |= 0;
    }
    COMMON &= ~(1u << 25);
    COMMON |= 0;
    if (!(p[2] & (1u << 28))) p[2] |= 1u << 28;
    p[3] &= 0xfffe0219u;
    p[3] |= 0x2006;
    if (h[12] != 449) p[3] |= h[12];
    if (p[4] & 1) p[4] &= ~1u;
    p[5] &= ~7u;
    p[5] |= 4;
    h[23] = 0;
    h[22] = (h[22] & ~3u) | 1;
    return 0;
}

/* The date and time callers use BCD, 24 h and zero daylight offsets.
 * Keep the reserved PM byte for a pre-existing 12 h configuration. */
Word calendar(Word *h, Byte *value, unsigned date) {
    Byte *state = (Byte *)h + 32;
    if (state[0] == 1) return 2;
    state[0] = 1;
    state[1] = 2;
    Port p = (Port)*h;
    Word bits = 0x168420;
    if (!date) {
        if (!(p[2] & 64)) value[3] = 0;
        bits = 0x172458 | ((value[3] & 64u) << 16);
    }
    p[9] = 202;
    p[9] = 83;
    unsigned failed = CALL(0x0800abe1)(h);
    if (!failed) {
        p[date] = bits;
        if (!date) {
            p[2] &= ~(1u << 18);
            p[2] |= 0;
        }
        p[3] &= ~128u;
        if (!(p[2] & 32)) failed = CALL(0x0800abf1)(h);
    }
    p[9] = 255;
    state[1] = failed ? 4 : 1;
    state[0] = 0;
    return !!failed;
}

struct Pin { unsigned short mask; Byte port, mode; };
#define RCC (*(volatile Word *)0x4002102cu)
#define GPIO ((void (*)(unsigned, unsigned, unsigned))0x0800737bu)
#define CONFIG ((void (*)(unsigned, Word *))0x080071f1u)
#define PRIORITY ((void (*)(unsigned, unsigned, unsigned))0x08007599u)
#define ENABLE ((void (*)(unsigned))0x08007585u)

__attribute__((optimize("no-move-loop-invariants","no-tree-loop-optimize")))
void gpio(void) {
    unsigned clocks = 0x08020180;
    RCC |= 4;
    (void)RCC;
    do {
        RCC |= clocks & 255;
        (void)RCC;
        clocks >>= 8;
    } while (clocks);
    const struct Pin *table = (const struct Pin *)0x0800acc0u;
    for (unsigned i = 0; i < 8; ++i)
        GPIO(0x50000000u + (table[i].port << 10), table[i].mask, table[i].mode);
    table = (const struct Pin *)0x0800ad00u;
    for (unsigned i = 0; i < 13; ++i) {
        unsigned port = 0x50000000u + (table[i].port << 10);
        unsigned mask = table[i].mask, mode = table[i].mode;
        {
            Word args[] = {mask, mode & 8 ? 0x10210000 : mode & 1, (mode >> 1) & 1, (mode >> 2) & 1, 0};
            CONFIG(port, args);
        }
    }
    for (unsigned irq = 5; irq <= 7; ++irq) {
        PRIORITY(irq, 0, 0);
        ENABLE(irq);
    }
}
