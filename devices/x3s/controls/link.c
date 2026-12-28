#include "controls.h"

/* Without the KEY page, expose the same control beside LOW and OD.
 * The group grid's focus group serves the physical encoder as well. */
static void link_style(void) {
    int active=selected(LINK_PREF);
    BOARD->fill(LINK_CARD,active?0x444d:0x2124,0);
    BOARD->text(LINK_LABEL,active?"Link +":"Link -");
}
static void link_click(void *event) {
    if (((u8 *)event)[8]!=7 || ((Obj *)event)[1]!=LINK_CARD) return;
    choose(LINK_PREF,!selected(LINK_PREF));
    *BOARD->dirty=1;
    ((void (*)(void))0x080f5721u)();
    link_style();
}
void x3p_link(Obj parent) {
    if (!ALT_LINK) return;
    Obj card=BOARD->card(parent,1,287,382,74,54);
    LINK_CARD=card;
    if (!card) return;
    BOARD->opacity(card,255,0);
    BOARD->radius(card,12,0);
    Obj label=BOARD->label(card,9,0,0,BOARD->font,0xffff,"");
    if (!label) return;
    LINK_LABEL=label;
    link_style();
    BOARD->listen(card,link_click,0,0);
}

void x3p_focus(Obj group, Obj palette) {
    BOARD->focus_add(group, palette);
    for (unsigned i = 0; i < 2; ++i)
        if (((Obj volatile *)0x2005fd90u)[i]) BOARD->focus_add(group, ((Obj volatile *)0x2005fd90u)[i]);
    if (ALT_LINK && LINK_CARD) BOARD->focus_add(group, LINK_CARD);
}
