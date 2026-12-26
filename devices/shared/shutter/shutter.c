/* The camera parser and contact interrupt may run in either order.
 * Record an edge only inside a validated main preparation. Never spin,
 * disable interrupts across a radio call, or count setup as a main flash. */
#include <stdint.h>
#ifndef K_DOCK
#define K_DOCK 0
#include "layout.h"
#define K_MOUNT 0
#endif
#define STR_(x) #x
#define STR(x) STR_(x)
#define B(a) (*(volatile uint8_t *)(a))
#define W(a) (*(volatile uint32_t *)(a))
#define CALL(a) ((void (*)(void))((a) | 1u))()
#define TX (B(K_ROLE) == 3)
#define MAIN (B(K_SHOT) == 10 || B(K_SHOT) == 26 || (K_MOUNT_C && B(K_SHOT) == 42))
#define MULTI ((B(K_SHOE_MODE) & 3) == 2)
enum { IDLE, PREPARING, PENDING, ARMED, CLOSED, CANCELLED, FIRING, PREFLASH };
struct round {
    uint32_t started;
    uint8_t phase, channel, id, protocol, mode, expected, preloaded;
#if K_DOCK
    uint8_t mount;
#endif
};
#define R ((volatile struct round *)K_STATE)
_Static_assert(sizeof(*R) <= 15, "overlapping shutter state");

static unsigned lock(void) {
    unsigned previous;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(previous) :: "memory");
    return previous;
}
static void unlock(unsigned previous) {
    __asm__ volatile("msr primask,%0" :: "r"(previous) : "memory");
}
#if K_DOCK
/* Variable-mount offsets and GPIO come from the host adapter. */
#elif K_COMPACT
#define INDEX 0x19
#define PIN_HIGH (W(0x40021010) & (1u << 8))
#define RADIO_BLOCKED (B(0x20000039) & 128)
#define PROTOCOL B(K_TX)
#else
#define K_PRELOAD (K_IT30 ? 0x16 : 0x15)
#define INDEX (0x19 - (!K_IT30 && K_MOUNT_C))
#define PIN_HIGH (K_IT30 ? W(0x40020010) & (1u << 10) : W(0x40020410) & (1u << 12))
#define RADIO_BLOCKED (B(K_IT30 ? 0x20000079 : 0x20000035) & 128)
#endif
#define GR_FLAGS B(0x2001ff94u)
#if !K_DOCK
#define LEGACY (K_IT30 && K_GR && (GR_FLAGS & 2))
#endif
#define IT_LINEAR (B(0x080a8000) != 0xff && (B(K_GR ? 0x2001ff94u : 0x2001ff9cu) & 8))
#if !K_COMPACT && !K_DOCK
#define PROTOCOL (K_IT30 ? IT_LINEAR : B(0x1000fe88) & 2)
#endif
#define STAGE(i) B(0x2001fed0u + (i))
#define LAST(i) B(0x2001fed5u + (i))
/* Offsets checked in the iT30 Gr state. Staging a new measurement
 * never replaces metadata belonging to the last successful edge. */
#define LAST_SYNC B(0x2001fedau)
#define LAST_CHANNEL B(0x2001fedbu)
#define LAST_ID B(0x2001fedcu)
#define COMMITTED B(0x2001feddu)

#define PRELOAD B(K_ROLE + K_PRELOAD)
static void retire_preload(void) {
    if (!K_EXPIRE || !R->preloaded) return;
    R->preloaded = 0;
    if (!PRELOAD || !TX) return;
    /* Run the existing terminal tick. It drops the pending radio byte,
     * resets the packet length and never enters the firing branch. */
    PRELOAD = 1;
    CALL(K_EXPIRE);
}

/* The displaced call is common to all accepted B commands. The checksum
 * and packet length have already been checked by the native byte parser. */
__attribute__((used, noinline)) static void begin(void) {
    unsigned op = B(K_PACKET);
    if (K_IT30 && K_GR) COMMITTED = 0;
    if (op == 0xb6 && TX && !LEGACY) {
        unsigned previous = lock();
        R->phase = PREPARING;
        R->started = K_CLOCK ? W(K_CLOCK) : 0;
        R->channel = B(K_CHANNEL);
        R->id = B(K_ID);
#if K_DOCK
        R->mount = K_MOUNT;
#endif
        R->protocol = PROTOCOL;
        R->mode = B(K_SHOE_MODE) & 3;  /* N installs HSS bit 4 after B3. */
        if (K_IT30 && K_GR)
            for (unsigned i = 0; i < 5; ++i) STAGE(i) = 0;
        unlock(previous);
        retire_preload();
    } else if (op == 0xb7 || (K_DOCK && op == 0xc7)) {
        R->phase = CANCELLED;
        retire_preload();
    } else if (!TX || LEGACY) {
        R->phase = IDLE;
    } else if (op == 0xb1 || op == 0xb2) {
        R->phase = PREFLASH;
        retire_preload();
    }
}

#if K_DOCK
void x5_shot_begin(void) { begin(); }
#else
__attribute__((naked)) void shot_packet(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl begin\n pop {r0-r3,r12,lr}\n"
                     "ldr pc,=" STR(K_ORIGINAL) "+1\n .ltorg");
}

