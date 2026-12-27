/* One modal foreground editor. Native press and release must hit the same
 * control. An edit never transmits. The host's normal update takes one
 * addressed packet per tick while this page is visible in TX mode. */
#include "../../shared/dial_menu.h"
typedef struct {
    u8 page, row, mount, profile;
    u32 network;
    struct DialMenu menu;
} Lighting;
#define L ((volatile Lighting *)0x2001fcc0u)
#define MENU (&L->menu)
_Static_assert(sizeof(Lighting) <= 64, "lighting overlaps host state");
#define PROFILE B(0x200000bcu)
#define NETWORK W(0x20000828u)

static u8 options(void) {
    return (WZ ? 3 : 5) | DM_LENS | (PROGRAM ? DM_PROGRAM : 0);
}
static int ready(void) {
    return visible() && B(0x20000828u)==3 && MOUNT<=1 &&
        !(B(0x200000a5u)&128) && !(B(0x2000009du)&16) &&
        !B(0x20000ab7u+2*R_MODEL) && !B(0x20000b70u+2*R_MODEL) &&
        !B(0x20000b86u+2*R_MODEL) && !B(0x2001fdb4u);
}
static void leave(void) {
    dm_stop(MENU);
    L->page=0;
}
static void tick(void) {
    if (!L->page) return;
    if (!visible()) { leave(); return; }
    if (!MENU->armed) return;
    if (!ready() || L->network!=NETWORK || L->mount!=MOUNT || L->profile!=PROFILE ||
        L->row/4+1!=L->page) {
        dm_stop(MENU);
        refresh();
        return;
    }
    if (dm_event(MENU,L->row,DM_POLL,options())) {
        const volatile struct LampCue *p=&MENU->packet;
        emit_addressed(MOUNT+p->group-10,p->key,p->value);
    }
    if (!MENU->armed) refresh();
}

enum { LIGHT_OPEN=10, LIGHT_BACK, LIGHT_HEAD, LIGHT_LED, LIGHT_CUES, LIGHT_KEYS };
static int lamp_hit(int x,int y) {
    if (!L->page) return x>=130 && x<=189 && y>=36 && y<64 ? LIGHT_OPEN : -1;
    if (x<0 || x>=320 || y<0 || y>=171) return -1;
    if (y<34) {
        if (x<80) return LIGHT_BACK;
        if (x<160) return LIGHT_HEAD;
        return PROGRAM ? LIGHT_BACK+x/80 : -1;
    }
    if (y>=170 || (x>=68 && x<252)) return -1;
    return LIGHT_KEYS + (y-34)/34*2 + (x>=252);
}
static void lamp_touch(unsigned i) {
    if (i==LIGHT_OPEN && !L->page) {
        dm_event(MENU,0,DM_STOP,options());
        L->page=1;
        L->row=0;
    } else if (!L->page) return;
    else if (i<LIGHT_HEAD) leave();
    else if (i<=LIGHT_CUES) {
        if (i!=LIGHT_HEAD && !PROGRAM) return;
        dm_stop(MENU);
        L->page=i-LIGHT_HEAD+1;
        L->row=(L->page-1)*4;
    } else if (i<LIGHT_KEYS+8) {
        unsigned part=i-LIGHT_KEYS;
        L->row=4*(L->page-1)+part/2;
        dm_event(MENU,L->row,(part&1)?DM_PLUS:DM_MINUS,options());
        if (MENU->armed) {
            L->mount=MOUNT;
            L->network=NETWORK;
            L->profile=PROFILE;
            if (!ready()) dm_stop(MENU);
        }
    }
    refresh();
}
static void tile(u32 ctx,Area a,const char *s,int active) {
    box(ctx,a,active?0x1267:0x39c7,5);
    caption(ctx,a,s,active?0x6ff3:0xffff);
}
static void display_led(u32 ctx) {
    if (!L->page) {
        tile(ctx,(Area){130,36,189,63},"LED",1);
        return;
    }
    box(ctx,(Area){0,0,319,171},0x0841,0);
    const char *titles[]={"Back","Head","LED","Steps"};
    unsigned tabs=PROGRAM?4:2;
    for (unsigned i=0;i<tabs;i++)
        tile(ctx,(Area){i*80+1,0,i*80+78,32},titles[i],L->page==i);
    for (unsigned i=0;i<4;i++) {
        unsigned row=(L->page-1)*4+i, y=35+i*34;
        dm_event(MENU,row,DM_VIEW,options());
        char title[5],value[5];
        for (unsigned j=0;j<4;j++) {
            title[j]=MENU->name[j];
            value[j]=MENU->value[j];
        }
        title[4]=value[4]=0;
        u16 color=row==L->row?0xfea0:0xffff;
        int save=row==DM_SAVE, action=row==DM_APPLY || row==DM_SEND || row==DM_RUN;
        caption(ctx,(Area){68,y,159,y+31},title,color);
        caption(ctx,(Area){160,y,251,y+31},action && !ready()?"TX?":value,color);
        tile(ctx,(Area){1,y,66,y+31},action?"Stop":save?"Clear":"-",0);
        tile(ctx,(Area){253,y,318,y+31},action?"Go":save?"Save":"+",1);
    }
}
