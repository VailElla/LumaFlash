/* The 168 x 96 and 160 x 96 boards store their settings in 20 records at
 * 100-byte intervals. Keep the original 72 bytes and their boot loader
 * intact. An optional 20-byte trailer carries three manual layouts. */
#include "../mode_link/codec.h"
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
#ifdef LOCAL_PULSE
    u8 pulse, remain;
#endif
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
#include "../mode_link/dot.h"
#include "../tcm.h"

struct MeterBinding {
    Bytes fec;
    struct lf_tcm_profile scale;
};
#define METER ((volatile struct lf_tcm *)0x200017d0u)
#define METER_BOARD(b) ((const struct MeterBinding *)(RADIO(b) + 1))
_Static_assert(sizeof(struct LinkState) <= 128 && sizeof(*METER) <= 48, "meter overlaps mode state");


#ifdef LOCAL_PULSE
/* Local LED only. A9 lamp edits and D6 never arm this mode. Keep the
 * existing continuous/intermittent options and the native thermal checks.
 * Drive the same timer and lookup table as the normal brightness ramp. */
enum { PULSE_BUILD = 16, PULSE_ON = 0xd6, PULSE_TICKS = 16 };
struct Lamp {
    Bytes inter, ramp, on, level, stop, ready;
    const u8 *levels;
    volatile u32 *timer;
    u32 (*set)(volatile u32 *, u32, u32, u32);
    u32 (*enable)(volatile u32 *, u32);
    u32 (*disable)(volatile u32 *, u32);
    u32 channel;
};
extern const struct Lamp *lamp_binding(void);
_Static_assert(sizeof(struct Lamp) == 48, "lamp profile");
_Static_assert(__builtin_offsetof(struct State, pulse) == 69, "local lamp");

static u32 lock(void) {
    u32 status;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(status) :: "memory");
    return status;
}
static void unlock(u32 status) {
    __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
}
static u8 allowed(const struct Lamp *p) {
    return *p->inter == 0 && !p->inter[1] && *p->on == 1 && *p->level < 10
        && !*p->stop && *p->timer;
}
static void dark(const struct Lamp *p, volatile struct State *s) {
    if (*p->timer && (s->remain || *p->ramp != 1)) p->disable(p->timer, p->channel);
    *p->ramp = 1;
    s->remain = 0;
}
static void select_pulse(const struct Board *b, u32 action) {
    volatile struct State *s = b->s;
    const struct Lamp *p = lamp_binding();
    dm_stop(&s->dial);
    if (*b->menu != 1 || *b->editing != 1 || *b->busy || *b->irq || *b->shot) return;
    u32 status = lock();
    if (action == DM_PLUS && !*p->inter) {
        /* A ramp value of 1 can still be a live output at entry. */
        if (*p->timer) p->disable(p->timer, p->channel);
        *p->ramp = 1;
        s->remain = 0;
        s->pulse = PULSE_ON;
    } else if (s->pulse == PULSE_ON) {
        dark(p, s);
        s->pulse = 0;
    }
    unlock(status);
}
void pulse_fire(u32 port, u32 pin, u32 state) {
    volatile struct State *s = binding()->s;
    if (s->pulse != PULSE_ON || s->dial.tag != 0xb7 || port != 0x48000400 || pin != 8192 || state != 1)
        return;
    const struct Lamp *p = lamp_binding();
    u32 status = lock();
    if (*p->ready == 1 && allowed(p)) {
        u8 n = p->levels[*p->level];
        if (!p->set(p->timer, p->channel, 8, n) && !p->enable(p->timer, p->channel)) {
            *p->ramp = n;
            s->remain = PULSE_TICKS;
        }
    } else dark(p, s);
    unlock(status);
}
u32 pulse_tick(void) {
    volatile struct State *s = binding()->s;
    if (s->pulse != PULSE_ON || s->dial.tag != 0xb7) return 0;
    const struct Lamp *p = lamp_binding();
    u32 status = lock();
    if (!allowed(p) || s->remain <= 1 || s->remain > PULSE_TICKS) dark(p, s);
    else --s->remain;
    if (*p->inter) s->pulse = 0;
    /* Finish an earlier INTER hold in the native task. Its countdown
     * branch cannot enable the timer, even when it consumes the last tick. */
    u32 own = s->pulse == PULSE_ON && !p->inter[1];
    unlock(status);
    return own;
}
#endif

