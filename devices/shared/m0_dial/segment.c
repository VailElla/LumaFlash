/* Four seven-segment digits, with one pair blinking while editing.
 * C shares its first row with the local head and uses eighths internally.
 * Other panels have an independent local head and three remote rows.
 * Ten boards write EEPROM bytes. P rolls 20 records at 100-byte steps.
 * Never change the stock record size or copy an unverified layout. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef volatile u8 *Bytes;
#define DM_SEGMENTS
#ifdef SEG_CANON
#define DM_FIXED_STOPS
#endif
#include "../dial_menu.h"

enum { PICK, KEEP, LOAD, ERR = 4, WAITING = 8 };
struct Banks {
    u8 row[3][3], generation;
    u16 tag;
    u32 check;
};
struct State {
    struct DialMenu dial;
    struct Banks banks;
    u8 slot, feedback, channel, id, dirty;
};
struct Board {
    volatile struct State *s;
    Bytes index, blink, mode, groups, flags, over, busy, meter, cache, pending, channel, id;
    void (*segment)(u32, u32);
    void (*digit)(u32, u32);
    void (*send)(u32, u32, u32);
    void (*tick)(void);
    u32 (*read)(u32);
    void (*write)(u32, u32);
    u16 tag;
    u8 first, options, low;
#ifdef SEG_PAGE
    void (*sync)(u32);
#endif
};
_Static_assert(sizeof(struct State) <= 80, "workspace");
_Static_assert(sizeof(struct Banks) == 16, "record size");
_Static_assert(sizeof(struct Board) <= 128, "profile");
extern const struct Board *binding(void);
#ifdef SEG_CANON
/* The cursor is checked against count() before an event is dispatched. */
#define DIAL_OPTIONS(b) (3 | DM_LENS | DM_PROGRAM)
#else
#define DIAL_OPTIONS(b) ((b)->options)
#endif
static u8 count(const struct Board *b) { return b->options & DM_PROGRAM ? 12 : 4; }
static void reset(const struct Board *b) {
    volatile struct State *s = b->s;
    dm_event(&s->dial, 0, DM_RESET, DIAL_OPTIONS(b));
    s->slot = s->feedback = s->dirty = 0;
    for (u8 i = 0; i < sizeof(s->banks); ++i) ((Bytes)&s->banks)[i] = 255;
}
static u32 checksum(volatile const struct Banks *p) {
    u16 v = 0xffff;
    for (u8 i = 0; i < 12; ++i) {
        v ^= ((volatile const u8 *)p)[i];
        for (u8 j = 0; j < 8; ++j) v = (v >> 1) ^ ((v & 1) ? 0xa001 : 0);
    }
    return v | ((u32)(u16)~v << 16);
}
static u8 valid(const struct Board *b, volatile const struct Banks *p) {
    return p->tag == b->tag && p->check == checksum(p);
}
static void copy(volatile struct Banks *dst, volatile const struct Banks *src) {
    for (u8 i = 0; i < sizeof(*dst); ++i) ((Bytes)dst)[i] = ((volatile const u8 *)src)[i];
}

#ifdef SEG_PAGE
#define OVER_COUNT 4
/* Link state follows the queue at +84. Keep the three scene banks at
 * bytes 52..67. A single checked word at +68 carries the TX preference. */
