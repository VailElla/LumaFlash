/* Mixed group list with independent LED slots L1..L6. No group, preset, master or RF writes.
 * Only the GUI thread edits snapshots. Encoder callbacks post detents. */
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define PTR(a) (*(void **)(a))
#define FN(p, result, ...) ((result (*)(__VA_ARGS__))((p) | 1u))
typedef struct {
    u32 draw, hal, text, invalidate, modal, drawer, click, drag, setup, tick, shift;
    u32 grid_draw, grid_setup, grid_click, grid_drag;
} Profile;
#define P ((const Profile *)0x081d4000u)
#define SCREEN_MULTIPLE_FONTS
#include "../scenes/screen.h"

enum { CLOSED, DETAIL };
enum { NONE, BACK, BIND, POWER, MINUS, PLUS, DIM, MODE, CCT, HUE, SAT, CANCEL };
enum { SLOTS = 6, ROW = 115, TILE = 155, RAIL_WIDTH = 400 };
typedef struct {
    u8 power, dim, cct, mode;
    u16 hue;
    u8 sat, changed;
} Light;
typedef struct {
    volatile u8 page;
    u8 bound, slot;
    volatile u8 key;
    u8 row, axis, moved;
    s16 x, origin;
    volatile s16 steps;
    volatile u8 press;
    u32 epoch;
    volatile u32 dial_epoch;
    Event down;
} Ui;
_Static_assert(sizeof(Light) == 8 && sizeof(Ui) <= 64, "Panel mailbox layout");
#define L ((volatile Light *)0x20180400u)
#define PENDING (*(volatile u16 *)0x20180440u)
#define EPOCH (*(volatile u32 *)0x20180444u)
#define S ((Ui *)0x2018044cu)
#define FOCUS B(0x20000faeu + P->shift)
#define MENU_FOCUS 18
#define LOCK B(0x2000113au + P->shift)
#define PAGE B(0x20000087u)
#define BIT(i) (1u << (i))
#define DARK 0x1082
#define CARD 0x2104
#define ACTIVE 0x11e5

static u32 enter(void) {
    u32 n;
    __asm volatile("mrs %0, primask\ncpsid i" : "=r"(n)::"memory");
    return n;
}
static void leave(u32 n) {
    __asm volatile("msr primask,%0" ::"r"(n) : "memory");
}
static int available(u8 *v) {
    return !PAGE && !LOCK && FOCUS != MENU_FOCUS && !v[P->modal] && *(s16 *)(v + P->drawer) <= -640 &&
           *(u32 *)(v + 0x7394) == (FOCUS ? 0u : 480u) && !*(u16 *)(0x20000faau + P->shift);
}
static void repaint(u8 *v, int y, int height) {
    Rect r = {0, y, 480, height};
    FN(P->invalidate + 0xa4, void, u8 *, Rect *)(v + 4, &r);
}

static int limit(int axis) {
    return axis == HUE ? 359 : 100;
}
static int low(int axis) {
    return axis == CCT ? 18 : 0;
}
static int value(const volatile Light *l, int axis) {
    return axis == HUE ? l->hue : axis == SAT ? l->sat : axis == CCT ? l->cct : l->dim;
}
static void change(unsigned i, int key, int val, u32 epoch) {
    if (i >= SLOTS || !(S->bound & BIT(i)))
        return;
    volatile Light *l = L + i;
    u32 irq = enter();
    if (epoch == EPOCH) {
        unsigned changed = 0;
        if (key == POWER) {
            if (!l->dim) {
                l->dim = 1;
                changed = 2;
            }
            l->power ^= 1;
            changed |= 1;
        } else if (key == MODE) {
            l->mode = 3 - l->mode;
            changed = 8;
        } else {
            val = min(limit(key), max(low(key), val));
            if (key == DIM) {
                if (l->power != (val != 0)) {
                    l->power = val != 0;
                    changed = 1;
                }
                if (l->dim != val) {
                    l->dim = val;
                    changed |= 2;
                }
            } else if (val != value(l, key)) {
                if (key == CCT) {
                    l->cct = val;
                    changed = 4;
                }
                if (key == HUE) {
                    l->hue = val;
                    changed = 16;
                }
                if (key == SAT) {
                    l->sat = val;
                    changed = 32;
                }
            }
        }
        if (changed && (B(0x20180004u) & 4)) {
            l->changed = changed | ((PENDING & BIT(i)) ? l->changed : 0);
            PENDING |= BIT(i);
        }
    }
    leave(irq);
}

