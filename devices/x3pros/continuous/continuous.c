/* Independent L1..L4 controller. No group, preset, master or RF writes.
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
} Profile;
#define P ((const Profile *)0x081d4000u)
#include "../scenes/screen.h"

enum { CLOSED, SETTINGS, LIST, DETAIL };
enum { NONE, OPEN, BACK, ENABLE, BIND, SELECT, POWER, DIM, MODE, CCT, HUE, SAT, CONFIG, CANCEL };
typedef struct {
    u8 power, dim, cct, mode;
    u16 hue;
    u8 sat, changed;
} Light;
typedef struct {
    volatile u8 page;
    u8 enabled, bound, slot;
    volatile u8 key;
    u8 row, axis, moved;
    s16 x, y, origin;
    volatile s16 steps;
    volatile u8 press;
    u32 epoch;
    volatile u32 dial_epoch;
} Ui;
_Static_assert(sizeof(Light) == 8 && sizeof(Ui) <= 64, "Panel mailbox layout");
#define L ((volatile Light *)0x20180400u)
#define PENDING (*(volatile u16 *)0x20180440u)
#define EPOCH (*(volatile u32 *)0x20180444u)
#define S ((Ui *)0x2018044cu)
#define FOCUS B(0x20000faeu + P->shift)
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
    return !PAGE && !LOCK && !v[P->modal] && *(s16 *)(v + P->drawer) <= -640 &&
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
    if (i >= 4 || !S->enabled || !(S->bound & BIT(i)))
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

static Rect entry(void) {
    return FOCUS ? (Rect){356, 602, 112, 36} : (Rect){104, 541, 92, 68};
}
static int inside(Rect r, int x, int y) {
    return x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h;
}
static int hit(int x, int y, u8 *row) {
    *row = S->slot;
    if (S->page == CLOSED)
        return inside(entry(), x, y) ? OPEN : NONE;
    if (x < 10 || x >= 470)
        return CANCEL;
    if (y >= 549 && y < 629) {
        if (x < 225)
            return BACK;
        if (x > 255)
            return S->page == LIST ? CONFIG : S->page == DETAIL ? MODE : ENABLE;
    }
    if (S->page == DETAIL) {
        if (y >= 57 && y < 129 && x >= 330)
            return POWER;
        if (y >= 141 && y < 272)
            return DIM;
        if (y >= 286 && y < 407)
            return L[S->slot].mode == 1 ? CCT : HUE;
        if (y >= 420 && y < 538 && L[S->slot].mode == 2)
            return SAT;
    } else if (y >= 62 && y < 522 && (y - 62) % 115 < 105) {
        *row = (y - 62) / 115;
        if (!S->enabled)
            return CANCEL;
        if (S->page == SETTINGS)
            return BIND;
        if (!(S->bound & BIT(*row)))
            return CANCEL;
        if ((y - 62) % 115 >= 66)
            return DIM;
        return x < 87 ? SELECT : x >= 385 ? POWER : DIM;
    }
    return CANCEL;
}
static int slider(int key) {
    return key == DIM || key == CCT || key == HUE || key == SAT;
}
enum { RAIL_WIDTH = 400 };

static void tap(int key, unsigned row) {
    if (key == OPEN)
        S->page = S->enabled && S->bound ? LIST : SETTINGS;
    if (key == BACK) {
        if (S->page == DETAIL || (S->page == SETTINGS && S->enabled && S->bound))
            S->page = LIST;
        else
            S->page = CLOSED;
    }
    if (key == CONFIG)
        S->page = SETTINGS;
    if (key == ENABLE || key == BIND) {
        u32 irq = enter();
        if (key == ENABLE) {
            S->enabled ^= 1;
            PENDING = 0;
        } else {
            S->bound ^= BIT(row);
            PENDING &= ~BIT(row);
            L[row] = (Light){.cct = 56, .mode = 1, .sat = 100};
        }
        ++EPOCH; /* cancel any snapshot claimed before changing the binding */
        leave(irq);
    }
    if (key == SELECT || (key == DIM && S->page == LIST)) {
        S->page = DETAIL;
        S->slot = row;
        S->axis = DIM;
    } else if (slider(key))
        S->axis = key;
    if (key == POWER || key == MODE) {
        change(row, key, 0, S->epoch);
        if (key == MODE)
            S->axis = L[row].mode == 1 ? CCT : HUE;
    }
}

void light_setup(u8 *v) {
    S->key = S->page = S->press = S->steps = 0;
    FN(P->setup, void, u8 *)(v);
}

