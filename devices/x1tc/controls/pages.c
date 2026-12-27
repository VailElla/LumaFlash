/* C/N/S numeric Fn pages. All EEPROM addresses are page/byte pairs, and
 * notifications go through the native group mapper and final radio path. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef volatile u8 *Bytes;
#define DM_SEGMENTS
#include "../../shared/trigger_menu.h"
#include "board.h"
#define S ((volatile struct TriggerMenu *)0x2900)
#define KEEP 7
#define ROW (M(CURSOR)-FIRST)

static u8 ready(void) {
    u8 shot = M(SYNC) & 15;
    return M(MENU) == 1 && M(EDIT) == 1 && !M(BUSY) && !M(CONTACT)
        && shot != 8 && shot != 10 && M(CHANNEL) < 32 && M(GR) < 16 && !M(ROLE);
}
static u8 survey(void) {
    volatile struct Survey *q = &S->survey;
    u8 samples[QS_SAMPLE], n = q->completed;
    if (n >= QS_TOTAL) return 0;
    u8 flags = IRQ;
    __asm__ volatile("cli" ::: "memory");
    u8 before = radio_read(0xf5) & 31, ok = 0;
    if ((before == 1 || before == 13) && before == (radio_read(0xf5) & 31)) {
        command(0x36);  /* SIDLE before changing FREQ and calibrating */
        tune(n / QS_ROUNDS);
        command(0x34);
        wait_us(600);
        u8 i = 0;
        while (i < QS_SAMPLE && (radio_read(0xf5)&31) == 13) {
            samples[i++] = radio_read(0xf4);
            wait_us(40);
        }
        command(0x36);
        command(0x3a);
        tune(S->channel);
        if (before == 13) command(0x34);
        ok = i == QS_SAMPLE;
    }
    IRQ = flags;
    if (ok) survey_add(q, samples);
    return ok;
}

#define PAIR(x,y) ((u16)(x) | (u16)(y)<<8)
#define ON PAIR(19,17)
#define OFF PAIR(18,18)
#define ERR PAIR(14,31)

/* The read-only monitor also draws the two high digits on the Fn field. */
extern u16 battery(void);
static u16 show(u8 row, u8 base) {
    volatile struct DialMenu *m = &S->dial;
    volatile struct LampCue *p = row < DM_LED ? &m->head : &m->led;
    u8 n;
    if (row >= base) {
        u8 item = row-base;
        if (item == TM_SCAN) {
            u8 done = S->survey.completed;
            if (done == QS_TOTAL) return ON;
            if (done == QS_ERROR) return ERR;
            if (!S->action) return OFF;
            n = done / QS_ROUNDS + 1;
        } else if (item == TM_RESULT) {
            if (S->survey.completed != QS_TOTAL || S->survey.selected >= 8) return OFF;
            n = S->survey.picks[S->survey.selected];
        } else {
            if (item && item == (S->status >> 2)) return (S->status & 3) == TM_OK ? ON : ERR;
            n = S->slot + 1;
        }
    } else if (row == DM_HEAD || row == DM_LED) return PAIR(16,p->group);
    else if (row == DM_FIELD || row == DM_KIND) {
        if (p->key == LF_ON) return PAIR(19,15);
        if (p->key == LF_LEVEL) return PAIR(13,1);
        return PAIR(12,12);
    } else if (row == DM_ADJ || row == DM_SET) {
        if (p->key == LF_ON) return p->value ? ON : OFF;
        n = p->value;
    } else if (row == DM_GAP) n = p->gap;
    else if (row == DM_STEP || row == DM_SAVE) {
        if (row == DM_SAVE && m->status == DM_SAVED) return ON;
        n = m->slot+1;
    } else {
        if (m->status == DM_CHECK) return ERR;
        return m->status == DM_PLAY || m->status == DM_DONE ? ON : OFF;
    }
    if (n == 100) return PAIR(15,23);
    u8 tens = 0;
    while (n >= 10) { ++tens; n -= 10; }
    return PAIR(tens,n);
}

