/* Only packets from the verified camera decoder reach this observer. */
#ifndef LUMA_X3_ROUND_H
#define LUMA_X3_ROUND_H
#include <stdint.h>

static inline void x3_marker(volatile uint8_t *marker, unsigned group, unsigned key, unsigned value) {
    if (group != 80) return;
    if (key == 0xb3) *marker = 1;
    if (key == 0xb4 && *marker == 1) *marker = value == 2 ? 2 : 0;
}
#endif
