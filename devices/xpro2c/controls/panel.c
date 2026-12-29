/* Shared Thumb-1 controls. Every board-specific address and scale is
 * provided by the verified profile. Pairing and radio setup are native. */
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define B(p) (*(volatile u8 *)(p))
#define W(p) (*(volatile u32 *)(p))
#define BIT(i) (1u << (i))
#define FN(p, result, ...) ((result (*)(__VA_ARGS__))((p) | 1u))

struct Profile {
    u32 config, cursor, frame, glyph, menu, pack, unpack, reset, step;
    u32 erase, unlock, program, lock, settle, pages;
    u32 zoom, build, floor, last, ttl;
    u16 brand, battery;
    u32 bias, bias_hs;
    u32 ticks, begin, end, sync, sync_mask, group_mode, muted, shutter, multi;
};
#define P ((const struct Profile *)0x08018800u)
_Static_assert(sizeof(*P) <= 128, "profile overflow");

enum { TTL, M, OFF };
enum { READY = 0x73 };
#define CFG(i) B(P->config + (i))
#define MODE(i) B(P->config - 64 + (i))
#define POWER(i) B(P->config - 48 + (i))
#define FEC(i) B(P->config - 32 + (i))
#define ZOOM(i) B(P->zoom + (i))
#define LAMP(i) B(P->config - 112 + (i))
#define FIXED(i) B(P->config - 96 + (i))
#define LEVEL(i) B(P->config - 80 + (i))
#define WIDE B(P->group_mode)
#define TCM CFG(6)
#define CURSOR B(P->cursor)
#define EDIT B(P->cursor - 1)
#define NOW W(P->ticks)

struct Row {
    u8 mode, power, fec, zoom, lamp, fixed, level;
};
struct Scene {
    u8 slot, version, wide, used;
    struct Row rows[16];
};
struct Bank {
    u32 magic, seq;
    struct Scene slots[5];
    u32 crc, commit;
};
struct Reading {
    u8 value[5], fec[5], mask, sync, context, linear, tcm;
};
#include "../../shared/lamp_sequence.h"
#include "../../shared/button_continuous_state.h"
struct State {
    u8 ready, flags, note, slot;
    u16 reserved; /* preserve native hook offsets */
    u8 phase, fired_once;
    u32 changed, staged;
    struct Reading draft, completed;
    u16 target, last_target;
    u32 fired;
    u8 cycle;
    struct ButtonLights lights;
    struct Continuous continuous;
    struct Bank work;
};
_Static_assert(sizeof(struct Bank) == 596, "scene ABI");
_Static_assert(sizeof(struct State) <= 768, "SRAM exceeds reserved range");
#define S ((volatile struct State *)0x20003000u)

#define LF_CHECK_SEED 0x93
#include "../../shared/trigger_preferences.h"
#include "../../shared/manual_power.h"

static int visible(unsigned i) {
    return i < 16 && (WIDE == 1 || (i >= 10 && i < 15));
}
#define LIGHT_TABLE 0x0801b3f0u
#define LIGHT_TOP 17
#define LIGHT_STRIDE 4
#define LIGHT_SIZE 2592
#define LIGHT_EDIT EDIT
#define HEAD_GROUP(i) visible(i)
#include "../../shared/button_lights.h"
static int metered(unsigned i) {
    return i >= 10 && i < 10 + P->ttl && WIDE == 0;
}
static unsigned maximum(void) {
    if (flags() & LOW) return P->floor;
    /* Native STEP offers 1/128, 1/256 and 1/512 in both dial modes. */
    unsigned j = CFG(4);
    if (j > 5) j = 0;
    unsigned limit = 70 + 10 * (j >= 3 ? j - 3 : j);
    return P->floor < limit ? P->floor : limit;
}
static int allowed(unsigned value) {
    return lf_in_range(value, maximum(), flags() & OD);
}
static void guard(void) {
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i)) continue;
        if (MODE(i) == M) {
            unsigned value = lf_manual(POWER(i), maximum(), flags() & OD);
            if (value == NONE) MODE(i) = OFF;
            else POWER(i) = value;
        } else if (MODE(i) == TTL && !metered(i)) {
            MODE(i) = OFF;
        }
    }
}
static void forget(void) {
    S->cycle = S->phase = S->completed.mask = S->draft.mask = 0;
}
static void notify(unsigned note, unsigned slot) {
    S->note = note;
    S->slot = slot;
    S->changed = NOW;
}

#include "scenes.h"

/* Byte 3 is padding in the native header. Native pack also emits zeros
 * at 138 and 139. Neither field is consumed by the settings decoder. */
