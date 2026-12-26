/* iT32, iT32R and WZ foreground display. E6 carries a sender FEC index,
 * never a flash level. The IRQ publishes the address and the pending
 * value together. Only the foreground may enter the LVGL redraw path.
 * Snapshot the local dial at receipt. A later edit wins, even before redraw. */
void ECHO_HANDLER(unsigned group,unsigned key,unsigned value,unsigned selected) {
    if (key==0xb1 || key==0xbc) {
        if (key==0xb1 ? value!=0 : value==0xff) E->pending=E->active=0;
        return;
    }
    if (group!=selected || group<10 || group>13 || value<0xa0 || value>0xb2 ||
        MODE!=4 || !ECHO_AUTO || !IN_TTL) return;
    E->published=ADDRESS;
    E->local=LOCAL;
    E->pending=(value-0xa0)+1;
}
static void receive_echo(void) {
    if (ECHO_VIEW!=2 || MODE!=4 || !IN_TTL) {
        E->pending=E->active=0;
        return;
    }
#ifdef ECHO_BUSY
    if (ECHO_BUSY) return;
#endif
    unsigned irq;
    __asm__ volatile("mrs %0,primask\n cpsid i":"=r"(irq)::"memory");
    unsigned pending=E->pending;
    E->pending=0;
    unsigned before=E->active;
    unsigned old=E->value;
    if (pending && pending<=19 && ECHO_AUTO && E->published==ADDRESS && E->local==LOCAL) {
        E->owner=ADDRESS;
        E->value=2*(10-(int)pending);
        E->active=1;
    } else if (pending || !ECHO_AUTO || E->owner!=ADDRESS || E->local!=LOCAL) E->active=0;
    __asm__ volatile("msr primask,%0"::"r"(irq):"memory");
    if ((before!=E->active || old!=E->value) && ECHO_WIDGET)
        FN(ECHO_REDRAW,void,void)();
}
