/* The two native Boolean EEPROM fields retain bit zero. Never expose
 * the power markers to the settings array or to the radio. */
#include "controls.h"
#if R_MODEL
#define NEXT_LOW "0x080147db"
#define NEXT_OD "0x080147e5"
#define READ_LOW "0x08040993"
#define READ_OD "0x0804099d"
#define RESET "0x080152c1"
#define TARGET 0x080a8ad8
#define CHOOSE 0x080a920a
#define FACE 0x0806a9d0
#define INIT 0x08043aec
#define DRAW 0x08043524
#else
#define NEXT_LOW "0x0801486f"
#define NEXT_OD "0x08014879"
#define READ_LOW "0x08040a0b"
#define READ_OD "0x08040a15"
#define RESET "0x0801535d"
#define TARGET 0x080963b4
#define CHOOSE 0x0809640c
#define FACE 0x0806ac48
#define INIT 0x08043b64
#define DRAW 0x0804359c
#endif
#define WZ 0
#include "../x5/host.h"
#define APPEND(name,addr,offset,on,off,next) \
__attribute__((naked)) void it_##name(void) { \
    __asm__ volatile( \
    "push {r2,r3}\n ldr r3,=" addr "\n ldrb r3,[r3]\n" \
    "cmp r3,#" on "\n it ne\n movne r3,#" off "\n and r2,r2,#1\n orrs r3,r2\n" \
    "strb r3,[r0,#" offset "]\n pop {r2,r3}\n ldr pc,=" next "\n"); \
}
#define EXTRACT(name,addr,offset,on,off,next) \
__attribute__((naked)) void it_##name(void) { \
    __asm__ volatile( \
    "push {r2,r3}\n ldrb r1,[r4,#" offset "]\n bic r2,r1,#1\n" \
    "cmp r2,#" on "\n it ne\n movne r2,#" off "\n ldr r3,=" addr "\n" \
    "strb r2,[r3]\n and r1,r1,#1\n pop {r2,r3}\n ldr pc,=" next "\n"); \
}
#if R_MODEL
/* Only the marked radio overlay contributes a fourth header control.
 * The slot is a build property. Keep the choice separate from KEY.
 * Both old OD markers are still accepted, bit zero belongs to the device. */
#define AR_BUILD (B(0x0808abcbu)==0xa5)
#define AR_SLOT B(0x0808abcau)
#define AR_PREF B(0x2001ff59u)
#define AR_ACTIVE (B(0x2001ff58u)==2)
#define AR_ALERT B(0x2001ff4du)
__attribute__((naked)) void it_pack_od(void) {
    __asm__ volatile(
        /* Bits 3 and 4 were staged by it_save_rf. Preserve native bit 0. */
        "push {r2,r3}\n and r2,r2,#1\n ldrb r3,[r0,#78]\n orrs r2,r3\n"
        "ldr r3,=0x2001ff59\n ldrb r3,[r3]\n cmp r3,#1\n it eq\n orreq r2,r2,#4\n"
        "ldr r3,=0x2001fd81\n ldrb r3,[r3]\n cmp r3,#74\n it eq\n orreq r2,r2,#2\n"
        "strb r2,[r0,#78]\n pop {r2,r3}\n ldr pc,=" NEXT_OD "\n");
}
__attribute__((naked)) void it_read_od(void) {
    __asm__ volatile(
        "push {r2,r3}\n ldrb r1,[r4,#78]\n bic r2,r1,#1\n and r1,r1,#1\n"
        /* Translate the new tag to the four existing OD/AR markers. */
        "lsrs r3,r2,#5\n cmp r3,#3\n bne 1f\n tst r2,#4\n ite eq\n"
        "moveq r3,#0xb4\n movne r3,#0x36\n tst r2,#2\n it ne\n eorne r3,r3,#0xfe\n mov r2,r3\n 1:\n"
        "cmp r2,#0x36\n it ne\n cmpne r2,#0xc8\n ite eq\n moveq r3,#1\n movne r3,#0\n"
        "push {r1}\n ldr r1,=0x2001ff59\n strb r3,[r1]\n pop {r1}\n"
        "cmp r2,#0x4a\n it ne\n cmpne r2,#0xc8\n ite eq\n moveq r2,#74\n movne r2,#180\n"
        "ldr r3,=0x2001fd81\n strb r2,[r3]\n pop {r2,r3}\n ldr pc,=" READ_OD "\n");
}
#else
APPEND(pack_od,"0x2001fd81","78","74","180",NEXT_OD)
EXTRACT(read_od,"0x2001fd81","78","74","180",READ_OD)
#endif
__attribute__((naked)) void it_reset(void) {
    __asm__ volatile(
    "strb r0,[r9,#25]\n push {r0,r1}\n ldr r0,=0x2001fd80\n"
#if R_MODEL
    "ldr r1,=0x2001ff59\n movs r0,#0\n strb r0,[r1]\n ldr r1,=0x2001fd94\n strh r0,[r1]\n ldr r0,=0x2001fd80\n"
#endif
    "movw r1,#0xb468\n strh r1,[r0]\n ldr r0,=0x2001fda0\n movs r1,#0x5a\n str r1,[r0]\n movs r1,#0\n str r1,[r0,#20]\n str r1,[r0,#28]\n ldr r0,=0x2001fee0\n str r1,[r0]\n pop {r0,r1}\n ldr pc,=" RESET "\n");
}

