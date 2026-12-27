/* The 168 x 96 and 160 x 96 boards store their settings in 20 records at
 * 100-byte intervals. Keep the original 72 bytes and their boot loader
 * intact. An optional 20-byte trailer carries three manual layouts. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef volatile u8 *Bytes;
#include "../dial_menu.h"

enum { PICK, KEEP, LOAD, ERR = 4, WAITING = 8 };
struct Banks {
    u8 row[3][4];
    u32 checksum, tag;
};
struct State {
    struct DialMenu dial;
    struct Banks banks;
    u8 slot, feedback, channel, id, dirty;
};
struct Board {
    volatile struct State *s;
    Bytes menu, editing, index, role, settings, flags, pending;
    Bytes mode, level, on, over, busy, irq, hold, shot, guard, cache, fb, record;
    volatile u32 *position;
    void (*draw)(u32, u32, u32, u32);
    void (*send)(u32, u32, u32);
    void (*tick)(void);
    u32 (*changed)(void);
    void (*read)(u32);
    void (*reset)(void);
    u32 (*program)(u32, u32, u32, u32);
    u32 (*lock)(void);
    u32 tag, first;
    u8 flags_mask, start, options, low;
};
_Static_assert(sizeof(struct Banks) == 20, "bank layout");
_Static_assert(sizeof(struct State) <= 80, "workspace");
_Static_assert(sizeof(struct Board) == 128, "profile");
extern const struct Board *binding(void);

static void reset(const struct Board *b) {
    volatile struct State *s = b->s;
    dm_event(&s->dial, 0, DM_RESET, b->options);
    s->slot = s->feedback = s->dirty = 0;
    for (u8 i = 0; i < sizeof(s->banks); ++i) ((Bytes)&s->banks)[i] = 255;
}
static u8 count(const struct Board *b) { return b->options & DM_PROGRAM ? 12 : 4; }
#ifdef V860_G3
#define width(b) 3
#define start(b) 0
#define use_enable(b) 1
#else
#define width(b) ((b)->options & 15)
#define start(b) ((b)->start)
#define use_enable(b) start(b)
#endif
static u8 ready(const struct Board *b) {
    return *b->menu == 1 && *b->editing == 1 && *b->role == 3 && (*b->mode & 0x13) == 1
        && !*b->busy && !*b->irq && !*b->hold && !*b->shot && !*b->guard;
}
static u8 legal(const struct Board *b, u8 level) {
#ifdef V860_G3
    return !(level & 1) && level <= ((*b->flags & b->flags_mask & 4) ? 60 : 42);
#else
    if (level > ((*b->flags & b->flags_mask & 4) ? b->low : 80)) return 0;
    while (level >= 10) level -= 10;
    return level == 0 || level == 3 || level == 7;
#endif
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
    return p->tag == b->tag && p->checksum == checksum(p);
}
static u8 actual_slot(u32 addr) {
    for (u32 p = 0x0801f000; p < 0x0801f000 + 2000; p += 100)
        if (p == addr) return 1;
    return 0;
}
void read_slot(u32 address) {
    const struct Board *b = binding();
    b->read(address);
    reset(b);
    if (!actual_slot(address) || *b->record != 0x5c) return;
    volatile const struct Banks *src = (volatile const struct Banks *)(address + 72);
    if (valid(b, src))
        for (u8 i = 0; i < sizeof(*src); ++i)
            ((Bytes)&b->s->banks)[i] = ((volatile const u8 *)src)[i];
}
#ifdef V860_G3
void wipe(void) {
    const struct Board *b = binding();
    reset(b);
    b->s->dirty = 1;
    *b->pending = 1;
}
void factory(void) {
    wipe();
    binding()->reset();
}
#else
void factory(void) {
    const struct Board *b = binding();
    reset(b);
    b->reset();
    /* The next settings write also commits the empty bank set. */
    b->s->dirty = 1;
    *b->pending = 1;
}
#endif
u32 changed(void) {
    const struct Board *b = binding();
    return b->changed() | b->s->dirty;
}
/* The native writer advances its cursor only on a successful word.
 * Check the cursor, the full 72-byte record and the empty trailer.
 * Always call the original lock routine, including on a failed write. */
