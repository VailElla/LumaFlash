/* Four-row editor for small C.Fn panels. Board code owns the cursor, network
 * identity and foreground radio guard. All addresses here are A9 addresses. */
#ifndef LF_DIAL_MENU_H
#define LF_DIAL_MENU_H
#include "lamp_sequence.h"

enum { DM_PLUS = 1, DM_MINUS, DM_VIEW, DM_POLL, DM_STOP, DM_RESET };
enum { DM_HEAD, DM_FIELD, DM_ADJ, DM_SEND, DM_LED, DM_KIND, DM_SET, DM_APPLY,
       DM_STEP, DM_GAP, DM_SAVE, DM_RUN };
enum { DM_IDLE, DM_SAVED, DM_CLEAR, DM_PLAY, DM_HALT, DM_DONE, DM_CHECK };
enum { DM_ZOOM = 0xb2, DM_LENS = 64, DM_PROGRAM = 128 };
struct DialMenu {
    struct LampCue packet;
    u8 armed, status, slot, tag;
    u8 name[4], value[4];
    struct LampCue head, led;
    struct LampSequence seq;
};
_Static_assert(sizeof(struct DialMenu) == 44, "dial controls size");
_Static_assert(__builtin_offsetof(struct DialMenu, seq) == 24, "dial controls layout");

static u8 dm_next(u8 n, u8 lo, u8 hi, u8 up) {
    if (n < lo || n > hi) return lo;
    return up ? (n == hi ? lo : n + 1) : (n == lo ? hi : n - 1);
}
static u8 dm_lens(u8 n) {
#ifdef DM_FIXED_STOPS
    /* Only a fixed-address image can place a direct table reference. */
    static const u8 mm[] = {0,24,28,35,50,70,80,105,135,200};
    return mm[n < 9 ? n : 9];
#else
    if (!n) return 0;
    if (n == 1) return 24;
    if (n == 2) return 28;
    if (n == 3) return 35;
    if (n == 4) return 50;
    if (n == 5) return 70;
    if (n == 6) return 80;
    if (n == 7) return 105;
    return n == 8 ? 135 : 200;
#endif
}
static void dm_copy(volatile struct LampCue *a, const volatile struct LampCue *b) {
    a->group = b->group;
    a->key = b->key;
    a->value = b->value;
    a->gap = b->gap;
}
static void dm_stop(volatile struct DialMenu *s) {
    if (s->armed) s->status = DM_HALT;
    s->armed = 0;
    cue_stop(&s->seq);
}
static u8 dm_check(const volatile struct LampCue *p, u8 limit, u8 lens) {
    if (p->group < 10 || p->group > limit) return 0;
    if (lens && p->key == DM_ZOOM) return p->value <= 9;
    return cue_valid(p);
}

#ifndef DM_SEGMENTS
#define DM_WORD(p,a,b,c,d) do { (p)[0]=a; (p)[1]=b; (p)[2]=c; (p)[3]=d; } while (0)
static void dm_number(volatile u8 *p, u8 n, u8 color) {
    /* Four glyphs only. Use the same full-scale indication as segment LCDs. */
    if (color && n == LF_CCT_MAX) { p[0] = 'F'; p[1] = 'L'; return; }
    u8 i = 0, x = 0;
    while (n >= 100) { n -= 100; ++x; }
    if (x) p[i++] = '0' + x;
    x = 0;
    while (n >= 10) { n -= 10; ++x; }
    if (x || i) p[i++] = '0' + x;
    p[i++] = '0' + n;
    if (color && i <= 2) p[i] = p[i+1] = '0';
}
static void dm_view(volatile struct DialMenu *s, volatile struct LampCue *p, u8 row) {
    volatile u8 *name = s->name, *v = s->value;
    DM_WORD(v, 0, 0, 0, 0);
    if (row == DM_HEAD || row == DM_LED) {
        if (row) DM_WORD(name,'L','E','D',0);
        else DM_WORD(name,'H','E','A','D');
        v[0] = p->group < 10 ? '0' + p->group : 'A' + p->group - 10;
    } else if (row == DM_FIELD || row == DM_KIND) {
        DM_WORD(name,'M','O','D','E');
        if (p->key == LF_LEVEL) DM_WORD(v,'D','I','M',0);
        else if (p->key == LF_COLOR) DM_WORD(v,'C','C','T',0);
        else if (p->key == DM_ZOOM) DM_WORD(v,'Z','O','O','M');
        else DM_WORD(v,'L','A','M','P');
    } else if (row == DM_ADJ || row == DM_SET) {
        DM_WORD(name,'V','A','L',0);
        if (p->key == LF_ON) {
            if (p->value) DM_WORD(v,'O','N',0,0);
            else DM_WORD(v,'O','F','F',0);
        } else if (p->key == DM_ZOOM && !p->value) DM_WORD(v,'A','U','T','O');
        else dm_number(v, p->key == DM_ZOOM ? dm_lens(p->value) : p->value, p->key == LF_COLOR);
    } else if (row == DM_STEP) {
        DM_WORD(name,'S','T','E','P');
        v[0] = '1' + s->slot;
    } else if (row == DM_GAP) {
        DM_WORD(name,'G','A','P',0);
        dm_number(v, p->gap, 0);
    } else if (row == DM_SAVE) {
        DM_WORD(name,'S','A','V','E');
        if (s->status == DM_SAVED) DM_WORD(v,'O','K',0,0);
        else if (s->status == DM_CLEAR) DM_WORD(v,'C','L','R',0);
        else v[0] = '1' + s->slot;
    } else {
        if (row == DM_RUN) DM_WORD(name,'R','U','N',0);
        else DM_WORD(name,'S','E','N','D');
        if (s->status == DM_PLAY) DM_WORD(v,'P','L','A','Y');
        else if (s->status == DM_CHECK) DM_WORD(v,'C','H','K',0);
        else if (s->status == DM_HALT) DM_WORD(v,'S','T','O','P');
        else if (s->status == DM_DONE) DM_WORD(v,'D','O','N','E');
        else DM_WORD(v,'S','E','T',0);
    }
}
#undef DM_WORD
#endif

