/* Shared iT32 / iT32R / WZ dock policy. The main CPU never infers
 * success from having transmitted D0. A reply must pass the existing
 * packet checksum and match a current request on this connection. */
#if WZ
#define it_x5_step wz_x5_step
#define it_x5_f_mount wz_x5_f_mount
#define it_x5_frame wz_x5_frame
#define it_x5_begin wz_x5_begin
#define it_x5_reply wz_x5_reply
#define it_x5_input wz_x5_input
#define it_x5_save wz_x5_save
#define it_x5_load wz_x5_load
#define X5_FRAME "0x08028895"
#define X5_BEGIN "0x08028b33"
#define X5_REPLY "0x08028e43"
#define X5_INPUT "0x08017f3b"
#define X5_SAVE "0x0801486f"
#define X5_LOAD "0x08040bcf"
#define X5_SHOOT (B(0x2001ff94u)==1)
#define X5_SHIFT 0xc0
#elif R_MODEL
#define X5_FRAME "0x080287b9"
#define X5_BEGIN "0x08028a57"
#define X5_REPLY "0x08028d67"
#define X5_INPUT "0x08017db3"
#define X5_SAVE NEXT_LOW
#define X5_LOAD READ_LOW
#define X5_SHOOT (B(0x1000ff84u)==0xa5)
#define X5_SHIFT 0x5a
#else
#define X5_FRAME "0x08028801"
#define X5_BEGIN "0x08028a9f"
#define X5_REPLY "0x08028daf"
#define X5_INPUT "0x08017f4f"
#define X5_SAVE NEXT_LOW
#define X5_LOAD READ_LOW
#define X5_SHOOT (B(0x1000ff84u)==0xa5)
#define X5_SHIFT 0x5a
#endif
#if R_MODEL
#define LOCAL_MODE "0x20000afb"
#define STALE_SHORT "0x20000b8b"
#else
#define LOCAL_MODE "0x20000af9"
#define STALE_SHORT "0x20000b89"
#endif
#define LINK_STATE 0x2001fee0u
#define LINKED B(LINK_STATE)
#define LINK_EDIT (WZ ? 0x080a0800u : R_MODEL ? 0x08069794u : 0x08069a0cu)
#define X5_ON 0xa5u
#define X5_OFF 0x5au
#define X5_INHIBIT 0xc3u
typedef struct {
    /* state = no receipt, awaiting D2, matched, inhibited, refreshing RF */
    u8 requested, state, tag, expected;
    u8 mount, variant, role, repaint;
    u8 power[4], channel, radio_id, next, local;
} Dock;
#define DOCK ((volatile Dock *)0x2001fda0u)
#define BRAND B(0x200000bcu)
#define VARIANT B(0x20000a2fu)

void x5_switch_input(volatile u8 *choice, volatile u8 *receipt, unsigned value);
static void x5_toggle(void) {
    x5_switch_input(&DOCK->requested, &DOCK->state, DOCK->requested==X5_ON ? X5_OFF : X5_ON);
}
static const char *x5_label(void) {
    if (DOCK->requested!=X5_ON)
        return DOCK->requested==X5_OFF && DOCK->state!=2 ? "X5 OFF?" : "X5 OFF";
    if (DOCK->state && DOCK->tag==X5_INHIBIT) return "M ONLY";
    return DOCK->state==2?"X5 M OK":"X5 M ?";
}

/* Preserve the native Boolean at bit zero and all existing LOW,
 * receive and transmit encodings. Old markers always decode as OFF. */
