/* X1T-F/O. The original C.Fn handlers own the cursor and the original
 * settings task owns current rows. Independent banks live above byte 63. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef volatile u8 *Bytes;
#define DM_SEGMENTS
#include "../../shared/trigger_menu.h"
#include "../../shared/x1t_screen.h"
#include "../../shared/tcm.h"
#define METER ((volatile struct lf_tcm *)0x20000e40u)

struct Board {
    volatile struct TriggerMenu *s;
    Bytes index, blink, prefs, flags, modes, spare, group, width, dirty, cache;
    Bytes channel, id, shot, busy, role;
    void (*glyph)(u32, u32);
    void (*send)(u32, u32, u32);
    u32 (*read)(u32);
    void (*write)(u32, u32);
    void (*tune)(u32);
    void (*cmd)(u32);
    void (*wait)(u32);
    void (*spi)(u32, u8 *, u32);
    u8 first, options, mask, version;
    u8 segments[28];
};
_Static_assert(sizeof(struct Board) == 128, "trigger profile");
extern void mode_event(unsigned action);
_Static_assert(sizeof(struct TriggerMenu) <= 0xa0, "trigger workspace");

static u8 ready(const struct Board *b) {
    u8 shot = *b->shot & 15;
    return b->index[-2] == 1 && b->index[-1] == 1 && !*b->busy && shot != 8 && shot != 10
        && *b->channel < 32 && *b->group <= 2 && !*b->role;
}
static void show(const struct Board *b, u8 row) {
    u16 name, digits;
    if (row == tm_count(b->options)+TM_ROWS+2) {
        name = PAIR(T,C);
        digits = b->s->status == 32 ? PAIR(O,N) : b->s->status == 33 ? PAIR(E,R) : PAIR(DASH,DASH);
    } else if (row == tm_count(b->options)+TM_ROWS+1) {
        name = PAIR(L,N);
        digits = *b->flags & 16 ? PAIR(O,N) : PAIR(O,F);
    } else if (row == tm_count(b->options)+TM_ROWS) {
        /* Read the filtered halfword used by the low and recovery tests.
         * It is a comparator code, not a percentage or battery voltage. */
        u8 f = b->version == 0x52;
        u16 n = *(volatile u16 *)(f ? 0x200000d4u : 0x200000ccu);
        u8 low = *(volatile u8 *)(f ? 0x200000c0u : 0x200000b4u);
        name = PAIR(B,T);
        digits = low ? PAIR(L,O) : PAIR(DASH,DASH);
        if (b->index[-1] == 1 && *b->blink && n <= 1023) {
            u8 h = 0;
            while (n >= 100) { ++h; n -= 100; }
            name = h < 10 ? h : pair(h);
            digits = n < 10 ? n : pair(n);
        }
    } else {
        x1t_screen(b->s, row, b->options, &name, &digits);
    }
    if ((name >> 8) >= sizeof(b->segments) || (name & 255) >= sizeof(b->segments)) return;
    b->glyph(b->segments[name >> 8], 14);
    b->glyph(b->segments[name & 255], 16);
    if (b->index[-1] != 1 || *b->blink)
        for (u8 i = 0; i < 2; ++i) {
            u8 digit = i ? digits & 255 : digits >> 8;
            if (digit < sizeof(b->segments)) b->glyph(b->segments[digit], 8 + 2*i);
        }
}

/* Each row is either OFF, a regular manual level in sixths, or 128 plus
 * signed TTL compensation in sixths. Accept the same thirds as cold boot.
 * Row zero in the native array is Multi. It must never enter a preset. */
struct Record {
    u8 row[4][6], generation, filled, version, marker;
    u16 crc, inverse;
};
_Static_assert(sizeof(struct Record) == 32, "EEPROM record");
static u16 checksum(const struct Record *p) {
    u16 crc = 0xffff;
    for (u8 i = 0; i < 28; ++i) {
        crc ^= ((const u8 *)p)[i];
        for (u8 j = 0; j < 8; ++j) crc = (crc >> 1) ^ ((crc & 1) ? 0xa001 : 0);
    }
    return crc;
}
static u8 read_record(const struct Board *b, u8 base, struct Record *p) {
    for (u8 i = 0; i < sizeof(*p); ++i) ((u8 *)p)[i] = b->read(base+i);
    return p->marker == 0xb7 && p->version == b->version && p->filled < 16
        && (u16)(p->crc ^ p->inverse) == 0xffff && p->crc == checksum(p);
}
static u8 put(const struct Board *b, u8 pos, u8 val) {
    if (b->read(pos) != val) b->write(pos, val);
    return b->read(pos) == val;
}
static u8 commit(const struct Board *b, u8 base, struct Record *p) {
    p->marker = 0xb7;
    p->version = b->version;
    ++p->generation;
    p->crc = checksum(p);
    p->inverse = ~p->crc;
    /* Older slot first, magic last. Never promote a torn record. */
    if (!put(b, base+27, 0)) return 0;
    for (u8 i = 0; i < sizeof(*p); ++i)
        if (i != 27 && !put(b, base+i, ((u8 *)p)[i])) return 0;
    return put(b, base+27, p->marker);
}
static u8 level_ok(const struct Board *b, u8 n) {
    if (n == 255) return 1;
    if (n & 1) return 0;
    if (n >= 110 && n <= 146) return 1;
    return n <= ((*b->flags & b->mask & 2) ? 60 : b->prefs[5] == 1 ? 48 : 42);
}
/* Resolve A..F independent of the active three/five-row window. The
 * displaced A/F and muted D/E always retain their separate physical modes. */
