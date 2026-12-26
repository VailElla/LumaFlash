#include "controls.h"
#if R_MODEL
#define SEND "0x0808c465"
#define AGAIN "0x08030bb5"
#define RECEIVE "0x08026db3"
#else
#define SEND "0x080ab15d"
#define AGAIN "0x08030bc1"
#define RECEIVE "0x08026daf"
#endif

void it_packet(void) {
    volatile u8 *frame=(volatile u8 *)0x20000863u;
    if (frame[0]!=0xa9 || frame[2]!=0xbc || frame[3]==OFF) return;
    if (!fits(frame[3])) {
        HOLD=(frame[1]<16?(frame[1]+6)%16+1:17);
        frame[3]=OFF;
    }
}
#define FILTER "push {r0-r3,r12,lr}\n bl it_packet\n pop {r0-r3,r12,lr}\n"
__attribute__((naked)) void it_send(void) {
    __asm__ volatile(FILTER "ldr pc,=" SEND "\n");
}
__attribute__((naked)) void it_repeat(void) {
    __asm__ volatile(FILTER "push {r4,r5,r6,lr}\n movs r0,#140\n ldr pc,=" AGAIN "\n");
}
__attribute__((naked)) void it_receive(void) {
    /* Only reached after the native dispatcher selected a BC update
     * for its own group. OD saturates at normal full on these heads.
     * Preserve FF. Unknown values do not become a usable setting. */
    __asm__ volatile(
    "cmp r2,#100\n bls 1f\n cmp r2,#130\n bhi 2f\n movs r2,#100\n b 1f\n"
    "2: cmp r2,#254\n ite eq\n moveq r2,#0\n movne r2,#255\n"
    "1: strb r2,[r1,r0]\n ldrb r3,[r3]\n ldr pc,=" RECEIVE "\n");
}

/* The older extension record uses seven bits. Newer records have a full
 * byte per power value and a separate enabled mask. Only change V2. */
#if R_MODEL
#define RESTORE "0x080a1601"
#define FAIL "0x080a1651"
#else
#define RESTORE "0x0809f2f5"
#define FAIL "0x0809f345"
#endif
__attribute__((naked)) void it_v2(void) {
    __asm__ volatile(
        "cmp r2,#254\n it ne\n cmpne r2,#130\n bhi 1f\n"
        "ldr pc,=" RESTORE "\n1: ldr pc,=" FAIL "\n");
}

void it_begin(void) {
    HOLD=0;
    W(POWER+16)=0;
    for (unsigned i=0;i<6;++i) {
        unsigned v=B(MANUALS+i);
        if (v<=100) continue;
        if (MODE==3 && i>=MOUNT && i<MOUNT+4u) {
            if (v>MAX_VALUE && v!=BOOST) {
                B(MANUALS+i)=OFF;
                B(MODES+i)=2;
            }
        } else {
            B(MANUALS+i)=v==BOOST?0:v>MAX_VALUE?OFF:100;
        }
    }
    it_guard();
}
__attribute__((naked)) void it_boot(void) {
    __asm__ volatile(
        "push {r0-r3,r12,lr}\n bl it_begin\n pop {r0-r3,r12,lr}\n"
        "ldr pc,=0x0809f1f1\n");
}

#if R_MODEL
/* E6 describes the sender's FEC, never the light's exposure target.
 * The ISR publishes a display value with the complete receive address.
 * Only the foreground may ask the existing receiver widgets to redraw. */
typedef struct {
    u32 owner,published;
    u8 active,value,local,pending;
} Echo;
#define E ((volatile Echo *)(POWER+8))
#define LOCAL B(0x20000b2eu)
#define AUTO (!(B(0x1000fc00u)&1))
#define IN_TTL (!(B(0x20000afbu)&3))

