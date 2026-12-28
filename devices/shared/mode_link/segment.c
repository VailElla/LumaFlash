/* TT350/V350 use the same dial binding for both radio roles. No receipt,
 * no group match or shot feedback. Only the foreground touches the radio. */
#include "codec.h"

typedef volatile u8 *Byte;
typedef struct {
    Byte state, index, blink, shooting, groups, flags, over, busy, meter, cache, pending, channel, id;
    void (*segment)(unsigned, unsigned);
    void (*digit)(unsigned, unsigned);
    void (*send)(unsigned, unsigned, unsigned);
    void (*tick)(void);
    u32 (*read)(u32);
    void (*write)(unsigned, unsigned);
} Board;
typedef struct {
    Codec key;
    const Board *b;
    const volatile u32 *clock;
    void (*sync)(unsigned);
    void (*foreground)(void);
    unsigned (*dial)(unsigned);
    void (*a9)(unsigned, unsigned, unsigned);
    void (*reset)(unsigned);
    u16 device;
    u8 profiles, station, row, last;
} Radio;
typedef struct {
    Link rx;
    Frame frame;
    u32 edited, slice, sequence;
    u16 source;
    u8 queued, ch, id, profile, index, active;
    /* P: active marker restored from the current flash slot. */
    u8 enabled, stored, previous, target;
} State;
static inline State *queue(void) {
    State *s = (State *)0x20000b00u;
    __asm__("" : "+r"(s));
    return s;
}
#define S queue()
_Static_assert(__builtin_offsetof(State, enabled) == 84, "slot ABI");
#define EEPROM ((Byte)0x08080000u)
static inline const Radio *radio(void) {
    const Radio *r = (const Radio *)0x0800abc0u;
    __asm__ volatile("" : "+r"(r));
    return r;
}

static inline unsigned on(const Board *b) {
#ifdef LINK_MENU_P
    (void)b;
    return S->enabled;
#else
    (void)b;
    return EEPROM[96] == 0xa6;
#endif
}
static inline unsigned busy(const Board *b) {
    return *b->busy || b->busy[2] || (*b->meter & 8);
}

#if defined(LINK_MENU) || defined(LINK_MENU_P)
void clear(unsigned pos) {
    const Radio *r = radio();
    const Board *b = r->b;
#ifdef LINK_MENU_P
    (void)b;
    S->enabled = 0;
#else
    if (pos == 19 && on(b)) b->write(96,0);
#endif
    S->queued = 0;
    r->reset(pos);
}

unsigned edit(unsigned action) {
    const Radio *r = radio();
    const Board *b = r->b;
    unsigned row = *b->index;
    if (b->index[1] != 3 || (row != r->row && row != r->last))
        return r->dial(action);
    unsigned link = row == r->last;
    unsigned n = b->id[1], enabled = on(b);
    if (link) {
        if (action == 3) {
            b->segment(0,15);
            b->digit(27,17);   /* Ln */
            b->digit(26,15);
            if (b->index[-1] != 1 || b->blink[1]) {
                b->digit(0,13);
                b->digit(enabled ? 26 : 15,11);
            }
            return 1;
        }
#ifdef LINK_MENU_P
        S->enabled = enabled ^= 1;
        b->state[64] = *b->pending = 1;
#else
        b->write(96, enabled ? 0 : 0xa6);
        enabled = on(b);
#endif
    } else {
        if (action == 3) return 0;
        if (action == 1 && n+1 < r->profiles) n++;
        if (action == 2 && n) n--;
    }
    S->queued = enabled ? n+1 : 0;
    S->ch = *b->channel+1;
    S->id = *b->id & 127;
    S->edited = *r->clock;
    S->profile = 0;
    return link;
}
#elif defined(LINK_RECEIVE)
void receive(unsigned group, unsigned key, unsigned value) {
    const Radio *r = radio();
    const Board *b = r->b;
    if (group != 0x50 || (unsigned)(key - LINK_FIRST) >= LINK_SIZE) {
        r->a9(group,key,value);
        return;
    }
    u8 ch = *b->channel+1, id = *b->id & 127;
    if (b->index[1] == 4 && ch && ch <= 32 && id < 100)
        mode_byte(&S->rx, &r->key, bind_address(ch,id), *r->clock, group,key,value);
}
#else
void idle(void) {
    const Radio *r = radio();
    const Board *b = r->b;
    r->foreground();
    if (S->active) return;
    u32 now = *r->clock;
    unsigned role = b->index[1], ch = *b->channel+1, id = *b->id & 127;
    unsigned current = b->id[1];
    if (role != 3) S->queued = 0;
    if (role != 4) S->rx.pending = S->rx.next = 0;
    if (role == 4) {
        unsigned mask;
        __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
        u8 target = take_mode(&S->rx, bind_address(ch,id), now, busy(b));
        __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
        if (target && target <= r->profiles && --target != current) {
#ifdef LINK_FLASH
            if (!S->previous) S->previous = current + 1;
            S->target = target;
            *b->pending = 1;
#else
            unsigned at = 19 + r->row;
            b->write(at,target);
            if (EEPROM[at] != target) return;
#endif
            b->id[1] = target;
            r->sync(id);
        }
        return;
    }
    if (!S->queued) return;
    u32 age = now - S->edited;
    if (S->queued != current+1 || S->queued > r->profiles || S->ch != ch || S->id != id ||
        ch > 32 || id > 99 || age > LINK_EXPIRE || S->sequence >= 0xffff00 ||
        (S->profile && now - S->slice > LINK_ASSEMBLY)) {
        S->queued = 0;
        return;
    }
    if (age < 100 || busy(b)) return;
    S->active = 1;
    if (!S->profile) {
        if (!S->sequence) S->source = r->device ^ S->edited ^ (r->station << 14);
        S->frame.data = ((u32)S->source << 16) | ((0x3fu + S->queued) << 8) | 0x4c;
        S->frame.serial = ++S->sequence | ((u32)r->station << 24);
        transform(&r->key, &S->frame, bind_address(ch,id), 1);
        S->profile = r->profiles;
        S->index = 0;
        S->slice = now;
    }
    unsigned carrier = S->profile-1;
    u8 saved[4];
    for (unsigned i=0;i<4;i++) saved[i] = b->cache[i+6];
    if (carrier != current) {
        b->id[1] = carrier;
        r->sync(id);
    }
    for (unsigned i=0;i<3 && !busy(b);i++) {
        unsigned j = S->index;
        if (carrier == 2 && j) j--;
        b->send(0x50,LINK_FIRST+j,((u8 *)&S->frame)[j]);
        if (++S->index == LINK_SIZE+(carrier == 2)) {
            S->index = 0;
            S->slice = now;
            if (!--S->profile) S->queued = 0;
            break;
        }
    }
    if (carrier != current) {
        b->id[1] = current;
        r->sync(id);
    }
    for (unsigned i=0;i<4;i++) b->cache[i+6] = saved[i];
    S->active = 0;
}
#endif
