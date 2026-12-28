#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef struct {s16 l,t,r,b;} Area;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define FN(p,result,...) ((result (*)(__VA_ARGS__))((p) | 1u))
#define WZ 0
#define MOUNT B(0x200000c9u)
#if R_MODEL
#define GLYPH 0x0806afd0u
#define BITMAP 0x08047920u
#define FACE 0x0806a9d0u
#define INIT 0x08043aecu
#define DRAW 0x08043524u
#define SEND 0x08022e80u
#define RESUME "0x080980f5"
#else
#define GLYPH 0x0806b248u
#define BITMAP 0x08047998u
#define FACE 0x0806ac48u
#define INIT 0x08043b64u
#define DRAW 0x0804359cu
#define SEND 0x08022dbcu
#define RESUME "0x08096593"
#endif
#define CFG (GLYPH+0x2df0)
#define PROGRAM (B(CFG+12)==1)
#define PULSES (B(CFG+24)==1)
static int visible(void) {
    return R_MODEL?B(0x1000fcdau)==1:W(0x1000fa44u)!=0;
}
static void refresh(void) {
    if (!visible()) return;
    if (R_MODEL) FN(0x080aa314,void,void)();
    else FN(0x0804e398,void,u32)(W(0x1000fa44u));
}
static void emit_addressed(unsigned row,unsigned key,unsigned value) {
    FN(SEND,void,unsigned,unsigned,unsigned)(row,key,value);
}
static void box(u32 ctx,Area a,u16 color,u8 radius) {
    union {u32 w[14];u16 h[28];u8 b[56];} style;
    for (unsigned i=0;i<14;i++) ((volatile u32 *)&style)[i]=0;
    style.h[0]=radius;
    style.b[3]=255;
    style.h[2]=color;
    FN(W(ctx+16),void,u32,void *,const Area *)(ctx,&style,&a);
}
static void caption(u32 ctx,Area a,const char *s,u16 color) {
    union {u32 w[8];u16 h[16];u8 b[32];} style;
    FN(INIT,void,void *)(&style);
    /* Only the localized mode-link tile uses the host's 17 px Chinese face. */
    u32 face=a.l==192 && (u8)*s>=0x80?(R_MODEL?0x08064f34u:0x080651acu):FACE;
    style.w[0]=face;
    style.h[6]=color;
    style.b[28]=2;
    a.t+=(a.b-a.t+1-*(const s16 *)(face+8))/2;
    FN(DRAW,void,u32,void *,const Area *,const char *,void *)(ctx,&style,&a,s,0);
}
#include "lights.h"

int lamp_target(int x,int y) {
    int i=lamp_hit(x,y);
    return L->page || i>=0 ? i : FN(W(CFG),int,int,int)(x,y);
}
void lamp_choose(unsigned i) {
    if (L->page || i>=LIGHT_OPEN) lamp_touch(i);
    else FN(W(CFG+4),void,unsigned)(i);
}
void lamp_x5_refresh(void) {
    FN(W(CFG+8),void,void)();
    tick();
}
__attribute__((naked)) static void render(u32 event __attribute__((unused))) {
    __asm__ volatile("push.w {r4-r11,lr}\n ldr pc,=" RESUME "\n .ltorg\n");
}
void lamp_draw(u32 event) {
    render(event);
#if !R_MODEL
    if (W(event)!=W(0x1000fa44u) || W(event)!=W(event+4)) return;
    if ((B(event+8)&127)==33) leave();
    if ((B(event+8)&127)!=22) return;
    event=W(event+16);
#endif
    if (event) display_led(event);
}
#define RESET_HOOK(name,offset) \
__attribute__((naked)) void lamp_##name(void) { \
    __asm__ volatile("push {r0,r1,r2}\n ldr r0,=0x2001fcc0\n movs r1,#0\n" \
        "str r1,[r0]\n str r1,[r0,#12]\n str r1,[r0,#52]\n ldr r0,=%c0\n ldr r1,[r0]\n" \
        "str r1,[sp,#8]\n pop {r0,r1,pc}\n" : : "i"(CFG+offset)); \
}
RESET_HOOK(boot,16)
RESET_HOOK(reset,20)

/* The host already resolves Unicode, aliases and fallback fonts. Translate
 * the resulting byte offset to an independently coded glyph. Read-only
 * bitmap data is consumed synchronously by its native 4-bit rasterizer. */
typedef struct {u16 plain,stored;} Index;
#define INDEX ((const Index *)GLYPH)
/* The two 4-bit fonts share one symbol table at the start of the title bank. */
#define ALPHABET ((const u8 *)(FACE-12860))
#define PIXELS ((u8 *)0x2001fbc0u)
const u8 *lamp_bitmap(u32 font,u32 cp) {
    u32 addr=FN(BITMAP,u32,u32,u32)(font,cp);
    if (addr<GLYPH || addr>=GLYPH+17585) return (const u8 *)addr;
    unsigned a=0,b=124;
    while (a+1<b) {
        unsigned mid=(a+b)/2;
        if (INDEX[mid].plain>addr-GLYPH) b=mid;
        else a=mid;
    }
    unsigned remaining=INDEX[b].plain-INDEX[a].plain;
    unsigned in=INDEX[a].stored,end=INDEX[b].stored;
    if (INDEX[a].plain!=addr-GLYPH || remaining>242 || in<500 || in>=end || end>0x2df0)
        return 0;
    unsigned out=0;
    while (in<end) {
        unsigned token=B(GLYPH+in++);
        if (token<112) {
            if (out>=remaining) return 0;
            PIXELS[out++]=ALPHABET[token];
        } else if (token<128) {
            unsigned count=token-111;
            if (in+count>end || out+count>remaining) return 0;
            while (count--) PIXELS[out++]=B(GLYPH+in++);
        } else if (token<192) {
            unsigned count=(token&31)+2;
            if (out+count>remaining) return 0;
            while (count--) PIXELS[out++]=token<160?0:255;
        } else {
            if (in==end) return 0;
            unsigned back=B(GLYPH+in++),count=token-189;
            if (!back || back>out || out+count>remaining) return 0;
            while (count--) {PIXELS[out]=PIXELS[out-back];out++;}
        }
    }
    return out==remaining?PIXELS:0;
}
