/* Volatile, single-pass lamp cues. No shot, channel or broadcast opcodes. */
#ifndef LF_LAMP_SEQUENCE_H
#define LF_LAMP_SEQUENCE_H

enum { LF_ON = 0xd3, LF_LEVEL = 0xd1, LF_COLOR = 0xd8, LF_STEPS = 4 };
struct __attribute__((aligned(4))) LampCue {
    u8 group, key, value, gap;
};
struct LampSequence {
    struct LampCue cue[LF_STEPS];
    u16 remaining;
    u8 next, count;
};
struct ButtonLights {
    struct LampSequence seq;
    struct LampCue draft[2];
    u8 slot, result;
};

static unsigned cue_valid(const volatile struct LampCue *p, unsigned low, unsigned high) {
    if (p->group > 15 || !p->gap || p->gap > 99) return 0;
    switch (p->key) {
    case LF_ON: return p->value <= 1;
    case LF_LEVEL: return p->value && p->value <= 100;
    case LF_COLOR: return p->value >= low && p->value <= high;
    default: return 0;
    }
}
static void cue_stop(volatile struct LampSequence *seq) {
    seq->remaining = seq->next = seq->count = 0;
}
static unsigned cue_arm(volatile struct LampSequence *seq, unsigned low, unsigned high) {
    cue_stop(seq);
    unsigned n = 0;
    while (n < LF_STEPS && cue_valid(&seq->cue[n], low, high)) ++n;
    if (!n) return 0;
    /* A gap in the list or an invalid step never starts a partial run. */
    for (unsigned i = n; i < LF_STEPS; ++i)
        if (seq->cue[i].key) return 0;
    seq->count = n;
    return n;
}
/* One call per foreground service. A gap is a count of 100 such services.
 * Never catch up by emitting a burst after the foreground was blocked. */
static volatile struct LampCue *cue_advance(volatile struct LampSequence *seq,
                                           unsigned low, unsigned high) {
    if (!seq->count) return 0;
    if (seq->count > LF_STEPS || seq->next >= seq->count) {
        cue_stop(seq);
        return 0;
    }
    if (seq->remaining && --seq->remaining) return 0;
    volatile struct LampCue *step = &seq->cue[seq->next];
    if (!cue_valid(step, low, high)) {
        cue_stop(seq);
        return 0;
    }
    if (++seq->next == seq->count) cue_stop(seq);
    else seq->remaining = (u16)step->gap * 100;
    return step;
}
#endif
