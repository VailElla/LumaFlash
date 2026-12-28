/* X3 Pro. Board addresses are provided by the checked adapter. The
 * manufacturer control flow still owns camera and radio I/O. */
#include <stdint.h>
#include <stddef.h>
#include "../../shared/x3_round.h"
#include "../../shared/manual_power.h"
#include "../../shared/x3_updates.h"
#define UPDATES ((volatile uint32_t *)0x20182838u)
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define PTR(a) (*(void **)(a))
#define FN(p, result, ...) ((result (*)(__VA_ARGS__))((p) | 1u))
#define BIT(i) (1u << (i))

typedef struct {
    u32 draw, step_click, step_drag, hal, text, invalidate, config, groups;
    u32 unpack, factory, power, all, set, tx4, queue, packet, busy, fast;
    u32 short_tx, receiver, tcm, conv, hss, protocol, limit, boost, ttl;
    u32 ticks, modal, drawer, saved_flags, preset;
} Board;
#define P ((const Board *)0x081e2000u)
#ifdef X3PRO_LEGACY_TTL
static const struct { u32 stamp, step_tick, main_tick, push; } *const TTL_UI = (const void *)0x081e2090u;
#endif
_Static_assert(sizeof(Board) == 128, "adapter mismatch");

typedef struct {
    u8 mode, power, fec, flags, lamp, follow, zoom, automatic, cct, flash;
} Group;
typedef struct {
    u8 values[5], fec[5], mask, profile, linear, hss, sync;
} Reading;
typedef struct {
    u32 magic, staged, expires;
    u16 padding; /* keep shutter and meter offsets */
    u8 touch, phase, message, reserved;
    s16 x,y;
    Reading draft, complete;
    u16 draft_id, complete_id;
    u8 setting[5];
    X3Curtain curtain;
} Runtime;
#define S ((volatile Runtime *)0x20183100u)
_Static_assert(sizeof(Runtime) <= 160 && offsetof(Runtime, phase) == 15 && sizeof(Group) == 10, "RAM");
#define MAGIC 0x33504f57u
#define GROUP(i) (((volatile Group *)P->groups) + (i))
#define CONFIG(i) B(P->config + (i))
#define TCM B(P->tcm + 3)
#define TICKS W(P->ticks)
#define LOW B(P->saved_flags)
#define OVER B(P->saved_flags + 1)
#define SAVE B(0x2000067du)
#define ON_LOW 0x96
#define ON_OVER 0x4b
#define OFF_LOW 0x69
#define OFF_OVER 0xb4
#define BOOST 254u
#define NONE 255u