static u8 transfer(const struct Board *b, u8 *row, u8 save) {
    u8 page = *b->group;
    if (page > 2 || *b->width != (page ? 5 : 3) || b->prefs[4]) return 0;
    for (u8 i = 0; i < 6; ++i) {
        u8 at = i+1-(page == 2), live = at && at <= 5;
        Bytes fields = live ? b->modes + at : b->spare;
        Bytes mode = !page && (i == 3 || i == 4) ? b->spare+i+1 : fields;
        u8 stride = live ? 6 : 1;
        if (save) {
            u8 m = *mode;
            if (m == 6) row[i] = 255;
            else if (m == 1 && fields[2*stride] <= 60) row[i] = fields[2*stride];
            else if (m == 0 && (u8)(fields[stride]+18) <= 36) row[i] = 128+fields[stride];
            else return 0;
            if (!level_ok(b, row[i])) return 0;
        } else {
            u8 v = row[i];
            *mode = v == 255 ? 6 : v <= 60;
            if (v <= 60) fields[2*stride] = fields[3*stride] = v;
            else if (v != 255) fields[stride] = v-128;
            if (!page && (i == 3 || i == 4)) *fields = 6;
        }
    }
    return 1;
}
static u8 bank(const struct Board *b, u8 op) {
    u8 slot = b->s->slot;
    if (slot >= 4) return 0;
    struct Record a, z;
    u8 left = read_record(b,64,&a), right = read_record(b,96,&z);
    struct Record *p = left && (!right || (u8)(a.generation-z.generation) < 128) ? &a : &z;
    if (!left && !right)
        for (u8 i = 0; i < sizeof(*p); ++i) ((u8 *)p)[i] = 0;
    u8 filled = p->filled & (1<<slot), *row = p->row[slot];
    if (op == TM_KEEP) {
        u8 snapshot[6], change = !filled;
        if (!transfer(b, snapshot, 1)) return 0;
        for (u8 i = 0; i < 6; ++i) {
            change |= row[i] != snapshot[i];
            row[i] = snapshot[i];
        }
        p->filled |= 1<<slot;
        return !change || (ready(b) && commit(b, p == &a ? 96 : 64, p));
    }
    if (!filled) return 0;
    for (u8 i = 0; i < 6; ++i) if (!level_ok(b, row[i])) return 0;
    u32 flags;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(flags) :: "memory");
    u8 ok = ready(b) && transfer(b, row, 0);
    if (ok) {
        /* Reload both B1 modes (including OFF) and BC power levels. */
        for (u8 i = 0; i < 5; ++i) {
            (b->cache-6)[i] = 253;
            b->cache[i] = 253;
        }
        *b->dirty = 1;
    }
    __asm__ volatile("msr primask,%0" :: "r"(flags) : "memory");
    return ok;
}

static u8 radio_state(const struct Board *b) {
    u8 status;
    b->spi(0xf5, &status, 1);
    return status & 31;
}
static u8 sample(const struct Board *b) {
    volatile struct Survey *q = &b->s->survey;
    u8 channel = *b->channel, samples[QS_SAMPLE], ok = 0;
    if (q->completed >= QS_TOTAL || channel >= 32) return 0;
    /* Isolate one round, including restoration, from sync interrupts. No
     * active transmission or pending radio recovery may be preempted. */
    u32 flags;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(flags) :: "memory");
    u8 original = radio_state(b);
    if (ready(b) && (original == 1 || original == 13) && original == radio_state(b)) {
        b->cmd(0x36);  /* SIDLE before changing FREQ and calibrating */
        b->tune(q->completed / QS_ROUNDS);
        b->cmd(0x34);
        b->wait(600);
        ok = 1;
        for (u8 i = 0; i < QS_SAMPLE; ++i) {
            if (radio_state(b) != 13) { ok = 0; break; }
            b->spi(0xf4, &samples[i], 1);
            b->wait(40);
        }
        b->cmd(0x36);
        b->cmd(0x3a);
        b->tune(channel);
        if (original == 13) b->cmd(0x34);
    }
    __asm__ volatile("msr primask,%0" :: "r"(flags) : "memory");
    if (ok && ready(b) && *b->channel == channel) {
        survey_add(q, samples);
        return 1;
    }
    return 0;
}

