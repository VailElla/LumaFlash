/* V100 X-sync base. Both builds execute the very same timer, interrupt and
 * manual dispatch code. The board file supplies all GPIO and ROM addresses.
 * A single fixed branch at K_POLICY selects the optional camera extension.
 * This module has no parser, camera identity, SPI or radio packet decoder. */
#include <stdint.h>
#include "layout.h"

#define BYTE(a) (*(volatile uint8_t *)(a))
#define WORD(a) (*(volatile uint32_t *)(a))
#define OPEN (WORD(K_GPIO) & K_MASK)
#define ACTIVE (!BYTE(K_BUSY) && (WORD(K_IMR) & K_MASK))
#define RELEASED BYTE(K_LATCH)
#define AUX_RELEASED BYTE(K_LATCH + 1)
#define AUX_RECENT BYTE(K_LATCH + 2)
#define SHOE_RECENT BYTE(K_LATCH + 3)
#define MANUAL_OWNER 0x80u
#define PHASE BYTE(K_STATE + 4)
#define STARTED WORD(K_STATE)
#define MANUAL 8u
#define RELEASE_TICKS 4u
#define COINCIDENCE_TICKS 10u

static int available(void) {
    return BYTE(K_VALID) == 0x7b && !BYTE(K_PROTECTION) && !BYTE(K_INHIBIT) &&
           !BYTE(K_BUSY) && BYTE(K_READY) == 1 && !BYTE(K_SHOT) && !BYTE(K_ROLE + K_PRELOAD);
}

static unsigned lock(void) {
    unsigned previous;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(previous) :: "memory");
    return previous;
}
static void unlock(unsigned previous) {
    __asm__ volatile("msr primask,%0" :: "r"(previous) : "memory");
}

/* Called from the board's 1 ms timer. A low contact can never re-arm the
 * next release, even after a recharge, clock wrap or an entire standby.
 * Preserve a pending falling edge if the timer beats its interrupt. */
void contact_tick(unsigned ms) {
    ((void (*)(unsigned))(K_TICK | 1u))(ms);
    unsigned previous = lock();
    if (!ACTIVE) RELEASED = 0;
    else if (OPEN) {
        if (RELEASED < RELEASE_TICKS) ++RELEASED;
    } else if (!(WORD(K_PENDING) & K_MASK)) RELEASED = 0;
    if (BYTE(K_BUSY) || !(WORD(K_IMR) & K_AUX_MASK)) AUX_RELEASED = 0;
    else if (WORD(K_AUX_GPIO) & K_AUX_MASK) {
        if (AUX_RELEASED < RELEASE_TICKS) ++AUX_RELEASED;
    } else if (!(WORD(K_PENDING) & K_AUX_MASK)) AUX_RELEASED = 0;
    if (AUX_RECENT) --AUX_RECENT;
    /* A newly completed B6 cannot reclaim a held manual edge after the
     * ten-tick interval. Preserve ownership until an actual release. */
    if (SHOE_RECENT & 0x7fu) --SHOE_RECENT;
    if (SHOE_RECENT == MANUAL_OWNER && RELEASED == RELEASE_TICKS) SHOE_RECENT = 0;
    unlock(previous);
}

/* Preserve the native suspend branch. The timer may already have stopped
 * when a sleeping unit receives the first edge. */
unsigned contact_busy(void) {
    unsigned busy = BYTE(K_BUSY);
    if (busy) RELEASED = AUX_RELEASED = 0;
    return busy;
}

/* PC8 is independently acknowledged by EXTI9_5. Preserve its wake, 40 us
 * level recheck and vendor output inhibit. Never start two exposures for
 * one closure presented to both inputs. A new digital main has its own
 * packet timing and is only excluded by an actual auxiliary claim. */
