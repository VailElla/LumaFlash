/* Secondary page on the native TX controls. The LED/STEP page retains
 * its own short-tap semantics. No action is implicit on a page change. */
#include "compact_meter.h"
#include "tcm.h"
struct tools {
    u8 page, operation, confirm, result;
};
static const char *const pages[] = {"", "TCM", "P1", "P2", "P3", "P4"};
static const char *tool_text(volatile struct tools *t) {
    if (t->result) return t->result == 1 ? "OK" : "N/A";
    if (t->confirm) return "OK?";
    if (t->page == 1) return "SET M";
    return t->operation == 0 ? "LOAD" : t->operation == 1 ? "SAVE" : "DEL";
}
static int tool_select(volatile struct tools *t, unsigned button) {
    t->result = 0;
    if (button == 3) {
        if (t->page == 1 || t->confirm) {
            t->confirm = 0;
            return 1;
        }
        t->confirm = 1;
        return 0;
    }
    t->confirm = 0;
    if (button == 1) {
        t->page = (t->page + 1) % 6;
        t->operation = 0;
    } else if (button && t->page != 1) {
        t->operation = (t->operation + (button == 2 ? 2 : 1)) % 3;
    }
    return 0;
}
static unsigned compact_level(unsigned val, unsigned linear, unsigned high) {
    return lf_tcm_packed(LF_TCM_SPEEDLITE(val, linear, high));
}
static int compact_convert(unsigned i, unsigned channel, unsigned id, unsigned linear,
                           unsigned fec, unsigned thirds, unsigned floor) {
    volatile struct compact_reading *r = &CM->last;
    if (i >= 5) return -1;
    unsigned valid = channel == r->channel && id == r->id && !!linear == !!r->protocol;
    unsigned sample = lf_tcm_consume(&r->value[i], valid, r->fec[i], fec);
    return sample ? (int)lf_tcm_grid(sample - 1, thirds, floor) : -1;
}
/* The patcher binds this literal to the independent lamp option. */
static int independent_lamps(void) {
    unsigned enabled;
    __asm__ volatile("ldr %0,=0x51ab0005" : "=r"(enabled));
    return enabled != 0;
}
