/* X3 SPI and hot-shoe entry points. Waiting is just a state change.
 * The original parser must transmit B3 and B4=2 and finish its preload
 * before a main contact can enter the native dispatcher. */
#include <stdint.h>
#include "layout.h"
#define STR_(x) #x
#define STR(x) STR_(x)
#define B(a) (*(volatile uint8_t *)(a))
#define W(a) (*(volatile uint32_t *)(a))
enum { IDLE, PREPARING, PENDING, ARMED, CLOSED };

struct release {
    uint8_t phase, marker, ch, id, protocol, sync, fast, shoot;
    uint32_t time;
};
#define R ((volatile struct release *)K_STATE)
_Static_assert(sizeof(*R) <= 24, "trigger overflow");

__attribute__((naked, noinline)) static void original_parser(unsigned data __attribute__((unused))) {
#if K_PRO
    __asm__ volatile("movs r2,#0\n push.w {r4-r10,lr}\n ldr pc,=" STR(K_PARSER) "+7\n .ltorg");
#elif K_C
    __asm__ volatile("push.w {r3-r11,lr}\n ldr pc,=" STR(K_PARSER) "+5\n .ltorg");
#else
    __asm__ volatile("push.w {r4-r12,lr}\n ldr pc,=" STR(K_PARSER) "+5\n .ltorg");
#endif
}
__attribute__((naked, noinline)) static void original_fire(void) {
#if K_PRO
    __asm__ volatile("push {r4,r5,r6,lr}\n ldr r2,=" STR(K_BLOCK) "\n"
                     "ldr pc,=" STR(K_FIRE) "+5\n .ltorg");
#else
    __asm__ volatile("push.w {r4-r8,lr}\n ldr pc,=" STR(K_FIRE) "+5\n .ltorg");
#endif
}

static unsigned lock(void) {
    unsigned prior;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(prior) :: "memory");
    return prior;
}
static void unlock(unsigned prior) {
    __asm__ volatile("msr primask,%0" :: "r"(prior) : "memory");
}
static int eligible(void) {
    return !B(K_BLOCK) && !B(K_BLOCK2) && !B(K_MUTE) && !B(K_ALT) &&
           (!K_PRO || B(K_CONFIG + 7) != 1) && B(K_CHANNEL) == R->ch &&
           B(K_CHANNEL + 1) == R->id && B(K_PROTOCOL) == R->protocol && B(K_SHOOT) == R->shoot;
}
static void discard(void) {
    /* Preserve the last completed measurement. Only drop this draft.
     * Run the native final prearm tick to flush a still-live radio byte. */
    B(K_PRO ? 0x2018310f : 0x2005fdc4) = 0;
    if (R->fast && B(K_PRELOAD)) {
        B(K_PRELOAD) = 1;
        ((void (*)(void))(K_EXPIRE | 1u))();
    }
    R->fast = 0;
}
static void dispatch(void) {
    if (eligible() && !B(K_CONTROL) && R->sync == B(K_SYNC) &&
        (!R->fast || B(K_PRELOAD))) original_fire();
    else discard();
}

void shot_edge(void) {
    unsigned prior = lock();
    unsigned phase = R->phase;
    if (!phase || B(K_ALT) || (phase == CLOSED && B(K_CONTROL))) {
        /* Native auxiliary and preflash signals keep their own commands. */
        if (phase && B(K_ALT)) R->phase = CLOSED;
        unlock(prior);
        original_fire();
        return;
    }
    if (phase == PREPARING || phase == ARMED)
        R->phase = phase == PREPARING && eligible() ? PENDING : CLOSED;
    unlock(prior);
    if (phase == ARMED) dispatch();
}

void shot_receive(unsigned data) {
    if (!B(K_INDEX)) {
        if (data == 0xb6 || data == 0xba) {
            unsigned prior = lock();
            R->phase = PREPARING;
            R->marker = 0;
            R->ch = B(K_CHANNEL);
            R->id = B(K_CHANNEL + 1);
            R->protocol = B(K_PROTOCOL);
            R->shoot = B(K_SHOOT);
            R->time = W(K_CLOCK);
            unlock(prior);
            discard();
        } else if (data == 0xb1 || data == 0xb2 || data == 0xb7 || data == 0xb8 || data == 0xb3) {
            R->phase = CLOSED;
            discard();
        }
    }
    original_parser(data);
    if (B(K_INDEX)) return;
    unsigned prior = lock();
    unsigned phase = R->phase;
    int fire = 0;
    unsigned complete = R->marker == 2;
    R->marker = 0;
    if (complete) R->fast = B(K_PRELOAD);
    if (phase == PENDING || phase == PREPARING) {
        R->phase = CLOSED;
        if (complete && eligible() && W(K_CLOCK) - R->time <= 250) {
            R->sync = B(K_SYNC);
            fire = phase == PENDING;
            if (!fire) R->phase = ARMED;
        }
    }
    int drop = !fire && R->phase == CLOSED && complete;
    unlock(prior);
    if (fire) dispatch();
    else if (drop) discard();
}
