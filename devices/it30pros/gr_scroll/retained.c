/* No Gr UI. Preserve the checked selector format in the unused high
 * bits of the five enable bytes. The native code owns the low bits and the
 * original power, FEC, radio and channel fields. No additional Flash writes. */
#include <stdint.h>
#include "layout.h"
typedef uint8_t u8;
typedef uint16_t u16;

enum { AVAILABLE = 0x03bf, VALID = 0x5a, NATIVE_MASK = (1u << (4 - FIRST)) - 1 };
struct retained { u8 flags, valid; u16 archived; };
/* The last four bytes of the cleared extension, just after the Shoot tile.
 * Do not alias the Shoot byte, receiver cache, tile pointer or TX16 window. */
#define PREF ((volatile struct retained *)0x2001ff9cu)
#define SHOOT (*(volatile u8 *)0x2001ff94u)
#define STANDALONE 1
_Static_assert(sizeof(*PREF) == 4, "preference storage exceeds extension");
#include "choices.h"

__attribute__((used)) static void load_choices(void) {
    PREF->valid = 0;
    PREF->flags = 0;
    PREF->archived = 0;
    int selected = load_record_choices();
    if (selected < 0) return;
    PREF->archived |= selected;
    PREF->valid = VALID;
    SHOOT = !!(PREF->flags & ALL_SHOOT);
}

u8 *retain_pack(u8 *record, unsigned nibble) {
    ((void (*)(u8 *, unsigned))0x51ab0001u)(record, nibble);
    if (record != (u8 *)K_RECORD || PREF->valid != VALID) return record;
    unsigned flags = PREF->flags & ~ALL_SHOOT;
    if (SHOOT == 1) flags = (flags | ALL_SHOOT) & ~SINGLE_PIN;
    write_choices(record, PREF->archived, clean_flags(flags));
#if K_NIBBLE
    /* Gr reads the earlier KEY/OPT tag. Store Shoot in the verified flags
     * above, leaving the low nibble to the native distance/step field. */
    if (SHOOT == 1) record[79] = (record[79] - 0x10) | 0x80;
#endif
    return record;
}

__attribute__((naked)) void retain_boot(void) {
    __asm__ volatile("bl load_choices\n ldr r3,=0x51ab0003\n bx r3\n .ltorg");
}

__attribute__((naked)) void retain_reset(void) {
    __asm__ volatile("ldr r3,=0x2001ff9c\n movs r2,#0\n str r2,[r3]\n"
                     "ldr r3,=0x51ab0005\n bx r3\n .ltorg");
}