static void reset(const struct Board *b) {
    volatile struct State *s = b->s;
    dm_event(&s->dial, 0, DM_RESET, b->options);
    reset_link();
    METER->phase = METER->last.mask = 0;
    s->slot = s->feedback = s->dirty = 0;
#ifdef LOCAL_PULSE
    s->pulse = s->remain = 0;
#endif
    for (u8 i = 0; i < sizeof(s->banks); ++i) ((Bytes)&s->banks)[i] = 255;
}
static u8 count(const struct Board *b) { return b->options & DM_PROGRAM ? 12 : 4; }
#ifdef LOCAL_PULSE
static u8 total(const struct Board *b) {
    return count(b) + 3 + !!(b->options & PULSE_BUILD);
}
#else
#define total(b) (count(b) + 3)
#endif
#ifdef V860_G3
#define width(b) 3
#define start(b) 0
#define use_enable(b) 1
#else
#define width(b) ((b)->options & 15)
#define start(b) ((b)->start)
#define use_enable(b) start(b)
#endif
static unsigned metered(const struct Board *b, unsigned i) {
    return i < width(b) && b->mode[1 + start(b) + i] == 0 &&
           (!use_enable(b) || b->on[start(b) + i] == 1);
}
void meter_sample(void) {
    const struct Board *b = binding();
#ifdef V860_G3
    Bytes f = (Bytes)0x20000501u;
#else
    Bytes f = RADIO(b)->fifo;
#endif
    unsigned g = f[1], key = f[2], i = g - 10;
    if (*b->role != 3 || f[0] != 0xa9) return;
    if (g == 80 && key == 0xb3) {
        if (b->s->dial.tag != 0xb7) reset(b);
        METER->phase = 0;
        if ((*b->shot & 15) == 10) lf_tcm_begin(METER);
    }
    if (!METER->phase) return;
    unsigned active = metered(b, i);
    lf_tcm_frame(METER, g, key, f[3], channel(b), radio_id(b), *b->flags & 1,
                 active, active ? METER_BOARD(b)->fec[i] : 0);
}
void meter_commit(void) {
    const struct Board *b = binding();
    if (*b->role == 3)
        lf_tcm_main(METER, channel(b), radio_id(b), *b->flags & 1,
                    b->mode + 1 + start(b), 0, METER_BOARD(b)->fec);
    else METER->phase = 0;
}
static unsigned meter_apply(const struct Board *b) {
    if (*b->role != 3 || *b->menu != 1 || *b->editing != 1 || (*b->mode & 3) == 2 ||
        *b->busy || *b->irq || *b->hold || *b->shot || *b->guard) return 0;
    u32 status;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(status) :: "memory");
    unsigned changed = 0;
    for (unsigned j = 0; j < width(b); ++j) {
        if (!metered(b, j)) continue;
        unsigned i = j + start(b);
        unsigned low = *b->flags & b->flags_mask & 4;
        int v = lf_tcm_take(METER, j, channel(b), radio_id(b), *b->flags & 1,
                            METER_BOARD(b)->fec[j], &METER_BOARD(b)->scale, 1,
#ifdef V860_G3
                            low ? 100 : 70);
        if (v < 0) continue;
        v = lf_tcm_six(v);
        unsigned base = 0;
        while (base < 42 && base + 2 <= (unsigned)v) base += 6;
        b->level[i+4] = base;
#else
                            low ? b->low : 80);
        if (v < 0) continue;
