/* The camera parser and contact interrupt may run in either order.
 * Record an edge only inside a validated main preparation. Never spin,
 * disable interrupts across a radio call, or count setup as a main flash. */
#include <stdint.h>
#include "../tcm.h"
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
#define ON_CAMERA (B(K_ROLE) == 0)
#define CAMERA (ON_CAMERA || TX)
#define ROUND_MODE ((B(K_SHOE_MODE) & 3) | (B(K_ROLE) << 2))
/* The fixed O dispatcher accepts a decoded 2A on a normal B6. Keep C's
 * offsets, GPIO recheck and TTL slot count exclusive to C. Never promote a
 * metering edge, HSS preload or Multi transaction to an ordinary main. */
#ifndef K_MOUNT_O
#define K_MOUNT_O 0
#endif
#define O_NORMAL (K_MOUNT_O && B(K_PACKET) == 0xb6 && !B(K_PACKET + 1) && !MULTI && !PRELOAD)
#define MAIN (B(K_SHOT) == 10 || B(K_SHOT) == 26 || \
              ((K_MOUNT_C || K_MOUNT_O) && B(K_SHOT) == 42 && (K_MOUNT_C || O_NORMAL)))
#define MULTI ((B(K_SHOE_MODE) & 3) == 2)
enum { IDLE, PREPARING, PENDING, ARMED, CLOSED, CANCELLED, FIRING, PREFLASH, MANUAL, METERING };
struct round {
    uint32_t started;
    uint8_t phase, preloaded;
    /* Only a digital preparation needs its exposure and routing metadata.
     * Keep the last manual timestamp in started across a metering burst. */
    union {
        struct { uint8_t channel, id, protocol, mode; };
        struct { uint16_t meter_low, meter_high; };
    };
    union { uint8_t expected, resume; };
#if K_DOCK
    uint8_t mount;
#endif
    /* Offset 11 belongs to the native C/N V100 exposure decoder. */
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
#ifdef K_MANUAL_FN
#define PIN_HIGH (W(K_GPIO) & K_MASK)
#else
#define PIN_HIGH (W(0x40020010) & (1u << 10))
#endif
#define RADIO_BLOCKED (B(K_IT30 ? 0x20000079 : 0x20000035) & 128)
#endif
#define GR_FLAGS B(0x2001ff94u)
#if K_CENTER
#define LEGACY (K_IT30 ? (B(K_CENTER) & 2) : B(K_PERSIST) == 0x5a && B(K_CENTER) == 1)
#elif !K_DOCK
#define LEGACY (K_IT30 && K_GR && (GR_FLAGS & 2))
#endif
#define IT_LINEAR (B(0x080a8000) != 0xff && (B(K_GR ? 0x2001ff94u : 0x2001ff9cu) & 8))
#if !K_COMPACT && !K_DOCK
#define PROTOCOL (K_IT30 ? IT_LINEAR : B(0x1000fe88) & 2)
#endif
#if !K_GR && !K_COMPACT && !K_DOCK
#include "../compact_meter.h"
#endif
#define STAGE(i) B(0x2001fed0u + (i))
#define LAST(i) B(0x2001fed5u + (i))
/* Offsets checked in the iT30 Gr state. Staging a new measurement
 * never replaces metadata belonging to the last successful edge. */
#define LAST_SYNC B(0x2001fedau)
#define LAST_CHANNEL B(0x2001fedbu)
#define LAST_ID B(0x2001fedcu)
#define COMMITTED B(0x2001feddu)

/* 12..14 are outside the preparation and the RX stamp at offset 15.
 * A cancelled foreground calculation must never publish a conversion.
 * Keep a separate, volatile slot for the on-camera head. */
#define LOCAL_RAW B(K_STATE + 12)
#define LOCAL_FEC B(K_STATE + 13)
#define LOCAL_TAG B(K_STATE + 14)
/* Manual-only tags share the inactive TCM slot. A blocked packet
 * has a deadline but cannot supply an edge to the checksum handler. */
#define BLOCKED_TAG 5u
#define EDGE_TAG (1u + B(K_ROLE))
_Static_assert(sizeof(*R) <= 12, "local TCM overlaps shutter state");

static unsigned profile(unsigned high) {
    unsigned context = 0xa0u | (high << 4);
#if K_DOCK
    /* Only the C pair uses the component selector. The label and the
     * generation flag are separate fields and do not identify a slot. */
    unsigned mount = K_MOUNT;
    context |= mount | (mount == 1 ? (B(0x20000a2fu) & 1) << 3 : 0);
#endif
    return context;
}

#if K_DOCK
__attribute__((section(".text.sample")))
#endif
__attribute__((used, noinline)) static int take_local(unsigned enabled) {
    unsigned tag = lf_tcm_consume(&LOCAL_TAG, enabled && ON_CAMERA && !LEGACY, LOCAL_FEC, B(K_FEC));
    if (tag != profile((B(K_SHOE_MODE) >> 4) & 1) || LOCAL_RAW > 100) return 0;
    B(K_SAMPLE) = LOCAL_RAW;
    return 1;
}

/* Native TTL -> M already changed the mode. With no applicable sample
 * leave the existing manual level untouched. Otherwise rejoin at the
 * original subtraction and model-specific output limits. */
__attribute__((naked)) void shot_tcm(void) {
    __asm__ volatile("push {r1,lr}\n bl take_local\n pop {r1,lr}\n cmp r0,#0\n it eq\n bxeq lr\n"
                     "ldr pc,=" STR(K_RESUME) "+1\n .ltorg");
}

#define PRELOAD B(K_ROLE + K_PRELOAD)
#if K_DOCK
__attribute__((section(".text.dock"), noinline))
#endif
static void retire_preload(void) {
    if (!K_EXPIRE || !R->preloaded) return;
    R->preloaded = 0;
    if (!PRELOAD || !TX) return;
    /* Run the existing terminal tick. It drops the pending radio byte,
     * resets the packet length and never enters the firing branch. */
    PRELOAD = 1;
    CALL(K_EXPIRE);
}

#if K_CENTER
/* Publish the menu choice and close the digital window atomically. The
 * native driver, not the menu, owns the camera shot and ready bytes. */
void shot_input(unsigned value) {
    unsigned previous = lock();
    R->phase = CANCELLED;
    LOCAL_TAG = 0;
    B(K_CENTER) = value;
    unlock(previous);
    retire_preload();
}
#endif

#ifdef K_MANUAL_FN
void shot_contact(unsigned admitted);
#define RELEASE_HELD() shot_contact(1)
#else
void shot_contact(void);
#define RELEASE_HELD() shot_contact()
#endif

/* The displaced call is common to all accepted B commands. The checksum
 * and packet length have already been checked by the native byte parser. */
#if K_DOCK
__attribute__((section(".text.dock")))
#endif
__attribute__((used, noinline)) static unsigned begin(void) {
    unsigned op = B(K_PACKET);
    unsigned role = B(K_ROLE);
    int camera = role == 0 || role == 3;
    int legacy = LEGACY;
    if (legacy && camera && ((op >= 0xb0 && op <= 0xb7) || op == 0xb9)) {
        /* A dedicated shoe can assert the same physical input once for
         * metering and again for exposure. Discarding the packet alone
         * turns the first edge into a manual main. Keep auxiliary packets
         * and repeated edges inside this window until B6/B7 or timeout. */
        unsigned previous = lock();
        unsigned phase = R->phase;
        /* A manual input cannot own a digital conversion. The tag is
         * reserved for the edge held until this packet is validated. */
        int fire = op == 0xb6 && LOCAL_TAG == EDGE_TAG &&
                   W(K_CLOCK) - R->started <= 250u;
        LOCAL_TAG = 0;
        B(K_SHOE + INDEX) = 0;
        if (op == 0xb1 || op == 0xb2) {
            if (phase != METERING) R->resume = phase == MANUAL ? MANUAL : CANCELLED;
            unsigned now = W(K_CLOCK);
            R->meter_low = now;
            R->meter_high = now >> 16;
            R->phase = METERING;
        } else if (phase == METERING) {
            if (op == 0xb6 || op == 0xb7) R->phase = R->resume;
        } else if (phase != MANUAL) R->phase = CANCELLED;
        unlock(previous);
        retire_preload();
        if (fire) RELEASE_HELD();
        return 1;
    }
    if (K_IT30 && K_GR) COMMITTED = 0;
    if (op == 0xb6 && camera && !legacy) {
        unsigned previous = lock();
#ifdef K_MANUAL_FN
        /* An ordinary M contact can arrive while the B6 bytes are still
         * being collected. Only this checksum-accepted packet can use it. */
        R->phase = LOCAL_TAG == EDGE_TAG && W(K_CLOCK) - R->started <= 250u ? PENDING : PREPARING;
#else
        R->phase = PREPARING;
#endif
        R->started = K_CLOCK ? W(K_CLOCK) : 0;
        R->channel = role == 0 ? B(K_FEC) : B(K_CHANNEL);
        R->id = B(K_ID);
#if K_DOCK
        R->mount = profile(0);
#endif
        R->protocol = PROTOCOL;
        R->mode = (B(K_SHOE_MODE) & 3) | (role << 2);  /* N installs HSS bit 4 after B3. */
#if !K_GR && !K_COMPACT && !K_DOCK
        for (unsigned i = 0; i < 5; ++i) CM->draft.value[i] = 0;
#endif
        if (K_IT30 && K_GR)
            for (unsigned i = 0; i < 5; ++i) STAGE(i) = 0;
        unlock(previous);
        retire_preload();
#if K_GR
        /* The camera can beat a foreground update after LOW/OD changes.
         * Send only the outstanding manual rows, outside the radio driver
         * and after the edge latch is ready. Never prepare on menu input. */
        if (role == 3 && !MULTI && !RADIO_BLOCKED && !B(K_BUSY) && !B(K_SIGNAL))
            CALL(K_UPDATES);
#endif
    } else if (op == 0xb7 || (K_DOCK && op == 0xc7)) {
        if (K_DOCK && op == 0xc7) LOCAL_TAG = 0;
#ifdef K_MANUAL_FN
        R->started = W(K_CLOCK);
#endif
        R->phase = CANCELLED;
        retire_preload();
    } else if (!camera || legacy) {
        if (R->phase < MANUAL) R->phase = IDLE;
    } else if (op == 0xb1 || op == 0xb2) {
        R->phase = PREFLASH;
        retire_preload();
    }
    return 0;
}

#if K_DOCK
void x5_shot_begin(void) { begin(); }
#else
__attribute__((naked)) void shot_packet(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl begin\n cmp r0,#0\n pop {r0-r3,r12,lr}\n bne shot_done\n"
                     "ldr pc,=" STR(K_ORIGINAL) "+1\n .ltorg");
}

