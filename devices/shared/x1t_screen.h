/* Logical seven-segment masks. Each board routes them to its existing glass;
 * the physical group/star electrode is never used for numbers. */
#ifndef LF_X1T_SCREEN_H
#define LF_X1T_SCREEN_H

enum { A=10, B, C, D, E, F, BLANK, N, DASH, U, S, T, Y, O, L, H, P, R };
#define PAIR(x,y) (((u16)(x)<<8) | (y))
static u16 pair(u8 i) {
    u8 k = 0;
    while (i >= 10) { i -= 10; ++k; }
    return PAIR(k ? k : BLANK, i);
}
static void x1t_screen(volatile struct TriggerMenu *s, u8 row, u8 options,
                       u16 *label, u16 *digits) {
    volatile struct DialMenu *m = &s->dial;
    volatile struct LampCue *p = row >= DM_LED ? &m->led : &m->head;
    u16 name, value;
    if (row >= tm_count(options)) {
        row -= tm_count(options);
        volatile struct Survey *q = &s->survey;
        if (row == TM_SCAN) {
            name = PAIR(S,C);
            value = q->completed == QS_TOTAL ? PAIR(O,N) :
                q->completed == QS_ERROR ? PAIR(E,R) :
                s->action == TM_SCAN ? pair(q->completed / QS_ROUNDS + 1) : PAIR(DASH,DASH);
        } else if (row == TM_RESULT) {
            name = PAIR(C, q->selected+1);
            value = q->completed == QS_TOTAL && q->selected < 8 ?
                pair(q->picks[q->selected]) : PAIR(DASH,DASH);
        } else {
            name = row == TM_SLOT ? PAIR(B,A) : row == TM_KEEP ? PAIR(B,S) : PAIR(B,L);
            value = pair(s->slot+1);
            if (row && (s->status >> 2) == row)
                value = (s->status & 3) == TM_OK ? PAIR(O,N) : PAIR(E,R);
        }
    } else if (row == DM_HEAD || row == DM_LED) {
        name = row ? PAIR(L,E) : PAIR(H,D);
        value = PAIR(BLANK,p->group);
    } else if (row == DM_FIELD || row == DM_KIND) {
        name = PAIR(T,Y);
        value = p->key == LF_LEVEL ? PAIR(D,L) : p->key == LF_COLOR ? PAIR(C,T) : PAIR(L,P);
    } else if (row == DM_ADJ || row == DM_SET) {
        name = PAIR(A,D);
        value = p->key == LF_ON ? PAIR(O,p->value ? N : F) :
            p->value == 100 ? PAIR(F,L) : pair(p->value);
    } else if (row == DM_STEP || row == DM_GAP || row == DM_SAVE) {
        name = row == DM_STEP ? PAIR(S,T) : row == DM_GAP ? PAIR(D,T) : PAIR(S,A);
        value = pair(row == DM_GAP ? p->gap : m->slot+1);
        if (row == DM_SAVE && m->status == DM_SAVED) value = PAIR(O,N);
        if (row == DM_SAVE && m->status == DM_CLEAR) value = PAIR(C,L);
    } else {
        name = row == DM_RUN ? PAIR(R,N) : PAIR(S,D);
        value = m->status == DM_PLAY ? PAIR(P,L) : m->status == DM_CHECK ? PAIR(E,R) :
            m->status == DM_HALT ? PAIR(S,T) : m->status == DM_DONE ? PAIR(O,N) : PAIR(DASH,DASH);
    }
    *label = name;
    *digits = value;
}
#endif