/* ScrollableContainer moves each child. Anchor paint and hit testing to the
 * same native children, including during kinetic scrolling and overscroll. */
#define Y(v, offset) (*(s16 *)((v) + (offset) + 6))
enum { GRID_SCROLL = 0x98, GRID_END = 0x4094, GRID_TOP = 0x40c0,
       LIST_SCROLL = 0x10c, LIST_END = 0x6c74, ADD_GROUP = 0x6ca0 };

static int near(int delta) {
    return delta > -12 && delta < 12;
}
static int count(void) {
    int n = 0;
    for (unsigned i = 0; i < SLOTS; i++)
        n += !!(S->bound & BIT(i));
    return n;
}
static void close_panel(void) {
    u32 irq = enter();
    S->page = CLOSED;
    S->key = S->press = S->steps = 0;
    leave(irq);
}
void light_setup(u8 *v) {
    close_panel();
    FN(P->setup, void, u8 *)(v);
    int extra = count() * ROW;
    Y(v, ADD_GROUP) += extra;
    Y(v, LIST_END) += extra;
}

void light_grid_setup(u8 *v) {
    close_panel();
    FN(P->grid_setup, void, u8 *)(v);
    /* Keep all 16 flash tiles and the colour wheel at stock coordinates.
     * Only move the two bilingual notes, warning icon and trailing spacer. */
    static const u16 footer[] = {0x3f48, 0x3f90, 0x3fd8, 0x4020, 0x4068, GRID_END};
    for (unsigned i = 0; i < sizeof(footer) / sizeof(*footer); i++)
        Y(v, footer[i]) += 2 * TILE;
}
static Rect tile(u8 *v, int i) {
    static const u16 columns[] = {15, 169, 322};
    return (Rect){columns[i % 3], Y(v, GRID_SCROLL) + Y(v, GRID_TOP) + 950 + i / 3 * TILE, 143, 143};
}
static int grid_hit(u8 *v, int x, int y) {
    if (y >= Y(v, GRID_SCROLL) && !LOCK)
        for (int i = 0; i < SLOTS; i++) {
            Rect r = tile(v, i);
            if (x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h)
                return i;
        }
    return -1;
}
void light_grid_click(u8 *v, const Event *e) {
    int i = grid_hit(v, e->x, e->y);
    if (!e->kind && i >= 0) {
        S->key = BIND;
        S->row = i;
        S->down = *e;
        return;
    }
    if (S->key == BIND) {
        S->key = NONE;
        if (e->kind == 1 && i == S->row && near(e->x - S->down.x) && near(e->y - S->down.y)) {
            u32 irq = enter();
            S->bound ^= BIT(i);
            PENDING &= ~BIT(i);
            L[i] = (Light){.cct = 56, .mode = 1, .sat = 100};
            ++EPOCH;
            leave(irq);
            repaint(v, 10, 630);
        }
        return;
    }
    FN(P->grid_click, void, u8 *, const Event *)(v, e);
}
void light_grid_drag(u8 *v, const Event *e) {
    if (S->key == BIND) {
        if (near(e->x2 - S->down.x) && near(e->y2 - S->down.y))
            return;
        S->key = NONE;
        FN(P->grid_click, void, u8 *, const Event *)(v, &S->down);
    }
    FN(P->grid_drag, void, u8 *, const Event *)(v, e);
}
static int list_y(u8 *v) {
    return Y(v, LIST_SCROLL) + Y(v, ADD_GROUP) - count() * ROW;
}
static int hit(u8 *v, int x, int y, u8 *row) {
    *row = S->slot;
    if (!S->page) {
        if (FOCUS || x < 10 || x >= 470 || y < 52 || y >= 517)
            return NONE;
        int dy = y - list_y(v);
        for (int i = 0; i < SLOTS; i++)
            if (S->bound & BIT(i)) {
                if (dy >= 0 && dy < 105) {
                    *row = i;
                    return x < 74 ? POWER : x < 140 ? MINUS : x >= 390 ? PLUS : DIM;
                }
                dy -= ROW;
            }
        return NONE;
    }
    if (x < 10 || x >= 470)
        return CANCEL;
    if (y >= 549 && y < 629)
        return x < 225 ? BACK : x > 255 ? MODE : CANCEL;
    if (y >= 57 && y < 129 && x >= 330)
        return POWER;
    if (y >= 141 && y < 272)
        return DIM;
    if (y >= 286 && y < 407)
        return L[S->slot].mode == 1 ? CCT : HUE;
    if (y >= 420 && y < 538 && L[S->slot].mode == 2)
        return SAT;
    return CANCEL;
}
static int slider(int key) {
    return key == DIM || key == CCT || key == HUE || key == SAT;
}
static void tap(int key, unsigned row) {
    if (key == BACK)
        close_panel();
    else if (key == DIM && !S->page) {
        S->slot = row;
        S->axis = DIM;
        S->page = DETAIL;
    } else if (slider(key))
        S->axis = key;
    else if (key == MINUS || key == PLUS)
        change(row, DIM, L[row].dim + (key == PLUS ? 1 : -1), S->epoch);
    else if (key == POWER || key == MODE) {
        change(row, key, 0, S->epoch);
        if (key == MODE)
            S->axis = L[row].mode == 1 ? CCT : HUE;
    }
}
void light_click(u8 *v, const Event *e) {
    if (!e->kind) {
        if (!available(v))
            close_panel();
        else {
            S->key = hit(v, e->x, e->y, &S->row);
            if (S->key) {
                S->down = *e;
                S->x = e->x;
                S->moved = 0;
                S->epoch = EPOCH;
                int k = S->page ? S->key : DIM;
                if (slider(k)) {
                    S->origin = (value(L + S->row, k) - low(k)) * RAIL_WIDTH / (limit(k) - low(k));
                    S->axis = k;
                }
                return;
            }
        }
    } else if (S->key) {
        u8 row;
        if (e->kind == 1 && !S->moved && available(v) && S->epoch == EPOCH &&
            near(e->x - S->down.x) && near(e->y - S->down.y) &&
            hit(v, e->x, e->y, &row) == S->key && row == S->row)
            tap(S->key, row);
        S->key = NONE;
        repaint(v, 50, 590);
        return;
    }
    if (!S->page)
        FN(P->click, void, u8 *, const Event *)(v, e);
}
void light_drag(u8 *v, const Event *e) {
    int dx = e->x2 - S->x, dy = e->y2 - S->down.y;
    if (S->key && (S->key == CANCEL || !available(v) || S->epoch != EPOCH)) {
        S->key = CANCEL;
        return;
    }
    if (S->key && !S->page && !S->moved && max(dy, -dy) > max(dx, -dx)) {
        if (near(dy))
            return;
        /* Vertical swipes belong to the same native scroll container. */
        S->key = NONE;
        FN(P->click, void, u8 *, const Event *)(v, &S->down);
    }
    if (!S->key && !S->page) {
        FN(P->drag, void, u8 *, const Event *)(v, e);
        return;
    }
    int k = S->page ? S->key : DIM;
    if (!S->moved) {
        if (S->page && !near(dy)) {
            S->key = CANCEL;
            return;
        }
        if (dx < 4 && dx > -4)
            return;
        S->moved = 1;
    }
    if (!slider(k))
        return;
    int w = RAIL_WIDTH, pos = min(w, max(0, S->origin + dx));
    if (pos != S->origin + dx) {
        S->origin = pos;
        S->x = e->x2;
    }
    change(S->row, k, low(k) + (pos * (limit(k) - low(k)) + w / 2) / w, S->epoch);
    if (!S->page) {
        int start = list_y(v), y = start + (S->down.y - start) / ROW * ROW;
        repaint(v, max(52, y), min(517, y + 105) - max(52, y));
    } else
        repaint(v, 141, 397);
}

