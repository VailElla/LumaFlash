/* X3 SPI and hot-shoe entry points. Waiting is just a state change.
 * The original parser must transmit B3 and B4=2 and finish its preload
 * before a main contact can enter the native dispatcher. */
#include <stdint.h>
#include "layout.h"
#include "../x3_round.h"
#define STR_(x) #x
#define STR(x) STR_(x)
#define B(a) (*(volatile uint8_t *)(a))
#define W(a) (*(volatile uint32_t *)(a))
enum { IDLE, PREPARING, PENDING, ARMED, CLOSED, MANUAL };
#define SHOE __attribute__((section(".manual"), noinline))

struct release {
    uint8_t phase, marker, ch, id, protocol, sync, fast, shoot;
    uint32_t time;
    uint8_t multi, metering, waiting;
    uint32_t meter_time, edge_time;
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

/* The early B3/B8 and the main B6/BA share two volatile words with
 * pending ONE edits. Bit 31 distinguishes an early ALL from X3_EDITS.
 * Discard only the early token, never a queued foreground edit. */
#define EARLY (1u << 31)
__attribute__((used)) static SHOE void cancel_snapshot(void) {
    unsigned prior = lock();
    if (W(K_PENDING) & EARLY) W(K_PENDING) = 0;
    unlock(prior);
}

SHOE int shot_refresh(unsigned early, uint32_t previous, unsigned meter_slots) {
    if (!early && !(previous & EARLY)) return 1;
    uint32_t now = W(K_CLOCK);
    if (!early && now - W(K_PENDING + 4) >= 250u) return 1;
    /* A menu or preset can change the radio or the rows without a
     * foreground send. Include all configured rows, even F and digits.
     * The common path without an early setup skips this entire scan. */
    unsigned flags = B(K_FLAGS);
    uint32_t context = B(K_CHANNEL) | B(K_CHANNEL + 1) << 8 |
                       flags << 16 | (uint32_t)B(K_PROTOCOL) << 24;
    context = context * 16777619u ^ meter_slots;
#if K_PRO
    context = context * 16777619u ^ B(K_CONFIG + 11);
#endif
    /* Multi uses one bank, independent of the normal rows. The three
     * bytes are count/power/Hz on Pro and power/count/Hz on X3. */
    unsigned base = K_GROUPS, size = K_PRO ? 16 * 10 : 10 * 6;
    if (flags & 128) {
        base = K_FLAGS + (K_PRO ? 1 : 0x31);
        size = 3;
    }
    for (unsigned i = 0; i < size; ++i)
        context = context * 16777619u ^ B(base + i);
    context |= EARLY;
    if (early) {
        W(K_PENDING + 4) = now;
        W(K_PENDING) = context;
    }
    return early || previous != context;
}

static int eligible(void) {
    return x3_multi(B(K_FLAGS)) == R->multi && !B(K_BLOCK) && !B(K_BLOCK2) && !B(K_MUTE) && !B(K_ALT) &&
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

/* Keep each native Legacy Hot Shoe page, including the small controller's
 * conversion to the stored M settings. Never synthesize an M value from
 * a pre-flash. The old SHOOT dialog and the app shortcut share the lock. */
__attribute__((used)) static SHOE void change_input(unsigned on) {
    unsigned saved = lock();
    cancel_snapshot();
    B(K_ALT) = on;
    R->waiting = R->metering = 0;
    R->phase = CLOSED;
    R->marker = 0;
    if (on) {
        B(K_SHOOT) = 0;
        B(K_SHOOT - 1) = 0;
        B(K_FLAGS) &= 127;
#if !K_PRO
        B(0x20000032) = 0;
#else
        for (unsigned i = 0; i < 5; ++i) {
            unsigned a = K_GROUPS + i*10;
            if (B(a) == 1) B(a) = 0;
        }
#endif
    }
    unlock(saved);
    discard();
}

#if K_PRO
__attribute__((used)) static SHOE int select_field(uint8_t *model, unsigned field, unsigned value) {
    if (field > (K_PRO_C ? 16u : 19u)) return 1;
    if (field == 16) cancel_snapshot();
    if (field == 4 && value < 2) {
        change_input(value);
        if (value) {
            model[0xd7] = model[0xd8] = model[0xd9] = model[0xe4] = 0;
        }
    }
    return B(K_ALT) && (field == 1 || field == 2 || field == 3 || field == 16);
}
SHOE __attribute__((naked)) void shot_select(void) {
    __asm__ volatile(
        "push {r0-r2,lr}\n bl select_field\n cmp r0,#0\n pop {r0-r2,lr}\n bne 1f\n"
        "ldr pc,=" STR(K_SELECTOR) "+5\n 1: bx lr\n .ltorg");
}
#else
SHOE __attribute__((naked)) void shot_select(void) {
    __asm__ volatile(
        "push {r0,r1,r3,lr}\n bl change_input\n movs r2,#0\n pop {r0,r1,r3,pc}");
}
SHOE __attribute__((naked)) void shot_shoot(void) {
    __asm__ volatile(
        "push {r0-r2,lr}\n bl cancel_snapshot\n pop {r0-r2,lr}\n"
        "ldr r1,=" STR(K_ALT) "\n ldrb r1,[r1]\n cbnz r1,1f\n"
        "push {r4-r6,lr}\n ldrb r1,[r0,#8]\n ldr pc,=" STR(K_SHOOT_UI) "+5\n"
        "1: bx lr\n .ltorg");
}
#endif

static SHOE int manual(void) {
    if (B(K_ALT) != 1 || B(K_SHOOT) || B(K_SHOOT-1) || B(K_FLAGS) & 128 ||
        B(K_BLOCK) || B(K_BLOCK2) || B(K_MUTE) || B(K_PRELOAD)) return 0;
#if K_PRO
    if (B(K_CONFIG+7) == 1) return 0;
#else
    if (B(0x20000032)) return 0;
#endif
    for (unsigned i = 0; i < 5; ++i) {
        unsigned a = K_GROUPS + i*(K_PRO ? 10 : 6);
        if ((B(a+3) & 0xc0) == 0xc0 && B(a) != 0) return 0;
    }
    return 1;
}

/* The legacy page changes the upstream shoe controller as well. If a
 * digital exposure packet was still in flight, consume its payload but
 * do not accept its checksum. Retain status, reply and upgrade traffic. */
void shot_edge(void);
static SHOE int suppress(unsigned data) {
    unsigned legacy = B(K_ALT);
    if (!legacy && !(W(K_PENDING) & EARLY)) return 0;
    if (!B(K_INDEX) || B(K_INDEX)+1 != B(K_LENGTH)) return 0;
    unsigned cmd = B(K_PACKET);
    if (cmd < 0xb0 || cmd > 0xba) return 0;
    /* Valid B1/B2 metering can occur between early setup and main.
     * A corrupt request must not lend that setup to a later shutter.
     * Always let the original digital checksum handler run. */
    unsigned sum = 1;
    for (unsigned i = 0; i < B(K_INDEX); ++i) sum += B(K_PACKET + i);
    if (!legacy) {
        if ((uint8_t)sum != data) cancel_snapshot();
        return 0;
    }
    unsigned prior = lock();
    int fire = 0;
    if ((uint8_t)sum == data) {
        fire = (cmd == 0xb6 || cmd == 0xba) && R->waiting == 1 && W(K_CLOCK) - R->edge_time <= 250u;
        if (cmd == 0xb1 || cmd == 0xb2) {
            R->meter_time = W(K_CLOCK);
            R->metering = 1;
        } else if (cmd == 0xb6 || cmd == 0xba || cmd == 0xb7) R->metering = 0;
    }
    R->waiting = 0;
    B(K_INDEX) = 0;
    if (R->phase != MANUAL) R->phase = CLOSED;
    R->marker = 0;
    unlock(prior);
    if (fire) shot_edge();
    return 1;
}

SHOE void shot_edge(void) {
    unsigned prior = lock();
    unsigned phase = R->phase;
    if (B(K_ALT)) {
        unsigned now = W(K_CLOCK);
        if (B(K_INDEX)) {
            unsigned cmd = B(K_PACKET);
            if (cmd == 0xb1 || cmd == 0xb2 || cmd == 0xb7 || cmd == 0xb6 || cmd == 0xba) {
                /* Time the first edge, including a rejected one. Repeats
                 * cannot renew a truncated packet or outlive debounce. */
                if (!R->waiting) {
                    R->edge_time = now;
                    R->waiting = (cmd == 0xb6 || cmd == 0xba) && manual() &&
                                 (phase != MANUAL || now - R->time >= 10) ? 1 : 2;
                }
                if (now - R->edge_time <= 250u) {
                    unlock(prior);
                    return;
                }
                B(K_INDEX) = 0;
                R->waiting = 0;
            }
        }
        if (R->metering && now - R->meter_time > 250u) R->metering = 0;
        int valid = !R->metering && manual() && (phase != MANUAL || now - R->time >= 10);
        if (valid) {
            R->time = now;
            R->phase = MANUAL;
        }
        unlock(prior);
        if (valid) original_fire();
        return;
    }
    if (!phase || (phase == CLOSED && B(K_CONTROL))) {
        /* Native auxiliary and preflash signals keep their own commands. */
        unlock(prior);
        original_fire();
        return;
    }
    if (phase == PREPARING) {
        if (eligible()) R->phase = PENDING;
        else {
            /* This edge closes the draft before the parser sees the
             * checksum. It must also retire the early ALL token now. */
            R->phase = CLOSED;
            cancel_snapshot();
        }
    } else if (phase == ARMED) R->phase = CLOSED;
    unlock(prior);
    if (phase == ARMED) dispatch();
}

void shot_receive(unsigned data) {
    if (suppress(data)) return;
    if (!B(K_INDEX) && !B(K_ALT)) {
        if (data == 0xb6 || data == 0xba) {
            unsigned prior = lock();
            R->phase = PREPARING;
            R->marker = 0;
            R->ch = B(K_CHANNEL);
            R->id = B(K_CHANNEL + 1);
            R->protocol = B(K_PROTOCOL);
            R->shoot = B(K_SHOOT);
            R->multi = x3_multi(B(K_FLAGS));
            R->time = W(K_CLOCK);
            unlock(prior);
            discard();
        } else if (data == 0xb1 || data == 0xb2 || data == 0xb7 || data == 0xb8 || data == 0xb3) {
            R->phase = CLOSED;
            /* B1/B2 can still be metering for the current shot. B7
             * cancels it. A new B3/B8 must retire its predecessor even
             * if this request never reaches the native snapshot call. */
            if (data > 0xb2) cancel_snapshot();
            discard();
        }
    }
    original_parser(data);
    if (B(K_INDEX)) return;
    unsigned prior = lock();
    unsigned phase = R->phase;
    int fire = 0;
    unsigned complete = x3_prepared(R->marker, R->multi);
    R->marker = 0;
    if (complete) R->fast = B(K_PRELOAD);
    if (phase == PENDING || phase == PREPARING) {
        R->phase = CLOSED;
        if (complete && eligible() && W(K_CLOCK) - R->time <= 250) {
            R->sync = B(K_SYNC);
            fire = phase == PENDING;
            if (!fire) R->phase = ARMED;
        } else cancel_snapshot();
    }
    int drop = !fire && R->phase == CLOSED && complete;
    unlock(prior);
    if (fire) dispatch();
    else if (drop) discard();
}
