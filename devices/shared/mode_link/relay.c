/* X1R/XR: dedicated receivers. Preserve camera-specific converter and
 * shutter state. A radio edit never calls the CH-at-boot LCD test. */
#include "codec.h"

typedef volatile u8 *Byte;
typedef struct {
    Link rx;
    u16 time;
    u8 previous, target;
} State;
_Static_assert(sizeof(State) <= 64, "relay state");

typedef struct {
    Codec key;
    State *s;
    Byte channel, id, mode, busy;
    const volatile u32 *clock;
    void (*sync)(u32);
    unsigned maximum;
    unsigned (*read)(unsigned);
    void (*write)(unsigned, unsigned);
    Byte dirty, shadow, menu, paint;
} Board;

static u16 now(const Board *b) {
    return b->clock ? *b->clock : b->s->time;
}
static u32 address(const Board *b) {
    return bind_address(*b->channel + 1, *b->id & 127);
}
void receive(u8 group, u8 key, u8 value, const Board *b) {
    if (*b->channel < 32 && (*b->id & 127) <= 99)
        mode_byte(&b->s->rx, &b->key, address(b), now(b), group, key, value);
}
static void reload(const Board *b) {
    b->sync(*b->id & 127);
    if (b->menu && b->menu[0] == 1 && b->menu[1] && b->menu[2] == 6)
        *b->paint = 0x67;
}
void service(const Board *b) {
    State *s = b->s;
    if (!b->clock) s->time += 5;
    if (!b->write && s->previous && !*b->dirty) {
        unsigned slot = *(Byte)0x2000003cu;
        Byte flash = (Byte)(0x0801f800u + slot*32);
        unsigned i = 0;
        if (slot < 8)
            while (i < 32 && flash[i] == b->shadow[i]) i++;
        if (i != 32 && *b->mode == s->target) {
            *b->mode = s->previous-1;
            reload(b);
        }
        s->previous = 0;
    }
    unsigned n = *b->busy & 15;
    unsigned defer = b->write ? *b->busy : n == 8 || n == 10;
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
    unsigned next = take_mode(&s->rx, address(b), now(b), defer);
    __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
    if (!next || next-1 > b->maximum || *b->mode == next-1) return;
    if (b->write) {
        b->write(6, next-1);
        if (b->read(6) != next-1) return;
    } else {
        if (!s->previous) s->previous = *b->mode + 1;
        *b->mode = s->target = next - 1;
        *b->dirty = 1;
    }
    reload(b);
}