struct LinkRecord { u8 enabled, stored, previous, target; };
#define LINK ((volatile struct LinkRecord *)0x20000b54u)
#define MARK 0x6aac9553u
#define POSITION (*(volatile u32 *)0x20000224)
#define RECORD ((Bytes)0x20000510)
static u8 aligned(u32 addr) {
    for (u32 k = 0x0801e000; k < 0x0801e000 + 2000; k += 100)
        if (addr == k) return 1;
    return 0;
}
void read_slot(u32 addr) {
    const struct Board *b = binding();
    b->read(addr);
    reset(b);
    if (aligned(addr) && *RECORD == 0x5c) {
        LINK->stored = LINK->enabled = *(volatile u32 *)(addr + 68) == MARK;
        volatile const struct Banks *v = (volatile const struct Banks *)(addr + 52);
        if (valid(b, v)) copy(&b->s->banks, v);
    }
}
void wipe(void) {
    const struct Board *b = binding();
    reset(b);
    b->s->dirty = 1;
    *b->pending = 1;
}
u32 changed(void) {
    return ((u32 (*)(void))0x0800d72d)() | binding()->s->dirty;
}
static u8 write_tail(const struct Board *b) {
    u32 addr = POSITION - 52;
    if (!aligned(addr)) return 0;
    for (u8 j = 0; j < 52; ++j) if (((Bytes)addr)[j] != RECORD[j]) return 0;
    volatile u32 *marker = (volatile u32 *)(addr+68);
    if (*marker != 0xffffffffu) return 0;
    if (LINK->enabled &&
        (((u32 (*)(u32,u32,u32,u32))0x08006b79)(2, addr+68, MARK, 0) || *marker != MARK))
        return 0;
    LINK->stored = LINK->enabled;
    volatile struct Banks *v = &b->s->banks;
    volatile struct Banks *dst = (volatile struct Banks *)(addr + 52);
    for (u8 j = 0; j < sizeof(*v); ++j) if (((Bytes)dst)[j] != 255) return 0;
    if (v->tag == 0xffff) return 1;
    if (!valid(b, v)) return 0;
    for (u8 j = 0; j < sizeof(*v); j += 4) {
        u32 word = 0;
        for (u8 k = 0; k < 4; ++k) word |= (u32)((Bytes)v)[j+k] << (k*8);
        if (word != 0xffffffffu &&
            ((u32 (*)(u32,u32,u32,u32))0x08006b79)(2, addr+52+j, word, 0)) return 0;
    }
    return valid(b, dst) && dst->check == v->check;
}
u32 finish_slot(void) {
    const struct Board *b = binding();
    u8 ok = write_tail(b);
    u32 result = ((u32 (*)(void))0x08006b65)();
    if (!ok) {
        LINK->enabled = LINK->stored;
        u32 addr = POSITION - 52;
        if (LINK->previous && b->id[1] == LINK->target &&
            (!aligned(addr) || ((Bytes)addr)[50] != LINK->target)) {
            b->id[1] = LINK->previous-1;
            b->sync(*b->id & 127);
        }
    }
    LINK->previous = 0;
    if (b->s->feedback == (KEEP | WAITING) || !ok)
        b->s->feedback = ok ? KEEP : KEEP | ERR;
    b->s->dirty = !ok;
    return result;
}
#else
#define OVER_COUNT 1
/* The byte map ends at 49. Use two independent copies at 64 and 80.
 * Invalidate the older copy first. Commit its high tag byte last. */
#define EEPROM ((Bytes)0x08080000)
#define BANK(n) ((volatile struct Banks *)(EEPROM + (n)))
static u8 latest(const struct Board *b) {
    u8 a = valid(b, BANK(64)), z = valid(b, BANK(80));
    if (a && z) return (u8)(BANK(64)->generation - BANK(80)->generation) < 128 ? 64 : 80;
    return a ? 64 : z ? 80 : 0;
}
u32 read_slot(u32 index) {
    const struct Board *b = binding();
    reset(b);
    u8 offset = latest(b);
    if (offset) copy(&b->s->banks, BANK(offset));
    return b->read(index);
}
static u8 put(const struct Board *b, u8 pos, u8 val) {
    if (EEPROM[pos] != val) b->write(pos, val);
    return EEPROM[pos] == val;
}
static u8 commit(const struct Board *b, volatile const struct Banks *v) {
    u8 offset = latest(b) == 64 ? 80 : 64;
    if (!put(b, offset+11, 0)) return 0;
    for (u8 i = 0; i < sizeof(*v); ++i)
        if (i != 11 && !put(b, offset+i, ((volatile const u8 *)v)[i])) return 0;
    return put(b, offset+11, v->tag >> 8) && valid(b, BANK(offset));
}
void wipe(u32 index) {
    if (index == 19) {
        const struct Board *b = binding();
        reset(b);
        for (u8 off = 64; off <= 80; off += 16)
            if (valid(b, BANK(off))) put(b, off+11, 0);
    }
}
#endif