enum { MANUAL, TTL, MULTI };
enum { NO_NOTE, RETRY, INVALID, EMPTY };
static unsigned enter(void) {
    u32 before;
    __asm__ volatile ("mrs %0,primask\n cpsid i" : "=r"(before) :: "memory");
    return before;
}
static void leave(u32 before) {
    __asm__ volatile ("msr primask,%0" :: "r"(before) : "memory");
}
static void clear(volatile void *target, unsigned n) {
    volatile u8 *data = target;
    while (n--) *data++ = 0;
}
static void initialize(void) {
    clear(S,sizeof(*S));
    S->magic = MAGIC;
}
static void start(void) {
    if (S->magic != MAGIC) initialize();
}
static void reset_measurements(void) {
    S->phase = S->draft.mask = S->complete.mask = 0;
}
static void note(unsigned message) {
    S->message = message;
    S->expires = TICKS + 1500;
}
static unsigned low(void) { return P->limit > 90 && LOW == ON_LOW; }
static unsigned linked(void) { return OVER==0x77 || OVER==0x88; }
static unsigned has_link(void) { return W(0x081cf83cu)==0x4b4e494cu; }
static unsigned boost(void) { return P->boost && (OVER == ON_OVER || OVER==0x77); }
static unsigned linear(void) { return P->protocol && B(P->protocol) == 1; }
static unsigned cap(void) {
    unsigned limit = P->limit;
    if (!low() && limit > 90) limit = 90;
    unsigned v = CONFIG(1);
    if (v < 70 || v > 130 || v % 10) v = 80;
    return v < limit ? v : limit;
}
static int allowed(unsigned power) {
    return lf_in_range(power, cap(), boost());
}
static unsigned nearest(unsigned value) {
    unsigned rest = value % 10;
    return value - rest + (rest < 2 ? 0 : rest < 5 ? 3 : rest < 9 ? 7 : 10);
}
static void guard(unsigned i) {
    volatile Group *g = GROUP(i);
    if (!(g->flags & 0x80) || g->mode != MANUAL) return;
    unsigned value = lf_manual(g->power, cap(), boost());
    if (value == NONE) g->flags &= ~0x40;
    else g->power = value;
}
static void guard_all(int step) {
    unsigned changed = 0;
    for (unsigned i = 0; i < 16; ++i) {
        volatile Group *g = GROUP(i);
        unsigned before = g->power, active = (g->flags & 0xc0) == 0xc0;
        if (step && (g->flags & 0x80) && g->mode == MANUAL && !CONFIG(2) &&
            g->power != BOOST && allowed(g->power))
            g->power = nearest(g->power);
        guard(i);
        if (active && (before != g->power || !(g->flags & 0x40))) changed |= BIT(i);
    }
    x3_changed(UPDATES, changed);
}
void panel_reconcile(void) {
    /* Quantize only on a STEP edit. Never round the special OD byte. */
    start();
    unsigned irq = enter();
    guard_all(1);
    leave(irq);
}
static void save_choices(void) {
    if (LOW != ON_LOW) LOW = OFF_LOW;
    if (OVER!=ON_OVER && !linked()) OVER=OFF_OVER;
    SAVE = 1;
}
void panel_boot(void) {
    FN(P->unpack, void, void)();
    initialize();
    B(0x201831a0u) = 0;
    clear((volatile void *)0x20183500u,32);
    if (LOW != ON_LOW) LOW = OFF_LOW;
    if (OVER!=ON_OVER && !linked()) OVER=OFF_OVER;
    guard_all(0);
    *UPDATES = 0;
#ifdef X3PRO_LEGACY_TTL
    if (B(P->protocol)>1) B(P->protocol)=0;
#endif
}
void panel_reset(void) {
    FN(P->factory, void, void)();
    initialize();
    B(0x201831a0u) = 0;
    clear((volatile void *)0x20183500u,32);
    LOW = OFF_LOW;
    OVER = OFF_OVER;
    B(P->saved_flags-1) = 0;
#ifdef X3PRO_LEGACY_TTL
    S->reserved=1; /* synchronize standard protocol on the next display tick */
#endif
    *UPDATES = 0;
    save_choices();
}
#ifdef X3PRO_LEGACY_TTL
static void request(u8 *view);
static int sync_protocol(void) {
    if (S->magic != MAGIC || S->phase || !S->reserved || S->reserved > 2) return 0;
    unsigned selected = S->reserved - 1;
    S->reserved = 0;
    B(P->protocol) = selected;
    reset_measurements();
    SAVE = 1;
    FN(TTL_UI->push,void,void)();
    return 1;
}
void panel_step_tick(u8 *view) {
    if (sync_protocol()) request(view);
    FN(TTL_UI->step_tick,void,u8 *)(view);
}
void panel_main_tick(u8 *view) {
    sync_protocol();
    FN(TTL_UI->main_tick,void,u8 *)(view);
}
#endif
void panel_toggle(unsigned button) {
#ifdef X3PRO_LEGACY_TTL
    if (button==4) {
        start();
        unsigned wanted = S->reserved ? S->reserved - 1 : (B(P->protocol)==1);
        S->reserved = 2 - wanted;
        return;
    }
#endif
    if (button==3 && has_link()) {
        OVER=(OVER==ON_OVER || OVER==0x77 ? ON_OVER : OFF_OVER) ^ (linked()?0:0x3c);
        SAVE=1;
        FN(0x081cf800u,void,void)();
        return;
    }
    start();
    if ((button == 1 && P->limit > 90) || (button == 2 && P->boost)) {
        unsigned irq = enter();
        if (button == 1) LOW = low() ? OFF_LOW : ON_LOW;
        else OVER = (boost() ? OFF_OVER : ON_OVER) ^ (linked()?0x3c:0);
        reset_measurements();
        guard_all(0);
        save_choices();
        leave(irq);
    }
}

