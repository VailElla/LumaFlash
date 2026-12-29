/* U5 HS internal PHY in full-speed device mode. One bounded foreground
 * service pass, no interrupts, DMA, OS dependencies or CPU clock changes. */
#include <stdint.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef void (*Action)(u32);
typedef struct {
    void (*previous)(void);
    volatile u32 *ticks;
    volatile u8 *settings, *packet, *busy;
    Action tune, identify, tx2, tx4;
    u32 (*initialize)(u32,u32,u32,u32);
} Board;
#define P ((const Board *)0x081DA000u)
#define DESCRIPTORS ((const u8 *)0x081DA040u)
#define W(addr) (*(volatile u32 *)(addr))
#define BIT(n) (1u<<(n))
#define RCC(i) W(0x46020C00u+(i))
#define PWR(i) W(0x46020800u+(i))
#define PHY W(0x46000474u)
#define U(i) W(0x42040000u+(i))
#define AHB U(8)
#define CFG U(12)
#define RESET U(16)
#define STATUS U(20)
#define RXPOP U(32)
#define DCFG U(0x800)
#define DCTL U(0x804)
#define IN(n) U(0x900u+32u*(n))
#define OUT(n) U(0xB00u+32u*(n))
#define INT_IN(n) U(0x908u+32u*(n))
#define INT_OUT(n) U(0xB08u+32u*(n))
#define TS_IN(n) U(0x910u+32u*(n))
#define TS_OUT(n) U(0xB10u+32u*(n))
#define FIFO(n) U(0x1000u+0x1000u*(n))
#define ACTIVE BIT(15)
#define NAK BIT(27)
#define BEGIN (BIT(31)|BIT(26))
#define INTR (ACTIVE|(3u<<18)|64u)
#define EP1_TX (INTR|BIT(22))
#define PKT BIT(19)
#define BUS_RESET BIT(12)
#define ENUM_DONE BIT(13)
#define SUSPEND BIT(11)
#define RESUME BIT(31)
#define DISCONNECT BIT(29)
#define MAGIC 0x55424831u

typedef struct {
    u32 magic, since;
    u8 stage, configured, idle, setup_size, received, suspended;
    u8 setup[8], report[8];
} Runtime;
#define S ((volatile Runtime *)0x20183400u)
_Static_assert(sizeof(Board) == 40 && sizeof(Runtime) <= 64, "USB layout");
enum { POWER, BOOST, PHY_START, SOFT_RESET, MODE, CONNECT, WAIT_RESET, FLUSH_TX, FLUSH_RX, RUN };

static void arm_setup(void) {
    TS_OUT(0) = (3u<<29) | PKT | 24u;
    OUT(0) = ACTIVE | BEGIN;
}

static void arm_report(void) {
    TS_OUT(1) = PKT | 64u;
    OUT(1) = INTR | BEGIN;
}

static void configure(u8 value) {
    S->configured = value;
    S->received = 0;
    IN(1) = OUT(1) = NAK;
    INT_IN(1) = INT_OUT(1) = 0xFFFFu;
    if (value) {
        IN(1) = EP1_TX | BIT(28) | NAK;
        OUT(1) = INTR | BIT(28);
        arm_report();
    }
}

static void change(unsigned stage) {
    S->stage = stage;
    S->since = *P->ticks;
}

static void restart(void) {
    S->magic = MAGIC;
    S->configured = S->received = S->setup_size = S->suspended = S->idle = 0;
    change(POWER);
}

/* The five startup sequences run PLL1 from a 16 MHz HSE and select VOS1.
 * Leave all CPU divisors, PLLs, pins and peripheral interrupt vectors alone.
 * A missing clock, supply or completion simply leaves USB unavailable. */
