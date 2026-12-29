/* Secondary page on the native TX controls. The LED/STEP page retains
 * its own short-tap semantics. No action is implicit on a page change. */
#include "compact_meter.h"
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
    int level;
    if (linear || MOUNT_C)
        level = ((192 - (int)val) * 10 + 4) / 8;
    else if (MOUNT_N) {
        int delta = high ? (int)((val + 128) & 255) - 75 : (int)val - 59;
        level = (1200 - delta * 10 + 6) / 12;
    } else {
        int zero = MOUNT_S ? 17 : MOUNT_O ? (high ? 9 : 10) :
                   MOUNT_F ? (high ? 2 : 11) : (high ? 5 : 10);
        level = 100 + zero - (int)val;
    }
    return 1 + (level < 0 ? 0 : level > 130 ? 130 : level);
}
static int compact_convert(unsigned i, unsigned channel, unsigned id, unsigned linear,
                           unsigned fec, unsigned thirds, unsigned floor) {
    volatile struct compact_reading *r = &CM->last;
    if (i >= 5 || !r->value[i] || channel != r->channel || id != r->id ||
        !!linear != !!r->protocol || fec != r->fec[i]) return -1;
    int n = r->value[i] - 1;
    r->value[i] = 0;
    if (thirds) {
        int rem = n % 10;
        n += (rem < 2 ? 0 : rem < 5 ? 3 : rem < 9 ? 7 : 10) - rem;
    }
    return (unsigned)n > floor ? (int)floor : n;
}
/* The patcher binds this literal to the independent lamp option. */
static int independent_lamps(void) {
    unsigned enabled;
    __asm__ volatile("ldr %0,=0x51ab0005" : "=r"(enabled));
    return enabled != 0;
}