void panel_adjust(unsigned i, int delta) {
    if (i >= 16 || !delta) return;
    start();
    volatile Group *g = GROUP(i);
    unsigned v = g->power;
    if (!allowed(v)) {
        if (v == BOOST && delta < 0) g->power = 0;
        else if (v < BOOST && delta > 0) g->power = cap();
    } else if (!(!v && delta > 0 && !boost()) && !(v == cap() && delta < 0)) {
        FN(P->power, void, unsigned, int)(i, delta);
        if (!allowed(g->power)) g->power = delta < 0 ? cap() : v;
    }
    guard(i);
}

void panel_all(int delta) {
    if (!delta) return;
    for (unsigned i=0; i<16; ++i) {
        const volatile Group *g = GROUP(i);
        if ((g->flags & 0xc0) != 0xc0 || g->mode != MANUAL) continue;
        unsigned v = g->power;
        if (!allowed(v) || (delta > 0 && v == (boost() ? BOOST : 0)) ||
            (delta < 0 && v == cap())) return;
    }
    FN(P->all, void, int)(delta);
}

void panel_set(u32 model, unsigned group, unsigned key, unsigned value) {
    if (group >= 16) return;
    start();
    if (key == 1 && !allowed(value)) {
        note(INVALID);
        return;
    }
    FN(P->set, void, u32, unsigned, unsigned, unsigned)(model,group,key,value);
    guard(group);
}

static unsigned limit_packet(unsigned key, unsigned value) {
    if (key != 0xbc || value == NONE) return value;
    unsigned next = lf_manual(value, cap(), boost());
    if (next == NONE) {
        start();
        note(INVALID);
    }
    return next;
}
u32 panel_queue(unsigned cmd, unsigned group, unsigned key, unsigned value) {
    if (cmd == 0xa9) value = limit_packet(key,value);
    return FN(P->queue,u32,unsigned,unsigned,unsigned,unsigned)(cmd,group,key,value);
}

static u16 identity(void) {
    return CONFIG(36) | (CONFIG(37) << 8);
}
static int current(const volatile Reading *r) {
    return S->draft_id == identity() && r->profile && r->profile == TCM && r->linear == linear() &&
           r->sync == B(P->tcm) && r->hss == !!B(P->hss);
}
static int eligible(unsigned i) {
    const volatile Group *g = GROUP(i);
    return i < P->ttl && g->mode == TTL && (g->flags & 0xc0) == 0xc0;
}
static void observe(unsigned group, unsigned key, unsigned value, u32 from) {
    int lin = from >= 0x081e8000 && from < 0x081ec000;
    if (!lin && (from < P->receiver || from >= P->receiver + 0xc00)) return;
    /* Camera-only marker for the interrupt dispatcher. This also runs
     * in M mode and with conversion disabled. */
    x3_marker((volatile u8 *)0x201831a1u, group, key, value);
    start();
    x3_curtain(&S->curtain, group, key, value, lin);
    volatile Reading *r = &S->draft;
    if (group == 80 && key == 0xb3) {
        r->mask = S->phase = 0;
        S->draft_id = identity();
        if (value > 1 || !TCM || (unsigned)lin != linear()) return;
        r->profile = TCM;
        r->sync = B(P->tcm);
        r->linear = lin;
        r->hss = value;
        S->phase = 1;
        return;
    }
    if (S->phase != 1 || lin != r->linear) return;
    if (group == 80 && key == 0xb4) {
        S->staged = TICKS;
        S->phase = value == 2 && r->mask ? 2 : 0;
        return;
    }
    if (group < 10 || group >= 10 + P->ttl || key != (lin ? 0xe5u : 0xb9u)) return;
    unsigned i = group-10;
    if (eligible(i)) {
        r->values[i] = value;
        r->fec[i] = GROUP(i)->fec;
        r->mask |= BIT(i);
    }
}
u32 panel_transmit(u32 a,u32 b,u32 c,u32 d) {
    /* Capture the last command on the actual TX path. A muted frame
     * never reaches this routine. Preserve all four original arguments. */
    u32 caller = (u32)__builtin_return_address(0);
    volatile u8 *buf = (volatile u8 *)P->packet;
    u8 cmd = buf[0], group = buf[1], key = buf[2], value = buf[3];
    if (cmd == 0xa9) {
        unsigned next = limit_packet(key,value);
        if (next != value) buf[3] = value = next;
    }
    u32 result = FN(P->tx4,u32,u32,u32,u32,u32)(a,b,c,d);
    if (cmd == 0xa9) {
        if (key == 0xbc && group < 16) {
            unsigned i = (group + 6) & 15;
            volatile Group *g = GROUP(i);
            if (value == ((g->flags & 0x40) ? g->power : NONE)) x3_sent(UPDATES, i);
        }
        observe(group,key,value,caller);
    }
    return result;
}

