/* The menu clock is the existing foreground service, never an interrupt.
 * Physical row numbers are indices relative to the first HEAD page. */
#ifndef LF_TRIGGER_MENU_H
#define LF_TRIGGER_MENU_H
#include "dial_menu.h"
#include "quiet_channels.h"

enum { TM_SLOT, TM_KEEP, TM_LOAD, TM_SCAN, TM_RESULT, TM_ROWS };
enum { TM_NONE, TM_OK, TM_ERR };
struct TriggerMenu {
    struct DialMenu dial;
    struct Survey survey;
    u8 slot, status, action, channel, id, network;
};

static u8 tm_count(u8 options) { return options & DM_PROGRAM ? 12 : 4; }
static void tm_reset(volatile struct TriggerMenu *s) {
    dm_event(&s->dial, 0, DM_RESET, 0);
    s->status = s->slot = s->action = s->survey.completed = s->survey.selected = 0;
}
static void tm_stop(volatile struct TriggerMenu *s) {
    if (s->action == TM_SCAN) s->survey.completed = QS_ERROR;
    dm_stop(&s->dial);
    s->action = TM_SLOT;
}
static void tm_turn(volatile struct TriggerMenu *s, u8 row, u8 action, u8 options) {
    u8 busy = s->dial.armed || s->action;
    u8 offset = tm_count(options);
    s->status = TM_NONE;
    if (row < offset) {
        /* dm_event handles the second click on a running sequence. */
        if (s->action) tm_stop(s);
        dm_event(&s->dial, row, action, options);
        return;
    }
    tm_stop(s);
    u8 up = action == DM_PLUS;
    row -= offset;
    if (row == TM_SLOT) s->slot = dm_next(s->slot, 0, 3, up);
    else if (row == TM_RESULT && s->survey.completed == QS_TOTAL)
        s->survey.selected = dm_next(s->survey.selected, 0, 7, up);
    else if (row <= TM_SCAN && !busy && up) {
        if (row == TM_SCAN) s->survey.completed = 0;
        s->action = row;
    }
}
#endif
