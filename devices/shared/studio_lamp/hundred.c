/* AD100 Pro II. Keep the stock delay, duty ramp and all pin decisions.
 * Only the LED timer's channel 4 is gated. Exposure uses a separate port. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef volatile u32 *Timer;
typedef u32 (*Drive)(Timer, u32);
typedef void (*Fn)(void);
enum { ARMED = 0xd6, WINDOW = 400, PERIODS = 16, CHANNEL = 12 };
typedef struct {
    u8 mode, remaining, requested, step;
    u16 window, compare;
} Lamp;
_Static_assert(sizeof(Lamp)==8,"local lamp state");
#define RAM(i) (*(volatile u8 *)(0x20000000u + (i)))
#define STATE ((volatile Lamp *)0x200005d0)
#define TIMER ((Timer)0x2000086c)
#define ENABLE ((Drive)0x08010ef1)
#define DISABLE ((Drive)0x08010f35)

static u32 lock(void) {
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
    return mask;
}
static void unlock(u32 mask) {
    __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
}
static int valid(void) {
    return RAM(0x96)==1 && !RAM(0x9b0) && !RAM(0xdc) && !RAM(0x1aa) && !RAM(0x1ab)
        && !RAM(0x11f) && !RAM(0x7a) && !RAM(0xa4) && !RAM(0x139);
}
static void dark(void) {
    if (*TIMER) DISABLE(TIMER, CHANNEL);
    STATE->remaining=0;
}
void lamp_boot(void) {
    STATE->mode=STATE->remaining=STATE->requested=STATE->step=0;
    STATE->window=STATE->compare=0;
    ((Fn)0x0800deb9)();
}
/* These are the two physical switch tests, after the home hold threshold
 * or a click on the lamp page. A hold already takes 210 main loop ticks. */
__attribute__((used)) static void select_lamp(void) {
    u32 mask=lock();
    volatile Lamp *s=STATE;
    if (RAM(0x96)) {
        if (s->mode==ARMED) {
            dark();
            s->mode=s->requested=s->window=0;
        } else s->window=WINDOW;
    } else if (s->window) {
        s->window=0;
        if (!RAM(0x9b0) && !RAM(0xdc)) {
            s->mode=ARMED;
            s->requested=0;
            dark();
        }
    }
    unlock(mask);
}
#define SELECT "push {r0-r3,r12,lr}\n bl select_lamp\n pop {r0-r3,r12,lr}\n"
__attribute__((naked)) void lamp_key(void) {
    __asm__ volatile(SELECT "ldr r0,=0x20000096\n ldrb r1,[r0]\n bx lr\n .ltorg\n");
}
__attribute__((naked)) void lamp_menu(void) {
    __asm__ volatile(SELECT "ldr r1,=0x20000096\n ldrb r0,[r1]\n bx lr\n .ltorg\n");
}
void lamp_task(void) {
    volatile Lamp *s=STATE;
    u32 mask=lock();
    if (s->window) --s->window;
    if (s->mode==ARMED) {
        if (RAM(0x9b0) || RAM(0xdc)) {
            /* A stationary PWM ramp can skip its enable call. Restart
             * the native ramp when switching back to continuous output. */
            dark();
            s->mode=s->requested=0;
            RAM(0xe2)=RAM(0xe3)=0;
        } else if (!valid()) {
            if (s->remaining) dark();
            /* The native task clears permission on a stop. On the final
             * blank tick it can instead keep the stable, approved duty
             * without calling either driver. Do not discard that duty. */
        } else if (s->remaining && !--s->remaining) dark();
    }
    unlock(mask);
    ((Fn)0x08013569)();
}
u32 lamp_enable(Timer base, u32 channel) {
    volatile Lamp *s=STATE;
    if (s->mode!=ARMED) return ENABLE(base,channel);
    s->step=RAM(0xc7);
    s->compare=((Timer)*base)[16];
    s->requested=valid() && s->compare && s->step<10;
    if (!s->requested) dark();
    return s->remaining ? ENABLE(base,channel) : 0;
}
u32 lamp_disable(Timer base, u32 channel) {
    STATE->requested=STATE->remaining=0;
    return DISABLE(base,channel);
}
__attribute__((used)) static void prepare(void) {
    volatile Lamp *s=STATE;
    if (s->mode!=ARMED) return;
    u32 mask=lock();
    if (s->requested && valid() && s->step==RAM(0xc7) && *TIMER
            && s->compare==((Timer)*TIMER)[16]) {
        s->remaining=PERIODS;
        ENABLE(TIMER,CHANNEL);
    } else if (s->remaining) dark();
    unlock(mask);
}
__attribute__((naked)) void lamp_shot(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl prepare\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x080100a3\n bx r12\n .ltorg\n");
}