static u8 write_tail(const struct Board *b) {
    u32 addr = *b->position - 72;
    if (!actual_slot(addr)) return 0;
    for (u8 i = 0; i < 72; ++i)
        if (((Bytes)addr)[i] != b->record[i]) return 0;
    volatile struct Banks *p = &b->s->banks;
    volatile struct Banks *dst = (volatile struct Banks *)(addr + 72);
    for (u8 i = 0; i < sizeof(*dst); ++i)
        if (((Bytes)dst)[i] != 255) return 0;
    if (p->tag == 0xffffffffu) return 1;
    if (!valid(b, p)) return 0;
    for (u8 i = 0; i < sizeof(*p); i += 4) {
        u32 word = 0;
        for (u8 j = 0; j < 4; ++j) word |= (u32)((Bytes)p)[i+j] << (8*j);
        if (word != 0xffffffffu && b->program(2, addr + 72 + i, word, 0)) return 0;
    }
    return valid(b, dst) && dst->checksum == p->checksum;
}
u32 finish_slot(void) {
    const struct Board *b = binding();
    u8 ok = write_tail(b);
    u32 result = b->lock();
    if (b->s->dirty || !ok) {
        if (b->s->feedback == (KEEP | WAITING) || !ok)
            b->s->feedback = ok ? KEEP : (KEEP | ERR);
        b->s->dirty = !ok;
    }
    return result;
}

static u8 bank(const struct Board *b, u8 key) {
    volatile struct State *s = b->s;
#ifdef V860_G3
    if (s->slot >= 3 || (s->dirty && key != KEEP) || !ready(b)) return key | ERR;
#else
    if (s->slot >= 3 || (s->dirty && key != KEEP) || *b->over || !ready(b)) return key | ERR;
#endif
    Bytes dst = s->banks.row[s->slot];
    u8 fresh[4], active = 0, lit = 0, different = 0;
    for (u8 j = 0; j < 4; ++j) {
        u8 i = j + start(b);
        fresh[j] = 255;
        if (j < width(b)) {
            u8 mode = b->mode[i+1], on = b->on[i];
            /* C uses the mode itself for OFF. Its on[] array belongs
             * to Multi and must survive an ordinary manual recall.
             * Other mounts can leave stale TTL values in inactive rows. */
            if ((use_enable(b) && on > 1) || mode > 2) return key | ERR;
            if (use_enable(b) ? on : mode != 2) {
                if (mode != 1 || !legal(b, b->level[i])) return key | ERR;
                fresh[j] = b->level[i];
                active = 1;
            }
        }
        if (fresh[j] != dst[j]) different = 1;
        if (key == LOAD && dst[j] != 255) {
            if (j >= width(b) || !legal(b, dst[j])) return key | ERR;
            lit = 1;
        }
    }
    if (!active) return key | ERR;
    if (key == KEEP) {
        if (!s->dirty && !different && valid(b, &s->banks)) return KEEP;
        for (u8 i = 0; i < 4; ++i) dst[i] = fresh[i];
        s->banks.checksum = checksum(&s->banks);
        s->banks.tag = b->tag;
        s->dirty = 1;
        *b->pending = 1;
        return KEEP | WAITING;
    }
    if (!lit || !valid(b, &s->banks)) return LOAD | ERR;
    u32 status;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(status) :: "memory");
    u8 ok = ready(b);
    if (ok) {
        for (u8 j = 0; j < width(b); ++j) {
            u8 i = j + start(b), n = dst[j];
            if (n != 255) {
                b->level[i] = n;
#ifdef V860_G3
                /* Keep the base-stop selector consistent with the native
                 * 6-tick full stops and the existing 42-tick LOW display. */
                u8 base = 0;
                while (base < 42 && base + 2 <= n) base += 6;
                b->level[i+4] = base;
#endif
            }
            if (use_enable(b)) b->on[i] = n != 255;
            b->mode[i+1] = n == 255 ? 2 : 1;
            b->cache[j] = 253;
        }
        *b->pending = 1;
    }
    __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
    return ok ? LOAD : LOAD | ERR;
}