struct Bank {
    u8 v[16], generation, tag;
    u16 crc;
};
static u16 checksum(struct Bank *p) {
    u16 crc = 0xffff;
    for (u8 i = 0; i < 18; ++i) {
        crc ^= ((u8 *)p)[i];
        for (u8 j = 0; j < 8; ++j)
            crc = (crc >> 1) ^ ((crc & 1) ? 0xa001 : 0);
    }
    return crc;
}
static u8 level_ok(u8 v) {
    if (v == 255) return 1;
    if (v >= 128 - UNIT*3 && v <= 128 + UNIT*3) {
#if UNIT == 8
        u8 r = v & 7;
        return r == 0 || r == 3 || r == 5;
#else
        return !(v & 1);
#endif
    }
    if (v > ((M(STATE) & 2) ? UNIT*10 : M(TABLE+5) == 1 ? UNIT*8 : UNIT*7)) return 0;
#if UNIT == 8
    v &= 7;
    return v == 0 || v == 2 || v == 5;
#else
    return !(v & 1);
#endif
}
static u8 read_bank(u8 page, u8 offset, struct Bank *p) {
    for (u8 i = 0; i < sizeof(*p); ++i) ((u8 *)p)[i] = read_byte(page,offset+i);
    return p->tag == TAG && p->crc == checksum(p);
}
static u8 put(u8 page, u8 pos, u8 value) {
    if (read_byte(page,pos) != value) write_byte(page,pos,value);
    return read_byte(page,pos) == value;
}
static u8 bank(u8 save) {
    u8 slot = S->slot;
    if (slot >= 4 || M(TABLE+4) || M(WIDTH) > 1) return 0;
    u8 page = 3+(slot&2), base = (slot & 1) ? 24 : 0;
    struct Bank a, z;
    u8 left = read_bank(page,base,&a), right = read_bank(page+1,base,&z);
    struct Bank *p = left && (!right || (u8)(a.generation-z.generation)<128) ? &a : &z;
    u8 change = !(left || right);
    if (change) {
        if (!save) return 0;
        p->generation = 0;
    } else {
        for (u8 i = 0; i < 16; ++i) if (!level_ok(p->v[i]) && !save) return 0;
    }
    if (!ready()) return 0;
    u8 flags = IRQ;
    __asm__ volatile("cli" ::: "memory");
    for (u8 i = 0; i < 16; ++i) {
        u8 pos = (i+M(GR)) & 15;
        Bytes mode = i < 5 ? (Bytes)MODE+i : (Bytes)(STATE-1)+i;
        Bytes fec = i < 5 ? (Bytes)FEC+i : (Bytes)(STATE+10)+i;
        Bytes power = i < 5 ? (Bytes)POWER+i : (Bytes)(STATE+21)+i;
        Bytes disp = i < 5 ? (Bytes)DISP+i : (Bytes)(STATE+32)+i;
        if (i == 3 || i == 4) {
            Bytes parked = (Bytes)(STATE-1)+i;
            if (!M(WIDTH)) mode = parked;
#ifdef X1N
            else if (save) {
                if (*mode == 6) mode = parked;
            } else {
                *parked = 6;
                if (p->v[pos] >= 110) { *mode = 6; mode = parked; }
            }
#endif
        }
        u8 v = p->v[pos];
        if (save) {
            u8 m = *mode, n;
            if (m == 6) n = 255;
            else if (m == 1 && *power <= 80) n = *power;
            else if (m == 0 && (u8)(*fec+24) <= 48) n = *fec+128;
            else n = 100;
            if (!level_ok(n)) { IRQ = flags; return 0; }
            change |= n != v;
            p->v[pos] = n;
        } else {
            *mode = v == 255 ? 6 : v <= 80;
            if (v <= 80) *disp = *power = v;
            else if (v != 255) *fec = v-128;
        }
    }
    if (!save) {
        M(TIMER) = 1;
#ifdef X1S
        for (u8 i = 0; i < 10; ++i) M(0x2137+i) = 253;
#endif
    }
    IRQ = flags;
    if (!save || !change) return 1;
    page += p == &a;
    p->generation++;
    p->tag = TAG;
    p->crc = checksum(p);
    if (!put(page,base+17,0)) return 0;
    for (u8 i = 0; i < sizeof(*p); ++i)
        if (i != 17 && !put(page,base+i,((u8 *)p)[i])) return 0;
    return put(page,base+17,TAG);
}