#define ECHO_DONE "0x08026f09"
#define ECHO_NEXT "0x0809c2e1"
#define ECHO_VIEW B(0x20000be7u)
#define ECHO_AUTO AUTO
#define ECHO_BUSY B(0x20000be2u)
#define ECHO_WIDGET W(0x20000cb8u)
#define ECHO_REDRAW 0x08026038u
#else
/* Test3 retains the native widget bytes at +4/+5, pending at +8. */
typedef struct {
    u32 published;
    u8 active,value,local,reserved;
    u8 pending;
    u32 owner;
} Echo;
#define E ((volatile Echo *)0x1000fa24u)
#define LOCAL B(0x20000b2cu)
#define IN_TTL (!(B(0x20000af9u)&3))
#define ECHO_DONE "0x08026f05"
#define ECHO_NEXT "0x08096919"
#define ECHO_VIEW B(0x20000be3u)
#define ECHO_AUTO (B(0x1000fa4cu)==1)
#define ECHO_BUSY B(0x20000bdeu)
#define ECHO_WIDGET W(0x20001ba8u)
#define ECHO_REDRAW 0x08026034u
_Static_assert(offsetof(Echo,active)==4 && offsetof(Echo,owner)==12, "Test3 echo layout");
#endif
#define ECHO_HANDLER it_echo
#define ADDRESS W(0x20000828u)
#include "echo_rx.h"

__attribute__((naked)) void it_dispatch(void) {
    __asm__ volatile(
        "cmp r1,#0xe6\n beq 1f\n cmp r1,#0xb1\n beq 1f\n cmp r1,#0xbc\n bne 2f\n"
        "1: push {r0-r3,r12,lr}\n bl it_echo\n pop {r0-r3,r12,lr}\n"
        "cmp r1,#0xe6\n it eq\n ldreq pc,=" ECHO_DONE "\n"
        "2: ldr pc,=" ECHO_NEXT "\n");
}
#if !R_MODEL
unsigned it_service(unsigned arg) {
    FN(0x08093dd0u,void,void)();
    receive_echo();
    return FN(0x080533e0u,unsigned,unsigned)(arg);
}
#else
void it_service(void) {
    FN(0x080a39d2u,void,void)();
    receive_echo();
}
__attribute__((naked)) void it_visibility(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r0,[r0]\n cbz r0,1f\n ldr pc,=0x080261ff\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x080261a7\n");
}
__attribute__((naked)) void it_number(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r1,[r0]\n cbz r1,1f\n adds r5,r0,#1\n ldr pc,=0x0803011f\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x080300ef\n");
}
__attribute__((naked)) void it_slider(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r1,[r0]\n cmp r1,#0\n"
        "ite eq\n ldreq r0,=0x20000b2e\n addne r0,#1\n"
        "ldr r5,[r11,#24]\n ldr pc,=0x0805947d\n");
}
#endif


/* Multi carries its own power bank. Keep BE/BF and the camera's native
 * shutter-duration cap later in B6. Never install a four-row Gr snapshot
 * in place of the 16-way Multi refresh. */
void it_round_start(unsigned g, unsigned key, unsigned value) {
    u32 send = R_MODEL ? 0x08022e80u : 0x08022dbcu;
    FN(send,void,unsigned,unsigned,unsigned)(g,key,value);
    if (B(0x1000ff84u)!=0xa5 || (B(MODES-1)&3)!=2 || MODE!=3 || MOUNT>1 ||
        B(0x200000a5u)&128 || B(0x20000b70u+2*R_MODEL)) return;
#if R_MODEL
    /* F/O emit slots 0..2 themselves in the following native loop. */
    unsigned n=B(0x200000cfu);
    if (!n || n>4) return;
    u8 brand=B(0x200000bcu);
    FN(send,void,unsigned,unsigned,unsigned)(80,0xb1,2);
    FN(0x08036be0,void,unsigned)(200);
    for (unsigned i=(brand==4 || brand==5)?3:0;i<n;i++) {
        unsigned slot=MOUNT+i;
        unsigned v=B(0x20000b3eu+slot)==1?B(0x1000ff34u):255;
        FN(send,void,unsigned,unsigned,unsigned)(slot,0xbd,v);
        FN(0x08036be0,void,unsigned)(200);
    }
#else
    /* The original queue uses the SPI completion callback as its
     * acknowledgement. Re-arm every group, including the OFF rows, but
     * preserve the pending restore and busy guards. The normal B4/D5
     * gates still reject an incomplete refresh. */
    if (!FN(0x0808d518,unsigned,void)() || B(0x1000fc5eu)!=1 ||
        FN(0x0808e674,unsigned,void)() || B(0x1000fc62u)) return;
    B(0x1000fc5fu)&=~1u;
    *(volatile u16 *)0x1000fc56u=0xffffu;
    FN(0x0808e5ee,unsigned,unsigned)(1);
#endif
}