static u8 ready(const struct Board *b) {
    return b->index[-2] == 1 && b->index[-1] == 1 && b->index[1] == 3
        && (*b->mode & 0x13) == 1 && !*b->busy && !b->busy[2] && !(*b->meter & 8);
}
static u8 legal(const struct Board *b, u8 v) {
#ifdef SEG_CANON
    u8 part = v & 7;
    return (part == 0 || part == 2 || part == 5)
        && v <= ((*b->flags & b->low & 4) ? 80 : 56);
#else
    return !(v & 1) && v <= ((*b->flags & b->low & 4) ? 60 : 42);
#endif
}
static u8 bank(const struct Board *b, u8 key) {
    volatile struct State *s = b->s;
    Bytes g = b->groups;
    if (s->slot >= 3 || (s->dirty && key != KEEP) || !ready(b)) return key | ERR;
#ifdef SEG_CANON
    if (b->index[-23]) return key | ERR;  /* local tube shares A */
#endif
    for (u8 i = 0; i < OVER_COUNT; ++i) if (b->over[i]) return key | ERR;
    struct Banks fresh;
    copy(&fresh, &s->banks);
    Bytes row = fresh.row[s->slot];
    u8 active = 0, different = 0;
    for (u8 i = 1; i < 4; ++i) {
#ifdef SEG_CANON
        u8 mode = g[i-1], on = mode != 2, level = g[4+i];
#else
        u8 mode = g[i], on = g[20+i], level = g[4+i];
#endif
        if (on > 1 || mode > 2 || (on && (mode != 1 || !legal(b, level)))) return key | ERR;
        if (key == KEEP) {
            u8 val = on ? level : 255;
            different |= row[i-1] != val;
            row[i-1] = val;
        }
        if (row[i-1] != 255) {
            if (!legal(b, row[i-1])) return key | ERR;
            active = 1;
        }
    }
    if (!active) return key | ERR;
    if (key == KEEP) {
        if (!different && !s->dirty && valid(b, &fresh)) return KEEP;
        fresh.generation++;
        fresh.tag = b->tag;
        fresh.check = checksum(&fresh);
#ifndef SEG_PAGE
        if (!commit(b, &fresh)) return KEEP | ERR;
#endif
        copy(&s->banks, &fresh);
#ifdef SEG_PAGE
        s->dirty = 1;
        *b->pending = 1;
        return KEEP | WAITING;
#else
        return KEEP;
#endif
    }
    if (!valid(b, &fresh)) return LOAD | ERR;
    u32 status;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(status) :: "memory");
    u8 ok = ready(b);
    if (ok) {
        for (u8 i = 1; i < 4; ++i) {
            u8 v = row[i-1];
#ifdef SEG_CANON
            if (v != 255) {
                g[4+i] = v;
                g[9+i] = v > 56 ? 56 : (v+7)&~7;
            }
            g[i-1] = v != 255 ? 1 : 2;
            b->cache[i-4] = 253;
#else
            if (v != 255) {
                u8 base = 0;
                while (base < 42 && base + 2 <= v) base += 6;
                g[4+i] = v;
                g[8+i] = base;
            }
            g[20+i] = v != 255;
            g[i] = 1;
#endif
            b->cache[i-1] = 253;
        }
        *b->pending = 1;
    }
    __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
    return ok ? LOAD : LOAD | ERR;
}