void panel_pack(volatile u8 *dst, unsigned a, unsigned b) {
    FN(P->pack, void, volatile u8 *, unsigned, unsigned)(dst, a, b);
    if (S->ready == READY && dst[0] == 0x55 && dst[1] == 0xaa) {
        dst[3] = 0xd3;
        dst[138] = 0x50 ^ retained(S->flags);
        dst[139] = preference_check(dst[138]);
    }
}
void panel_factory(volatile u8 *dst, unsigned a, unsigned b) {
    init(0);
    panel_pack(dst, a, b);
}
void panel_reset(void) {
    init(0);
    FN(P->reset, void, void)();
}
void panel_boot(volatile u8 *src) {
    FN(P->unpack, void, volatile u8 *)(src);
    unsigned valid = src[0] == 0x55 && src[1] == 0xaa;
    unsigned known = valid && src[3] == 0xd3 && (src[138] & 0xe8) == 0x40 &&
                     src[139] == preference_check(src[138]);
    init(known ? (src[138] ^ 0x50) : 0);
    if (valid) {
        /* The native unpacker copies bytes 118..119 to levels 0..1 and
         * skips levels 2..3. Pack writes all sixteen in group order. */
        for (unsigned i = 0; i < 4; ++i) {
            unsigned value = src[116 + i];
            LEVEL(i) = value >= 10 && value <= 100 ? value : 50;
        }
        guard();
    }
}
unsigned panel_step(unsigned dir, unsigned value) {
    unsigned next = FN(P->step, unsigned, unsigned, unsigned)(dir, value);
    if (!allowed(value)) {
        /* Moving back into range is an explicit dial action. */
        if ((value == BOOST && dir) || (value != BOOST && value < BOOST && !dir))
            return value == BOOST ? 0 : maximum();
        return value;
    }
    if (next == BOOST && !(flags() & OD)) return 0;
    return allowed(next) ? next : maximum();
}

/* The native ALL loop first checks every participating group, then
 * changes them. Apply the runtime range during that first pass. */
unsigned panel_edge(unsigned dir, unsigned value) {
    if (!allowed(value)) return 1;
    return dir ? value == maximum() : value == ((flags() & OD) ? BOOST : 0);
}

static unsigned setting(unsigned index) {
    unsigned n = P->last;
    for (unsigned mask = 1; mask <= OD; mask <<= 1)
        if ((P->build & mask) && ++n == index) return mask;
    return 0;
}
void panel_toggle(unsigned index, unsigned forward) {
    if (link_row(index)) {
        if (S->ready != READY) init(0);
        S->flags ^= MODE_LINK;
        link_edited();
        return;
    }
    if (sync_row(index) < SYNC_ROWS) {
        continuous_turn(sync_row(index), forward);
        return;
    }
    if (light_row(index) != 255) {
        light_turn(light_row(index), forward);
        return;
    }
    unsigned mask = setting(index);
    if (!mask) return;
    unsigned irq = enter();
    if (S->ready != READY) init(0);
    S->flags ^= mask;
    forget();
    guard();
    leave(irq);
}
static void text(unsigned line, unsigned x, const char *s) {
    while (*s && x < 137) {
        unsigned c = *s++;
        if (c != ' ') {
            unsigned g = c >= 'A' ? c - 'A' + 10 : (c == '>' ? 0x41 : c - '0');
            FN(P->glyph, void, unsigned, unsigned, unsigned, unsigned)(line, x, g, 0);
        }
        x += 8;
    }
}
static void inverse(unsigned line) {
    for (unsigned i = 0; i < 288; ++i) B(P->frame + 144 * line + i) ^= 255;
}
void panel_menu(void) {
    if (LIGHT_EDIT <= 1 && sync_row(CURSOR) < SYNC_ROWS) {
        continuous_draw(sync_row(CURSOR));
        return;
    }
    if (EDIT <= 1 && link_row(CURSOR)) {
        link_draw(flags());
        return;
    }
    if (EDIT <= 1 && light_row(CURSOR) != 255) {
        light_draw(light_row(CURSOR));
        unsigned bars = B(0x20000000u + P->battery);
        if (bars <= 4) {
            text(1, 10, "BAT");
            light_number(1, 42, bars);
        }
        return;
    }
    if (CURSOR <= P->last || EDIT > 1) {
        FN(P->menu, void, void)();
        return;
    }
    text(17, 4, EDIT ? "SET TO RETURN" : "LIGHT SETTINGS");
    unsigned bars = B(0x20000000u + P->battery);
    if (bars <= 4) {
        char digit[] = {'0' + bars, 0};
        text(1, 10, "BAT");
        text(1, 42, digit);
        text(1, 58, "OF 4");
    }
    for (unsigned j = 1; j <= 3; ++j) {
        unsigned mask = setting(P->last + j);
        if (!mask) break;
        unsigned line = 16 - 4 * j;
        unsigned on = flags() & mask;
        text(line + 1, 10, mask == LINEAR ? "TTL TX" : mask == LOW ? "LOW" : "OD");
        text(line + 1, 92, mask == LINEAR ? (on ? "LIN" : "STD") : (on ? "ON" : "OFF"));
        if (CURSOR == P->last + j) {
            if (EDIT) text(line + 1, 81, ">");
            inverse(line);
        }
    }
}
void panel_banner(void) {
    if (S->ready != READY || B(0x20000115u)) return;
    guard();
    unsigned n = S->note;
    if (NOW - S->changed > 1400) S->note = n = 0;
    if (!n || n > MANUAL_ONLY) return;
    if (B(P->cursor - 2) == 1 && n == BAD_POWER) return;
    static const char *const label[] = {"", "SAVED", "LOADED", "EMPTY", "CHECK GROUP",
                                       "SAVE ERROR", "RETRY TTL", "CHECK POWER", "M ONE ONLY"};
    fill((volatile void *)(P->frame + 16 * 144), 288, 0);
    text(17, 6, label[n]);
    if (n <= EMPTY && S->slot < 5) {
        char slot[] = {'P', (char)('1' + S->slot), 0};
        text(17, 114, slot);
    }
    inverse(16);
}