#endif
        lf_tcm_lock(&b->mode[i+1], &b->level[i], 1, v);
        b->cache[j] = 253;
        changed = 1;
    }
    if (changed) *b->pending = 1;
    __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
    return changed;
}
u32 mode_limit(void) {
    const struct Board *b = binding();
    return b->first + total(b) - 1 + 2 * (*b->role == 3);
}
void mode_wrap(void) {
    *binding()->index = mode_limit();
}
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
    read_link(b, address);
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
    return b->changed() | b->s->dirty | LINK_RAM->dirty;
}
/* The native writer advances its cursor only on a successful word.
 * Check the cursor, the full 72-byte record and the empty trailer.
 * Always call the original lock routine, including on a failed write. */
static u8 write_tail(const struct Board *b) {
    u32 addr = *b->position - 72;
    if (!actual_slot(addr)) return 0;
    for (u8 i = 0; i < 72; ++i)
        if (((Bytes)addr)[i] != b->record[i]) return 0;
    LINK_RAM->previous = 0;  /* All 72 bytes including KEY read back. */
    volatile struct Banks *p = &b->s->banks;
    volatile struct Banks *dst = (volatile struct Banks *)(addr + 72);
    for (u8 i = 0; i < sizeof(*dst); ++i)
        if (((Bytes)dst)[i] != 255) return 0;
    if (p->tag == 0xffffffffu) return save_link(b, addr);
    if (!valid(b, p)) return 0;
    for (u8 i = 0; i < sizeof(*p); i += 4) {
        u32 word = 0;
        for (u8 j = 0; j < 4; ++j) word |= (u32)((Bytes)p)[i+j] << (8*j);
        if (word != 0xffffffffu && b->program(2, addr + 72 + i, word, 0)) return 0;
    }
    return valid(b, dst) && dst->checksum == p->checksum && save_link(b, addr);
}
u32 finish_slot(void) {
    const struct Board *b = binding();
    u8 ok = write_tail(b);
    u32 result = b->lock();
    int link_change = LINK_RAM->previous || LINK_RAM->dirty;
    committed(b, ok);
    if (b->s->dirty || (!ok && !link_change)) {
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
    if (row == total(b) + 1) {
        label(n,'T','C','M',0);
        if (s->feedback == 16) label(v,'O','K',0,0);
        else if (s->feedback == 17) label(v,'C','H','K',0);
        else label(v,'S','E','T',0);
        return;
    }
    if (row == total(b)) {
        label(n,'L','I','N','K');
        if (LINK_RAM->enabled) label(v,'O','N',0,0);
        else label(v,'O','F','F',0);
        return;
    }
#ifdef LOCAL_PULSE
    if (key == 3) {
        label(n,'P','U','L','S');
        if (*lamp_binding()->inter) label(v,'I','N','T',0);
        else if (s->pulse == PULSE_ON) label(v,'O','N',0,0);
        else label(v,'O','F','F',0);
        return;
    }
#endif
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
    for (u8 i = row & 0xfc; i < (row & 0xfc) + 4 && i < total(b) + 2 * (*b->role == 3); ++i) {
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
    if (*b->index < b->first) {
        if (action != DM_VIEW && b->settings + *b->index == RADIO(b)->mode)
            arm_link(b, action);
        return 0;
    }
    u8 row = *b->index - b->first;
    if (row >= total(b) + 2 * (*b->role == 3)) {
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
    if (row == total(b) + 1) {
        dm_stop(&s->dial);
        s->feedback = action == DM_PLUS && meter_apply(b) ? 16 : 17;
        return 1;
    }
    if (row == total(b)) {
        LINK_RAM->enabled ^= 1;
        LINK_RAM->dirty = LINK_RAM->enabled != LINK_RAM->stored;
        *b->pending = 1;
        arm_link(b, 0);
        return 1;
    }
#ifdef LOCAL_PULSE
    if (row == count(b) + 3) {
        select_pulse(b, action);
        return 1;
    }
#endif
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
    mode_service(b);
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