int it_target(int x,int y) {
    if (y>=0 && y<34) {
        if (x>=54 && x<141) return 7;
#if R_MODEL
        if (AR_BUILD) {
            if (x>=143 && x<202) return 5;
            if (x>=204 && x<255) return 8;
            if (x>=257 && x<319) return 6;
            return -1;
        }
#endif
        if (x>=143 && x<229) return 5;
        if (x>=231 && x<319) return 6;
    }
    return FN(TARGET,int,int,int)(x,y);
}

void it_choose(unsigned i) {
    if (i<5) {
        FN(CHOOSE,void,unsigned)(i);
        return;
    }
#if R_MODEL
    if (i>7 && !(i==8 && AR_BUILD)) return;
#else
    if (i>7) return;
#endif
    FOCUS=i;
    FAILED=0;
    if (i==5) LOW=low()?OFF_LOW:ON_LOW;
    else if (i==7) x5_toggle();
#if R_MODEL
    else if (i==8) {
        AR_PREF=!AR_PREF;
        if (B(0x20001570u+B(0x200000d0u))) FN(LINK_EDIT,void,void)();
    }
#endif
    else OD=boost()?OFF_OD:ON_OD;
    SCENE_ERROR=0;
    it_guard();
    DIRTY=1;
#if R_MODEL
    FN(0x080aa314,void,void)();
#else
    FN(0x0804e398,void,u32)(W(0x1000fa44u));
#endif
}

typedef struct {s16 x,y,right,bottom;} Area;
static void label(void *ctx,int left,int right,const char *s,u16 color) {
    union {u32 w[8];u16 h[16];u8 b[32];} style;
    FN(INIT,void,void *)(&style);
    style.w[0]=FACE;
    style.h[6]=color;
    style.b[28]=2;
    Area a={left,(34-*(const s16 *)(FACE+8))/2,right,33};
    FN(DRAW,void,void *,void *,const Area *,const char *,void *)(ctx,&style,&a,s,0);
}
void it_header(void *ctx) {
    if (FAILED) {
        label(ctx,54,316,"Save failed",0xfba0);
        return;
    }
    label(ctx,54,140,SCENE_ERROR?"RANGE":x5_label(),SCENE_ERROR||FOCUS==7?0xfea0:DOCK->state==2?0x57d0:0xffff);
#if R_MODEL
    if (AR_BUILD) {
        char ar[]="AR-";
        if (AR_ACTIVE) ar[2]='0'+(AR_SLOT&3);
        label(ctx,143,201,low()?"LOW+":"LOW-",FOCUS==5?0xfea0:low()?0x57d0:0xce59);
        label(ctx,204,254,AR_ACTIVE&&AR_ALERT?"ATK":ar,FOCUS==8?0xfea0:AR_ACTIVE?0x57d0:0xce59);
        label(ctx,257,318,boost()?"OD+":"OD-",FOCUS==6?0xfea0:boost()?0x57d0:0xce59);
        return;
    }
#endif
    label(ctx,143,228,low()?"LOW ON":"LOW OFF",FOCUS==5?0xfea0:low()?0x57d0:0xce59);
    label(ctx,231,318,boost()?"OD ON":"OD OFF",FOCUS==6?0xfea0:boost()?0x57d0:0xce59);
}