static void label(Bytes dst, u8 a, u8 b, u8 c, u8 d) {
    dst[0] = a;
    dst[1] = b;
    dst[2] = c;
    dst[3] = d;
}
static void show_field(const struct Board *b, u8 row) {
    volatile struct State *s = b->s;
    u8 first = count(b);
    if (row < first) {
        dm_event(&s->dial, row, DM_VIEW, b->options);
        return;
    }
    Bytes n = s->dial.name, v = s->dial.value;
    u8 key = row - first;
    if (key == PICK) label(n,'B','A','N','K');
    else if (key == KEEP) label(n,'K','E','E','P');
    else label(n,'L','O','A','D');
    label(v,'1'+s->slot,0,0,0);
    if (!key || (s->feedback & 3) != key) return;
    if (s->feedback & ERR) label(v,'C','H','K',0);
#ifdef V860_G3
    else if (s->feedback & WAITING) label(v,'B','U','S','Y');
#else
    else if (s->feedback & WAITING) label(v,'W','A','I','T');
#endif
    else label(v,'O','K',0,0);
}
static void text(const struct Board *b, u8 line, u8 x, Bytes word) {
    for (u8 i = 0; i < 4 && word[i]; ++i) {
        u8 ch = word[i];
        if (ch >= '0' && ch <= '9') ch -= '0';
        else if (ch >= 'A' && ch <= 'Z') ch = ch == 'W' ? 121 : ch - 55;
        else continue;
#ifdef V860_G3
        b->draw(line, x-7*i, ch, 0);
#else
        b->draw(line, x+8*i, ch, 1);
#endif
    }
}
static void render(const struct Board *b, u8 row) {
    volatile struct DialMenu *s = &b->s->dial;
    for (u8 i = row & 0xfc; i < (row & 0xfc) + 4 && i < count(b) + 3; ++i) {
        show_field(b, i);
#ifdef V860_G3
        u8 line = 9 - 2*(i & 3);
        text(b, line, 138, s->name);
        text(b, line, 61, s->value);
#else
        u8 line = 2 + 2*(i & 3);
        text(b, line, 7, s->name);
        text(b, line, 93, s->value);
#endif
    }
#ifndef V860_G3
    Bytes p = b->fb + (2 + 2*(row & 3))*168 + (*b->editing ? 86 : 2);
    for (u8 i = 0; i < 78; ++i) {
        p[i] ^= 255;
        p[i+168] ^= 255;
    }
#endif
}
u32 dial_entry(u32 action) {
    const struct Board *b = binding();
    volatile struct State *s = b->s;
    if (*b->index < b->first) return 0;
    u8 row = *b->index - b->first;
    if (row >= count(b) + 3) {
        dm_stop(&s->dial);
        *b->index = b->first;
        return 1;
    }
    if (s->dial.tag != 0xb7) reset(b);
    if (action == DM_VIEW) {
        render(b, row);
#ifdef V860_G3
        return 1 + (row & 3);
#else
        return 1;
#endif
    }
    if (!ready(b)) {
        dm_stop(&s->dial);
        s->dial.status = DM_CHECK;
        s->feedback = (row - count(b)) | ERR;
        return 1;
    }
    if (row < count(b)) dm_event(&s->dial, row, action, b->options);
    else {
        u8 armed = s->dial.armed;
        dm_stop(&s->dial);
        s->feedback = 0;
        if (row == count(b)) s->slot = dm_next(s->slot, 0, 2, action == DM_PLUS);
        else if (action == DM_PLUS && !armed) s->dial.armed = row;
    }
    if (s->dial.armed) {
        s->channel = b->settings[5];
        s->id = b->settings[6];
    }
    return 1;
}
void foreground(void) {
    const struct Board *b = binding();
    volatile struct State *s = b->s;
    b->tick();
    if (s->dial.tag != 0xb7 || !s->dial.armed) return;
    u8 row = s->dial.armed;
    if (!ready(b) || s->channel != b->settings[5] || s->id != b->settings[6]
        || *b->index != b->first + row || row >= count(b)+3) {
        dm_stop(&s->dial);
        return;
    }
    if (row >= count(b)) {
        dm_stop(&s->dial);
        if (row > count(b)) s->feedback = bank(b, row - count(b));
    } else if (dm_event(&s->dial, row, DM_POLL, b->options)) {
        volatile struct LampCue *p = &s->dial.packet;
        b->send(p->group - 10 + start(b), p->key, p->value);
    }
}
