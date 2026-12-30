/* Controls after the last native TX group. The RC9 idle callback
 * handles lighting commands. Only confirmed preset actions write flash. */
typedef struct {
    Obj screen, list, strip;
    u32 radio;
    struct tools tools;
    u8 values[9][4], index, channel, pending, busy;
} Strip;
#define STRIP_STATE ((volatile Strip *)0x1000fd18u)
_Static_assert(sizeof(Strip) <= 0x68, "V100 lamp row overlaps RC9 state");

static const u8 commands[] = {0xd3, 0xd1, 0xd8, 0xc3};
static const u8 low[] = {0, 1, 18, 18}, high[] = {1, 100, 100, 100};

static int lamp_active(void) {
    volatile Strip *s = STRIP_STATE;
    return TX && !MULTI && SCENE == 1 && SCREEN && s->screen == SCREEN && s->list == LIST &&
           s->strip && s->index < 9 && s->channel < 4;
}
static int occupied(void) {
    return (FLAGS & 128) || (B(0x20000031) & 8) || (B(0x20000036) & 2) || B(K_BLOCKED) == 1;
}
static void native_set(unsigned i, unsigned m, unsigned level, unsigned fec) {
    lf_tcm_lock(mode(i), power(i), m, level);
    if (i < NATIVE_COUNT) {
        *compensation(i) = fec;
        B(K_ENABLED + i) = m != OFF;
        if (m != OFF) B(K_ACTIVE_MASK) |= BIT(i + FIRST_ROW);
        else B(K_ACTIVE_MASK) &= ~BIT(i + FIRST_ROW);
        CM->last.value[i] = 0;
    }
    SAVE = 1;
}
static int use_tool(volatile Strip *s) {
    unsigned page = s->tools.page, op = s->tools.operation;
    if (SHOT || occupied() || s->pending || s->busy || !page || page > 5) return 0;
    if (page == 1) {
        unsigned i = tile_index[s->index];
        if (i >= NATIVE_COUNT || *mode(i) != TTL) return 0;
        int v = compact_convert(i, B(K_ROLE + 1), B(K_ROLE + 3), TX_LINEAR, *compensation(i),
                                B(0x2000005a), 100);
        if (v < 0) return 0;
        native_set(i, MANUAL, v, *compensation(i));
        return 1;
    }
    unsigned n = page - 2;
    if (!scan_bank(0)) return 0;
    volatile struct Scene *p = &BANK->scene[n];
    if (op == 0) {
        if (scene_check(p, n)) return 0;
        for (unsigned k = 0; k < 9; ++k) {
            const volatile struct SceneGroup *g = &p->group[k];
            if (g->level > 100 || (g->mode == TTL && tile_index[k] >= NATIVE_COUNT)) return 0;
        }
        unsigned irq = lock();
        for (unsigned k = 0; k < 9; ++k) {
            unsigned i = tile_index[k];
            const volatile struct SceneGroup *g = &p->group[k];
            native_set(i, g->mode, g->level, g->fec);
            s->values[k][0] = g->lamp >= FREE;
            if (g->pct) s->values[k][1] = g->pct;
            if (g->led) s->values[k][2] = g->led;
            if (g->flash) s->values[k][3] = g->flash;
        }
        unlock(irq);
        return 1;
    }
    if (op == 2 && scene_check(p, n)) return 0;
    memset((void *)p, 0, sizeof(*p));
    if (op == 1) {
        p->mask = SUPPORTED;
        p->version = 1;
        p->index = n;
        for (unsigned k = 0; k < 9; ++k) {
            unsigned i = tile_index[k];
            volatile struct SceneGroup *g = &p->group[k];
            g->mode = flash_mode(i);
            g->level = *power(i);
            g->fec = i < NATIVE_COUNT ? *compensation(i) : 0;
            g->lamp = s->values[k][0] ? FREE : DARK;
            g->pct = s->values[k][1];
            g->led = s->values[k][2];
            if (independent_lamps()) g->flash = s->values[k][3];
        }
        if (scene_check(p, n)) return 0;
    }
    return commit_scene();
}
static void draw_lamps(void *ctx) {
    volatile Strip *s = STRIP_STATE;
    static const char *const labels[] = {"LED", "DIM", "CCT", "FLASH"};
    static const int edge[] = {0, 72, 186, 254, 412, 480};
    int y = ((i16 *)((u8 *)s->strip + 20))[1];
    for (int j = 0; j < 5; ++j)
        box(ctx, edge[j] + 2, y + 2, edge[j + 1] - edge[j] - 4, 78,
            j == 3 ? RGB(0x126b5c) : CARD, 7);
    char id[2] = {names[tile_index[s->index]], 0};
    label(ctx, 36, y + 41, NORMAL, WHITE, STEPS->page ? "P" : id);
    if (s->tools.page) {
        label(ctx, 129, y + 41, NORMAL, WHITE, pages[s->tools.page]);
        label(ctx, 333, y + 41, NORMAL, WHITE, tool_text(&s->tools));
        sign(ctx, 220, y + 41, 0, WHITE);
        sign(ctx, 446, y + 41, 1, WHITE);
        return;
    }
    label(ctx, 129, y + 41, NORMAL, WHITE, STEPS->page ? "STEP" : labels[s->channel]);
    sign(ctx, 220, y + 41, 0, WHITE);
    sign(ctx, 446, y + 41, 1, WHITE);
    unsigned m = s->channel, n = s->values[s->index][m];
    char buf[12], *end = decimal(buf, m > 1 ? n * 100 : n);
    *end++ = m > 1 ? 'K' : '%';
    *end = 0;
    label(ctx, 333, y + 41, NORMAL, WHITE, STEPS->page ? ts_text(STEPS, buf) : m ? buf : n ? "ON" : "OFF");
}
static void lamp_event(Event *e) {
    volatile Strip *s = STRIP_STATE;
    if (e->target != e->current || e->current != s->strip) return;
    unsigned code = e->code & 127;
    if (code == DELETE) {
        ts_close(STEPS);
        s->strip = 0;
        s->pending = 0;
        return;
    }
    if (!lamp_active() || zooming()) return;
    if (code == POST) {
        draw_lamps(e->param);
        return;
    }
    if ((code != SHORT && code != LONG) || e->param != TOUCH || !e->param || s->busy) return;
    const Pointer *p = e->param;
    if (p->x < 0 || p->x >= 480) return;
    unsigned x = p->x, m = s->channel;
    volatile struct tools *t = &s->tools;
    if (code == LONG && x < 72) {
        s->pending = 0;
        ts_close(STEPS);
        t->page = !t->page;
        t->operation = t->confirm = t->result = 0;
        invalidate(s->strip);
        return;
    }
    if (t->page) {
        if (code != SHORT) return;
        unsigned id = x < 72 ? 0 : x < 186 ? 1 : x < 254 ? 2 : x < 412 ? 3 : 4;
        if (tool_select(t, id)) t->result = use_tool(s) ? 1 : 2;
        if (!id) s->index = (s->index + 1) % 9;
        invalidate(s->strip);
        return;
    }
    if (code == LONG || STEPS->page) {
        if (!independent_lamps()) return;
        s->pending = 0;
        if (code == LONG) {
            if (x < 72 || x >= 186) return;
            ts_toggle(STEPS, (tile_index[s->index] + 10) & 15);
        } else if (x < 186) ts_close(STEPS);
        else ts_change(STEPS, x < 254 ? -1 : x >= 412 ? 1 : 0, identity());
        invalidate(s->strip);
        return;
    }
    if (x >= 254 && x < 412) {
        if (!occupied() && !s->pending) {
            s->radio = identity();
            s->pending = 1;
        }
        return;
    }
    s->pending = 0;
    if (x < 72) s->index = (s->index + 1) % 9;
    else if (x < 186) s->channel = (m + 1) % (independent_lamps() ? 4 : 3);
    else {
        int n = s->values[s->index][m];
        s->values[s->index][m] = limit(n + (x >= 412 ? 1 : -1), low[m], high[m]);
    }
    invalidate(s->strip);
}
__attribute__((used, noinline)) static void lamp_mount(void) {
    volatile Strip *s = STRIP_STATE;
    memset((void *)s, 0, sizeof(*s));
    memset((void *)STEPS, 0, sizeof(*STEPS));
    if (!TX || MULTI || SCENE != 1 || !SCREEN || !LIST ||
        FN(K_COUNT, unsigned, Obj)(LIST) != 16 + FIRST_ROW) return;
    for (unsigned i = 0; i < 9; ++i) {
        s->values[i][1] = 50;
        s->values[i][2] = 42;
        s->values[i][3] = 56;
    }
    Obj row = surface(LIST, (16 + FIRST_ROW) * PITCH, 82);
    if (!row) return;
    if (!listen(row, lamp_event, 0, 0)) {
        destroy(row);
        return;
    }
    s->screen = SCREEN;
    s->list = LIST;
    s->strip = row;
}
__attribute__((used, noinline)) static void lamp_flush(void) {
    volatile Strip *s = STRIP_STATE;
    if (STEPS->seq.count) {
        volatile struct LampCue *p = ts_poll(STEPS, identity(),
            lamp_active() && !s->busy && !occupied() && !zooming());
        if (p) {
            s->busy = 1;
            emit((p->group + 6) & 15, p->key, p->value);
            s->busy = 0;
        }
        return;
    }
    if (!s->pending || s->busy) return;
    s->pending = 0;
    if (!lamp_active() || s->radio != identity() || occupied() || zooming()) return;
    unsigned i = s->index, m = s->channel, n = s->values[i][m];
    if (n < low[m] || n > high[m]) return;
    s->busy = 1;
    emit(tile_index[i], commands[m], n);
    s->busy = 0;
}