#endif
static int eligible(void) {
#if K_DOCK
    unsigned mount = K_MOUNT;
    if (!mount || mount == 6 || mount > 7 || mount != B(K_SHOE+10) || profile(0) != R->mount) return 0;
#endif
    return CAMERA && !LEGACY && !B(K_SIGNAL) && B(K_READY) == 1 && !B(K_BUSY) &&
           ROUND_MODE == R->mode &&
           (ON_CAMERA || (!RADIO_BLOCKED && B(K_CHANNEL) == R->channel && B(K_ID) == R->id &&
                          PROTOCOL == R->protocol));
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
#ifdef K_MANUAL_FN
    return W(K_GPIO);
#else
    return W(0x40020010);
#endif
#endif
}
#endif

static void dispatch(int deferred) {
    if (!MAIN || !eligible() || R->expected != B(K_SHOT) || (R->preloaded && !PRELOAD)) {
        R->phase = CANCELLED;
        retire_preload();
        return;
    }
#ifdef K_DIGITAL_FN
    if (!((unsigned (*)(void))(K_DIGITAL_FN | 1u))()) {
        R->phase = CANCELLED;
        retire_preload();
        return;
    }
#endif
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
    if (ON_CAMERA && !R->mode && !B(K_SHOT) && B(K_SWITCH) && B(K_SAMPLE) <= 100 &&
        B(K_FEC) == R->channel && W(K_CLOCK) - R->started <= 250u) {
        lf_tcm_publish(&LOCAL_RAW, &LOCAL_FEC, &LOCAL_TAG, B(K_SAMPLE), R->channel,
                       profile(R->expected == 26));
    }
#if !K_GR && !K_COMPACT && !K_DOCK
    if (TX && !MULTI && W(K_CLOCK) - R->started <= 250u) {
        volatile struct compact_reading *p = &CM->last;
        unsigned same = p->channel == R->channel && p->id == R->id &&
                        p->protocol == R->protocol && p->sync == R->expected;
        lf_tcm_commit_packed(p->value, CM->draft.value, p->fec, CM->draft.fec, same);
        p->channel = R->channel;
        p->id = R->id;
        p->protocol = R->protocol;
        p->sync = R->expected;
    }
#endif
    if (K_IT30 && K_GR && B(K_TCM) && !MULTI && TX && W(K_CLOCK) - R->started <= 250u) {
        unsigned mode = (R->protocol ? 8u : 0u) | (R->expected == 26);
        unsigned matches = LAST_SYNC == mode && LAST_CHANNEL == R->channel && LAST_ID == R->id;
        lf_tcm_commit_packed(&LAST(0), &STAGE(0), 0, 0, matches);
        LAST_SYNC = mode;
        LAST_CHANNEL = R->channel;
        LAST_ID = R->id;
        COMMITTED = 1;
    }
}

