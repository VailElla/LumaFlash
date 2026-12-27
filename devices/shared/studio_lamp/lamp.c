/* A volatile selection on the native modeling key. No change to radio,
 * shot energy, switch persistence, calibration tables or thermal policy. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef volatile u8 *Byte;
typedef void (*Action)(void);
typedef void (*Pin)(u32, u32, u32);
typedef u32 (*Timer)(volatile u32 *, u32);
typedef struct {
    u8 mode, window, remaining, channels, type;
} State;
typedef struct {
    volatile State *state;
    Action key, task;
    Pin gpio;
    u32 port, line;
    Timer enable, disable;
    volatile u32 *timer;
    Byte on, inter, head, settling, inhibit[4], connected;
} Board;

enum { ARMED = 0xd6, WINDOW = 80, PERIODS = 16 };
_Static_assert(sizeof(Board)==72 && sizeof(State)<=8,"studio bindings");

__attribute__((naked)) static const Board *board(void) {
    __asm__ volatile("ldr r0,1f\n bx lr\n .align 2\n 1: .global lamp_table\n lamp_table: .word 0\n");
}
static u32 lock(void) {
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
    return mask;
}
static void unlock(u32 mask) {
    __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
}
static int allowed(const Board *b) {
    if (!*b->on || (b->inter && *b->inter)) return 0;
    if (b->connected && !*b->connected) return 0;
    if (b->head && (*b->settling || b->state->type != *b->head)) return 0;
    for (unsigned i=0;i<4;i++) if (b->inhibit[i] && *b->inhibit[i]) return 0;
    return 1;
}
/* Toggle only the lamp output previously requested by the native task.
 * A changed head or a newly asserted stop cannot use an earlier request. */
static void drive(const Board *b, unsigned active) {
    volatile State *s=b->state;
    if (b->timer) {
        Timer change=active?b->enable:b->disable;
        if (!*b->timer) return;
        for (unsigned i=0;i<=1;i++) if (s->channels & (1u<<i)) change(b->timer,i*16);
    } else {
        b->gpio(b->port,b->line,active);
    }
}
void lamp_boot(void) {
    volatile State *s=board()->state;
    s->mode=s->window=s->remaining=s->channels=s->type=0;
    ((Action)0x080030c1)();
}
void lamp_key(void) {
    const Board *b=board();
    volatile State *s=b->state;
    u8 before=*b->on;
    b->key();
    u32 mask=lock();
    /* A native OFF followed quickly by a physical ON selects FL. An
     * ordinary single press, an RF switch or a menu exit cannot arm it. */
    if (before && !*b->on) {
        if (s->mode==ARMED) {
            drive(b,0);
            s->mode=s->window=s->remaining=0;
        } else s->window=WINDOW;
    } else if (!before && *b->on && s->window) {
        s->window=0;
        if (!b->inter || !*b->inter) {
            s->mode=ARMED;
            s->remaining=0;
            drive(b,0);
        }
    }
    unlock(mask);
}
void lamp_task(void) {
    const Board *b=board();
    volatile State *s=b->state;
    if (s->window) --s->window;
    if (s->mode==ARMED) {
        u32 mask=lock();
        if (b->inter && *b->inter) {
            s->remaining=s->mode=0;
        } else if (s->remaining && (!allowed(b) || !--s->remaining)) {
            s->remaining=0;
            drive(b,0);
        }
        unlock(mask);
    }
    b->task();
}
void lamp_line(u32 port,u32 pin,u32 on) {
    const Board *b=board();
    volatile State *s=b->state;
    if (port==b->port && pin==b->line) {
        if (b->head) s->type=*b->head;
        s->channels=on;
        if (!on) s->remaining=0;
        if (s->mode==ARMED && !s->remaining) on=0;
    }
    b->gpio(port,pin,on);
}
u32 lamp_enable(volatile u32 *timer,u32 channel) {
    const Board *b=board();
    volatile State *s=b->state;
    s->channels|=channel?2:1;
    if (s->mode==ARMED && !s->remaining) return 0;
    return b->enable(timer,channel);
}
u32 lamp_disable(volatile u32 *timer,u32 channel) {
    const Board *b=board();
    b->state->channels&=~(channel?2:1);
    return b->disable(timer,channel);
}
__attribute__((used)) static void prepare(void) {
    const Board *b=board();
    volatile State *s=b->state;
    if (s->mode!=ARMED) return;
    if (s->channels && allowed(b)) {
        s->remaining=PERIODS;
        drive(b,1);
    } else if (s->remaining) {
        /* A second release can precede the next lamp task. */
        s->remaining=0;
        drive(b,0);
    }
}
/* This is the call immediately before an accepted leading edge. The
 * original gate driver returns directly to its original delay routine. */
__attribute__((naked)) void lamp_shot(void) {
    __asm__ volatile("push {r0-r2,lr}\n bl prepare\n pop {r0-r3}\n mov lr,r3\n"
                     "ldr r3,1f\n bx r3\n .align 2\n 1: .global lamp_gpio\n lamp_gpio: .word 0\n");
}