#ifdef SEG_CANON
extern void render(const struct Board *b, u32 row);
_Static_assert(__builtin_offsetof(struct Board, options) == 79, "panel options");
_Static_assert(__builtin_offsetof(struct State, slot) == 60, "bank layout");
#else
enum { A=10, B, C, D, E, F, BLANK, N, DASH, U, S, T, Y=23, O=25, ON, L, H, P,
#ifdef SEG_PAGE
       R=31
#else
       R=30
#endif
};
#define PAIR(x,y) (((x)<<8) | (y))
static u16 pair(u8 i) {
    u8 k = 0;
    while (i >= 10) { i -= 10; ++k; }
    return PAIR(k ? k : BLANK, i);
}
static void render(const struct Board *b, u8 row) {
    volatile struct State *s = b->s;
    volatile struct DialMenu *m = &s->dial;
    volatile struct LampCue *p = row >= DM_LED ? &m->led : &m->head;
    u16 name, value;
    if (row >= count(b)) {
        row -= count(b);
        name = row == PICK ? PAIR(B,A) : row == KEEP ? PAIR(B,S) : PAIR(B,L);
        value = pair(s->slot+1);
        if (row && (s->feedback & 3) == row) {
            if (s->feedback & ERR) value = PAIR(E,R);
            else if (s->feedback & WAITING) value = PAIR(DASH,DASH);
            else value = PAIR(O,N);
        }
    } else if (row == DM_HEAD || row == DM_LED) {
        name = row ? PAIR(L,E) : PAIR(H,D);
        value = PAIR(BLANK,p->group);
    } else if (row == DM_FIELD || row == DM_KIND) {
        name = PAIR(T,Y);
        value = p->key == LF_LEVEL ? PAIR(D,L) : p->key == LF_COLOR ? PAIR(C,T) :
            p->key == DM_ZOOM ? PAIR(2,O) : PAIR(L,P);
    } else if (row == DM_ADJ || row == DM_SET) {
        name = PAIR(A,D);
        value = p->key == LF_ON ? PAIR(O,p->value ? ON : F) :
            p->key == DM_ZOOM ? (p->value ? pair(p->value) : PAIR(A,U)) :
            p->value == 100 ? PAIR(F,L) : pair(p->value);
    } else if (row == DM_STEP || row == DM_GAP || row == DM_SAVE) {
        name = row == DM_STEP ? PAIR(S,T) : row == DM_GAP ? PAIR(D,T) : PAIR(S,A);
        value = pair(row == DM_GAP ? p->gap : m->slot+1);
        if (row == DM_SAVE && m->status == DM_SAVED) value = PAIR(O,N);
        if (row == DM_SAVE && m->status == DM_CLEAR) value = PAIR(C,L);
    } else {
        name = row == DM_RUN ? PAIR(R,N) : PAIR(S,D);
        value = m->status == DM_PLAY ? PAIR(P,L) : m->status == DM_CHECK ? PAIR(E,R) :
            m->status == DM_HALT ? PAIR(S,T) : m->status == DM_DONE ? PAIR(O,N) : PAIR(DASH,DASH);
    }
    b->segment(0,15);
    b->digit(name >> 8,17);
    b->digit(name & 255,15);
    if (b->index[-1] != 1 || b->blink[1]) {
        b->digit(value >> 8,13);
        b->digit(value & 255,11);
    }
}
#endif
u32 dial_entry(u32 action) {
    const struct Board *b = binding();
    volatile struct State *s = b->s;
    if (*b->index < b->first) return 0;
    u8 row = *b->index - b->first;
    if (row >= count(b)+3) return 1;
    if (s->dial.tag != 0xb7) reset(b);
    if (action == DM_VIEW) {
        render(b, row);
        return 1;
    }
    if (!ready(b)) {
        dm_stop(&s->dial);
        s->dial.status = DM_CHECK;
        s->feedback = (row - count(b)) | ERR;
        return 1;
    }
    if (row < count(b)) dm_event(&s->dial, row, action, DIAL_OPTIONS(b));
    else {
        u8 armed = s->dial.armed;
        dm_stop(&s->dial);
        s->feedback = 0;
        if (row == count(b)) s->slot = dm_next(s->slot, 0, 2, action == DM_PLUS);
        else if (action == DM_PLUS && !armed) s->dial.armed = row;
    }
    if (s->dial.armed) {
        s->channel = *b->channel;
        s->id = *b->id;
    }
    return 1;
}
void foreground(void) {
    const struct Board *b = binding();
    volatile struct State *s = b->s;
    b->tick();
    if (s->dial.tag != 0xb7 || !s->dial.armed) return;
    u8 row = s->dial.armed;
    if (!ready(b) || s->channel != *b->channel || s->id != *b->id
        || *b->index != b->first + row || row >= count(b)+3) {
        dm_stop(&s->dial);
        return;
    }
    if (row >= count(b)) {
        dm_stop(&s->dial);
        if (row > count(b)) s->feedback = bank(b, row - count(b));
    } else if (dm_event(&s->dial, row, DM_POLL, DIAL_OPTIONS(b))) {
        volatile struct LampCue *p = &s->dial.packet;
        b->send(p->group - 10, p->key, p->value);
    }
}