#if K_CENTER
/* Keep the board's original level recheck, debounce, head enable and D5
 * path. Only the fork inside a claimed manual interrupt is overridden. */
_Static_assert(MANUAL == 8 && __builtin_offsetof(struct round, phase) == 4, "route ABI");
__attribute__((naked)) void shot_route(void) {
    __asm__ volatile(
        "push {r3}\n ldr r3,=" STR(K_STATE) "\n ldrb r3,[r3,#4]\n cmp r3,#8\n pop {r3}\n beq 1f\n"
#if K_ALTERNATE
        "cbz r2,2f\n 1: cmp r1,#0\n"
#else
        "cbz r1,2f\n 1: cmp r0,#0\n"
#endif
        "ldr pc,=" STR(K_ROUTE_M) "+1\n 2: ldr pc,=" STR(K_ROUTE_D) "+1\n .ltorg");
}

#ifdef K_MANUAL_FN
static int manual_ready(void) {
    /* All-Shoot belongs to the digital extension. Only a user-selected
     * ONE round may enter the same base used by a plain X-sync build. */
    if (W(0x1000ff80) == 0x56463032 && W(0x1000ffe4) == 0x41534f4e) return 0;
    return ((int (*)(void))(K_READY_FN | 1u))();
}
#else
static int manual_ready(void) {
    if (B(K_READY) != 1 || B(K_SHOT) || B(K_BUSY) || RADIO_BLOCKED ||
        PIN_HIGH || MULTI || (B(K_SHOE_MODE) & 16) || PRELOAD) return 0;
    if (B(K_SHOOT)) return 0;
    if (!TX) return !B(K_ROLE) && (B(K_SHOE_MODE) & 3) == 1;
    for (unsigned i = 0; i < K_SLOTS; ++i) {
        unsigned mode = B(K_SHOE_MODE + 1 + i);
        if (!mode || mode > 2) return 0;
    }
#if K_IT30
    /* Paged groups A-E outside the visible window can also meter. */
    if (B(0x2001fea1)) {
        unsigned count = K_MOUNT_C ? 4 : 3;
        unsigned first = B(0x2001fea0) * count;
        for (unsigned i = 0; i < 5; ++i)
            if ((i < first || i >= first + count) && B(0x2001fef0u+i) && !B(0x2001feb0u+i)) return 0;
    }
#endif
    return 1;
}
#endif
#elif K_DOCK
static int manual_ready(void) {
    /* The dock still checks the complete D2 receipt inside K_CONTACT. */
    return B(0x2001fda1u) == 2 && !PIN_HIGH;
}
#elif K_IT30 && K_GR
static int manual_ready(void) {
    /* The Gr contact hook additionally checks every selected group. */
    return !PIN_HIGH && !B(K_BUSY) && !(B(K_SHOE_MODE) & 16) &&
           (TX || !B(K_ROLE)) && B(K_READY) == 1 && !B(K_SHOT) && !RADIO_BLOCKED;
}
#endif

