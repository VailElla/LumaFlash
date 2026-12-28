/* Receiver-only nodes, usable on Thumb-1. The receive hook returns before
 * the shot dispatcher. Only the original foreground task changes settings. */
#include "codec.h"

typedef volatile u8 *Byte;
typedef struct {
    Link link;
    u16 time;
} Receiver;
_Static_assert(sizeof(Receiver) <= 64, "receiver scratch overflow");
typedef struct {
    Codec key;
    Receiver *state;
    Byte channel, id, role, mode, busy, alarm;
    volatile u32 *tick;
    void (*save)(void);
    u8 enabled, maximum, first, period;
} Board;

static u16 clock_ms(const Board *b) {
    return b->tick ? *b->tick : b->state->time;
}

static u32 address(const Board *b) {
    return bind_address(*b->channel + b->first, *b->id);
}

static int active(const Board *b) {
    return !b->role || *b->role == b->enabled;
}

void receive(u8 group, u8 key, u8 value, const Board *b) {
    if (active(b))
        mode_byte(&b->state->link, &b->key, address(b), clock_ms(b), group, key, value);
}

u8 pending(const Board *b) {
    Receiver *s = b->state;
    s->time += b->period;
    if (!active(b)) {
        s->link.pending = s->link.next = 0;
        return 0;
    }
    u8 next = take_mode(&s->link, address(b), clock_ms(b), b->busy && *b->busy);
    return next && next - 1 <= b->maximum ? next : 0;
}

void apply(const Board *b) {
    u8 request = pending(b);
    if (!request || request - 1 == *b->mode) return;
    *b->mode = request - 1;
    if (b->alarm) *b->alarm = 0;
    if (b->save) b->save();
}
