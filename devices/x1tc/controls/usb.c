/* XMEGA B1 full-speed HID. The controller reads the endpoint table in
 * SRAM. No USB IRQ, DMA, timers or changes to the existing CPU clock. */
typedef unsigned char u8;
typedef unsigned short u16;
#include "board.h"

#if defined(X1C)
#define SHORT 0xa84c
#define SYNC_FN 0xb6b2
#elif defined(X1N)
#define SHORT 0xb5d2
#define SYNC_FN 0xbf8e
#else
#define SHORT 0x7de0
#define SYNC_FN 0x8ccc
#endif
#define fire ((void (*)(u8))(SHORT/2))
#define identify ((void (*)(u8))(SYNC_FN/2))

#define CLK M(0x44)
#define OSC M(0x50)
#define READY M(0x51)
#define DFLL M(0x60)
#define NVM_CMD M(0x1ca)
#define NVM_STATUS M(0x1cf)
#define CTRL M(0x4c0)
#define LINK M(0x4c1)
#define ADDRESS M(0x4c3)
#define FLAGS M(0x4ca)
#define TRANS M(0x4cc)

#define BASE 0x2b00
struct Endpoint {
    u8 status, control;
    u16 count, data, aux;
};
#define EP ((volatile struct Endpoint *)BASE)
#define OUT0 EP[0]
#define IN0 EP[1]
#define OUT1 EP[2]
#define IN1 EP[3]
#define CONFIG M(BASE+32)
#define PENDING M(BASE+33)
#define IDLE M(BASE+34)
#define RX0 ((volatile u8 *)(BASE+64))
#define TX0 ((volatile u8 *)(BASE+128))
#define RX1 ((volatile u8 *)(BASE+192))
#define TX1 ((volatile u8 *)(BASE+256))
#define DONE 32
#define SETUP 16
#define NAK 2
#define DATA1 1

static void endpoints(void) {
    ADDRESS = 0;
    CONFIG = 0;
    PENDING = 255;
    IDLE = 0;
    for (u8 i=0; i<4; ++i) {
        EP[i].control = 0;
        EP[i].count = 0;
        EP[i].data = BASE+64+64*i;
        EP[i].aux = 0;
        EP[i].status = i ? NAK : 0;
        if (i<2) EP[i].control = 0x43;
    }
    TRANS = 255;
}

static inline u8 calibration(u16 index) {
    u8 v;
    __asm__ volatile("lpm %0,Z" : "=r"(v) : "z"(index) : "memory");
    return v;
}

/* Start the dedicated RC oscillator only when the CPU is already on
 * XOSC. Factory trim reads are short and never overlap EEPROM activity. */
static void attach(void) {
    if ((M(0x40)&7) != 3 || (NVM_STATUS&128)) return;
    M(0x70) &= ~64;
    if (!(OSC&2) || (M(0x56)&6)!=4 || M(0x64) || M(0x65)!=0x80 || M(0x66)!=0xbb) {
        u8 flags = IRQ;
        __asm__ volatile("cli" ::: "memory");
        if (!(NVM_STATUS&128)) {
            u8 saved = NVM_CMD;
            NVM_CMD = 2;
            u8 c0 = calibration(26), c1 = calibration(27);
            u8 b = calibration(28), a = calibration(29);
            NVM_CMD = saved;
            M(0x4fa) = c0;
            M(0x4fb) = c1;
            DFLL = 0;
            M(0x62) = a;
            M(0x63) = b;
            M(0x56) = (M(0x56)&~6) | 4;
            M(0x64) = 0;
            M(0x65) = 0x80;
            M(0x66) = 0xbb; /* 48 MHz / 1 kHz USB SOF */
            OSC |= 2;
        }
        IRQ = flags;
        return;
    }
    if (!(READY&2)) return;
    DFLL = 1;
    CLK = 2;
    CLK = 3;
    LINK = 0;
    CTRL = 0;
    M(0x4c8) = 0;
    M(0x4c9) = 0;
    M(0x4c6) = BASE & 255;
    M(0x4c7) = BASE >> 8;
    endpoints();
    FLAGS = 255;
    CTRL = 0xc1;
    LINK = 1;
}

static u8 descriptor(u8 n) {
    u16 ptr = (u16)USB_FLASH+n;
    u8 v;
#if USB_FLASH >= 65536
    /* Save and restore RAMPZ before the next interrupt or application LPM. */
    u8 irq = IRQ;
    __asm__ volatile("cli" ::: "memory");
    u8 saved = M(0x3b);
    M(0x3b) = 1;
    __asm__ volatile("elpm %0,Z" : "=r"(v) : "z"(ptr) : "memory");
    M(0x3b) = saved;
    IRQ = irq;
#else
    __asm__ volatile("lpm %0,Z" : "=r"(v) : "z"(ptr) : "memory");
#endif
    return v;
}