__attribute__((used,section(".text.linked"))) unsigned x5_pack_low(void) {
#if WZ
    unsigned raw=S->left;
    unsigned value=((raw&240)==0x90 ? 0x90 : 0x60) | ((raw&14)==6 ? 6 : 10);
#else
    unsigned value=low()?ON_LOW:OFF_LOW;
#endif
    if (DOCK->requested==X5_ON) value^=X5_SHIFT;
    return LINKED==1 ? value^(WZ?0x16:0x0c) : value;
}
__attribute__((used,section(".text.linked"))) void x5_load_low(unsigned encoded) {
    unsigned value=encoded&254u;
#if WZ
    unsigned flag=value&0xf0;
    int linked=(flag==0x70 || flag==0x80 || flag==0x40 || flag==0xb0) &&
        ((value&14)==0 || (value&14)==12);
    if (linked) value^=0x16;
    int active=(value&240)==0x50 || (value&240)==0xa0;
    S->left=active?value^X5_SHIFT:value;
#else
    unsigned candidate=value^0x0c;
    int linked=candidate==ON_LOW || candidate==OFF_LOW ||
        candidate==(ON_LOW^X5_SHIFT) || candidate==(OFF_LOW^X5_SHIFT);
    if (linked) value=candidate;
    int active=value==(ON_LOW^X5_SHIFT) || value==(OFF_LOW^X5_SHIFT);
    LOW=(active?value^X5_SHIFT:value)==ON_LOW?ON_LOW:OFF_LOW;
#endif
    W(LINK_STATE)=linked;
    W(0x2001fdb4u)=0;
    W(0x2001fdbcu)=0;
    DOCK->state=0;
    DOCK->requested=active?X5_ON:X5_OFF;
}
__attribute__((naked)) void it_x5_save(void) {
    __asm__ volatile(
    "push {r0-r4,lr}\n bl x5_pack_low\n mov r3,r0\n ldr r0,[sp]\n ldr r2,[sp,#8]\n"
    "and r2,#1\n orrs r3,r2\n strb r3,[r0,#77]\n pop {r0-r4,lr}\n ldr pc,=" X5_SAVE "\n");
}
__attribute__((naked)) void it_x5_load(void) {
    __asm__ volatile(
    "push {r0-r4,lr}\n ldrb r0,[r4,#77]\n bl x5_load_low\n pop {r0-r4,lr}\n"
    "ldrb r1,[r4,#77]\n and r1,#1\n ldr pc,=" X5_LOAD "\n .ltorg\n");
}

static unsigned x5_level(unsigned g) {
    unsigned i=g+MOUNT;
    if (MODE!=3 || i>=(WZ?4u:5u) || B(MODES+i)==2) return 255;
    return B(MANUALS+i);
}
static int fits(unsigned v);
static int x5_manual(void) {
    unsigned mode=B(MODES-1);
    if (X5_SHOOT || MOUNT>1 || !BRAND || BRAND==6 || BRAND>7 ||
        MOUNT!=(BRAND!=1) || (mode&0x10) || (mode&3)>=2) return 0;
    if (MODE==0) return (mode&3)==1 && B(MANUALS)<=100;
    if (MODE!=3 || (mode&3)!=1) return 0;
    for (unsigned i=0;i<(WZ?4u:4u+MOUNT);i++) {
        unsigned m=B(MODES+i);
        if (m!=2 && (m!=1 || (i<MOUNT?B(MANUALS+i)>100:!fits(B(MANUALS+i))))) return 0;
    }
    return 1;
}

/* After the body's mode queue. Only the dock uses these last four
 * bytes. A detached module never shares a mutable host counter. */
