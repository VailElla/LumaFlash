/* One modal foreground editor. Native press and release must hit the same
 * control. An edit never transmits. The host's normal update takes one
 * addressed packet per tick while this page is visible in TX mode. */
#include "../../shared/dial_menu.h"
typedef struct {
    u8 page, row, mount, profile;
    u32 network;
    struct DialMenu menu;
    u8 pulse, ticks;
} Lighting;
#define L ((volatile Lighting *)0x2001fcc0u)
#define MENU (&L->menu)
_Static_assert(sizeof(Lighting) <= 64, "lighting overlaps host state");
_Static_assert(__builtin_offsetof(Lighting,pulse)==52, "lighting reset");
#define PROFILE B(0x200000bcu)
#define NETWORK W(0x20000828u)

/* The head switch, temperature request and INTER are independent of the
 * remote-light page. Keep the board's calibrated levels and timer APIs. */
#define LAMP_INTER B(R_MODEL?0x2000158cu:WZ?0x20001554u:0x20001548u)
#define LAMP_SW B(0x20000ae8u+2*R_MODEL)
#define LAMP_LEVEL B(0x20000ae9u+2*R_MODEL)
#define LAMP_STOP B(0x20000b67u+2*R_MODEL)
#define LAMP_HOLD (0x20000af2u+2*R_MODEL)
#define LAMP_RAMP (*(volatile u16 *)(0x20000bb0u+2*R_MODEL))
#define LAMP_WAIT (*(volatile u16 *)0x2000010eu)
static int local_pwm(unsigned duty) {
    if (!duty && !LAMP_RAMP) return 1;
#if R_MODEL
    FN(0x08020ae4,void,unsigned)(duty);
#else
    unsigned timer=WZ?0x2000184cu:0x20001840u;
    unsigned compare=WZ?0x080197fcu:0x08019810u;
    if (!W(timer) || B(timer+5)) return 0;
    if (FN(compare,unsigned,unsigned,unsigned,unsigned,unsigned)(timer,16,8,duty) ||
        FN(compare+(duty?32:136),unsigned,unsigned,unsigned)(timer,16)) return 0;
#endif
    LAMP_RAMP=duty;
    return 1;
}
static int allow_light(void) {
    return LAMP_SW==1 && !LAMP_STOP && !B(LAMP_HOLD) && !LAMP_WAIT;
}
__attribute__((used)) static void light_release(void) {
    if (L->pulse!=1) return;
    unsigned n=LAMP_LEVEL;
    if (LAMP_INTER || !allow_light() || n>9) {
        if (L->ticks) {
            L->ticks=0;
            local_pwm(0);
        }
        return;
    }
    unsigned duty=R_MODEL?(n?140+(1120*n)/9:182):B((WZ?0x08062716u:0x080622eeu)+n);
    if (local_pwm(duty)) L->ticks=16;
}
/* All six release sites have already accepted the shot and masked IRQs.
 * Tail-call their original delay or HSS setup with all arguments intact. */
#if WZ
#define LOCAL_FN(name) wz_lamp_##name
#define WAIT_FN 0x08036dec
#define HIGH_TX 0x08018c6c
#define HIGH_RX 0x08018da0
#elif R_MODEL
#define LOCAL_FN(name) lamp_##name
#define WAIT_FN 0x08036be0
#define HIGH_TX 0x08018c20
#define HIGH_RX 0x08018d54
#else
#define LOCAL_FN(name) lamp_##name
#define WAIT_FN 0x08036c28
#define HIGH_TX 0x08018c80
#define HIGH_RX 0x08018db4
#endif
#define LAMP_CALL(name,fn) \
__attribute__((naked)) void LOCAL_FN(name)(void) { \
    __asm__ volatile("push {r0-r3,r12,lr}\n bl light_release\n pop {r0-r3,r12,lr}\n" \
                     "ldr pc,=%c0\n" : : "i"((fn)+1)); \
}
LAMP_CALL(fire,WAIT_FN)
LAMP_CALL(high_tx,HIGH_TX)
LAMP_CALL(high_rx,HIGH_RX)