/* Only a camera-driven preparation may stage a sample. Subscribe to the
 * final B9 or E5 value, never to a user-interface estimate of the shot. */
static unsigned context(void) {
    return B(P->sync) & P->sync_mask;
}
static unsigned target(void) {
    return B(P->group_mode - 4) | (B(P->group_mode - 3) << 8);
}
static int current(const volatile struct Reading *r) {
    return target() == (r == &S->draft ? S->target : S->last_target) &&
           TCM && TCM == r->tcm && r->linear == (flags() & LINEAR) &&
           !WIDE && (context() == r->context ||
           /* The shot byte is cleared in the ISR epilogue. Idle is not
            * a new front-curtain request. A named new mode still wins. */
           (r == &S->completed && P->sync_mask == 16 && !B(P->sync)));
}
static void sample(unsigned group, unsigned key, unsigned v, u32 origin) {
    volatile struct Reading *p = &S->draft;
    if (group == 80 && key == 0xb3) {
        /* Preflash, TEST, cancel and incomplete camera transactions
         * invalidate only the candidate, never a previous main. */
        S->phase = p->mask = 0;
        if (origin < P->begin || origin >= P->end || v > 1) return;
        S->cycle = 1;
        p->sync = v; /* Track HSS even when TCM is disabled. */
        if (!TCM || WIDE) return;
        p->linear = flags() & LINEAR;
        p->tcm = TCM;
        p->context = context();
        S->target = target();
        S->phase = 1;
        return;
    }
    if (group == 80 && key == 0xb4) {
        if (v != 2) {
            S->phase = 0;
            if (S->cycle == 1 || S->cycle == 2) S->cycle = 3;
        } else if (S->cycle == 1) {
            S->staged = NOW;
            S->cycle = 2;
        }
    }
    if (S->phase != 1) return;
    if (group == 80 && key == 0xb4) {
        S->staged = NOW;
        S->phase = v == 2 && p->mask && current(p) ? 2 : 0;
        return;
    }
    if (metered(group) && MODE(group) == TTL && key == (p->linear ? 0xe5u : 0xb9u)) {
        unsigned i = group - 10;
        p->value[i] = v;
        p->fec[i] = FEC(group);
        p->mask |= BIT(i);
    }
}
/* The dedicated PE7 interrupt has already woken the board. The original
 * low-level confirmation and assertion of the PC output remain downstream.
 * A manual shutter must not consume a pending TTL conversion. */
unsigned panel_shoe(unsigned digital) {
    unsigned shot = B(P->multi >> 16 | 0x20000000u);
    if (CFG(7) != 1) {
        if (S->ready != READY || digital != 1) return 0;
        /* An ordinary main waits for the camera, even after its reading
         * expires. Keep the short lifetime of a preloaded HSS release. */
        if (S->cycle == 2 && S->draft.sync && NOW - S->staged > 250) S->cycle = 3;
        /* F, O and L accept another PE7 edge even after they clear SHOT.
         * Let the next preflash through. Only camera B3 starts a new main. */
        return S->cycle == 3 && (shot & 15) != 8 ? 2 : 0;
    }
    if (S->ready != READY || (shot & 15) == 8 || (W(0x48001010) & BIT(7))) return 2;
    S->phase = 0;
    if (S->fired_once && NOW - S->fired < 4) return 2;
    if (CFG(5) || context() || (B((P->multi & 65535) | 0x20000000u) & 3) == 2) goto blocked;
    unsigned active = 0;
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i) || MODE(i) == OFF) continue;
        if (MODE(i) != M || !allowed(POWER(i))) goto blocked;
        active = 1;
    }
    if (active) return 1;
