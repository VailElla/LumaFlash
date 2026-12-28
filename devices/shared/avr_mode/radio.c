/* XMEGA A1U/B1. The binding is written by a board-specific startup shim.
 * Pointers in it are ordinary 16-bit SRAM addresses and AVR word PCs.
 * Run the native A9 serializers only between foreground polls. */
#include "../mode_link/codec.h"
typedef volatile u8 *Byte;
typedef struct {
    Codec key;
    Byte mode, channel, id, role;
    Byte flags, busy, hold, shot, fifo;
    void (*send)(u8,u8,u8);
    void (*sync)(u8);
    u8 (*read)(u8,u8);
    void (*write)(u8,u8,u8);
    u16 device;
    u8 station, profiles, page, slot;
} Radio;
typedef struct {
    Link rx;
    Frame frame;
    u32 sequence;
    u16 source, now, edited, slice;
    u8 queued, channel, id, profile, index, active;
} Queue;
_Static_assert(sizeof(Radio) == 50, "binding");
_Static_assert(sizeof(Queue) == 82, "queue");
_Static_assert(__builtin_offsetof(Queue, now) == 70, "timer");
_Static_assert(__builtin_offsetof(Queue, queued) == 76, "request");

#define S ((Queue *)0x3c70u)
#define R ((const Radio *)0x3cd0u)
enum { POLL, RECEIVE, LOCAL, TOGGLE, ENABLE = 64 };

static inline u8 busy(void) {
    u8 state = *R->shot & 15;
    return *R->busy || *R->hold || state == 8 || state == 10;
}

#ifdef MODE_TX
static void arm(u8 action, u8 channel, u8 id) {
    if (action == TOGGLE) *R->flags ^= ENABLE;
    /* The vendor dial stores KEY right after returning, with different
     * wraps for different mounts. Sample it at the first idle poll. */
    S->queued = *R->flags & ENABLE ? 255 : 0;
    S->channel = channel;
    S->id = id;
    S->edited = S->now;
    S->profile = 0;
}

static void transmit(u8 channel, u8 id) {
    u8 current = *R->mode;
    u16 age = S->now - S->edited;
    if (S->queued == 255) S->queued = current+1;
    if (!(*R->flags & ENABLE) || S->queued != current+1 || S->queued > R->profiles ||
        S->channel != channel || S->id != id || !channel || channel > 32 || id > 99 ||
        age > LINK_EXPIRE || S->sequence >= 0xffff00ul ||
        (S->profile && (u16)(S->now - S->slice) > LINK_ASSEMBLY)) {
        S->queued = S->profile = 0;
        return;
    }
    if (age < 100 || busy()) return;
    S->active = 1;
    if (!S->profile) {
        if (!S->sequence) S->source = R->device ^ S->edited ^ ((u16)R->station << 14);
        S->frame.data = ((u32)S->source << 16) | ((0x3ful + S->queued) << 8) | 0x4c;
        S->frame.serial = ++S->sequence | ((u32)R->station << 24);
        transform(&R->key, &S->frame, bind_address(channel,id), 1);
        S->profile = R->profiles;
        S->index = 0;
        S->slice = S->now;
    }
    u8 carrier = S->profile - 1;
    u8 saved[4];
    for (u8 i=0; i<4; ++i) saved[i] = R->fifo[i];
    if (carrier != current) {
        *R->mode = carrier;
        R->sync(id);
    }
    for (u8 j=0; j<3 && !busy(); ++j) {
        u8 i = S->index;
        if (carrier == 2 && i) --i;
        R->send(0x50, LINK_FIRST+i, ((u8 *)&S->frame)[i]);
        if (++S->index == LINK_SIZE + (carrier == 2)) {
            S->index = 0;
            S->slice = S->now;
            if (!--S->profile) S->queued = 0;
            break;
        }
    }
    if (carrier != current) {
        *R->mode = current;
        R->sync(id);
    }
    for (u8 i=0; i<4; ++i) R->fifo[i] = saved[i];
    S->active = 0;
}
#endif

#ifdef MODE_RX
static void apply(u32 address) {
    u8 status;
    __asm__ volatile("in %0,0x3f\n\tcli" : "=r"(status) :: "memory");
    u8 n = take_mode(&S->rx,address,S->now,busy());
    __asm__ volatile("out 0x3f,%0" :: "r"(status) : "memory");
    if (!n || n > R->profiles || --n == *R->mode) return;
    if (R->read(R->page,R->slot) != n) {
        R->write(R->page,R->slot,n);
        if (R->read(R->page,R->slot) != n) return;
    }
    *R->mode = n;
    R->sync(*R->id & 127);
}
#endif

__attribute__((section(".start"), used))
void _start(u8 group, u8 key, u8 value, u8 action) {
    u8 ch = *R->channel + 1, id = *R->id & 127;
    u8 role = R->role ? *R->role : 4;
    if (S->active) return;
#ifdef MODE_RX
    if (action == RECEIVE) {
        if (role == 4 && ch && ch <= 32 && id <= 99)
            mode_byte(&S->rx,&R->key,bind_address(ch,id),S->now,group,key,value);
        return;
    }
    if (role != 4) S->rx.next = S->rx.pending = 0;
    else if (action == POLL) apply(bind_address(ch,id));
#endif
#ifdef MODE_TX
    if (role != 3) S->queued = S->profile = 0;
    else if (action >= LOCAL) arm(action,ch,id);
    else if (action == POLL && S->queued) transmit(ch,id);
#endif
}
