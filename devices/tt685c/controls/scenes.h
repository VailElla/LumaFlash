/* EEPROM page 1 offsets 0..5 belong to existing preferences. Each manual
 * bank owns two nine-byte records in 8..61. A tag is written last. */
#ifndef LF_AVR_SCENES_H
#define LF_AVR_SCENES_H

typedef volatile u8 *Byte;
typedef u8 (*Read)(u8, u8);
typedef void (*Write)(u8, u8, u8);
struct Record {
    u8 tag, generation, row[5], check, inverse;
};
struct Board {
    Read read;
    Write write;
    Byte role, group, local, power, display, mode, enabled, over, shot, busy, hold, settings;
    u8 unit, marker, low;
};
struct Control {
    struct DialMenu menu;
    u8 channel, id, slot, feedback;
    struct Board board;
    struct Record record[3];
};
_Static_assert(__builtin_offsetof(struct Control, board) == 48, "board offset");
_Static_assert(sizeof(struct Record) == 9 && sizeof(struct Board) == 31, "binding layout");
_Static_assert(sizeof(struct Control) <= 108, "G1 workspace");
enum { BANK_PICK, BANK_SAVE, BANK_LOAD, BANK_RESET = 7 };

static u8 valid_level(volatile struct Board *b, u8 n) {
    u8 stops = (b->low && (*b->settings & 4)) ? 10 : 7;
    if (n > stops * b->unit) return 0;
    if (b->unit == 6) return !(n & 1);
    u8 x = n & 7;
    return x == 0 || x == 2 || x == 5;
}
static u8 available(volatile struct Board *b) {
    if (*b->role != 3 || (b->group[8] & 0x13) != 1 || *b->shot || *b->busy || *b->hold) return 0;
    /* C shares A with the local head. Require the individual layout and
     * an explicitly disabled local head. Other boards have a separate row. */
    return !b->local || (b->group[1] == 1 && !(*b->local & 1));
}
static u8 capture(volatile struct Board *b, volatile struct Record *r) {
    if (!available(b)) return 0;
    u8 count = b->local ? 5 : 3, lit = 0;
    for (u8 i = 0; i < 5; ++i) {
        r->row[i] = 255;
        if (i >= count) continue;
        u8 mode = b->mode[i];
        if (b->enabled) {
            if (!b->enabled[i]) continue;
            if (b->enabled[i] != 1) return 0;
        } else if (mode == 2) continue;
        if (mode != 1 || b->over[i]) return 0;
        u8 n = b->power[i];
        if (!valid_level(b, n)) return 0;
        r->row[i] = n;
        lit = 1;
    }
    return lit;
}
static u8 check_byte(volatile struct Record *r) {
    u8 n = 0;
    for (u8 i = 0; i < 7; ++i) {
        n ^= ((Byte)r)[i];
        for (u8 j = 0; j < 8; ++j)
            n = (n << 1) ^ ((n & 128) ? 7 : 0);
    }
    return n;
}
static u8 fetch(volatile struct Board *b, volatile struct Record *r, u8 addr, u8 marker) {
    if ((r->tag = b->read(1, addr)) != marker) return 0;
    for (u8 j = 1; j < 9; ++j) ((Byte)r)[j] = b->read(1, addr + j);
    return r->check == check_byte(r) && (u8)(r->check ^ r->inverse) == 255;
}
static u8 put(volatile struct Board *b, u8 addr, u8 value) {
    if (b->read(1, addr) == value) return 1;
    b->write(1, addr, value);
    return b->read(1, addr) == value;
}
static u8 store(volatile struct Board *b, volatile struct Record *r, u8 addr) {
    r->check = check_byte(r);
    r->inverse = ~r->check;
    if (!put(b, addr, 0)) return 0;
    for (u8 j = 1; j < 9; ++j)
        if (!put(b, addr + j, ((Byte)r)[j])) return 0;
    return put(b, addr, r->tag);
}
static void reset_banks(volatile struct Board *b) {
    for (u8 i = 0; i < 3; ++i) {
        for (u8 j = 8 + 18 * i; j < 26 + 18 * i; j += 9)
            if (b->read(1, j) == b->marker + i) put(b, j, 0);
    }
}
static u8 recall(volatile struct Board *b, volatile struct Record *r) {
    u8 count = b->local ? 5 : 3, lit = 0;
    for (u8 i = 0; i < 5; ++i) {
        u8 n = r->row[i];
        if (n == 255) continue;
        if (i >= count || !valid_level(b, n)) return 0;
        lit = 1;
    }
    if (!lit || !available(b)) return 0;
    /* Commit only after checking every row. Interrupts stay enabled
     * throughout EEPROM access and validation. */
    u8 flags;
    __asm__ volatile("in %0, 0x3f\n\tcli" : "=r"(flags) :: "memory");
    u8 ok = !*b->shot && !*b->busy && !*b->hold;
    if (ok) {
        for (u8 i = 0; i < count; ++i) {
            u8 n = r->row[i];
            if (n != 255) {
                b->power[i] = b->display[i] = n;
                b->over[i] = 0;
                b->mode[i] = 1;
            } else if (!b->enabled) b->mode[i] = 2;
            if (b->enabled) b->enabled[i] = n != 255;
        }
    }
    __asm__ volatile("out 0x3f, %0" :: "r"(flags) : "memory");
    return ok;
}
static u8 bank_action(volatile struct Control *c, u8 row) {
    volatile struct Board *b = &c->board;
    volatile struct Record *draft = &c->record[2];
    if (c->slot >= 3 || !capture(b, draft)) return 0;
    u8 offset = 8 + c->slot * 18;
    u8 marker = b->marker + c->slot;
    u8 a = fetch(b, &c->record[0], offset, marker);
    u8 z = fetch(b, &c->record[1], offset + 9, marker);
    u8 diff = c->record[1].generation - c->record[0].generation;
    if (a && z && diff != 1 && diff != 255) return 0;
    u8 newer = z && (!a || diff == 1);
    volatile struct Record *previous = &c->record[newer];
    if (row == BANK_LOAD) return (a || z) && recall(b, previous);
    if (row != BANK_SAVE) return 0;
    if (a || z) {
        u8 same = 1;
        for (u8 i = 0; i < 5; ++i)
            if (draft->row[i] != previous->row[i]) same = 0;
        if (same) return 1;
    }
    draft->tag = marker;
    draft->generation = (a || z) ? previous->generation + 1 : 0;
    return store(b, draft, offset + ((a && !newer) ? 9 : 0));
}
static void bank_event(volatile struct Control *c, u8 row, u8 key, u8 action) {
    volatile struct DialMenu *s = &c->menu;
    if (action == DM_VIEW) {
        Byte n = s->name, v = s->value;
        if (key == BANK_PICK) { n[0]='B'; n[1]='A'; n[2]='N'; n[3]='K'; }
        else if (key == BANK_SAVE) { n[0]='K'; n[1]='E'; n[2]='E'; n[3]='P'; }
        else { n[0]='L'; n[1]='O'; n[2]='A'; n[3]='D'; }
        v[0]='1'+c->slot; v[1]=v[2]=v[3]=0;
        if (key && (c->feedback & 3) == key) {
            if (c->feedback & 4) { v[0]='C'; v[1]='H'; v[2]='K'; }
            else { v[0]='O'; v[1]='K'; }
        }
        return;
    }
    u8 armed = s->armed;
    dm_stop(s);
    if (action == DM_POLL && armed == row && key) {
        c->feedback = bank_action(c, key) ? key : key | 4;
    } else if (action == DM_PLUS || action == DM_MINUS) {
        c->feedback = 0;
        if (!key) c->slot = dm_next(c->slot, 0, 2, action == DM_PLUS);
        else if (action == DM_PLUS && !armed) s->armed = row;
    }
}
#endif