static void advance(void) {
    u32 elapsed = *P->ticks - S->since;
    switch (S->stage) {
    case POWER:
        RCC(0x94) |= BIT(2);
        PWR(0x10) |= BIT(24);
        if (!(PWR(0x3C)&BIT(24)) || !(PWR(0x3C)&BIT(17))) return;
        PWR(0x10) |= BIT(28);
        PWR(0x0C) |= BIT(19)|BIT(20);
        change(BOOST);
        break;
    case BOOST:
        if (!(PWR(0x0C)&BIT(13))) return;
        RCC(0xA8) |= BIT(1);
        RCC(0xE4) &= ~(3u<<30);
        RCC(0x8C) |= BIT(15)|BIT(14);
        (void)RCC(0x8C);
        PHY = (PHY & ~63u) | (3u<<2);
        PHY |= 1;
        change(PHY_START);
        break;
    case PHY_START:
        if (elapsed < 2 || !(RESET & BIT(31))) return;
        CFG &= ~BIT(22);
        AHB = 0;
        RESET = 1;
        change(SOFT_RESET);
        break;
    case SOFT_RESET:
        if ((RESET&1) || !(RESET&BIT(31))) return;
        AHB = 0;
        U(24) = 0;
        CFG = (CFG & ~(BIT(29)|BIT(22)|(15u<<10))) | BIT(30) | (6u<<10);
        change(MODE);
        break;
    case MODE:
        if (elapsed < 25 || (STATUS&1)) return;
        DCTL |= 2;
        U(0xE00) = 0;
        U(0x38) = (U(0x38)&~BIT(21)) | BIT(23) | BIT(24);
        DCFG = 1; /* full speed via HS PHY */
        U(0x24) = 128; /* FIFO words: RX 128, EP0 IN 32, EP1 IN 32 */
        U(0x28) = (32u<<16) | 128;
        U(0x104) = (32u<<16) | 160;
        STATUS = ~0u;
        change(CONNECT);
        break;
    case CONNECT:
        if (elapsed < 3) return;
        DCTL &= ~2u;
        change(WAIT_RESET);
        break;
    case FLUSH_TX:
        if (RESET&BIT(5)) return;
        RESET = BIT(4);
        change(FLUSH_RX);
        break;
    case FLUSH_RX:
        if (RESET&BIT(4)) return;
        INT_OUT(0) = INT_IN(0) = 0xFFFFu;
        IN(0) = ACTIVE | NAK;
        arm_setup();
        change(RUN);
        break;
    default:
        break;
    }
}

static void reply(unsigned ep, const u8 *data, unsigned length) {
    TS_IN(ep) = PKT | length;
    IN(ep) = (ep ? EP1_TX : ACTIVE) | BEGIN;
    for (unsigned i=0; i<length; i+=4) {
        u32 word = 0;
        for (unsigned j=0; j<4 && i+j<length; ++j)
            if (data && i+j<(ep ? 8u : length)) word |= (u32)data[i+j] << (8*j);
        FIFO(ep) = word;
    }
}

static void request(void) {
    const volatile u8 *q = S->setup;
    unsigned kind = q[0], op = q[1], value = q[2] | (q[3]<<8), length = q[6] | (q[7]<<8);
    u8 small[2] = {0, 0};
    const u8 *src = small;
    unsigned n = 0;
    if (S->setup_size != 8) goto stall;
    S->setup_size = 0;
    if ((kind == 128 || kind == 129) && op == 6 && !q[2]) {
        const u8 *p = DESCRIPTORS + 88;
        while (p != DESCRIPTORS+103 && *p != q[3]) p += 3;
        if (p == DESCRIPTORS+103) goto stall;
        src = DESCRIPTORS+p[1];
        n = p[2];
    } else if (kind == 0 && op == 5 && value < 128 && !length) {
        DCFG = 1u | (value<<4);
    } else if (kind == 0 && op == 9 && value <= 1 && !length) {
        configure(value);
    } else if (kind == 128 && op == 8) {
        small[0] = S->configured;
        n = 1;
    } else if ((kind&0xFC) == 128 && op == 0) {
        n = 2;
    } else if (kind == 0x21 && op == 10 && !length) {
        S->idle = q[3];
    } else if (kind == 0xA1 && op == 2) {
        small[0] = S->idle;
        n = 1;
    } else if (kind == 129 && op == 10) {
        n = 1;
    } else if (!(kind == 1 && op == 11 && !value && !length)) {
        goto stall;
    }
    arm_setup();
    reply(0, src, n < length ? n : length);
    return;
stall:
    IN(0) = ACTIVE | BIT(21);
    arm_setup();
}

#include "../../shared/runtime_hid.h"