void light_click(u8 *v, const Event *e) {
    if (!e->kind) {
        S->key = available(v) ? hit(e->x, e->y, &S->row) : NONE;
        if (S->key) {
            S->x = e->x;
            S->y = e->y;
            S->moved = 0;
            S->epoch = EPOCH;
            if (slider(S->key)) {
                int k = S->key;
                S->origin = (value(L + S->row, k) - low(k)) * RAIL_WIDTH / (limit(k) - low(k));
                S->axis = k;
            }
            return;
        }
    } else if (S->key) {
        u8 row;
        if (e->kind == 1 && !S->moved && available(v) && S->epoch == EPOCH && e->x - S->x < 14 &&
            S->x - e->x < 14 && e->y - S->y < 14 && S->y - e->y < 14 &&
            hit(e->x, e->y, &row) == S->key && row == S->row)
            tap(S->key, row);
        S->key = NONE;
        repaint(v, 50, 590);
        return;
    }
    if (!S->page)
        FN(P->click, void, u8 *, const Event *)(v, e);
}
void light_drag(u8 *v, const Event *e) {
    if (!S->key && !S->page) {
        FN(P->drag, void, u8 *, const Event *)(v, e);
        return;
    }
    int dx = e->x2 - S->x, dy = e->y2 - S->y;
    int k = S->key;
    if (!available(v) || S->epoch != EPOCH) {
        S->key = CANCEL;
        return;
    }
    if (!S->moved) {
        if (dy > 14 || dy < -14) {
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
    if (S->page == LIST)
        repaint(v, 62 + 115 * S->row, 105);
    else
        repaint(v, 141, 397);
}

/* Do not let the physical dial edit a hidden flash group. Defer GUI work
 * to handleTickEvent. A detent changes the last touched detail rail. */
int light_wheel(int button) {
    if (PAGE || !S->page)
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
    if (!S->page)
        return;
    u32 irq = enter(), epoch = EPOCH;
    int n = S->steps, press = S->press;
    S->press = S->steps = 0;
    leave(irq);
    if (!available(v) || S->key || S->page != DETAIL || epoch != S->dial_epoch || (!n && !press))
        return;
    int axis = S->axis;
    if (n)
        change(S->slot, axis, value(L + S->slot, axis) + n, epoch);
    if (press)
        S->axis = axis == DIM ? (L[S->slot].mode == 1 ? CCT : HUE) : axis == HUE ? SAT : DIM;
    repaint(v, 57, 481);
}

static const u16 *slot_name(int i) {
    static const u16 names[4][3] = {u"L1", u"L2", u"L3", u"L4"};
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
    text(clip, x + w / 2, y - (S->page == LIST ? 48 : 31), 180, WHITE, at);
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
void light_draw(u8 *v, const Rect *clip) {
    FN(P->draw, void, u8 *, const Rect *)(v, clip);
    if (!available(v))
        return;
    if (!S->page) {
        button(clip, entry(), u"LED", S->enabled);
        return;
    }
    rect(clip, (Rect){-10, 50, 500, 600}, DARK);
    button(clip, (Rect){10, 549, 215, 80}, u"BACK", 0);
    if (S->page == DETAIL) {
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
        return;
    }
    int settings = S->page == SETTINGS;
    for (int i = 0; i < 4; i++) {
        int y = 62 + 115 * i, bound = S->bound & BIT(i);
        const volatile Light *l = L + i;
        rect(clip, (Rect){10, y, 460, 105}, CARD);
        text(clip, 49, y + (settings ? 52 : 35), 75, bound && S->enabled ? GREEN : GREY, slot_name(i));
        if (settings) {
            text(clip, 240, y + 52, 260, S->enabled ? WHITE : GREY,
                 !S->enabled ? u"OFF"
                 : bound     ? u"UNLINK"
                             : u"LINK");
            if (bound)
                rect(clip, (Rect){395, y + 44, 42, 16}, ACTIVE);
        } else if (bound) {
            rail(clip, 40, y + 83, RAIL_WIDTH, l, DIM);
            button(clip, (Rect){385, y + 6, 80, 59}, l->power ? u"ON" : u"OFF", l->power);
        } else
            text(clip, 240, y + 52, 260, GREY, u"-");
    }
    button(clip, (Rect){255, 549, 215, 80}, settings ? (S->enabled ? u"LED ON" : u"LED OFF") : u"SET",
           settings && S->enabled);
}

void *memset(void *p, int n, unsigned size) {
    u8 *b = p;
    while (size--)
        *b++ = n;
    return p;
}
