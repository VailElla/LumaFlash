/* Receiver-only nodes, usable on Thumb-1. The receive hook returns before
 * the shot dispatcher. Only the original foreground task changes settings. */
#include "codec.h"

typedef volatile u8 *Byte;
_Static_assert(sizeof(Link) <= 64, "receiver scratch overflow");
typedef struct {
    Codec key;
    Link *state;
    Byte channel, id, role, mode, busy, alarm;
    volatile u32 *tick;
    void (*save)(void);
    u8 enabled, maximum, first;
} Board;

static u32 address(const Board *b) {
    return bind_address(*b->channel + b->first, *b->id);
}

static int active(const Board *b) {
    return !b->role || *b->role == b->enabled;
}

void receive(u8 group, u8 key, u8 value, const Board *b) {
    if (active(b))
        mode_byte(b->state, &b->key, address(b), *b->tick, group, key, value);
}

u8 pending(const Board *b) {
    Link *s = b->state;
    u32 mask;
    u8 next = 0;
    /* Only the handoff from the RF interrupt is critical. Let the native
     * scheduler and radio reload run with the caller's interrupt state. */
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
    if (!active(b)) s->pending = s->next = 0;
    else next = take_mode(s, address(b), *b->tick, b->busy && *b->busy);
    __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
    return next && next - 1 <= b->maximum ? next : 0;
}

void apply(const Board *b) {
    u8 request = pending(b);
    if (!request || request - 1 == *b->mode) return;
    *b->mode = request - 1;
    if (b->alarm) *b->alarm = 0;
    if (b->save) b->save();
}