static void handle_report(void) {
    const volatile u8 *p = S->report;
    u8 op=p[2], a=p[3], b=p[4], c=p[5];
    if (!HID_VALID(S->received, p, op, a, b, c)) return;
    if (op == HID_MIRROR) {
        u8 yes = !!a;
        u8 response[8] = {HID_MAGIC0,HID_MAGIC1,HID_PONG,yes,HID_VERSION,0,HID_PONG_XOR(yes),p[7]};
        if (!(IN(1)&BIT(31))) reply(1,response,HID_SIZE);
        return;
    }

    /* Native TX, scan and pairing own the radio until they finish.
     * Discard input during a metering/curtain sequence, never defer FIRE. */
    volatile u8 *busy = P->busy;
    if (busy[0] || busy[2] || busy[3] || busy[-3]) return;
    if (W(0x20183100u)==0x33504F57u && *(volatile u8 *)0x2018310Fu
            && *P->ticks-W(0x20183104u)<=250) return;
    volatile u8 *tx = P->packet;
    if (op == HID_FIRE || op == HID_SHORT) {
        unsigned count = op == HID_FIRE && HID_REPEAT(a) ? 2 : 1;
        do {
            tx[0]=0xD5;
            tx[1]=op == HID_FIRE ? HID_FIRE_CODE : a;
            tx[2]=tx[3]=0;
            P->tx2(0);
        } while (--count && !*busy);
    } else if (op == HID_PROP) {
        if ((HID_BAD_GROUP(a)) || (HID_BAD_POWER(b,c))) return;
        tx[0]=0xA9;
        tx[1]=a;
        tx[2]=b;
        tx[3]=c;
        P->tx4(0); /* same runtime LOW / OD guard as physical controls */
    } else if (op == HID_CHANNEL && HID_TUNER(a,b)) {
        P->settings[0]=a;
        P->settings[1]=b;
        P->tune(a);
        P->identify(b);
        busy[6]=a;
        busy[5]=b;
    }
}

static void receive(void) {
    /* Only retain the report header. Drain every occupied FIFO word,
     * including padding, status OUTs and packets for unknown endpoints. */
    u32 info = RXPOP;
    unsigned count = (info>>4)&2047u, ep=info&15, type=(info>>17)&15u;
    volatile u8 *dest = 0;
    if (type==6 && ep==0) {
        S->setup_size = count==8 ? 8 : 0;
        dest=S->setup;
    } else if (type==2 && ep==1) {
        S->received = count==64 && S->configured && !S->suspended ? 64 : 0;
        dest=S->report;
    }
    for (unsigned i=0; i<count; i+=4) {
        u32 word=FIFO(0);
        if (dest && i<8)
            for (unsigned j=0; j<4; ++j) dest[i+j]=(u8)(word>>(8*j));
    }
}

static void service(void) {
    if (!(RCC(0)&BIT(17))) {
        S->magic=0;
        return;
    }
    if (S->magic!=MAGIC || S->stage>RUN ||
            (S->stage>=PHY_START && (RCC(0x8C)&0xC000)!=0xC000)) restart();
    if (S->stage<WAIT_RESET) {
        advance();
        return;
    }
    if (!(PWR(0x3C)&BIT(24))) {
        DCTL |= 2;
        restart();
        return;
    }
    u32 flags=STATUS;
    if (flags&(DISCONNECT|BUS_RESET)) {
        STATUS=flags&(DISCONNECT|BUS_RESET|RESUME|SUSPEND);
        S->suspended=S->idle=S->setup_size=0;
        configure(0);
        DCFG=1;
        if (flags & BUS_RESET) {
            RESET=BIT(5)|(16u<<6);
            change(FLUSH_TX);
        } else change(WAIT_RESET);
        return;
    }
    if (S->stage!=RUN) {
        advance();
        return;
    }
    if (flags&ENUM_DONE) {
        STATUS=ENUM_DONE;
        DCTL |= BIT(8);
    }
    if (flags&SUSPEND) {
        STATUS=SUSPEND;
        S->suspended=1;
        S->received=0;
    }
    if (flags&RESUME) {
        STATUS=RESUME;
        S->suspended=0;
    }
    for (unsigned n=0; n<8 && (STATUS&BIT(4)); ++n) receive();
    if (STATUS&BIT(4)) return;
    for (unsigned ep=0; ep<2; ++ep) {
        u32 done=INT_IN(ep);
        if (done) INT_IN(ep)=done;
    }
    u32 ctrl=INT_OUT(0);
    if (ctrl) {
        INT_OUT(0)=ctrl;
        if (ctrl&BIT(3)) request();
        else if (ctrl&1) arm_setup();
    }
    u32 out=INT_OUT(1);
    if (out) {
        INT_OUT(1)=out;
        if ((out&1) && S->configured) {
            if (!S->suspended && !(STATUS&(BUS_RESET|SUSPEND|DISCONNECT))) handle_report();
            S->received=0;
            arm_report();
        }
    }
}

void usb_poll(void) {
    P->previous();
    service();
}

/* This SRAM bank is outside the startup zero range. Invalidate it even
 * if the loader left the device clocks on and the last packet was FIRE. */
u32 usb_boot(u32 a, u32 b, u32 c, u32 d) {
    S->magic=0;
    return P->initialize(a,b,c,d);
}
