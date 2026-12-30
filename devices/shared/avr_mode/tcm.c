/* A1U/B1 board bindings follow the radio queue. Only external groups
 * participate. Both native power arrays contain encoder detents. */
#define LF_TCM_AVR 1
#include "../tcm.h"
typedef volatile uint8_t *Bytes;
typedef struct {
    Bytes fifo, flags, channel, id, role, shot, mode, fec, power, display;
    Bytes enabled, over, minimum, bank;
    struct lf_tcm_profile profile;
    uint8_t count;
} Board;
#define B ((const Board *)0x3d10u)
#define S ((volatile struct lf_tcm *)0x3d30u)
_Static_assert(sizeof(Board) == 32 && sizeof(*S) == 31, "TCM binding");

__attribute__((section(".start"))) void _start(uint8_t action) {
    uint8_t linear = *B->flags & 1, channel = *B->channel, id = *B->id;
    volatile uint8_t *bank = (volatile uint8_t *)0x3d4fu;
    if (B->bank && *bank != *B->bank) {
        S->last.mask = S->phase = 0;
        *bank = *B->bank;
    }
    if (*B->role != 3) return;
    if (!action) {
        uint8_t group = B->fifo[1], key = B->fifo[2];
        /* X1T has already rotated the on-air address. Keep ALL untouched. */
        if (B->bank && group < 16) group = (group - *bank) & 15;
        uint8_t i = group - 10;
        if (key == 0xb3 && group == 80 && (*B->shot & 15) == 10)
            lf_tcm_begin(S);
        uint8_t use = i < B->count && !B->mode[i] && (!B->enabled || B->enabled[i]);
        lf_tcm_frame(S, group, key, B->fifo[3], channel, id, linear, use, use ? B->fec[i] : 0);
    } else if (action == 1) {
        lf_tcm_main(S, channel, id, linear, B->mode, 0, B->fec);
    } else {
        uint8_t floor = (*B->flags & (B->minimum ? 2 : 4)) ? 100 :
                        B->minimum && *B->minimum == 1 ? 80 : 70;
        for (uint8_t i = 0; i < B->count; ++i) {
            int level = lf_tcm_take(S, i, channel, id, linear, B->fec[i], &B->profile, 1, floor);
            if (level < 0 || B->mode[i] || (B->enabled && !B->enabled[i])) continue;
            uint8_t ticks = lf_tcm_ticks(level, B->profile.units == 8 ? 8 : 6);
            B->display[i] = ticks;
            if (B->over) B->over[i] = 0;
            lf_tcm_lock(B->mode + i, B->power + i, 1, ticks);
        }
    }
}