/* X5 digital profiles own their gate writes. The radio burst alone is
 * insufficient: a disabled local row must never trigger a lamp. Restore
 * the exact register-store operand pair at the first PA0 / PA7 edge. */
#define LAMP_GATE(name,src,base) \
__attribute__((naked)) void LOCAL_FN(name)(void) { \
    __asm__ volatile("push {r0-r3,r12,lr}\n mrs r0,apsr\n push {r0,r1}\n" \
                     "bl light_release\n pop {r0,r1}\n msr apsr_nzcvq,r0\n" \
                     "pop {r0-r3,r12,lr}\n str.w " src ",[" base ",#24]\n bx lr\n"); \
}
#if R_MODEL
LAMP_GATE(g95,"r9","r5")
LAMP_GATE(g96r,"r10","r6")
LAMP_GATE(g97r,"r10","r7")
LAMP_GATE(g9br,"r10","r11")
LAMP_GATE(g9b,"r9","r11")
#else
LAMP_GATE(g08,"r0","r8")
LAMP_GATE(g28,"r2","r8")
LAMP_GATE(g96,"r9","r6")
LAMP_GATE(g98,"r9","r8")
#endif

/* Enter after the native thermal task and clamp. Let an outstanding
 * INTER hold or startup delay drain in its original branch. */
__attribute__((used)) static int light_tick(void) {
    if (L->pulse!=1 || LAMP_INTER) {
        L->ticks=0;
        return 0;
    }
    unsigned mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
    if (!allow_light()) L->ticks=0;
    if (L->ticks) --L->ticks;
    if (!L->ticks) local_pwm(0);
    __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
    return !B(LAMP_HOLD) && !LAMP_WAIT;
}
__attribute__((naked)) void LOCAL_FN(task)(void) {
    __asm__ volatile("push {r0,lr}\n bl light_tick\n cmp r0,#0\n pop {r0,lr}\n"
                     "it ne\n popne.w {r4-r10,pc}\n ldr r9,=%c0\n bx lr\n .ltorg\n"
                     : : "i"(LAMP_HOLD));
}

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