unsigned contact_aux(void) {
    unsigned previous = lock();
    unsigned blocked = !available() || (WORD(K_AUX_GPIO) & K_AUX_MASK) ||
        AUX_RELEASED != RELEASE_TICKS || AUX_RECENT || (SHOE_RECENT & 0x7fu);
    /* Consume both samples even on a rejected edge. A simultaneously low
     * PB12 can remain pending for longer than the coincidence window. */
    RELEASED = AUX_RELEASED = 0;
    if (!blocked) AUX_RECENT = COINCIDENCE_TICKS;
    unlock(previous);
    return blocked;
}

unsigned contact_digital(void) {
    unsigned previous = lock();
    unsigned allowed = !AUX_RECENT && !(SHOE_RECENT & MANUAL_OWNER);
    if (allowed) {
        AUX_RELEASED = 0;
        SHOE_RECENT = COINCIDENCE_TICKS;
    }
    unlock(previous);
    return allowed;
}

int contact_ready(void);

/* Recheck the permission after the native 40 us delay and before TX.
 * A charge drop in that window must not trigger the remote lamps. */
unsigned contact_role(void) {
    if (PHASE == MANUAL && !contact_ready()) return 0;
    return BYTE(K_ROLE);
}

/* The TX short command precedes this call in the native manual branch.
 * An OFF row must not fall through to the vendor's alternate flash mode. */
void contact_local(void) {
    if (PHASE == MANUAL && !contact_ready()) return;
    if (PHASE == MANUAL && BYTE(K_ROLE) == 3 &&
        (BYTE(K_SHOE_MODE + 1) != 1 || BYTE(K_ENABLED) != 1 ||
         (K_MOUNT_C && BYTE(K_C_MASTER) != 1))) return;
    ((void (*)(void))(K_HEAD | 1u))();
}

/* The native handler owns the interrupt acknowledge and all sibling
 * lines. Consume even an ineligible closure before consulting the policy.
 * A digital extension may still need a short metering pulse. */
void contact_irq(void) {
    unsigned previous = lock();
    unsigned admitted = RELEASED == RELEASE_TICKS && ACTIVE && !OPEN;
    RELEASED = AUX_RELEASED = 0;
    unlock(previous);
    ((void (*)(unsigned))(K_POLICY | 1u))(admitted);
}

int contact_ready(void) {
    unsigned mode = BYTE(K_SHOE_MODE);
    if (!ACTIVE || OPEN || !available() ||
        (BYTE(K_RADIO) & 128u) || (mode & 16u) || (mode & 3u) >= 2) return 0;
    if (!BYTE(K_ROLE)) return (mode & 3u) == 1;
    if (BYTE(K_ROLE) != 3) return 0;
    /* On C the five slots are A-E. Other boards use local M plus A-D.
     * A configured fifth remote in Gr has a separate TTL enable bit. */
    for (unsigned i = 1; i <= K_SLOTS; ++i) {
        unsigned m = BYTE(K_SHOE_MODE + i);
        if (m != 1 && m != 2) return 0;
    }
#if K_GR && !K_MOUNT_C
    if (BYTE(K_GROUPS + 148) && (BYTE(K_GROUPS) & 16) && !BYTE(K_SHOE_MODE + 6)) return 0;
#endif
    return 1;
}

/* Only this function claims a manual exposure. Keep the vendor's 40 us
 * pin recheck, power calculation, inhibit, head enable and short TX call.
 * No timer, output, ready flag, calibration or persistent preference is set. */
void contact_manual(unsigned admitted) {
    unsigned previous = lock();
    unsigned now = WORD(K_CLOCK);
    if (!admitted || !contact_ready() || AUX_RECENT ||
        (PHASE == MANUAL && now - STARTED < COINCIDENCE_TICKS)) {
        unlock(previous);
        return;
    }
    STARTED = now;
    PHASE = MANUAL;
    SHOE_RECENT = MANUAL_OWNER | COINCIDENCE_TICKS;
    unlock(previous);
    ((void (*)(void))(K_CONTACT | 1u))();
}