#endif
static int eligible(void) {
#if K_DOCK
    if (K_MOUNT != R->mount || K_MOUNT != B(K_SHOE+10)) return 0;
#endif
    return TX && !LEGACY && !B(K_SIGNAL) && B(K_READY) == 1 && !B(K_BUSY) &&
           !RADIO_BLOCKED && B(K_CHANNEL) == R->channel && B(K_ID) == R->id &&
           PROTOCOL == R->protocol && (B(K_SHOE_MODE) & 3) == R->mode;
}

#if K_MOUNT_C
/* C checks the same input a third time during normal digital dispatch.
 * Use the falling edge already accepted by this round even on a short
 * pulse. Other calls still sample the live GPIO. */
unsigned shot_pin(void) {
    if (R->phase == FIRING) return 0;
#if K_DOCK
    return W(0x40020410u);
#elif K_COMPACT
    return W(0x40021010);
#else
    return K_IT30 ? W(0x40020010) : W(0x40020410);
#endif
}
#endif

static void dispatch(int deferred) {
    if (!MAIN || !eligible() || R->expected != B(K_SHOT) || (R->preloaded && !PRELOAD)) {
        R->phase = CANCELLED;
        retire_preload();
        return;
    }
    R->phase = FIRING;
    /* Normally re-enter the entire native contact routine. A short
     * already-sampled pulse can be gone by the end of the packet. In
     * that case continue at its digital dispatcher without re-reading
     * the released pin, leaving the local head and radio checks intact. */
    if (deferred && PIN_HIGH) {
        if (!PRELOAD) B(K_SHOE + INDEX - 4) = 1;
        CALL(K_DIGITAL);
        B(K_SHOE + INDEX + 4) = 0;
#if K_DOCK
        B(K_SHOE + 0x48) = 0;
#else
        if (K_MOUNT_C) B(K_SHOE + INDEX + 15) = 0;
#endif
    } else {
        CALL(K_CONTACT);
    }
    R->phase = CLOSED;
    R->preloaded = 0;
    if (K_IT30 && K_GR && B(K_TCM) && !MULTI && TX && W(K_CLOCK) - R->started <= 250u) {
        unsigned mode = (R->protocol ? 8u : 0u) | (R->expected == 26);
        unsigned matches = LAST_SYNC == mode && LAST_CHANNEL == R->channel && LAST_ID == R->id;
        for (unsigned i = 0; i < 5; ++i) {
            if (STAGE(i) || !matches) LAST(i) = STAGE(i);
            STAGE(i) = 0;
        }
        LAST_SYNC = mode;
        LAST_CHANNEL = R->channel;
        LAST_ID = R->id;
        COMMITTED = 1;
    }
}

/* Called after EXTI, wake and camera input checks. The edge is consumed
 * before entering a flash routine, even if another edge arrives there. */
void shot_contact(void) {
    unsigned previous = lock();
    unsigned phase = R->phase;
    if (phase == PREFLASH && MAIN) {
        unlock(previous);
        return;
    }
    if (phase == IDLE || phase == PREFLASH || !TX || LEGACY || B(K_SIGNAL)) {
        if (phase == PREPARING || phase == PENDING || phase == ARMED) R->phase = CANCELLED;
        unlock(previous);
        CALL(K_CONTACT);
        return;
    }
    if ((phase == PREPARING || phase == ARMED) && !PIN_HIGH) {
        if (!eligible()) R->phase = CANCELLED;
        else R->phase = phase == PREPARING ? PENDING : CLOSED;
    }
    int claimed = phase == ARMED && R->phase == CLOSED;
    int rejected = phase == ARMED && R->phase == CANCELLED;
    unlock(previous);
    if (claimed) dispatch(0);
    if (rejected) retire_preload();
}

/* This is after B4, any HSS preloading and the final preparation call,
 * not the early native 0A/1A store used by the exposure calculations. */
__attribute__((used, noinline)) static void finish(void) {
    B(K_SHOE + INDEX) = 0;
    unsigned previous = lock();
    unsigned phase = R->phase;
    int claimed = 0;
    /* The parser also takes its done exit on checksum failure. Never
     * pair the new camera edge with a previous unconsumed preparation. */
    if (K_IT30 && K_GR && B(K_PACKET) == 0xb6) COMMITTED = 0;
    if (phase == ARMED && B(K_PACKET) == 0xb6) R->phase = CANCELLED;
    if (phase == PENDING || phase == PREPARING) {
        if (!MAIN || !TX || B(K_PACKET) != 0xb6) R->phase = CANCELLED;
        else {
            R->expected = B(K_SHOT);
            claimed = phase == PENDING;
            R->phase = claimed ? CLOSED : ARMED;
        }
    }
    /* An early rejected edge can precede the actual preload. Track the
     * driver even if the round was already cancelled by that point. */
    if (K_EXPIRE && TX && B(K_PACKET) == 0xb6 && PRELOAD) R->preloaded = 1;
    int discard = R->phase == CANCELLED;
    unlock(previous);
    if (discard) retire_preload();
    if (claimed) dispatch(1);
}

__attribute__((naked)) void shot_done(void) {
#if K_DOCK
    __asm__ volatile("bl finish\n pop.w {r3-r11,pc}");
#else
    __asm__ volatile("bl finish\n pop.w {r4-r12,pc}");
#endif
}