static void done(void) {
    if (S->magic != MAGIC || S->phase != 2) return;
    S->phase = 0;
    const volatile Reading *a = &S->draft;
    volatile Reading *b = &S->complete;
    if (!current(a) || !x3_current(&S->curtain, TICKS-S->staged)) return;
    for (unsigned i=0; i<P->ttl; ++i)
        if ((a->mask & BIT(i)) && eligible(i) && a->fec[i] == GROUP(i)->fec) {
            if (x3_curtain_changed(&S->curtain) ||
                S->complete_id != S->draft_id || b->profile != a->profile) b->mask = 0;
            S->complete_id = S->draft_id;
            b->profile = a->profile;
            S->setting[i] = a->sync;
            b->linear = (b->linear & ~BIT(i)) | (a->linear << i);
            b->hss = (b->hss & ~BIT(i)) | (a->hss << i);
            b->values[i] = a->values[i];
            b->fec[i] = a->fec[i];
            b->mask |= BIT(i);
        }
}
void panel_fire(unsigned command) {
    int busy = B(P->busy);
    FN(P->short_tx,void,unsigned)(command);
    if (!busy && command == 0x19) done();
    else S->phase = 0;
}
void panel_fast(unsigned a, unsigned b) {
    FN(P->fast,void,unsigned,unsigned)(a,b);
    done();
}
void panel_take(unsigned i) {
    /* Entered from MODE after the group byte has switched to M. */
    if (i >= P->ttl) return;
    start();
    volatile Reading *r = &S->complete;
    volatile Group *g = GROUP(i);
    unsigned mask = r->mask;
    r->mask &= ~BIT(i);
    if (TCM) {
        if ((mask & BIT(i)) && S->complete_id == identity() && r->profile == TCM &&
            S->setting[i] == B(P->tcm) && ((r->linear >> i) & 1u) == linear() &&
            ((r->hss >> i) & 1u) == !!B(P->hss) &&
            (g->flags & 0xc0) == 0xc0 && r->fec[i] == g->fec) {
            /* The standard calibration reads the menu sync byte. Use
             * the completed shot's B3, even for camera-selected HSS.
             * Conversion is a pure native lookup with no I/O. */
            unsigned irq = enter();
            unsigned saved = B(P->tcm);
            B(P->tcm) = (r->hss >> i) & 1u;
            unsigned v = FN(P->conv,unsigned,unsigned,unsigned)(r->values[i],i);
            B(P->tcm) = saved;
            leave(irq);
            if (v <= LF_LOWEST) g->power = lf_manual(v, cap(), 0);
            else note(INVALID);
        } else note(RETRY);
    }
    guard(i);
}

#include "screen.h"

/* Freestanding aggregate initialization for the native text style. */
void *memset(void *ptr, int value, size_t n) {
    volatile u8 *data = ptr;
    while (n--) *data++ = value;
    return ptr;
}
