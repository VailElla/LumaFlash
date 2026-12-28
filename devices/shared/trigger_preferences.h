/* Shared Cortex-M settings for panels with independent LINEAR, LOW and OD
 * choices. The board owns S, P, READY, record offsets and the check seed.
 * Preserve the existing interrupt mask and clear only the volatile prefix. */
#ifndef LF_TRIGGER_PREFERENCES_H
#define LF_TRIGGER_PREFERENCES_H

enum { LINEAR = 1, LOW = 2, OD = 4, MODE_LINK = 16, BOOST = 254, NONE = 255 };

static void fill(volatile void *p, unsigned count, u8 value) {
    volatile u8 *d = p;
    while (count--) *d++ = value;
}
static unsigned enter(void) {
    u32 previous;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(previous) :: "memory");
    return previous;
}
static void leave(unsigned previous) {
    __asm__ volatile("msr primask,%0" :: "r"(previous) : "memory");
}
static unsigned flags(void) {
    return S->ready == READY ? S->flags & P->build : 0;
}

/* Keep a verified TX choice across a build without the codec. Runtime paths
 * continue to read flags(). Never carry inactive output permissions through
 * a downgrade. Factory reset and unrecognized records still pass zero. */
static unsigned retained(unsigned value) {
    return value & (P->build | LINEAR);
}

static unsigned preference_check(unsigned value) {
    unsigned c = LF_CHECK_SEED ^ value;
    for (unsigned j = 0; j < 8; ++j)
        c = (c >> 1) ^ (c & 1 ? 0x8c : 0);
    return c;
}
static void init(unsigned value) {
    fill(S, offsetof(struct State, work), 0);
    /* The foreground mode sender has no persistent queue. */
    fill((volatile u8 *)S + 0x400, 36, 0);
    S->flags = retained(value);
    S->ready = READY;
}

#endif