blocked:
    notify(MANUAL_ONLY, NONE);
    return 2;
}
static void commit_main(void) {
    if (S->cycle == 2) S->cycle = 3;
    if (S->phase != 2) return;
    S->phase = 0;
    volatile struct Reading *p = &S->draft;
    volatile struct Reading *r = &S->completed;
    if (NOW - S->staged > 250 || !current(p)) return;
    if (!current(r) || r->sync != p->sync) r->mask = 0;
    S->last_target = S->target;
    r->linear = p->linear;
    r->context = p->context;
    r->sync = p->sync;
    r->tcm = p->tcm;
    for (unsigned i = 0; i < P->ttl; ++i) {
        if ((p->mask & BIT(i)) && MODE(10 + i) == TTL && FEC(10 + i) == p->fec[i]) {
            r->value[i] = p->value[i];
            r->fec[i] = p->fec[i];
            r->mask |= BIT(i);
        }
    }
}
void panel_fast(void) {
    /* N and L release a preloaded one-byte FIFO with no D5 serializer. */
    if (S->ready == READY && S->cycle == 2 && CFG(7) != 1) commit_main();
}
void panel_fire(unsigned command, u32 origin) {
    if (CFG(7) == 1 && S->ready == READY) {
        if (command == 9) {
            S->fired_once = 1;
            S->fired = NOW;
        }
        S->phase = 0;
        return;
    }
    if (S->ready != READY) return;
    /* S sends a separate HSS timing command before the camera main. */
    if (command == 0x1a && origin == 0x08005aadu) return;
    /* Only the native hot-shoe paths. USB, TEST and wireless remote
     * triggers can all emit identical D5 bytes. */
    const volatile u32 *sites = (const volatile u32 *)P->shutter;
    unsigned caller = origin - 0x08000005u;
    int match = 0;
    for (unsigned i = 0; i < 5; ++i)
        if (sites[i] && sites[i] == caller) match = 1;
    if (!match || (command != 9 && command != 0x19)) {
        S->phase = 0;
        return;
    }
    commit_main();
}
unsigned panel_value(unsigned group, unsigned key, unsigned v, u32 origin) {
    /* Suppress even the linear header in the default standard mode. */
    if (key >= 0xe0 && key <= 0xe5 && !(flags() & LINEAR)) return 256;
    if (P->muted && (B(P->muted) == 1 || B(P->muted) == 2)) {
        S->phase = 0;
        return v;
    }
    if (key == 0xbc && v != NONE) {
        if (group >= 16 && group != 80) return NONE;
        v = lf_manual(v, maximum(), flags() & OD);
        if (v == NONE && S->ready == READY) notify(BAD_POWER, NONE);
    }
    if (S->ready == READY) sample(group, key, v, origin);
    return v;
}
static int level(const volatile struct Reading *r, int v) {
    if (r->linear || P->brand == 1) return v < 192 ? ((192 - v) * 10 + 4) / 8 : 0;
    if (P->brand == 2) {
        int delta = r->sync ? ((v + 128) & 255) - 68 : v - 58;
        int n = 1206 - delta * 10;
        return n <= 0 ? 0 : (n * 0xaaab) >> 19;
    }
    return 100 + (r->sync ? (int)P->bias_hs : (int)P->bias) - v;
}
void panel_take(unsigned group) {
    volatile struct Reading *r = &S->completed;
    if (S->ready != READY || !metered(group) || !TCM) return;
    unsigned i = group - 10;
    unsigned mask = r->mask;
    r->mask &= ~BIT(i);
    if (!current(r) || !(mask & BIT(i)) || r->fec[i] != FEC(group) || MODE(group) != TTL) {
        notify(RETRY, NONE);
        return;
    }
    int value = level(r, r->value[i]);
    if (value < 0) value = 0;
    if (value > LF_LOWEST) {
        notify(RETRY, NONE);
        return;
    }
    value = lf_manual(value, maximum(), 0);
    if (CFG(4) < 3) {
        unsigned tenths = value;
        unsigned whole = 0;
        while (tenths >= 10) { whole += 10; tenths -= 10; }
        value = whole + (tenths < 2 ? 0 : tenths < 5 ? 3 : tenths < 9 ? 7 : 10);
    }
    POWER(group) = value;
}