#define LEASE_STAGE B(0x2001ff38u)
#define LEASE_HI B(0x2001ff39u)
#define LEASE_LO B(0x2001ff3au)
#define LEASE_MODE B(0x2001ff3bu)
#define HOST_CTR W(0x2001ff8cu)
#define BODY_MODE B(0x2001ff58u)
static __attribute__((noinline)) void x5_lease(u8 *p,unsigned tag) {
    /* The three high fields and bit 2 are ignored by the D0 mode
     * decoder. Preserve the native lower bits and all Multi groups. */
    unsigned e=HOST_CTR>>12;
    p[2]=(p[2]&0x1b)|((e&7)<<5)|((e&8)>>1);
    p[3]=(p[3]&1)|((e>>5)<<1);
    p[5]=(p[5]&127)|((e&16)<<3);
    p[9]=tag==0x60 ? 0x80|(p[9]&31) : tag|0x10;
}
int x5_valid(void);
__attribute__((used,section(".text.linked"))) void x5_prepare(u8 *p) {
    if (DOCK->requested!=X5_ON && DOCK->requested!=X5_OFF) return;
    unsigned tag=0x60;
    if (DOCK->requested==X5_ON) {
        tag=x5_manual() && p[1]==0 ? X5_ON : X5_INHIBIT;
        p[9]=tag;
        p[8]&=~0x10;
        p[1]=0;
        p[2]=1;
    } else p[9]=(p[9]&31)|tag;
    unsigned value=p[6]+p[7]+tag;
    LEASE_STAGE=0;
    if ((p[6]&128) && BODY_MODE==2) x5_lease(p,tag);
    /* Repeated D0 polls of exactly the same live selection do not
     * disarm the shoe or start another radio refresh. */
    unsigned unchanged=DOCK->tag==tag && DOCK->state && x5_valid();
    if (!unchanged) {
        DOCK->state=0;
        DOCK->repaint=1;
        DOCK->next=0;
    }
    for (unsigned g=0;g<4;g++) {
        unsigned v=tag==X5_ON?x5_level(g):255;
        DOCK->power[g]=v;
        value=value*5+v;
        if (tag==X5_ON) {
            unsigned at=13+2*(g+(BRAND!=1));
            p[at]=v==255?2:1;
            p[at+1]=v;
        }
    }
    LEASE_MODE=BODY_MODE;
    DOCK->expected=value;
    DOCK->mount=BRAND;
    DOCK->variant=VARIANT;
    DOCK->role=MODE;
    DOCK->channel=B(0x20000829u);
    DOCK->radio_id=B(0x2000082bu);
    DOCK->tag=tag;
    DOCK->local=B(MANUALS);
    if (!unchanged) DOCK->state=1;
    if (tag==X5_INHIBIT) DOCK->repaint=1;
}
__attribute__((used)) int x5_valid(void) {
    if (LEASE_MODE!=BODY_MODE) return 0;
    if (DOCK->mount!=BRAND || DOCK->variant!=VARIANT || DOCK->role!=MODE) return 0;
    if (DOCK->channel!=B(0x20000829u) || DOCK->radio_id!=B(0x2000082bu)) return 0;
    if (DOCK->tag==0x60) return DOCK->requested==X5_OFF;
    if (DOCK->local!=B(MANUALS) || DOCK->requested!=X5_ON || !x5_manual() || DOCK->tag!=X5_ON) return 0;
    for (unsigned i=0;i<4;i++) if (DOCK->power[i]!=x5_level(i)) return 0;
    return 1;
}
__attribute__((used)) void x5_confirm(unsigned value,unsigned cmd) {
    if (cmd==0xd3) {
        LEASE_STAGE=value<=15;
        LEASE_HI=value;
        return;
    }
    if (cmd==0xd4) {
        LEASE_STAGE=LEASE_STAGE==1 ? 2 : 0;
        LEASE_LO=value;
        return;
    }
    unsigned page=0;
    if (LEASE_MODE==2) {
        if (LEASE_STAGE!=2) return;
        value^=LEASE_HI^LEASE_LO;
        page=((unsigned)LEASE_HI<<8)|LEASE_LO;
        if (!page || page>=4095) return;
    }
    LEASE_STAGE=0;
    if (!DOCK->state || DOCK->expected!=value) DOCK->state=0;
    else if (DOCK->tag==X5_INHIBIT) DOCK->state=3;
    else if (!x5_valid()) DOCK->state=0;
    else {
        if (page && (HOST_CTR>>12)+1<page) HOST_CTR=(page-1)<<12;
        if (DOCK->state!=1) return;
        DOCK->state=(MODE==3 && DOCK->tag==X5_ON)?4:2;
    }
    DOCK->repaint=1;
}

/* F normally clears the two mode bits when digital camera detection
 * is absent. A plain center connection never announces a camera. */
