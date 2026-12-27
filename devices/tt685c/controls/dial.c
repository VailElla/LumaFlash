/* One position-independent XMEGA menu. Pointers, row and flags arrive
 * in ordinary AVR call registers. No access to EEPROM, RF or the LCD. */
typedef unsigned char u8;
typedef unsigned short u16;
#include "../../shared/dial_menu.h"

__attribute__((section(".start"), used))
u8 _start(volatile struct DialMenu *s, u8 row, u8 action, u8 options) {
    return dm_event(s, row, action, options);
}