static void configure(u8 value) {
    CONFIG = value;
    OUT1.control = IN1.control = 0;
    OUT1.count = IN1.count = 0;
    OUT1.status = value ? 0 : NAK;
    IN1.status = NAK;
    if (value) OUT1.control = IN1.control = 0x83;
}

static void setup(void) {
    u8 type = RX0[0], op = RX0[1], v = RX0[2], hi = RX0[3];
    u8 size = RX0[7] ? 255 : RX0[6];
    u8 n = 0;
    PENDING = 255;
    OUT0.control = IN0.control = 0x43;
    IN0.status = NAK;
    if (OUT0.count != 8) goto stall;
    if (op==6 && (type==128 || type==129)) {
        u8 i=88;
        for (; i<103; i+=3) if (descriptor(i)==hi) break;
        if (i>=103 || v) goto stall;
        u8 p=descriptor(i+1);
        n=descriptor(i+2);
        if (n>size) n=size;
        for (u8 k=0; k<n; ++k) TX0[k] = descriptor(p+k);
    } else if (type==0 && op==5 && !hi && v<128 && !size) {
        PENDING = v;
    } else if (type==0 && op==9 && !hi && v<2 && !size) {
        configure(v);
    } else if (type==128 && op==8) {
        TX0[0]=CONFIG;
        n=1;
    } else if ((type&0xfc)==128 && op==0) {
        TX0[0]=TX0[1]=0;
        n=2;
    } else if (type==0x21 && op==10 && !size) {
        IDLE=hi;
    } else if (type==0xa1 && op==2) {
        TX0[0]=IDLE;
        n=1;
    } else if (type==129 && op==10) {
        TX0[0]=0;
        n=1;
    } else if (!(type==1 && op==11 && !hi && !v && !size)) {
        goto stall;
    }
    IN0.count = n<size ? n : size;
    OUT0.count = 0;
    OUT0.status = DATA1;
    IN0.status = DATA1;
    return;
stall:
    OUT0.control = IN0.control = 0x47;
    OUT0.count = 0;
    OUT0.status = 0;
}

#include "../../shared/runtime_hid.h"

static void report(void) {
    u8 op=RX1[2], a=RX1[3], b=RX1[4], c=RX1[5];
    if (!HID_VALID(OUT1.count, RX1, op, a, b, c)) return;
    if (op == HID_MIRROR) {
        if (!(IN1.status&NAK)) return;
        for (u8 i=0; i<HID_SIZE; ++i) TX1[i]=0;
        TX1[0]=HID_MAGIC0;
        TX1[1]=HID_MAGIC1;
        TX1[2]=HID_PONG;
        TX1[3]=a!=0;
        TX1[4]=HID_VERSION;
        TX1[6]=HID_PONG_XOR(TX1[3]);
        TX1[7]=RX1[7];
        IN1.count=HID_SIZE;
        IN1.status &= DATA1;
        return;
    }
    if (M(ROLE) || M(BUSY) || M(CONTACT)) return;
    if (op == HID_FIRE) {
        fire(HID_FIRE_CODE);
        if (HID_REPEAT(a)) fire(HID_FIRE_CODE);
    } else if (op == HID_PROP) {
        if (HID_BAD_GROUP(a)) return;
        if (HID_BAD_POWER(b,c)) return;
        /* Preserve the requested on-air address through the active GR offset. */
        send(a==HID_ALL ? HID_ALL : NATIVE_ROW(a),b,c);
    } else if (op == HID_SHORT) {
        fire(a);
    } else if (op == HID_CHANNEL && HID_TUNER(a,b)) {
        M(CHANNEL)=a;
        M(ID)=b;
        tune(a);
        identify(b);
    }
}

__attribute__((section(".start"))) void _start(void) {
    if (CLK!=3 || CTRL!=0xc1 || !(LINK&1) || !(OSC&2) || !(DFLL&1)
            || M(0x4c6)!=(BASE&255) || M(0x4c7)!=(BASE>>8)) {
        attach();
        return;
    }
    if (FLAGS&16) {
        FLAGS=16;
        endpoints();
        return;
    }
    if (OUT0.status&SETUP) {
        setup();
        return;
    }
    if (IN0.status&DONE) {
        IN0.status=NAK;
        if (PENDING!=255) {
            ADDRESS=PENDING;
            PENDING=255;
        }
    }
    if (OUT0.status&DONE) {
        OUT0.count=0;
        OUT0.status=0;
    }
    if (CONFIG==1 && (OUT1.status&DONE)) {
        report();
        OUT1.count=0;
        OUT1.status &= DATA1;
    }
}