#if !R_MODEL
unsigned it_factory(void) {
    unsigned result=FN(0x0809fbe0,unsigned,void)();
    if (!result) {
        FN(0x08096906,void,void)();  /* Restore any temporary camera profile. */
        FN(0x0809415a,void,void)();  /* Reload the newly initialized journal. */
        B(0x1000fa53u)=B(0x1000fa54u)=B(0x1000fa55u)=0;
    }
    return result;
}
#endif

void it_x5_refresh(void) {
#if R_MODEL
    FN(0x0801fedc,void,void)();
    if (x5_redraw()) FN(0x080aa314,void,void)();
#else
    FN(0x0801febc,void,void)();
    if (x5_redraw() && W(0x1000fa44u))
        FN(0x0804e398,void,u32)(W(0x1000fa44u));
#endif
}

/* Share the existing display-control bank so the lighting page can retain
 * its native 17 px TTL fallback glyphs in the separate tight bitmap bank. */
#define LINK_LABEL __attribute__((section(".rodata.linkcaption"),aligned(1)))
static const char link_cn_on[] LINK_LABEL="同步 是", link_cn_off[] LINK_LABEL="同步 否";
static const char link_en_on[] LINK_LABEL="TX Link ON", link_en_off[] LINK_LABEL="TX Link OFF";
__attribute__((section(".text.linked"))) const char *it_link_caption(int on) {
    unsigned settings=R_MODEL?0x20001570u:0x2000152cu;
    int zh=B(settings+B(0x200000d8u))==0;
    return zh?(on?link_cn_on:link_cn_off):(on?link_en_on:link_en_off);
}

#if R_MODEL
/* Laid out first in the R display bank. The lamp panel supplies its own
 * tile painter, so both menus share the same font, clip and hit regions. */
typedef void (*Tile)(u32,Area,const char *,int);
#define PAGE B(0x2001fcc0u)
#define NEAR B(POWER+20)
#define BLOCK B(POWER+21)
__attribute__((section(".text.rf")))
int it_rf(u32 ctx,Tile draw,int x,int y) {
    if (draw) {
        draw(ctx,(Area){226,0,263,32},"RF",PAGE==4);
        if (PAGE!=4) return 0;
        draw(ctx,(Area){4,38,315,99},NEAR?"Dist 0-30m":"Dist 1-80m",NEAR);
        draw(ctx,(Area){4,105,315,166},BLOCK?"S1/S2 Block":"S1/S2 Allow",BLOCK);
        return 1;
    }
    if (!ctx) {
        if (y<34 && x>=226 && x<264) return 25;
        if (PAGE!=4 || y<34) return 0;
        if (x>=4 && x<=315) {
            if (y>=38 && y<=99) return 26;
            if (y>=105 && y<=166) return 27;
        }
        return -1;
    }
    if (ctx==25) PAGE=4;
    else if (PAGE==4 && (ctx==26 || ctx==27)) {
        if (ctx==26) NEAR=!NEAR;
        else if ((BLOCK=!BLOCK)) {
            B(0x20001570u+B(0x200000d2u))=0;
            B(0x20000b85u)=0;
        }
        DIRTY=1;
    }
    return 0;
}
#endif