__attribute__((section(".start"), used))
u16 _start(u8 action, u8 options) {
    if (action == DM_RESET || action == KEEP || S->dial.tag != 0xb7) {
        tm_reset(S);
        if (action == KEEP) {
            for (u8 page = 3; page < 7; ++page) {
                put(page,17,0);
                put(page,41,0);
            }
        }
        if (action >= DM_POLL) return 0;
    }
    u8 row = ROW, base = tm_count(options);
    if (action == DM_VIEW) return row == base+TM_ROWS ? battery() : show(row,base);
    if (action == DM_POLL && !S->action && !S->dial.armed) return 0;
    if (row >= base+TM_ROWS || !ready()) goto stop;
    if (action != DM_POLL) {
        tm_turn(S,row,action,options);
        S->channel = M(CHANNEL);
        S->id = M(ID);
        S->network = M(KEY);
        return 0;
    }
    u8 op = S->action;
    if (S->channel != M(CHANNEL) || S->id != M(ID) || S->network != M(KEY)
        || (op && row != base+op)) goto stop;
    if (op == TM_SCAN) {
        if (!survey()) goto stop;
        if (S->survey.completed == QS_TOTAL) S->action = 0;
    } else if (op == TM_KEEP || op == TM_LOAD) {
        S->action = 0;
        S->status = (op<<2) | (bank(op == TM_KEEP) ? TM_OK : TM_ERR);
    } else if (dm_event(&S->dial,row,DM_POLL,options)) {
        volatile struct LampCue *p = &S->dial.packet;
        send((p->group - 10 - M(GR)) & 15, p->key, p->value);
    }
    return 0;
stop:
    tm_stop(S);
    return 0;
}

#ifndef X1S
static void fraction(u8 line, u8 minus, u8 third) {
    if (M(V2)) {
        u8 col = 24 - 6*line;
        PAINT(SEG)(0,col-1);
        if (!minus) PAINT(SEG)(0,col-3);
        PAINT(SEG)(0,col);
        PAINT(SEG)(1,col);
        if (third) PAINT(SEG)(2,col);
        PAINT(SEG)(3,col);
    } else if (!line) {
        PAINT(SEG)(0,22);
        if (!minus) PAINT(SEG)(1,22);
        PAINT(SEG)(2,22);
        PAINT(SEG)(3,21);
        if (third) PAINT(SEG)(3,22);
    } else {
        u8 row = line == 1 ? 0 : 2;
        PAINT(SEG)(row+1,14);
        if (!minus) PAINT(SEG)(row,14);
        PAINT(SEG)(line == 1 ? 0 : 3,15);
        PAINT(SEG)(row,line == 1 ? 17 : 16);
        if (third) PAINT(SEG)(line,15);
    }
}
static void digits(u8 line, u8 left, u8 right) {
    if (M(V2)) {
        u8 col = 20 - line*6;
        PAINT(GLASS2)(left,col);
        PAINT(GLASS2)(right,col+2);
    } else if (!line) {
        PAINT(UPPER)(left,25);
        PAINT(UPPER)(right,23);
    } else {
        PAINT(LEFT)(left,2-line);
        PAINT(RIGHT)(right,2-line);
    }
}

#ifdef X1C
#include "glass.h"
#endif
/* Three rows share the same signed scale in thirds. Retain the native
 * digit functions and fraction electrodes on both generations of glass. */
__attribute__((section(".comp"), used))
void comp(u8 n, u8 focused, u8 line) {
    u8 minus = n < 18, mark = 14, whole = 14, f = 0;
    if ((u8)(n-9) <= 18) {
        whole = 0;
        f = minus ? 18-n : n-18;
        while (f >= 3) { f -= 3; ++whole; }
        mark = minus && whole ? 18 : 16;
        if (!whole) {
            u8 mode = M(FOCUS);
            if (n != 18 || !focused || (mode != 6 && (u8)(mode-16) > 2)) whole = 16;
        }
    }
    if (f) fraction(line,minus,f == 1);
    digits(line,mark,whole);
}
#endif
