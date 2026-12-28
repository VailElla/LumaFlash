/* Dedicated C.Fn remotes. Route the three short bursts through the
 * board's A9 sender, including its original replay counter and FIFO.
 * Nothing calls a scene, profile packer or shutter handler. */
#include "codec.h"

#if defined(LINK_PRO) || defined(LINK_PAGE)
#define LINK_LEGACY
#endif

typedef volatile u8 *Byte;
typedef struct {
    u8 queued, channel, id, profile, index, active;
    u16 source;
    u32 edited, slice, sequence, tick;
    Frame frame;
} Queue;
_Static_assert(sizeof(Queue) == 36, "panel queue ABI");
typedef struct {
    Codec key;
    Queue *q;
    Byte flags, mode, channel, mute, shot, contact, fifo;
    const volatile u32 *clock;
    void (*sync)(unsigned);
    void (*send)(unsigned, unsigned, unsigned);
    u16 board;
    u8 station, profiles;
#ifdef LINK_LEGACY
    Byte ident;
#endif
} Radio;

static unsigned address(const Radio *r) {
#ifdef LINK_LEGACY
    return *r->ident & 127;
#else
    return r->channel[1] & 127;
#endif
}

#ifdef LINK_PAGE
/* The original XPro C.Fn owns all rows through BEST. The dial service
 * enters before storing the next KEY position. */
typedef struct {
    Byte state, index, unused[9];
    void (*glyph)(u32, u32, u32, u32);
    u32 other[7];
    u8 labels[28][4];
} Board;
_Static_assert(sizeof(Board) == 188, "XPro page layout");
typedef struct {
    Radio radio;
    void (*service)(const Radio *);
    void (*previous)(const Board *, unsigned);
    u8 last, row;
} Config;
void page(const Board *b, unsigned action) {
    const Config *cfg = (const Config *)0x0800abc0u;
    /* Keep exactly one relocatable literal, including byte fields. */
    __asm__ volatile("" : "+r"(cfg));
    const Radio *r = &cfg->radio;
    Queue *q = r->q;
    unsigned row = *b->index;
    if (action >= 4 || (row >= ((const u8 *)b)[72] && row != cfg->last))
        cfg->previous(b, action);
    if (action == 4) {
        cfg->service(r);
        return;
    }
    if (action >= 6) {
        for (unsigned i=0; i<sizeof(*q); i++) ((u8 *)q)[i] = 0;
        return;
    }
    unsigned n = *r->mode;
    if (row == cfg->last) {
        if (action == 3) {
            if (b->index[-1]) b->glyph(13,68,65,0);
            u32 title = 0x14171215;  /* LINK */
            for (unsigned i=0; i<4; i++) {
                b->glyph(13,16+i*8, title & 255, 0);
                title >>= 8;
                u8 ch = b->labels[(*r->flags & 16) ? 20 : 21][i];
                if (ch < 131) b->glyph(13,88+i*8,ch,0);
            }
            return;
        }
        *r->flags ^= 16;
    } else if (row != cfg->row || action == 3) return;
    else if (action == 1) n = n+1 == r->profiles ? 0 : n+1;
    else n = n ? n-1 : r->profiles-1u;
    q->queued = (*r->flags & 16) ? n+1 : 0;
    q->channel = *r->channel + 1;
    q->id = address(r);
    q->edited = *r->clock;
    q->profile = 0;
}
#else
#ifndef LINK_PRO
#ifdef LINK_LEGACY
void service(const Radio *r);
void event(const Radio *r, unsigned action) {
    Queue *q = r->q;
    if (action == 3) {
        service(r);
        return;
    }
    if (action == 4) {
        for (unsigned i=0; i<sizeof(*q); i++) ((u8 *)q)[i] = 0;
        return;
    }
    unsigned n = *r->mode;
    /* The X1T dial stops at each end instead of wrapping. */
    if (action == 1 && n+1 < r->profiles) ++n;
    if (action == 2 && n) --n;
    q->queued = (*r->flags & 16) ? n+1 : 0;
#else
void arm(const Radio *r) {
    Queue *q = r->q;
    q->queued = (*r->flags & 16) ? *r->mode + 1 : 0;
#endif
    q->channel = *r->channel + 1;
    q->id = address(r);
    q->edited = r->clock ? *r->clock : q->tick;
    q->profile = 0;
}

#endif

static unsigned busy(const Radio *r) {
    u8 n = r->mute ? *r->mute : 0;
#ifdef LINK_LEGACY
    unsigned shot = *r->shot & 15;
    return n || shot == 8 || shot == 10 || (r->contact && *r->contact);
#else
    return n == 1 || n == 2 || (*r->shot & 0x1f) || *r->contact;
#endif
}

void service(const Radio *r) {
    Queue *q = r->q;
    u32 now = r->clock ? *r->clock : (q->tick += 5);
    if (!q->queued || q->active) return;
    u32 age = now - q->edited;
    unsigned current = *r->mode;
    if (age > LINK_EXPIRE || !(*r->flags & 16) || q->queued != current + 1 ||
        q->queued > r->profiles || q->channel != *r->channel + 1 ||
        q->id != address(r) || !q->channel || q->channel > 32 || q->id > 99 ||
        q->sequence >= 0xffff00 || (q->profile && now - q->slice > LINK_ASSEMBLY)) {
        q->queued = q->profile = 0;
        return;
    }
    if (age < 100 || busy(r)) return;
    q->active = 1;
    if (!q->profile) {
        if (!q->sequence) q->source = r->board ^ q->edited ^ (r->station << 14);
        q->frame.data = ((u32)q->source << 16) | ((0x3fu + q->queued) << 8) | 0x4c;
        q->frame.serial = ++q->sequence | ((u32)r->station << 24);
        transform(&r->key, &q->frame, bind_address(q->channel, q->id), 1);
        q->profile = r->profiles;
        q->index = 0;
        q->slice = now;
    }
    unsigned carrier = q->profile - 1;
    u8 saved[4];
    for (unsigned n = 0; n < 4; n++) saved[n] = r->fifo[n];
    if (carrier != current) {
        *r->mode = carrier;
        r->sync(q->id);
    }
    for (unsigned n = 0; n < 3 && !busy(r); n++) {
        unsigned i = q->index;
        if (carrier == 2 && i) i--;
        r->send(0x50, LINK_FIRST + i, ((u8 *)&q->frame)[i]);
        if (++q->index == LINK_SIZE + (carrier == 2)) {
            q->index = 0;
            q->slice = now;
            if (!--q->profile) q->queued = 0;
            break;
        }
    }
    if (carrier != current) {
        *r->mode = current;
        r->sync(q->id);
    }
    for (unsigned n = 0; n < 4; n++) r->fifo[n] = saved[n];
    q->active = 0;
}
#endif
