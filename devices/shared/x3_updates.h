/* ONE normally leaves changed settings to the foreground task. A camera
 * packet can preempt that task just after a range edit. Share the volatile
 * early-snapshot word with shoot_x3: an edit invalidates the early snapshot.
 * The low bits are native row indices, never wire addresses or power bytes. */
#ifndef LF_X3_UPDATES_H
#define LF_X3_UPDATES_H
#include <stdint.h>

#define X3_EDITS 0x4d310000u

static inline void x3_changed(volatile uint32_t *word, unsigned mask) {
    if (!mask) return;
    uint32_t prev = *word;
    *word = ((prev & 0xffff0000u) == X3_EDITS ? prev : X3_EDITS) | mask;
}

static inline void x3_sent(volatile uint32_t *word, unsigned index) {
    if ((*word & 0xffff0000u) != X3_EDITS) return;
    /* A shutter interrupt can consume all rows while a foreground sender
     * retires one. Never write the old mask back over the new shot. */
    unsigned irq;
    __asm__ volatile ("mrs %0, primask\n cpsid i" : "=r"(irq) :: "memory");
    uint32_t prev = *word;
    if ((prev & 0xffff0000u) == X3_EDITS) {
        unsigned left = prev & ~(1u << index);
        *word = left == X3_EDITS ? 0 : left;
    }
    __asm__ volatile ("msr primask, %0" :: "r"(irq) : "memory");
}
#endif