/* low nibble: number of head groups starting at A. DM_LENS and DM_PROGRAM
 * are independent opt-ins. A nonzero return grants one validated packet. */
static u8 dm_event(volatile struct DialMenu *s, u8 row, u8 action, u8 options) {
    if (action == DM_RESET || s->tag != 0xb7) {
        for (u8 i = 0; i < sizeof(*s); ++i) ((volatile u8 *)s)[i] = 0;
        s->tag = 0xb7;
        s->led.key = s->head.key = LF_ON;
        s->led.group = s->head.group = 10;
        s->led.gap = s->head.gap = 1;
        if (action == DM_RESET || action == DM_POLL) return 0;
    }
    if (row > ((options & DM_PROGRAM) ? DM_RUN : DM_SEND) || action == DM_STOP) {
        dm_stop(s);
        return 0;
    }
    u8 ext = row >= DM_LED, limit = ext ? 15 : 9 + (options & 15);
    u8 lens = !ext && (options & DM_LENS);
    volatile struct LampCue *p = ext ? &s->led : &s->head;
    if (action == DM_VIEW) {
#ifndef DM_SEGMENTS
        dm_view(s, p, row);
#endif
        return 0;
    }
    if (action == DM_POLL) {
        if (!s->armed || s->armed != row) {
            dm_stop(s);
            return 0;
        }
        if (row == DM_RUN) {
            p = cue_advance(&s->seq);
            if (!p) {
                if (!s->seq.count) dm_stop(s);
                return 0;
            }
        } else if (row != DM_SEND && row != DM_APPLY) {
            dm_stop(s);
            return 0;
        }
        if (ext ? !cue_valid(p) :
                !dm_check(p, limit, lens) || (p->key == LF_LEVEL && p->value < 10)) {
            dm_stop(s);
            return 0;
        }
        dm_copy(&s->packet, p);
        if (!ext && p->key == LF_LEVEL && s->status == DM_PLAY) {
            s->packet.key = 0xd6;
            s->packet.value = 0;
            s->status = DM_IDLE;
            return 1;
        }
        if (p->key == DM_ZOOM) s->packet.value = dm_lens(p->value);
        if (!s->seq.count) {
            s->status = DM_DONE;
            s->armed = 0;
        }
        return 1;
    }
    u8 running = s->armed;
    dm_stop(s);
    s->status = DM_IDLE;
    u8 up = action == DM_PLUS;
    if (action != DM_MINUS && !up) return 0;
    if (row == DM_HEAD || row == DM_LED) p->group = dm_next(p->group, ext ? 0 : 10, limit, up);
    else if (row == DM_FIELD || row == DM_KIND) {
        u8 k = p->key == LF_ON ? 0 : p->key == LF_LEVEL ? 1 : p->key == LF_COLOR ? 2 : 3;
        k = dm_next(k, 0, lens ? 3 : 2, up);
        p->key = k == 0 ? LF_ON : k == 1 ? LF_LEVEL : k == 2 ? LF_COLOR : DM_ZOOM;
        p->value = k == 1 ? 50 : k == 2 ? 42 : 0;
    } else if (row == DM_ADJ || row == DM_SET) {
        if (p->key == LF_ON) p->value ^= 1;
        else if (p->key == LF_LEVEL) p->value = dm_next(p->value, ext ? 1 : 10, 100, up);
        else if (p->key == DM_ZOOM) p->value = dm_next(p->value, 0, 9, up);
        else p->value = dm_next(p->value, LF_CCT_MIN, LF_CCT_MAX, up);
    } else if (row == DM_STEP) {
        s->slot = dm_next(s->slot, 0, 3, up);
        if (s->seq.cue[s->slot].key) dm_copy(p, &s->seq.cue[s->slot]);
    } else if (row == DM_GAP) p->gap = dm_next(p->gap, 1, 99, up);
    else if (row == DM_SAVE && s->slot < 4) {
        if (up) dm_copy(&s->seq.cue[s->slot], p);
        else s->seq.cue[s->slot].key = 0;
        s->status = up ? DM_SAVED : DM_CLEAR;
    } else if (row == DM_SEND || row == DM_APPLY || row == DM_RUN) {
        if (!up || running) s->status = DM_HALT;
        else {
            if (row == DM_RUN) {
                /* Independent lights use all 16 A9 destinations, including zero. */
                if (!cue_arm(&s->seq)) {
                    s->status = DM_CHECK;
                    return 0;
                }
            }
            s->status = DM_PLAY;
            s->armed = row;
        }
    }
    return 0;
}
#endif
