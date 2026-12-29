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

/* The collapsed drawer lives on LVGL's top layer. Reordering the
 * screen's children cannot make the A-C / A-D page button reachable.
 * Only forward a hit on that button. Open drawers and dialogs win. */
typedef void *Obj;
#define CALL(addr, ret, ...) ((ret (*)(__VA_ARGS__))((addr) | 1u))
Obj retain_hit(Obj top, const int16_t *point) {
    Obj (*find)(Obj, const int16_t *) = CALL(K_HIT, Obj, Obj, const int16_t *);
    Obj normal = find(top, point);
    if (!normal || point[1] >= 24 || *(volatile u8 *)K_ROLE != 3 ||
        *(volatile u8 *)K_PAGE != 1 || *(volatile u8 *)K_TRANSITION ||
        (*(volatile u8 *)K_SHOE_MODE & 3) == 2) return normal;
    const int16_t *area = (const int16_t *)((u8 *)normal + 0x14);
    if (area[0] || area[1] != -196 || area[2] != 319 || area[3] != 23) return normal;
    Obj screen = *(Obj volatile *)K_SCREEN;
    Obj bank = *(Obj volatile *)0x2001fea4u;
    if (!bank || !screen || CALL(K_ACTIVE, Obj, Obj)(0) != screen) return normal;
    return find(screen, point) == bank ? bank : normal;
}

/* A reused row must not retain A's red stripe when it shows D or 0. */
void retain_label(Obj label, const char *name, unsigned relative) {
    CALL(K_TEXT, void, Obj, const char *)(label, name);
    unsigned slot = relative + FIRST;
    if (slot > 3) return;
    Obj bar = ((Obj volatile *)(K_UI + 0x44))[slot];
    if (!bar || !CALL(K_VALID, int, Obj)(bar)) return;
    unsigned wire = *name >= 'A' ? *name - 'A' + 10 : *name - '0';
    if (wire < 16)
        CALL(K_BG, void, Obj, unsigned, unsigned)(bar, ((const u16 *)K_COLORS)[wire], 0);
}

__attribute__((used)) static void load_choices(void) {
    for (unsigned i = 0; i < 28; ++i) *(volatile u8 *)(0x2001fe00u + i) = 0;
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
    if (record != (u8 *)K_RECORD || (PREF->valid != VALID && !LINKED)) return record;
    if (PREF->valid != VALID) {
        PREF->flags = 0;
        PREF->archived = NATIVE_MASK;
        PREF->valid = VALID;
    }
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
                     "ldr r3,=0x2001fe00\n str r2,[r3,#12]\n str r2,[r3,#16]\n"
                     "ldr r3,=0x51ab0005\n bx r3\n .ltorg");
}
