/* Compile the shared primitives for the split Thumb-1 renderer slots.
 * Each leaf is inserted at a register boundary in panel.S and X3. */
#define LF_TCM_MEM
#include "../../shared/tcm.h"

unsigned e5(uint8_t raw) {
    return lf_tcm_level(raw, 1, 0, 8, 0);
}

unsigned grid(unsigned level, unsigned step, unsigned floor, unsigned setting) {
    return lf_tcm_grid(level, setting == step, floor);
}

unsigned lookup(int sample, const uint8_t *table, int units, int bias) {
    return lf_tcm_lookup(sample, table, units, bias);
}

void lock(uint8_t level, uint8_t *row) {
    lf_tcm_lock(row, row + 16, 1, level);
}

void sample(unsigned i, unsigned key, uint8_t raw, uint8_t fec) {
    register uint8_t *state __asm__("r4");
    __asm__("" : "=r"(state));
    lf_tcm_store(state + 16, state + 21, state + 2, i, raw, fec);
}