__attribute__((naked)) void it_x5_f_mount(void) {
    __asm__ volatile(
    "push {r1,r2}\n ldr r1,=0x2001fda0\n ldrb r1,[r1]\n"
    "cmp r1,#0xa5\n it ne\n andne r0,r0,#0xfc\n pop {r1,r2}\n bx lr\n");
}
__attribute__((naked)) void it_x5_frame(void) {
    __asm__ volatile(
    "cbnz r0,1f\n mov r0,sp\n push {r2,r3,r12,lr}\n bl x5_prepare\n pop {r2,r3,r12,lr}\n"
    "movs r0,#0\n1: ldrb r1,[sp,#23]\n ldr pc,=" X5_FRAME "\n");
}
__attribute__((naked)) void it_x5_begin(void) {
    __asm__ volatile(
    "strb r0,[r4]\n strb r7,[r6,#25]\n cmp r0,#0xc7\n bne 1f\n"
    "ldr r1,=0x2001fda0\n strb r5,[r1,#1]\n strb r7,[r1,#7]\n"
    "1: cmp r0,#0xd2\n blo 2f\n cmp r0,#0xd4\n bhi 2f\n strb r11,[r6,#26]\n"
    "adds r0,#1\n strb r0,[r6,#64]\n pop {r3-r11,pc}\n"
    "2: ldr pc,=" X5_BEGIN "\n");
}
__attribute__((naked)) void it_x5_reply(void) {
    __asm__ volatile(
    "ldrb r0,[r4]\n cmp r0,#0xd2\n blo 1f\n cmp r0,#0xd4\n bhi 1f\n mov r1,r0\n ldrb r0,[r4,#1]\n bl x5_confirm\n"
    "strb r5,[r6,#25]\n pop {r3-r11,pc}\n"
    "1: and r1,r0,#0xf0\n cmp r0,#0xc7\n it ne\n cmpne r1,#0xb0\n bne 3f\n"
    "push {r0-r3,r12,lr}\n bl x5_shot_begin\n pop {r0-r3,r12,lr}\n"
    "ldr r2,=0x2001fda0\n ldrb r2,[r2]\n cmp r2,#0xa5\n bne 3f\n"
    "cmp r0,#0xb1\n blo 3f\n cmp r0,#0xb7\n bhi 3f\n"
    "strb r5,[r6,#25]\n pop {r3-r11,pc}\n"
    "3: ldr pc,=" X5_REPLY "\n");
}
__attribute__((naked)) void it_x5_input(void) {
    __asm__ volatile(
    "ldr r9,=" LOCAL_MODE "\n ldr r0,=0x2001fda0\n ldrb r2,[r0]\n"
    "cmp r2,#0xa5\n bne 1f\n ldrb r0,[r0,#1]\n cmp r0,#2\n bne 2f\n"
    "push {r1,r2}\n bl x5_valid\n pop {r1,r2}\n cbz r0,2f\n"
    /* The native branch sends D509 once, then fires the manual head.
     * Clear a stale digital short-frame request before entering it. */
    "ldr r2,=" STALE_SHORT "\n movs r3,#0\n strb r3,[r2]\n movs r0,#1\n"
    "ldr pc,=" X5_INPUT "\n1: ldrb r0,[r6,#6]\n ldr pc,=" X5_INPUT "\n"
    "2: pop {r4-r12,pc}\n .ltorg\n");
}

/* Only call GUI invalidation on the foreground service path. */
void it_x5_step(void) {
    if (DOCK->state!=4 || !x5_valid() || B(0x200000a5u)&128 ||
        B(0x20000b70u+2*R_MODEL) || B(0x20000b4au+2*R_MODEL)) return;
    /* Refresh one property per foreground service pass. Never send
     * group configuration from EXTI. WZ still explicitly disables D
     * on the separate-local-row mounts. */
    unsigned n=DOCK->next;
    if (n>=8) return;
    unsigned g=n>>1;
    u32 send=WZ?0x08022e44u:R_MODEL?0x08022e80u:0x08022dbcu;
    FN(send,void,unsigned,unsigned,unsigned)(g+MOUNT,n&1?0xbc:0xb1,n&1?DOCK->power[g]:1);
    if (DOCK->state!=4 || !x5_valid() || DOCK->next!=n) return;
    DOCK->next=n+1;
    if (n==7) {
        DOCK->state=2;
        DOCK->repaint=1;
    }
}

static int x5_redraw(void) {
    it_x5_step();
    if ((DOCK->state==2 || DOCK->state==4) && !x5_valid()) {
        DOCK->state=0;
        DOCK->repaint=1;
    }
    if (!DOCK->repaint) return 0;
    DOCK->repaint=0;
    return 1;
}
