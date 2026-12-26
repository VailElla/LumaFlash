/* Only packets from the verified camera decoder reach this observer. */
#ifndef LUMA_X3_ROUND_H
#define LUMA_X3_ROUND_H
#include <stdint.h>

enum { X3_ARM_ALL = 2, X3_OPEN = 128, X3_BANK = 31 };
static inline void x3_marker(volatile uint8_t *marker, unsigned group, unsigned key, unsigned value) {
    if (group == 80 && key == 0xb3) *marker = X3_OPEN;
    if (key != 0xb4 || !(*marker & X3_OPEN)) return;
    if (value != 2) *marker = 0;
    else if (group == 80) *marker = X3_ARM_ALL;
    else if (group >= 10 && group < 15) *marker |= 1u << (group - 10);
}

static inline unsigned x3_multi(unsigned flags) {
    return flags & 128 ? flags & (128 | X3_BANK) : 0;
}

static inline int x3_prepared(unsigned marker, unsigned multi) {
    /* Addressed B4 packets only replace the broadcast for a complete,
     * nonempty Multi mask. The actual parser must also have returned. */
    if (!multi) return marker == X3_ARM_ALL;
    return (multi & X3_BANK) && (marker == X3_ARM_ALL || marker == multi);
}
#endif
