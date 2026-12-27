/* First-generation XPro. The original dial handler and C.Fn page own
 * selection/edit state. The foreground task alone sends or changes tuning. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef volatile u8 *Bytes;
#define DM_SEGMENTS
#include "../../shared/trigger_menu.h"

struct Board {
    volatile struct TriggerMenu *s;
    Bytes index,prefs,flags,cache,channel,key,shot,busy,multi;
    volatile u16 *timer;
    void (*glyph)(u32,u32,u32,u32);
    void (*send)(u32,u32,u32);
    void (*write)(u32,u32);
    void (*tune)(u32);
    void (*cmd)(u32);
    void (*wait)(u32);
    u32 (*read)(u32);
    u8 first,options,mask,scale;
    u8 labels[28][4];
};
_Static_assert(sizeof(struct Board) == 188, "control profile");
#define S (b->s)

static u8 ready(const struct Board *b) {
    u8 shot = *b->shot & 15;
    return b->index[-2] == 1 && b->index[-1] == 1 && !*b->busy
        && shot != 8 && shot != 10 && *b->channel < 32;
}

#include "banks.h"

/* Read status only. Never displace an active TX or change the saved CH.
 * Each round covers one channel and restores the previous RF state. */
static u8 sample(const struct Board *b) {
    volatile struct Survey *q = &S->survey;
    u8 ch = *b->channel, samples[QS_SAMPLE], ok = 0;
    if (q->completed >= QS_TOTAL || ch >= 32) return 0;
    u32 flags;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(flags) :: "memory");
    u8 original = b->read(0xf5) & 31;
    if (ready(b) && (original == 1 || original == 13) && original == (b->read(0xf5)&31)) {
        b->cmd(0x36);  /* SIDLE before changing FREQ and calibrating */
        b->tune(q->completed / QS_ROUNDS);
        b->cmd(0x34);
        b->wait(600);
        u8 i = 0;
        while (i < QS_SAMPLE && (b->read(0xf5)&31) == 13) {
            samples[i++] = b->read(0xf4);
            b->wait(40);
        }
        b->cmd(0x36);
        b->cmd(0x3a);
        b->tune(ch);
        if (original == 13) b->cmd(0x34);
        ok = i == QS_SAMPLE;
    }
    __asm__ volatile("msr primask,%0" :: "r"(flags) : "memory");
    if (!ok || !ready(b) || *b->channel != ch) return 0;
    survey_add(q,samples);
    return 1;
}

static void word(const struct Board *b, u8 n, u8 line, u8 x) {
    for (u8 i = 0; i < 4; ++i) {
        u8 glyph = b->labels[n][i];
        if (glyph < 131) b->glyph(line,x,glyph,0);
        x += 8;
    }
}

static void draw(const struct Board *b, u8 row, u8 base) {
    volatile struct DialMenu *s = &S->dial;
    volatile struct LampCue *p = row < DM_LED ? &s->head : &s->led;
    u8 id = row >= base ? row-base+12 : row;
    u8 v = 0, text = 26;
    word(b,id,13,16);
    if (b->index[-1]) b->glyph(13,68,65,0);
    if (id == 0 || id == 4) {
        b->glyph(13,88,p->group,0);
        return;
    }
    if (id == 1 || id == 5) text = p->key == LF_ON ? 17 : p->key == LF_LEVEL ? 18 : 19;
    else if (id == 2 || id == 6) {
        if (p->key != LF_ON) v = p->value;
        else text = p->value ? 20 : 21;
    } else if (id == 8 || id == 10) {
        if (id == 10 && s->status == DM_SAVED) text = 27;
        else if (id == 10 && s->status == DM_CLEAR) text = 21;
        else v = s->slot+1;
    } else if (id == 9) v = p->gap;
    else if (id < 12) {
        if (s->status >= DM_PLAY && s->status <= DM_CHECK) text = 22+s->status-DM_PLAY;
    } else if (id <= 14) {
        if (id > 12 && (S->status>>2) == id-12) text = (S->status&3) == TM_OK ? 27 : 25;
        else v = S->slot+1;
    } else if (id == 15) {
        if (S->action) v = S->survey.completed/QS_ROUNDS+1;
        else if (S->survey.completed == QS_TOTAL) text = 27;
        else if (S->survey.completed == QS_ERROR) text = 25;
    } else if (S->survey.completed == QS_TOTAL && S->survey.selected < 8) {
        v = S->survey.picks[S->survey.selected];
        b->glyph(13,49,S->survey.selected+1,0);
    } else text = 21;
    if (v) {
        u8 tens = 0;
        if (v >= 100) { b->glyph(13,88,1,0); v -= 100; }
        while (v >= 10) { v -= 10; ++tens; }
        b->glyph(13,96,tens,0);
        b->glyph(13,104,v,0);
        if ((id == 2 || id == 6) && p->key == LF_COLOR) {
            b->glyph(13,112,0,0);
            b->glyph(13,120,0,0);
        }
    } else word(b,text,13,88);
}

void pages(const struct Board *b, u32 action) {
    u8 row = *b->index - b->first;
    const u8 options = 6 | (b->options & DM_PROGRAM);
    u8 base = tm_count(options);
    if (action >= DM_RESET || S->dial.tag != 0xb7) {
        tm_reset(S);
        if (action == 7) erase_banks(b);
        if (action >= DM_POLL) return;
    }
    if (action == DM_POLL && !S->action && !S->dial.armed) return;
    if (row >= base+TM_ROWS) goto stop;
    if (action == DM_VIEW) {
        draw(b,row,base);
        return;
    }
    if (!ready(b)) goto stop;
    if (action != DM_POLL) {
        tm_turn(S,row,action,options);
        S->channel = *b->channel;
        S->id = b->prefs[9];
        S->network = *b->key;
        return;
    }
    u8 op = S->action;
    if (S->channel != *b->channel || S->id != b->prefs[9] || S->network != *b->key
        || (op && row != base+op)) goto stop;
    if (op == TM_SCAN) {
        if (!sample(b)) goto stop;
        if (S->survey.completed == QS_TOTAL) S->action = 0;
    } else if (op == TM_KEEP || op == TM_LOAD) {
        S->action = 0;
        S->status = (op<<2) | (bank(b, op == TM_KEEP) ? TM_OK : TM_ERR);
    } else if (dm_event(&S->dial,row,DM_POLL,options)) {
        volatile struct LampCue *p = &S->dial.packet;
        b->send(p->group,p->key,p->value);
    }
    return;
stop:
    tm_stop(S);
}