/* Do not let the physical dial edit a hidden flash group. Defer GUI work
 * to handleTickEvent. A detent changes the last touched detail rail. */
int light_wheel(int button) {
    if (PAGE || FOCUS == MENU_FOCUS || !S->page)
        return 0;
    if (!LOCK && !S->key && S->page == DETAIL) {
        if (S->dial_epoch != EPOCH) {
            S->press = S->steps = 0;
            S->dial_epoch = EPOCH;
        }
        if (button == 1)
            S->press = 1;
        else
            S->steps = max(-360, min(360, S->steps + 1 - button));
    }
    return 1;
}
void light_tick(u8 *v) {
    FN(P->tick, void, u8 *)(v);
    if (!S->page && (!S->key || S->key == CANCEL))
        return;
    /* PA6 opens the native drawer without a screen setup. Hand input
     * back with the pixels. Consume the end of any existing LED drag. */
    if (!available(v)) {
        int captured = S->key;
        close_panel();
        if (captured) S->key = CANCEL;
        repaint(v, 50, 590);
        return;
    }
    u32 irq = enter(), epoch = EPOCH;
    int n = S->steps, press = S->press;
    S->press = S->steps = 0;
    leave(irq);
    if (S->key || S->page != DETAIL || epoch != S->dial_epoch || (!n && !press))
        return;
    int axis = S->axis;
    if (n)
        change(S->slot, axis, value(L + S->slot, axis) + n, epoch);
    if (press)
        S->axis = axis == DIM ? (L[S->slot].mode == 1 ? CCT : HUE) : axis == HUE ? SAT : DIM;
    repaint(v, 57, 481);
}

