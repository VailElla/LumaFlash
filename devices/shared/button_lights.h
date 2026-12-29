/* Native C.Fn extension for button remotes. SET edits the highlighted row.
 * SEND and RUN require an explicit positive detent while editing. */
#ifndef LF_BUTTON_LIGHTS_H
#define LF_BUTTON_LIGHTS_H
struct LightProfile {
    u32 poll, send;
    u8 first, program, model, direct;
    u32 link;
};
_Static_assert(sizeof(struct LightProfile) == 16, "button light profile size");
#define LP ((const struct LightProfile *)LIGHT_TABLE)
#define LS (&S->lights)
enum { LF_GROUP, LF_FIELD, LF_VALUE, LF_SEND, LF_SLOT, LF_GAP, LF_STORE, LF_PLAY };
enum { LF_NONE, LF_SENT, LF_SAVED, LF_CLEAR, LF_RUNNING, LF_DONE, LF_STOP, LF_INVALID };
static void text(unsigned line, unsigned x, const char *s);

static unsigned light_active(void);
static void light_number(unsigned y, unsigned x, unsigned value);
static unsigned step_adjust(unsigned n, unsigned min, unsigned max, unsigned cw);
#include "button_continuous.h"

/* This row follows the last light control in both menu variants. */
static unsigned link_row(unsigned index) {
    return sync_row(index) == SYNC_ROWS;
}
static void link_draw(unsigned value) {
    fill((volatile u8 *)P->frame, LIGHT_SIZE, 0);
    text(LIGHT_TOP, 0, LIGHT_EDIT ? "E" : ">");
    text(LIGHT_TOP, 12, "MODE LINK");
    text(LIGHT_TOP, 96, (value & MODE_LINK) ? "ON" : "OFF");
}
static void link_edited(void) {
    FN(0x0801b800u, void, void)();
}
static unsigned light_row(unsigned index) {
    unsigned i = index - LP->first;
    return i < (LP->program ? 12u : 4u) ? i : 255;
}
static unsigned step_adjust(unsigned n, unsigned min, unsigned max, unsigned cw) {
    if (n < min || n > max) return min;
    return cw ? (n == max ? min : n + 1) : (n == min ? max : n - 1);
}
static volatile struct LampCue *light_draft(unsigned external) {
    volatile struct LampCue *p = &LS->draft[external];
    if (!cue_valid(p, 28, 65) || (!external && !HEAD_GROUP(p->group))) {
        p->group = 10;
        p->key = LF_ON;
        p->value = 0;
        p->gap = 1;
    }
    return p;
}
static void send_lamp(volatile struct LampCue *p, unsigned head) {
    if (!cue_valid(p, 28, 65)) return;
    if (head && (!HEAD_GROUP(p->group) || (p->key == LF_LEVEL && p->value < 10))) return;
    /* Dedicated addressed requests. The module's stored rows, master
     * switch and the flash bank are deliberately left untouched. */
    if (head && p->key == LF_LEVEL)
        FN(LP->send, void, unsigned, unsigned, unsigned)(p->group, 0xd6, 0);
    FN(LP->send, void, unsigned, unsigned, unsigned)(p->group, p->key, p->value);
}
static unsigned light_active(void) {
    return S->ready == READY && B(P->cursor - 2) == 1 && LIGHT_EDIT == 1;
}
static void next_lamp(void) {
    volatile struct LampCue *p = cue_advance(&LS->seq, 28, 65);
    if (p) send_lamp(p, 0);
    if (!LS->seq.count) LS->result = p ? LF_DONE : LF_INVALID;
}
void panel_period(void) {
    FN(LP->poll, void, void)();
    if (S->ready == READY) FN(0x0801b820u, void, void)();
    if (S->ready == READY) continuous_service();
    if (!LP->program || !LS->seq.count) return;
    if (!light_active() || light_row(CURSOR) != 11) {
        cue_stop(&LS->seq);
        LS->result = LF_STOP;
    } else next_lamp();
}
static void light_turn(unsigned i, unsigned cw) {
    if (!light_active() || i != light_row(CURSOR)) return;
    unsigned external = i >= 4;
    unsigned row = external ? i - 4 : i;
    volatile struct LampCue *p = light_draft(external);
    if (LS->slot >= LF_STEPS) LS->slot = 0;
    unsigned running = LS->seq.count;
    cue_stop(&LS->seq);
    LS->result = LF_NONE;
    switch (row) {
    case LF_GROUP:
        do p->group = step_adjust(p->group, 0, 15, cw);
        while (!external && !HEAD_GROUP(p->group));
        break;
    case LF_FIELD: {
        unsigned field = p->key == LF_ON ? 0 : p->key == LF_LEVEL ? 1 : 2;
        field = step_adjust(field, 0, 2, cw);
        p->key = field == 0 ? LF_ON : field == 1 ? LF_LEVEL : LF_COLOR;
        p->value = field == 0 ? 0 : field == 1 ? 25 : 40;
        break;
    }
    case LF_VALUE:
        if (p->key == LF_ON) p->value ^= 1;
        else if (p->key == LF_LEVEL) p->value = step_adjust(p->value, external ? 1 : 10, 100, cw);
        else p->value = step_adjust(p->value, 28, 65, cw);
        break;
    case LF_SEND:
        if (cw) {
            send_lamp(p, !external);
            LS->result = LF_SENT;
        }
        break;
    case LF_SLOT:
        LS->slot = step_adjust(LS->slot, 0, LF_STEPS - 1, cw);
        if (LS->seq.cue[LS->slot].key) *p = LS->seq.cue[LS->slot];
        break;
    case LF_GAP:
        p->gap = step_adjust(p->gap, 1, 99, cw);
        break;
    case LF_STORE:
        if (cw) LS->seq.cue[LS->slot] = *p;
        else LS->seq.cue[LS->slot].key = 0;
        LS->result = cw ? LF_SAVED : LF_CLEAR;
        break;
    case LF_PLAY:
        if (!cw || running) LS->result = LF_STOP;
        else if (!cue_arm(&LS->seq, 28, 65)) LS->result = LF_INVALID;
        else {
            LS->result = LF_RUNNING;
            next_lamp();
        }
        break;
    }
}