/* Keep the first edge's deadline even if a truncated packet never
 * completes. The previous release tick is reusable only after debounce.
 * No digital preparation or local conversion can own this manual slot. */
static int hold_edge(unsigned phase) {
    if (!B(K_SHOE + INDEX)) return 0;
    unsigned op = B(K_PACKET);
    if (op != 0xb1 && op != 0xb2 && op != 0xb7 && op != 0xb6) return 0;
    unsigned now = W(K_CLOCK);
    unsigned tag = LOCAL_TAG;
    if (tag && tag <= BLOCKED_TAG) {
        if (now - R->started <= 250u) return 1;
        B(K_SHOE + INDEX) = 0;
        LOCAL_TAG = 0;
        return 0;
    }
    unsigned last = phase == METERING ? R->resume : phase;
    LOCAL_TAG = BLOCKED_TAG;
    if (last == MANUAL && now - R->started < 10u) return 1;
    if (phase == METERING) R->resume = CANCELLED;
    else R->phase = CANCELLED;
    R->started = now;
    if (op == 0xb6 && CAMERA && manual_ready()) LOCAL_TAG = EDGE_TAG;
    return 1;
}

/* Called after EXTI, wake and camera input checks. The edge is consumed
 * before entering a flash routine, even if another edge arrives there. */