static const u16 *slot_name(int i) {
    static const u16 names[SLOTS][3] = {u"L1", u"L2", u"L3", u"L4", u"L5", u"L6"};
    return names[i];
}
static void button(const Rect *clip, Rect r, const u16 *name, int on) {
    rect(clip, r, on ? ACTIVE : CARD);
    text(clip, r.x + r.w / 2, r.y + r.h / 2, r.w, WHITE, name);
}
static void rail(const Rect *clip, int x, int y, int w, const volatile Light *l, int axis) {
    int n = value(l, axis), p = (n - low(axis)) * w / (limit(axis) - low(axis));
    u16 buf[12], *end = buf + 6, *at = end;
    if (axis == CCT)
        n *= 100;
    do {
        *--at = '0' + n % 10;
        n /= 10;
    } while (n);
    if (axis != HUE)
        *end++ = axis == CCT ? 'K' : '%';
    *end = 0;
    text(clip, x + w / 2, y - 31, 180, WHITE, at);
    rect(clip, (Rect){x - 5, y, w + 10, 10}, 0x4208);
    if (axis == HUE || axis == CCT) {
        static const u16 rgb[] = {0xf800, 0xffe0, 0x07e0, 0x07ff, 0x001f, 0xf81f, 0xf800};
        static const u16 temp[] = {0xfc83, 0xffff, 0x551f};
        const u16 *stops = axis == HUE ? rgb : temp;
        int bands = axis == HUE ? 6 : 2;
        if (clip->y < y + 9 && clip->y + clip->h > y) {
            void *hal = PTR(P->hal);
            const u32 *vt = PTR(hal);
            u16 *pixels = FN(vt[10], u16 *, void *)(hal);
            if (pixels)
                for (int j = max(x, clip->x); j < min(x + w, clip->x + clip->w); j++) {
                    int t = (j - x) * bands * 32 / w;
                    u32 a = stops[t / 32], b = stops[t / 32 + 1];
                    a = (a | (a << 16)) & 0x07e0f81f;
                    b = (b | (b << 16)) & 0x07e0f81f;
                    u32 v = (a + (((b - a) * (t % 32)) >> 5)) & 0x07e0f81f;
                    for (int k = max(y + 1, clip->y); k < min(y + 9, clip->y + clip->h); k++)
                        pixels[480 * k + j] = v | (v >> 16);
                }
            FN(vt[11], void, void *)(hal);
        }
    } else
        rect(clip, (Rect){x - 5, y, p + 10, 10}, 0xffff);
    rect(clip, (Rect){x + p - 10, y - 5, 20, 20}, 0xffff);
}
static void detail(const Rect *clip, int y, int h, int axis, const u16 *name) {
    rect(clip, (Rect){10, y, 460, h}, CARD);
    text(clip, 82, y + 38, 132, S->axis == axis ? GREEN : GREY, name);
    rail(clip, 40, y + h - 32, RAIL_WIDTH, L + S->slot, axis);
}
static Rect viewport(const Rect *clip, int top, int bottom) {
    int y = max(clip->y, top);
    return (Rect){clip->x, y, clip->w, max(0, min(clip->y + clip->h, bottom) - y)};
}
void light_grid_draw(u8 *v, const Rect *clip) {
    FN(P->grid_draw, void, u8 *, const Rect *)(v, clip);
    Rect area = viewport(clip, Y(v, GRID_SCROLL), 640);
    for (int i = 0; i < SLOTS; i++) {
        Rect r = tile(v, i);
        int on = S->bound & BIT(i);
        rect(&area, r, CARD);
        text_font(&area, r.x + 71, r.y + 73, 140, on ? WHITE : 0xff707070, slot_name(i), 16);
        text(&area, r.x + 71, r.y + 24, 120, on ? GREEN : GREY, u"LED");
        rect(&area, (Rect){r.x + 46, r.y + 110, 52, 10}, on ? 0x578f : 0);
    }
}
static void list(u8 *v, const Rect *clip) {
    if (FOCUS || !S->bound)
        return;
    Rect area = viewport(clip, 52, 517);
    int y = list_y(v);
    for (int i = 0; i < SLOTS; i++) {
        if (!(S->bound & BIT(i)))
            continue;
        const volatile Light *l = L + i;
        int dim = l->dim;
        u16 buf[5] = {0, 0, '0' + dim % 10, '%', 0};
        if (dim >= 10)
            buf[1] = '0' + dim / 10 % 10;
        if (dim == 100)
            buf[0] = '1';
        rect(&area, (Rect){10, y, 460, 105}, CARD);
        rect(&area, (Rect){10, y, 64, 105}, l->power ? ACTIVE : 0x2945);
        text_font(&area, 42, y + 47, 64, WHITE, slot_name(i), 25);
        rect(&area, (Rect){28, y + 82, 28, 4}, l->power ? 0x578f : 0);
        text(&area, 105, y + 52, 56, WHITE, u"-");
        text_font(&area, 226, y + 50, 170, l->power ? WHITE : GREY,
                  l->power ? buf + (dim == 100 ? 0 : dim >= 10 ? 1 : 2) : u"OFF", 25);
        text(&area, 344, y + 52, 90, l->power ? GREEN : GREY, l->mode == 1 ? u"CCT" : u"RGB");
        text(&area, 430, y + 52, 60, WHITE, u"+");
        if (l->power)
            rect(&area, (Rect){75, y + 94, dim * 390 / 100, 8}, 0x578f);
        y += ROW;
    }
}
void light_draw(u8 *v, const Rect *clip) {
    FN(P->draw, void, u8 *, const Rect *)(v, clip);
    if (!available(v))
        return;
    if (!S->page) {
        list(v, clip);
        return;
    }
    rect(clip, (Rect){-10, 50, 500, 600}, DARK);
    button(clip, (Rect){10, 549, 215, 80}, u"BACK", 0);
    const volatile Light *l = L + S->slot;
    text(clip, 68, 92, 112, GREEN, slot_name(S->slot));
    text(clip, 222, 92, 174, WHITE, l->mode == 1 ? u"CCT" : u"RGB");
    button(clip, (Rect){330, 57, 140, 72}, l->power ? u"ON" : u"OFF", l->power);
    detail(clip, 141, 131, DIM, u"LED");
    if (l->mode == 1)
        detail(clip, 286, 121, CCT, u"CCT");
    else {
        detail(clip, 286, 121, HUE, u"HUE");
        detail(clip, 420, 118, SAT, u"SAT");
    }
    button(clip, (Rect){255, 549, 215, 80}, l->mode == 1 ? u"RGB" : u"CCT", 0);
}

void *memset(void *p, int n, unsigned size) {
    u8 *b = p;
    while (size--)
        *b++ = n;
    return p;
}
