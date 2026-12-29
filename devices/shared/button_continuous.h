/* Four independent LumaSync slots. This editor never writes the native
 * radio tables. The foreground parser and service share USART1, not an IRQ
 * sender. Only local edits made while connected are eligible for delivery. */
#define LC (&S->continuous)
enum { SYNC_ENABLE, SYNC_SLOT, SYNC_BIND, SYNC_DIM, SYNC_POWER, SYNC_MODE,
       SYNC_TEMP, SYNC_HUE, SYNC_SAT, SYNC_ROWS };

static unsigned sync_row(unsigned index) {
    return index - LP->first - (LP->program ? 12u : 4u);
}
static int connected(void) {
    return B(LP->link) == 2;
}
static void clear_pending(void) {
    for (unsigned i = 0; i < 4; ++i) LC->slots[i].pending = 0;
}
static unsigned clipped(unsigned n, unsigned low, unsigned high, unsigned cw) {
    return cw ? n + (n < high) : n - (n > low);
}
static void continuous_turn(unsigned row, unsigned cw) {
    if (!light_active() || sync_row(CURSOR) != row) return;
    if (row == SYNC_ENABLE) {
        LC->enabled = !!cw;
        if (!cw) clear_pending();
        return;
    }
    if (!LC->enabled) return;
    if (row == SYNC_SLOT) {
        LC->slot = step_adjust(LC->slot, 0, 3, cw);
        return;
    }
    unsigned slot = LC->slot;
    volatile struct ContinuousSlot *s = &LC->slots[slot];
    if (row == SYNC_BIND) {
        if (!cw) {
            LC->bound &= ~BIT(slot);
            fill(s, sizeof(*s), 0);
        } else if (!(LC->bound & BIT(slot))) {
            LC->bound |= BIT(slot);
            s->cct = 56;
            s->mode = 1;
            s->sat = 100;
        }
        return;
    }
    if (!(LC->bound & BIT(slot))) return;

    unsigned changed = 0, old;
    switch (row) {
    case SYNC_DIM:
        old = s->dim;
        s->dim = clipped(old, 0, 100, cw);
        if (old != s->dim) {
            changed = 2;
            if (s->power != !!s->dim) changed |= 1;
            s->power = !!s->dim;
        }
        break;
    case SYNC_POWER:
        if (s->power != !!cw) {
            changed = 1;
            s->power = !!cw;
            if (cw && !s->dim) {
                s->dim = 1;
                changed |= 2;
            }
        }
        break;
    case SYNC_MODE:
        if (s->mode != 1 + !!cw) {
            s->mode = 1 + !!cw;
            changed = 8;
        }
        break;
    case SYNC_TEMP:
        if (s->mode != 1) return;
        old = s->cct;
        s->cct = clipped(old, 18, 100, cw);
        if (s->cct != old) changed = 4;
        break;
    case SYNC_HUE:
        if (s->mode != 2) return;
        old = s->hue;
        s->hue = clipped(old, 0, 359, cw);
        if (s->hue != old) changed = 16;
        break;
    case SYNC_SAT:
        if (s->mode != 2) return;
        old = s->sat;
        s->sat = clipped(old, 0, 100, cw);
        if (s->sat != old) changed = 32;
        break;
    }
    if (connected()) s->pending |= changed;
    else clear_pending();
}

static u8 sync_crc(u8 crc, u8 b) {
    crc ^= b;
    for (unsigned i = 0; i < 8; ++i)
        crc = (crc >> 1) ^ ((crc & 1) ? 0x8c : 0);
    return crc;
}

/* Bound polling even if the peripheral or millisecond tick stops. A stalled
 * partial packet is finished with an invalid CRC before the next event. */
