/* iT30 Pro, unmodified TX group layout. The settings header sits above
 * the native carousel. Only tapping the value queues one property for
 * the existing radio poller. Hold the group for TCM and preset actions. */
#include <stdint.h>
#include <stddef.h>
#include "layout.h"
#define STR2(n) #n
#define STR(n) STR2(n)
#define CALL(a, ret, ...) ((ret (*)(__VA_ARGS__))((a) | 1u))
#define B(a) (*(volatile uint8_t *)(a))
#define PTR(a) (*(Obj volatile *)(a))
typedef void *Obj;
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#include "../../shared/touch_steps.h"
#define K_IT30 1
#define COMPACT_TOOLS 1
#define gr_rollover lamp_rollover
#include "../../shared/compact_tools.h"
enum { GROUP, TARGET, LESS, APPLY, MORE, BUTTONS };
enum { POWER, DIM, TEMP, FLASH, MODES };
typedef struct {
    Obj screen, card[BUTTONS];
    unsigned ready;
    u16 on;
    u8 level[9][MODES-1];
    u8 group, target, pending, channel, address, value;
    struct TouchSteps steps;
} State;
#define TOOLS ((volatile struct tools *)0x2001fe20u)
#define S ((volatile State *)0x2001fd40u)
_Static_assert(sizeof(State) <= 96, "outside reserved controls memory");
#include "compact.h"
static const char *const names[] = {"A","B","C","D","E","F","1","2","3"};
static const char *const modes[] = {"LED","DIM","CCT","FLASH"};
static const u8 commands[] = {0xd3,0xd1,0xd8,0xc3};
static const u8 minimum[] = {0,1,18,18}, maximum[] = {1,100,100,100};
#define STEPS (&S->steps)
static unsigned network(void) { return B(K_CHANNEL) | (B(K_ID) << 8); }
static unsigned level(unsigned g, unsigned m) {
    return m ? S->level[g][m-1] : (S->on >> g) & 1;
}
static int current(void) {
    return S->ready == 0x4c4d5031 && B(K_ROLE) == 3 && B(K_PAGE) == 3 && (B(K_SHOE_MODE) & 3) != 2 &&
           !B(K_TRANSITION) && S->screen && PTR(K_MENU_SCREEN) == S->screen &&
           CALL(K_ACTIVE, Obj, Obj)(0) == S->screen;
}
static void style(Obj o, unsigned a, unsigned v) {
    CALL(a, void, Obj, unsigned, unsigned)(o, v, 0);
}
static const u8 width[] = {42, 76, 42, 100, 42};
static void text(unsigned i, const char *s) {
    int pixels = 0;
    for (const char *p = s; *p; ++p)
        pixels += *p == 'I' || *p == '-' ? 7 : *p == 'M' || *p == '%' ? 19 : 14;
    style(S->card[i], K_PAD_LEFT, pixels < width[i] ? (width[i] - pixels) / 2 : 0);
    CALL(K_TEXT, void, Obj, const char *)(S->card[i], s);
}
static void refresh(void) {
    unsigned g = S->group, m = S->target, v = level(g, m);
    if (TOOLS->page) {
        text(GROUP, names[g]);
        text(TARGET, pages[TOOLS->page]);
        text(APPLY, tool_text(TOOLS));
        return;
    }
    if (STEPS->page) {
        char label[9];
        text(GROUP, "P");
        text(TARGET, "STEP");
        text(APPLY, ts_text(STEPS, label));
        return;
    }
    text(GROUP, names[g]);
    text(TARGET, modes[m]);
    if (!m) {
        text(APPLY, v ? "ON" : "OFF");
        return;
    }
    char buf[9], *p = buf + sizeof(buf);
    *--p = 0;
    *--p = m == DIM ? '%' : 'K';
    if (m != DIM) v *= 100;
    do {
        *--p = '0' + v % 10;
        v /= 10;
    } while (v);
    text(APPLY, p);
}
static void click(Obj e) {
    unsigned id = ((unsigned *)e)[3];
    unsigned code = ((u8 *)e)[8] & 127;
    if (id >= BUTTONS || ((Obj *)e)[1] != S->card[id] ||
        (id <= TARGET ? code != 4 && code != 5 : code != 4) || !current()) return;
    unsigned g = S->group, m = S->target;
    volatile struct tools *t = TOOLS;
    if (id == GROUP && code == 5) {
        S->pending = 0;
        ts_close(STEPS);
        t->page = !t->page;
        t->operation = t->confirm = t->result = 0;
        refresh();
        return;
    }
    if (t->page) {
        if (code != 4) return;
        if (tool_select(t, id)) t->result = use_tool(t->page, t->operation, g) ? 1 : 2;
        if (id == GROUP) S->group = (g + 1) % 9;
        refresh();
        return;
    }
    if (STEPS->page || code == 5) {
        if (!independent_lamps()) return;
        S->pending = 0;
        if (id == TARGET || id == GROUP) ts_toggle(STEPS, g < 6 ? g + 10 : g - 5);
        else ts_change(STEPS, (int)id - APPLY, network());
        refresh();
        return;
    }
    if (id == APPLY) {
        if (S->pending || B(K_SHOT) || (B(0x20000079) & 128)) return;
        S->channel = B(K_CHANNEL);
        S->address = B(K_ID);
        S->value = level(g, m);
        S->pending = 1;
        return;
    }
    S->pending = 0;
    if (id == GROUP) S->group = (g + 1) % 9;
    else if (id == TARGET) S->target = (m + 1) % (independent_lamps() ? MODES : FLASH);
    else {
        int n = (int)level(g, m) + (id == MORE ? 1 : -1);
        if (m) S->level[g][m-1] = n < minimum[m] ? minimum[m] : n > maximum[m] ? maximum[m] : n;
        else if (n > 0) S->on |= 1u << g;
        else S->on &= ~(1u << g);
    }
    refresh();
}
__attribute__((used, noinline)) static void mount(void) {
    for (unsigned i = 0; i < sizeof(State); ++i) B((unsigned)S + i) = 0;
    *TOOLS = (struct tools){0};
    Obj screen = PTR(K_MENU_SCREEN);
    if (!screen || B(K_ROLE) != 3 || (B(K_SHOE_MODE) & 3) == 2) return;
    for (unsigned g = 0; g < 9; ++g) {
        S->level[g][DIM-1] = 50;
        S->level[g][TEMP-1] = 42;
        S->level[g][FLASH-1] = 56;
    }
    /* The drawer owns rows 0..23 on all six boards. Move the menu
     * as one object to keep the native wheel and hit rectangles aligned. */
    if (!PTR(K_MENU_CONT)) return;
    CALL(K_ALIGN, void, Obj, int, int, int)(PTR(K_MENU_CONT), 1, 0, 22);
    for (unsigned i = 0, x = 3; i < BUTTONS; ++i) {
        Obj o = CALL(K_LABEL, Obj, Obj)(screen);
        if (!o) return;
        S->card[i] = o;
        CALL(K_CLEAR_FLAG, void, Obj, unsigned)(o, 0x10 | 0x4000 | 0x8000);
        CALL(K_ADD_FLAG, void, Obj, unsigned)(o, 2 | 0x400);
        style(o, K_OPACITY, 255);
        style(o, K_BG, CALL(K_COLOR, unsigned, unsigned)(i == APPLY ? 0x116c63 : 0x243247));
        style(o, K_FG, 0xffff);
        style(o, K_RADIUS, 7);
        style(o, K_FONT, K_NORMAL);
        style(o, K_PAD_TOP, 3);
        CALL(K_SIZE, void, Obj, unsigned, unsigned)(o, width[i], 31);
        CALL(K_ALIGN, void, Obj, int, int, int)(o, 1, x, 25);
        CALL(K_LISTEN, void, Obj, void (*)(Obj), unsigned, unsigned)(o, click, i <= TARGET ? 0 : 4, i);
        x += width[i] + 3;
    }
    text(LESS, "-"); text(MORE, "+");
    refresh();
    S->screen = screen;
    S->ready = 0x4c4d5031;
}
__attribute__((naked)) void lamp_header(void) {
    __asm__ volatile("push {r4,lr}\n ldr r3,=0x51ab0001\n blx r3\n bl mount\n pop {r4,pc}\n .ltorg");
}
__attribute__((used, noinline)) static void dispatch(void) {
    unsigned dest, command, value;
    if (!S->pending && !STEPS->seq.count) return;
    unsigned ready = current() && !B(K_SHOT) && !(B(0x20000079) & 128);
    if (STEPS->seq.count) {
        volatile struct LampCue *p = ts_poll(STEPS, network(), ready);
        if (!p) return;
        dest = p->group;
        command = p->key;
        value = p->value;
    } else {
        S->pending = 0;
        if (!ready || S->channel != B(K_CHANNEL) || S->address != B(K_ID)) return;
        unsigned m = S->target, g = S->group;
        if (g >= 9 || m >= MODES || S->value < minimum[m] || S->value > maximum[m]) return;
        dest = g < 6 ? g + 10 : g - 5;
        command = commands[m];
        value = S->value;
    }
    /* Decoded at build time: paged send_prop accepts a direct address;
     * in the fixed layout the native emitter adds the mount's A offset. */
    unsigned banked;
    __asm__ volatile("ldr %0,=0x51ab0003" : "=r"(banked));
    if (banked) dest |= 0x80;
    else dest -= 10 - FIRST;
    CALL(K_SEND, void, unsigned, unsigned, unsigned)(dest, command, value);
}
__attribute__((naked)) void lamp_tail(void) {
    __asm__ volatile("bl dispatch\n pop.w {r4-r10,pc}");
}