#define LINK_TX (B(0x20000828u)==3)
#define LINK_ON (B(0x2001fee0u)==1)
enum { LIGHT_LINK=24, LIGHT_OPEN=10, LIGHT_BACK, LIGHT_HEAD, LIGHT_LED, LIGHT_CUES, LIGHT_FLASH, LIGHT_KEYS };
#if R_MODEL && !WZ
typedef void (*RadioTile)(u32,Area,const char *,int);
#define RADIO_TAB FN(0x08095e40u,int,u32,RadioTile,int,int)
#endif
static int lamp_hit(int x,int y) {
    if (!L->page && LINK_TX && x>=192 && x<320 && y>=36 && y<64) return LIGHT_LINK;
    if (!L->page) return x>=130 && x<=189 && y>=36 && y<64 ? LIGHT_OPEN : -1;
    if (x<0 || x>=320 || y<0 || y>=171) return -1;
#ifdef RADIO_TAB
    int target=RADIO_TAB(0,0,x,y);
    if (target) return target;
#endif
    if (y<34) {
        if (x>=256) return PULSES ? LIGHT_FLASH : -1;
#ifdef RADIO_TAB
        if (x>=112 && !PROGRAM) return -1;
        return LIGHT_BACK+(x>=168?3:x/56);
#else
        if (x>=128 && !PROGRAM) return -1;
        return LIGHT_BACK+x/64;
#endif
    }
    if (y>=170 || (x>=68 && x<252)) return -1;
    return LIGHT_KEYS + (y-34)/34*2 + (x>=252);
}
static void lamp_touch(unsigned i) {
    if (i==LIGHT_LINK && !L->page && LINK_TX) {
        B(0x2001fee0u)=!LINK_ON;
        B(0x20000820u)=1;
        FN(WZ ? 0x080a0800u : R_MODEL ? 0x08069794u : 0x08069a0cu,void,void)();
    } else if (i==LIGHT_OPEN && !L->page) {
        dm_event(MENU,0,DM_STOP,options());
        L->page=1;
        L->row=0;
    } else if (!L->page) return;
#ifdef RADIO_TAB
    else if (i>=25) {
        dm_stop(MENU);
        RADIO_TAB(i,0,0,0);
    }
#endif
    else if (i<LIGHT_HEAD) leave();
    else if (i<=LIGHT_CUES) {
        if (i!=LIGHT_HEAD && !PROGRAM) return;
        dm_stop(MENU);
        L->page=i-LIGHT_HEAD+1;
        L->row=(L->page-1)*4;
    } else if (i==LIGHT_FLASH && PULSES) {
        dm_stop(MENU);
        unsigned mask;
        __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
        L->ticks=0;
        L->pulse=!L->pulse && !LAMP_INTER;
        if (L->pulse) local_pwm(0);
        __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
    } else if (i>=LIGHT_KEYS && i<LIGHT_KEYS+8) {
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
/* A foreground redraw snapshots the editor's two aligned, four-byte
 * captions. The second word supplies a terminator for either caption. */
typedef u32 __attribute__((may_alias)) CaptionWord;
typedef union {u32 words[2]; char text[8];} Caption;
_Static_assert((__builtin_offsetof(Lighting,menu)+__builtin_offsetof(struct DialMenu,name))%4==0,
               "aligned lighting caption");
_Static_assert((__builtin_offsetof(Lighting,menu)+__builtin_offsetof(struct DialMenu,value))%4==0,
               "aligned lighting value");
static void display_led(u32 ctx) {
    if (!L->page) {
        tile(ctx,(Area){130,36,189,63},"LED",1);
        if (LINK_TX) {
            int on=LINK_ON;
#if WZ
            int zh=B(0x20001538u+B(0x200000d8u))==0;
            const char *title=zh?(on?"同步 是":"同步 否"):(on?"TX Link ON":"TX Link OFF");
#else
            const char *title=FN(W(CFG+28),const char *,int)(on);
#endif
            tile(ctx,(Area){192,36,319,63},title,on);
        }
        return;
    }
    box(ctx,(Area){0,0,319,171},0x0841,0);
    static const char *const titles[]={"Back","Head","LED","Steps"};
    unsigned tabs=PROGRAM?4:2;
    for (unsigned i=0;i<tabs;i++)
#ifdef RADIO_TAB
        tile(ctx,(Area){i*56+1,0,i*56+54,32},titles[i],L->page==i);
#else
        tile(ctx,(Area){i*64+1,0,i*64+62,32},titles[i],L->page==i);
#endif
#ifdef RADIO_TAB
    if (PULSES)
        tile(ctx,(Area){265,0,318,32},LAMP_INTER?"INTER":L->pulse?"FL on":"FL off",L->pulse);
    if (RADIO_TAB(ctx,tile,0,0)) return;
#else
    if (PULSES)
        tile(ctx,(Area){257,0,318,32},LAMP_INTER?"INTER":L->pulse?"FL on":"FL off",L->pulse);
#endif
    const char *blocked=B((WZ?0x20001538u:R_MODEL?0x20001570u:0x2000152cu)
                          +B(0x200000d8u))==0?"无发射":"TX?";
    for (unsigned i=0;i<4;i++) {
        unsigned row=(L->page-1)*4+i, y=35+i*34;
        dm_event(MENU,row,DM_VIEW,options());
        Caption title={{*(const volatile CaptionWord *)MENU->name,0}};
        Caption value={{*(const volatile CaptionWord *)MENU->value,0}};
        u16 color=row==L->row?0xfea0:0xffff;
        int save=row==DM_SAVE, action=row==DM_APPLY || row==DM_SEND || row==DM_RUN;
        caption(ctx,(Area){68,y,159,y+31},title.text,color);
        caption(ctx,(Area){160,y,251,y+31},action && !ready()?blocked:value.text,color);
        tile(ctx,(Area){1,y,66,y+31},action?"Stop":save?"Clear":"-",0);
        tile(ctx,(Area){253,y,318,y+31},action?"Go":save?"Save":"+",1);
    }
}
