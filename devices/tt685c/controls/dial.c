/* One relocatable XMEGA menu. Pointers, row and flags arrive in ordinary
 * AVR call registers. The foreground task handles bank operations. The
 * factory reset also invalidates the bank markers. */
typedef unsigned char u8;
typedef unsigned short u16;
#include "../../shared/dial_menu.h"
#include "scenes.h"

__attribute__((section(".start"), used))
u8 _start(volatile struct Control *c, u8 row, u8 action, u8 options) {
    if (action == BANK_RESET) {
        reset_banks(&c->board);
        return 0;
    }
    if (c->menu.tag != 0xb7) {
        c->slot = c->feedback = 0;
        dm_event(&c->menu, 0, DM_RESET, options);
        if (action == DM_POLL) return 0;
    }
    u8 start = options & DM_PROGRAM ? 12 : 4;
    if (row < start) return dm_event(&c->menu, row, action, options);
    if (row < start + 3) bank_event(c, row, row - start, action);
    else dm_stop(&c->menu);
    return 0;
}