static void continuous_send(const u8 *frame) {
    unsigned budget = 20000;
    unsigned status = LP->direct ? 0x40013800u : 0x4001381cu;
    unsigned data = LP->direct ? 0x40013804u : 0x40013828u;
    while (LC->written < 16) {
        while (!(W(status) & 0x80)) {
            /* The link can return before the next foreground poll. Cancel
             * every slot as soon as a disconnect is visible, even on a
             * stalled UART. A partial frame is invalidated on recovery. */
            if (!connected()) {
                clear_pending();
                return;
            }
            if (!--budget) return;
        }
        unsigned i = LC->written;
        unsigned irq = enter();
        if (!connected()) {
            frame = 0;
            clear_pending();
        }
        if (!i && !frame) {
            leave(irq);
            return;
        }
        u8 b;
        if (i == 15) b = LC->crc ^ !frame;
        else if (frame) b = frame[i];
        else b = i == 1 ? 0xbe : i == 2 ? 12 : 0;
        W(data) = b;
        leave(irq);
        LC->crc = sync_crc(LC->crc, b);
        LC->written++;
    }
    LC->written = LC->crc = 0;
}
static void continuous_service(void) {
    if (!LC->enabled && !LC->written) return;
    if (!connected()) {
        clear_pending();
        return;
    }
    if (LC->written) {
        /* A stalled USART must not consume another full wait on every tick. */
        if (W(LP->direct ? 0x40013800u : 0x4001381cu) & 0x80) continuous_send(0);
        return;
    }
    for (unsigned i = 0; i < 4; ++i) {
        unsigned n = (LC->next + i) & 3;
        volatile struct ContinuousSlot *s = &LC->slots[n];
        unsigned changed = s->pending;
        if (!changed || !(LC->bound & BIT(n))) continue;
        s->pending = 0;
        LC->next = (n + 1) & 3;
        u8 frame[] = {0xf0, 0xbe, 12, 2, LP->model, ++LC->seq, n + 1, s->power,
                      s->dim, s->cct, s->mode, s->hue, s->hue >> 8, s->sat, changed};
        continuous_send(frame);
        return;
    }
}

static void continuous_draw(unsigned row) {
    static const char *const label[] = {"LUMASYNC", "SLOT", "BIND", "LEVEL PCT",
                                        "POWER", "MODE", "CCT K", "HUE", "SAT PCT"};
    unsigned slot = LC->slot;
    volatile struct ContinuousSlot *s = &LC->slots[slot];
    unsigned bound = LC->bound & BIT(slot);
    unsigned first = row < 3 ? 0 : row < 6 ? 3 : 6;
    char title[] = {'L', '1' + slot, 0};
    fill((volatile u8 *)P->frame, LIGHT_SIZE, 0);
    text(LIGHT_TOP, 10, title);
    text(LIGHT_TOP, 42, connected() ? "BT" : "NO BT");
    text(LIGHT_TOP, 94, !LC->enabled ? "OFF" : !bound ? "FREE" :
         s->mode == 1 ? "CCT" : "RGB");
    for (unsigned i = first; i < first + 3; ++i) {
        unsigned y = LIGHT_TOP - (i - first + 1) * LIGHT_STRIDE;
        if (i == row) text(y, 0, LIGHT_EDIT ? "E" : ">");
        text(y, 10, label[i]);
        const char *word = 0;
        unsigned number = 0;
        if (i == SYNC_ENABLE) word = LC->enabled ? "ON" : "OFF";
        else if (!LC->enabled) word = "OFF";
        else if (i == SYNC_SLOT) word = title;
        else if (i == SYNC_BIND) word = bound ? "YES" : "NO";
        else if (!bound) word = "BIND";
        else if (i == SYNC_DIM) number = s->dim;
        else if (i == SYNC_POWER) word = s->power ? "ON" : "OFF";
        else if (i == SYNC_MODE) word = s->mode == 1 ? "CCT" : "RGB";
        else if (i == SYNC_TEMP && s->mode == 1) number = s->cct * 100;
        else if (i == SYNC_TEMP || s->mode != 2) word = "NA";
        else number = i == SYNC_HUE ? s->hue : s->sat;
        if (word) text(y, 94, word);
        else light_number(y, 94, number);
    }
}
