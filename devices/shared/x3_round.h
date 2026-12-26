/* Only packets from the verified camera decoder reach this observer. */
#ifndef LUMA_X3_ROUND_H
#define LUMA_X3_ROUND_H
#include <stdint.h>

/* Only BA supplies a second-curtain tag. Require both header bytes
 * followed by an ordinary B3. The parser gate still enforces the 250 ms
 * preparation limit. Once prepared, the camera owns the delayed edge.
 * A fresh preflash, cancellation, input change or failed checksum
 * discards the pending measurement in the common trigger handler. */
typedef struct { uint8_t header, rear, last; } X3Curtain;
static inline void x3_curtain(volatile X3Curtain *c, unsigned group,
                              unsigned key, unsigned value, int linear) {
    if (group != 80) return;
    if (key == 0xe0) c->header = (value & 5) == 4;
    else if (key == 0xe1) c->header = c->header == 1 && value == 0x2d ? 2 : 0;
    else if (key == 0xb3) {
        c->rear = linear && !value && c->header == 2;
        c->header = 0;
    }
}

static inline int x3_current(const volatile X3Curtain *c, uint32_t elapsed) {
    return elapsed <= 250 || c->rear;
}

/* Change context only when at least one eligible sample is published. */
static inline int x3_curtain_changed(volatile X3Curtain *c) {
    if (c->last == c->rear) return 0;
    c->last = c->rear;
    return 1;
}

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