static void light_number(unsigned y, unsigned x, unsigned value) {
    char digits[6];
    unsigned i = 5;
    digits[i] = 0;
    do {
        unsigned n = 0;
        while (value >= 10) {
            ++n;
            value -= 10;
        }
        digits[--i] = '0' + value;
        value = n;
    } while (value && i);
    text(y, x, digits + i);
}
static void light_draw(unsigned i) {
    static const char *const labels[] = {"GROUP", "FIELD", "VALUE", "SEND", "STEP", "GAP", "STORE", "RUN"};
    static const char *const result[] = {"", "SENT", "SAVED", "CLEARED", "RUNNING", "DONE", "STOPPED", "CHECK"};
    unsigned external = i >= 4;
    volatile struct LampCue *p = light_draft(external);
    unsigned page = i >= 8 ? 4 : 0;
    unsigned slot = LS->slot < LF_STEPS ? LS->slot : 0;
    unsigned mark = LS->result <= LF_INVALID ? LS->result : 0;
    fill((volatile u8 *)P->frame, LIGHT_SIZE, 0);
    for (unsigned n = 0; n < 4; ++n) {
        unsigned y = LIGHT_TOP - n * LIGHT_STRIDE;
        unsigned row = n + page;
        unsigned focus = (i & 3) == n;
        if (focus) text(y, 0, LIGHT_EDIT ? "E" : ">");
        text(y, 10, labels[row]);
        unsigned x = 58;
        switch (row) {
        case LF_GROUP: {
            char group[] = {p->group > 9 ? 'A' + p->group - 10 : '0' + p->group, 0};
            text(y, x, group);
            text(y, 90, external ? "LED" : "HEAD");
            break;
        }
        case LF_FIELD:
            text(y, x, p->key == LF_ON ? "SWITCH" : p->key == LF_LEVEL ? "LEVEL" : "CCT");
            break;
        case LF_VALUE:
            if (p->key == LF_ON) text(y, x, p->value ? "ON" : "OFF");
            else {
                light_number(y, x, p->key == LF_COLOR ? p->value * 100 : p->value);
                if (p->key == LF_COLOR) text(y, 92, "K");
            }
            break;
        case LF_SEND:
            text(y, x, mark == LF_SENT ? "SENT" : "CW");
            break;
        case LF_SLOT:
            light_number(y, x, slot + 1);
            text(y, 80, LS->seq.cue[slot].key ? "SET" : "EMPTY");
            break;
        case LF_GAP:
            light_number(y, x, p->gap);
            text(y, 86, "X100");
            break;
        case LF_STORE:
            text(y, x, mark == LF_SAVED || mark == LF_CLEAR ? result[mark] : "CW DEL CCW");
            break;
        case LF_PLAY:
            text(y, x, mark >= LF_RUNNING ? result[mark] : "CW CCW OFF");
            break;
        }
    }
}
#endif
