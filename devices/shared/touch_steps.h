/* One-row sequencer for existing lamp pages. Hold the colour field
 * (the field name on a strip) to enter or leave. Tap to advance.
 * Only a short + on RUN arms the idle poller. Never send in a UI event. */
#ifndef LF_TOUCH_STEPS_H
#define LF_TOUCH_STEPS_H
#include "lamp_sequence.h"
#ifndef STEP_FN
#define STEP_FN
#endif
enum { TS_SLOT = 1, TS_GROUP, TS_KIND, TS_VALUE, TS_GAP, TS_SAVE, TS_RUN };
enum { TS_PREVIEW, TS_STORED, TS_REMOVED, TS_MISSING, TS_HALTED };
struct TouchSteps {
    struct LampSequence seq;
    struct LampCue draft;
    u32 network;
    u8 page, slot, status;
};
_Static_assert(sizeof(struct TouchSteps) == 32, "lamp editor storage");

static STEP_FN unsigned ts_next(unsigned n, unsigned lo, unsigned hi, int dir) {
    if (n < lo || n > hi) return lo;
    return dir > 0 ? (n == hi ? lo : n + 1) : (n == lo ? hi : n - 1);
}
static STEP_FN void ts_close(volatile struct TouchSteps *s) {
    cue_stop(&s->seq);
    s->page = 0;
    s->status = TS_PREVIEW;
}
static STEP_FN void ts_toggle(volatile struct TouchSteps *s, unsigned group) {
    unsigned open = s->page;
    ts_close(s);
    if (open) return;
    s->page = TS_SLOT;
    s->slot = 0;
    if (s->seq.cue[0].key) s->draft = s->seq.cue[0];
    else {
        s->draft.group = group;
        s->draft.key = LF_ON;
        s->draft.value = 0;
        s->draft.gap = 1;
    }
}
static STEP_FN unsigned ts_groups(volatile struct TouchSteps *s) {
    for (unsigned i = 0; i < LF_STEPS; ++i) {
        volatile struct LampCue *p = &s->seq.cue[i];
        if (p->key && (p->group >= 16 || !(TS_MASK & (1u << p->group)))) return 0;
    }
    return 1;
}
static STEP_FN void ts_change(volatile struct TouchSteps *s, int dir, unsigned net) {
    volatile struct LampCue *p = &s->draft;
    unsigned page = s->page;
    if (!page || page > TS_RUN || s->slot >= LF_STEPS) {
        ts_close(s);
        return;
    }
    unsigned running = s->seq.count;
    cue_stop(&s->seq);
    s->status = TS_PREVIEW;
    if (!dir) s->page = ts_next(page, 1, TS_RUN, 1);
    else if (page == TS_SLOT) {
        s->slot = ts_next(s->slot, 0, LF_STEPS - 1, dir);
        if (s->seq.cue[s->slot].key) *p = s->seq.cue[s->slot];
    } else if (page == TS_GROUP) {
        for (unsigned i = 0; i < 16; ++i) {
            p->group = ts_next(p->group, 0, 15, dir);
            if (TS_MASK & (1u << p->group)) break;
        }
    } else if (page == TS_KIND) {
        unsigned k = ts_next(p->key == LF_ON ? 0 : p->key == LF_LEVEL ? 1 : 2, 0, 2, dir);
        p->key = k == 0 ? LF_ON : k == 1 ? LF_LEVEL : LF_COLOR;
        p->value = k == 0 ? 0 : k == 1 ? 50 : 42;
    } else if (page == TS_VALUE) {
        if (p->key == LF_ON) p->value ^= 1;
        else if (p->key == LF_LEVEL) p->value = ts_next(p->value, 1, 100, dir);
        else p->value = ts_next(p->value, TS_MIN, TS_MAX, dir);
    } else if (page == TS_GAP) {
        p->gap = ts_next(p->gap, 1, 99, dir);
    } else if (page == TS_SAVE) {
        if (dir < 0) {
            s->seq.cue[s->slot].key = 0;
            s->status = TS_REMOVED;
        } else {
            s->seq.cue[s->slot] = *p;
            s->status = TS_STORED;
        }
    } else if (running || dir < 0) s->status = TS_HALTED;
    else if (!ts_groups(s) || !cue_arm(&s->seq, TS_MIN, TS_MAX)) s->status = TS_MISSING;
    else s->network = net;
}
static STEP_FN volatile struct LampCue *ts_poll(volatile struct TouchSteps *s, unsigned net,
                                               unsigned ready) {
    if (!s->seq.count) return 0;
    if (!ready || s->page != TS_RUN || s->network != net || !ts_groups(s)) {
        cue_stop(&s->seq);
        return 0;
    }
    return cue_advance(&s->seq, TS_MIN, TS_MAX);
}
static STEP_FN const char *ts_text(volatile struct TouchSteps *s, char *buf) {
    unsigned page = s->page, n = s->draft.value, key = s->draft.key;
    if (page == TS_SAVE)
        return s->status == TS_STORED ? "SAVED" : s->status == TS_REMOVED ? "EMPTY" : "SAVE";
    if (page == TS_RUN)
        return s->status == TS_MISSING ? "CHECK" : s->status == TS_HALTED ? "STOP" : "RUN";
    if (page == TS_KIND) return key == LF_ON ? "POWER" : key == LF_LEVEL ? "DIM" : "CCT";
    if (page == TS_GROUP) {
        unsigned g = s->draft.group;
        buf[0] = 'G'; buf[1] = ' '; buf[2] = g < 10 ? '0' + g : 'A' + g - 10; buf[3] = 0;
        return buf;
    }
    if (page == TS_VALUE && key == LF_ON) return n ? "ON" : "OFF";
    char *end = buf + 8;
    *--end = 0;
    if (page == TS_SLOT) n = s->slot + 1;
    else if (page == TS_GAP) n = s->draft.gap;
    else if (key == LF_COLOR) {
        n *= 100;
        *--end = 'K';
    } else *--end = '%';
    do {
        *--end = '0' + n % 10;
        n /= 10;
    } while (n);
    if (page == TS_SLOT || page == TS_GAP) {
        *--end = ' ';
        *--end = page == TS_SLOT ? 'S' : 'T';
    }
    return end;
}
#endif