#ifdef K_MANUAL_FN
void shot_contact(unsigned admitted) {
#else
void shot_contact(void) {
#endif
    unsigned previous = lock();
    unsigned phase = R->phase;
    int legacy = LEGACY;
#ifdef K_MANUAL_FN
    /* Never let a partial packet fall through to the native manual fork.
     * A closed or cancelled round only releases control after 250 ms
     * of inactivity, and still needs a new fully qualified closure. */
    if (!legacy && (phase == IDLE || phase == MANUAL ||
            ((phase == CLOSED || phase == CANCELLED) && W(K_CLOCK) - R->started > 250u))) {
        if (B(K_SHOE + INDEX)) {
            if (admitted) hold_edge(phase);
            unlock(previous);
            return;
        }
        unsigned allowed = admitted && manual_ready();
        unlock(previous);
        if (allowed) ((void (*)(unsigned))(K_MANUAL_FN | 1u))(1);
        return;
    }
    if (legacy && !admitted && phase != PREPARING && phase != PENDING && phase != ARMED) {
        unlock(previous);
        return;
    }
#endif
    if (legacy && hold_edge(phase)) {
        unlock(previous);
        return;
    }
    if (phase == METERING) {
        unsigned metered = R->meter_low | ((unsigned)R->meter_high << 16);
        if (legacy && W(K_CLOCK) - metered <= 250u) {
            unlock(previous);
            return;
        }
        R->phase = phase = R->resume;
    }
    if (legacy) {
        LOCAL_TAG = 0;
        /* A rejected contact still retires the pending digital edge,
         * including a fast strobe installed by the previous profile. */
        if (phase == PREPARING || phase == PENDING || phase == ARMED) {
            R->phase = CANCELLED;
            unlock(previous);
            retire_preload();
            return;
        }
#ifdef K_MANUAL_FN
        int allowed = admitted && manual_ready();
        unlock(previous);
        if (allowed) ((void (*)(unsigned))(K_MANUAL_FN | 1u))(1);
#else
        unsigned now = W(K_CLOCK);
        if (!manual_ready() || (phase == MANUAL && now - R->started < 10u)) {
            unlock(previous);
            return;
        }
        R->started = now;
        R->phase = MANUAL;
        unlock(previous);
        CALL(K_CONTACT);
#endif
        return;
    }
    if (phase == MANUAL) R->phase = phase = IDLE;
    if (phase == PREFLASH && MAIN) {
        unlock(previous);
        return;
    }
    if (phase == IDLE || phase == PREFLASH || !CAMERA || legacy || B(K_SIGNAL)) {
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
    if (LOCAL_TAG < 0xa0) LOCAL_TAG = 0;
    /* C/N calculate the normal pulse in a periodic job. A shutter
     * interrupt can preempt that job, so run the same calculation after
     * the last camera byte while the edge can still only be latched.
     * Other mounts compute in the head dispatcher. Keep the stock local
     * refresh, and include an enabled TTL head on an enhanced sender.
     * The selected protocol alone can outlive an optional firmware build. */
    if (K_CALCULATE && (R->phase == PREPARING || R->phase == PENDING)
        && MAIN && B(K_SHOT) != 26 && !(B(K_SHOE_MODE) & 3)
#if K_DOCK
        && (K_MOUNT == 1 || K_MOUNT == 2)
#endif
        && (ON_CAMERA || (TX && !B(K_SHOE_MODE + 1) && B(K_HEAD_ENABLE) &&
            B(K_HEAD_CODE) != 0xff && PROTOCOL == K_HEAD_LINEAR))
    ) CALL(K_CALCULATE);
    unsigned previous = lock();
    unsigned phase = R->phase;
    int claimed = 0;
    /* The parser also takes its done exit on checksum failure. Never
     * pair the new camera edge with a previous unconsumed preparation. */
    if (K_IT30 && K_GR && B(K_PACKET) == 0xb6) COMMITTED = 0;
    if (phase == ARMED && B(K_PACKET) == 0xb6) R->phase = CANCELLED;
    if (phase == PENDING || phase == PREPARING) {
        if (!MAIN || !CAMERA || B(K_PACKET) != 0xb6) R->phase = CANCELLED;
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