void trigger_event(const struct Board *b, u32 action) {
    volatile struct TriggerMenu *s = b->s;
    u8 row = *b->index - b->first;
    if (action == 8 || action == 9) {
        Bytes m = b->modes + 1;
        unsigned linear = *b->flags & 1;
        unsigned group = *b->group;
        unsigned network = *b->channel | (group << 5);
        if (action == 9) {
            lf_tcm_main(METER, network, *b->id, linear, m, 0, m+6);
            return;
        }
        Bytes p = b->cache + 5;
        if (p[1] == 80 && p[2] == 0xb3) {
            METER->phase = 0;
            if ((*b->shot & 15) == 10 && !b->prefs[1]) lf_tcm_begin(METER);
        }
        unsigned i = p[1] - 10 - (group == 2);
        unsigned ok = i < *b->width && i < 5 && !m[i];
        lf_tcm_frame(METER, ok ? i + 10 : p[1], p[2], p[3], network, *b->id, linear,
                     ok, ok ? m[i+6] : 0);
        return;
    }
    if (action == DM_RESET || action == 7 || s->dial.tag != 0xb7) {
        tm_reset(s);
        METER->phase = METER->last.mask = 0;
        mode_event(4);
        if (action == 7) {
            put(b, 64+27, 0);
            put(b, 96+27, 0);
        }
        if (action >= DM_POLL) return;
    }
    if (action == DM_POLL) mode_event(3);
    if (action == DM_VIEW && row <= tm_count(b->options) + TM_ROWS+2) {
        show(b, row);
        return;
    }
    if (row >= tm_count(b->options) + TM_ROWS) {
        if (row == tm_count(b->options)+TM_ROWS+2 && action == DM_PLUS && ready(b) && !b->prefs[4]) {
            const struct lf_tcm_profile *scale = (const struct lf_tcm_profile *)(b+1);
            unsigned floor = (*b->flags & b->mask & 2) ? 100 : b->prefs[5] == 1 ? 80 : 70;
            u32 irq;
            __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(irq) :: "memory");
            s->status = 33;
            for (unsigned i = 0; i < *b->width && i < 5; ++i) {
                Bytes m = b->modes + i + 1;
                if (*m) continue;
                int value = lf_tcm_take(METER, i, *b->channel | (*b->group << 5), *b->id,
                                        *b->flags & 1, m[6], scale, 1, floor);
                if (value < 0) continue;
                m[18] = lf_tcm_six(value);
                lf_tcm_lock(m, m+12, 1, m[18]);
                b->cache[i] = 253;
                *b->dirty = 1;
                s->status = 32;
            }
            __asm__ volatile("msr primask,%0" :: "r"(irq) : "memory");
        }
        if (row == tm_count(b->options)+TM_ROWS+1 &&
            (action == DM_PLUS || action == DM_MINUS)) {
            *b->flags ^= 16;
            *b->dirty = 1;
            mode_event(0);
        }
        tm_stop(s);
        return;
    }
    if (action == DM_POLL && !s->action && !s->dial.armed) return;
    if (!ready(b)) {
        tm_stop(s);
        s->dial.status = DM_CHECK;
        return;
    }
    if (action != DM_POLL) {
        tm_turn(s, row, action, b->options);
        s->channel = *b->channel;
        s->id = b->id[0];
        s->network = b->id[1];
        return;
    }
    u8 op = s->action;
    if (*b->channel != s->channel || b->id[0] != s->id || b->id[1] != s->network ||
        (op && row != tm_count(b->options) + op)) {
        tm_stop(s);
        return;
    }
    if (op == TM_SCAN) {
        if (!sample(b)) tm_stop(s);
        else if (s->survey.completed == QS_TOTAL) s->action = 0;
    } else if (op == TM_KEEP || op == TM_LOAD) {
        s->action = 0;
        s->status = (op<<2) | (bank(b, op) ? TM_OK : TM_ERR);
    } else if (dm_event(&s->dial, row, DM_POLL, b->options)) {
        /* The native serializer adds 10 or 11; group A on B..F is -1.
         * Always pass the full word so it cannot alias literal ALL (80). */
        volatile struct LampCue *p = &s->dial.packet;
        b->send((u32)p->group - 10 - (*b->group == 2), p->key, p->value);
    }
}
