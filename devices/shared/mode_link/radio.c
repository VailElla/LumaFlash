/* Mode control for the touch radios. The group/property handler has
 * already passed the ordinary FIFO or AR validation when receive() runs.
 * No UI, nonvolatile write or RF reconfiguration runs from that handler. */
#include "codec.h"
#include <stddef.h>

typedef volatile u8 *Byte;
typedef volatile u32 *Word;
typedef struct {
    u8 enabled, queued, channel, id;
    u16 edited, source;
    u32 sequence;
    Frame request;
    Link rx;
    u16 part_at;
    u8 profile, index;
    u32 tile;
} State;
_Static_assert(sizeof(State) <= 96 && offsetof(State, tile) == 80, "radio state");
typedef struct {
    Codec key;
    State *s;
    Byte role, channel, id, mode, dirty, alarm, shot, inhibit;
    Word tick, counter;
    Byte fifo;
    void (*reg)(unsigned, unsigned);
    void (*tune)(unsigned);
    void (*sync)(unsigned);
    void (*send)(void);
    void (*refresh)(void);
    Byte replay, invalidate, persist, camera, indexed, selector;
    u16 board;
    u8 slot, maximum, tx, rx, first, blocked;
} Radio;

static u32 address(const Radio *r) {
    return bind_address(*r->channel + r->first, *r->id);
}

static u16 clock_ms(const Radio *r) {
    return *r->tick;
}

static int busy(const Radio *r) {
    return *r->shot || (*r->inhibit & r->blocked) || (r->camera && *r->camera);
}

static unsigned current(const Radio *r) {
    u8 key = r->indexed ? r->indexed[*r->selector] : *r->mode;
    if (!r->replay || !key) return key;
    return 1 + (r->maximum == 2 && *r->replay == 1);
}

static void assign(const Radio *r, u8 mode) {
    if (r->replay) {
        /* OFF suspends AR on radios with two independent preferences. */
        if (mode) *r->replay = mode == 2;
        if (r->indexed) {
            r->indexed[*r->selector] = mode != 0;
            *r->mode = mode;
        } else {
            *r->mode = mode != 0;
        }
    } else {
        *r->mode = mode;
    }
}

/* local() is reached only from a committed menu event. Repeated clicks
 * replace the previous target and start a new settling interval. */
void local(const Radio *r) {
    State *s = r->s;
    s->rx.pending = s->rx.next = s->profile = 0;
    if (r->indexed) *r->mode = current(r);
    s->queued = (s->enabled == 1 && *r->role == r->tx) ? current(r) + 1 : 0;
    s->channel = *r->channel;
    s->id = *r->id;
    s->edited = clock_ms(r);
}

void receive(u8 group, u8 key, u8 value, const Radio *r) {
    if (*r->role == r->rx)
        mode_byte(&r->s->rx, &r->key, address(r), clock_ms(r), group, key, value);
}

static void carrier(const Radio *r, u8 mode) {
    assign(r, mode);
    /* The existing radio register hook enables whitening and the long
     * preamble and the channel setter supplies the signed AR offset. */
    r->reg(6, mode == 2 ? 12 : 4);
    r->reg(8, 0);
    r->reg(0x13, 0x22);
    r->tune(*r->channel);
    r->sync(*r->id);
}

static void prepare(const Radio *r, State *s, u16 now) {
    if (!s->sequence) {
        /* Session namespace, never a recipient address or a credential. */
        s->source = r->board ^ s->edited ^ (r->slot << 14);
    }
    s->request.data = (u32)s->source << 16 | (0x3f + s->queued) << 8 | 0x4c;
    s->request.serial = ++s->sequence | ((u32)r->slot << 24);
    transform(&r->key, &s->request, address(r), 1);
    s->profile = r->maximum + 1;
    s->index = 0;
    s->part_at = now;
    if (s->profile == 3 && (*r->counter & 63))
        *r->counter = (*r->counter + 63) & ~63u;
}

/* Keep the camera path responsive. Each slice owns the native transmit
 * buffer for at most three packets, then restores the user's carrier.
 * The native packet sender applies its own authenticated wrapper in AR. */
static void transmit(const Radio *r, State *s, u16 now) {
    unsigned active = current(r), profile = s->profile - 1;
    u8 suspended = r->replay ? *r->replay : 0;
    u8 saved[4];
    for (unsigned i = 0; i < 4; ++i) saved[i] = r->fifo[i];
    if (profile != active) carrier(r, profile);
    unsigned n = LINK_SIZE + (profile == 2);
    for (unsigned slice = 0; slice < 3 && !busy(r); ++slice) {
        unsigned i = s->index;
        if (profile == 2 && i) --i;
        r->fifo[0] = 0xa9;
        r->fifo[1] = 0x50;
        r->fifo[2] = LINK_FIRST + i;
        r->fifo[3] = ((u8 *)&s->request)[i];
        r->send();
        if (++s->index == n) {
            s->index = 0;
            s->part_at = now;
            if (!--s->profile) s->queued = 0;
            break;
        }
    }
    for (unsigned i = 0; i < 4; ++i) r->fifo[i] = saved[i];
    if (profile != active) carrier(r, active);
    if (r->replay && !active) *r->replay = suspended;
}

void service(const Radio *r) {
    State *s = r->s;
    unsigned role = *r->role;
    if (role != r->tx) s->queued = s->profile = 0;
    if (role == r->rx) {
        /* Snapshot the request and time together. A later IRQ can enqueue
         * the next choice without being cleared by this foreground poll. */
        u32 mask;
        __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
        u8 request = take_mode(&s->rx, address(r), clock_ms(r), busy(r));
        __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
        if (!request) return;
        u8 target = request - 1;
        if (target > r->maximum || target == current(r)) return;
        assign(r, target);
        if (r->invalidate) *r->invalidate = 255;
        if (r->persist) *r->persist = 0x5a;
        *r->alarm = 0;
        *r->dirty = 1;
        if (r->refresh) r->refresh();
        /* The original poll immediately follows, including SYNC cache
         * invalidation for KEY <-> AR and the normal EEPROM scheduler. */
        return;
    }
    s->rx.next = s->rx.pending = 0;
    if (!s->queued) return;
    u16 now = clock_ms(r), age = now - s->edited;
    if (age > LINK_EXPIRE || !s->enabled || *r->channel != s->channel || *r->id != s->id ||
        current(r) + 1 != s->queued || s->sequence >= 0xfffeff ||
        (s->profile && (u16)(now - s->part_at) > LINK_ASSEMBLY)) {
        s->queued = s->profile = 0;
        return;
    }
    if (age < 100 || busy(r)) return;
    if (!s->profile) prepare(r, s, now);
    transmit(r, s, now);
}
