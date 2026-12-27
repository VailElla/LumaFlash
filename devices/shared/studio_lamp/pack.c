/* P2400 has one common supply switch and two active-low PWM channels.
 * Leave the supply, native ramps, head identification and flash budget to
 * the original program. Only mask the two LED compare registers. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned short u16;
typedef void (*Action)(void);
typedef u32 (*Compare)(volatile u32 *, u32, u32, u32);
typedef struct {
    u8 armed, window, remaining, duty;
} Lamp;

#define BYTE(n) (*(volatile u8 *)(0x20000000u + (n)))
#define HALF(n) (*(volatile u16 *)(0x20000000u + (n)))
#define RECORD ((volatile Lamp *)0x20002040u)
#define TIMER ((volatile u32 *)0x20000360u)
#define COMPARE ((Compare)0x0800abb9u)
enum { MODE = 0xd6, DARK = 255, WINDOW = 80, PERIODS = 16 };

static u32 lock(void) {
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
    return mask;
}
static void unlock(u32 mask) {
    __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
}
static int enabled(unsigned n) {
    return BYTE(n ? 0x10e : 0x1d7);
}
static int allowed(unsigned n) {
    return enabled(n) && BYTE(0x24e + n) && !BYTE(0x13c + n) && !BYTE(0x144)
        && !HALF(0x134) && !BYTE(0x1834) && !BYTE(0x22c);
}
static void output(unsigned n, u8 value) {
    if (*TIMER) COMPARE(TIMER, n ? 0 : 16, 8, value);
}

__attribute__((naked)) void lamp_boot(void) {
    __asm__ volatile("ldr r0,=0x20002040\n movs r1,#255\n lsl r1,r1,#24\n"
                     "str r1,[r0]\n str r1,[r0,#4]\n"
                     "ldr r0,=0x080030c1\n bx r0\n .ltorg");
}

static void press(unsigned n) {
    volatile Lamp *s=RECORD+n;
    unsigned before=enabled(n);
    ((Action)(n ? 0x0800d489u : 0x0800d431u))();
    u32 mask=lock();
    if (before && !enabled(n)) {
        s->window=s->armed ? 0 : WINDOW;
        if (s->armed) output(n,DARK);
        s->armed=s->remaining=0;
    } else if (!before && enabled(n) && s->window) {
        s->window=0;
        if (!BYTE(0x1834) && !BYTE(0x22c)) {
            s->duty=DARK;
            s->armed=MODE;
            s->remaining=0;
            output(n,DARK);
        }
    }
    unlock(mask);
}
void lamp_key(void) { press(0); }
void lamp_key_b(void) { press(1); }

void lamp_task(void) {
    u32 mask=lock();
    for (unsigned n=0;n<2;n++) {
        volatile Lamp *s=RECORD+n;
        if (s->window) --s->window;
        if (s->remaining && (!allowed(n) || !--s->remaining)) {
            s->remaining=0;
            output(n,DARK);
        }
        if (BYTE(0x1834)) s->armed=0;
    }
    unlock(mask);
    ((Action)0x0800e969u)();
}

u32 lamp_compare(volatile u32 *timer, u32 channel, u32 offset, u32 value) {
    unsigned n=channel==0;
    volatile Lamp *s=RECORD+n;
    u32 mask=lock();
    s->duty=value;
    if (s->armed && (!s->remaining || !allowed(n))) value=DARK;
    u32 result=COMPARE(timer,channel,offset,value);
    unlock(mask);
    return result;
}

/* Executed with interrupts already masked by the release routine. Use
 * the bank and skip flags that precede each head's leading edge. */
__attribute__((used)) static void prepare(unsigned alternate) {
    for (unsigned n=0;n<2;n++) {
        volatile Lamp *s=RECORD+n;
        if (s->armed!=MODE) continue;
        if (s->duty==DARK || !allowed(n)) {
            if (s->remaining) {
                s->remaining=0;
                output(n,DARK);
            }
            continue;
        }
        if (!alternate && BYTE(0x126+n)) continue;
        unsigned group=BYTE(n ? 0x10b : 0x1d4);
        if (group>=16 || BYTE((n ? 0x464 : 0x180c)+group+alternate*16)==255) continue;
        s->remaining=PERIODS;
        output(n,s->duty);
    }
}

/* One common call before either edge. Replay the displaced address
 * loads. No calls are added between channels or within a gate. */
__attribute__((naked)) void lamp_main(void) {
    __asm__ volatile("push {r0-r2,lr}\n movs r0,#0\n bl prepare\n pop {r0-r3}\n"
                     "ldr r0,=0x20000126\n ldr r7,=0x20000144\n bx r3\n .ltorg");
}
__attribute__((naked)) void lamp_alternate(void) {
    __asm__ volatile("push {r0-r2,lr}\n movs r0,#1\n bl prepare\n pop {r0-r3}\n"
                     "ldr r1,=0x200001d4\n ldr r0,=0x2000181c\n bx r3\n .ltorg");
}
