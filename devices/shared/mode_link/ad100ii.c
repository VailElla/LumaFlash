/* AD100 Pro II V1.07. RF1 carries a channel prefix, RF2 uses the selected
 * 2.4 GHz channel. Both feed the same validated four-byte command decoder.
 * The interrupt only queues a new mode. All saving and tuning is foreground. */
#include "codec.h"

#define BYTE(n) (*(volatile u8 *)(0x20000000u + (n)))
#define MODE BYTE(0x5a0)
#define ID BYTE(0x9be)
#define CH BYTE(0x9bd)
#define WIRELESS BYTE(0x9bb)
#define RECORD BYTE(0xa01)
#define AR_ENABLED BYTE_CONFIG->enabled
typedef void (*Writer)(u32, u32);
typedef void (*Reader)(u8 *, u32);
typedef void (*Call)(void);
typedef struct { Codec shot, control; int delta; u32 enabled; } Config;
typedef struct { Link link; Window window; u16 tick; u8 alert, busy; } Radio;
#define BYTE_CONFIG ((const Config *)0x08064f50)
#define RF ((Radio *)0x200005d8)
#define RF1_WRITE ((Writer)0x08015537)
#define RF2_WRITE ((Writer)0x0801fd7f)
#define RF1_READ ((Reader)0x08015453)
#define RF2_READ ((Reader)0x0801fcc5)
_Static_assert(sizeof(Config) == 48, "profile size");
_Static_assert(sizeof(Radio) <= 0x80, "radio state overlaps next region");

static int secure(void) { return MODE == 2 && AR_ENABLED; }

void radio_frequency(u32 channel) {
    const u8 *table = (const u8 *)0x08033180;
    if (channel > 32) return;
    u32 word = (u32)table[channel] << 16 | (u32)table[channel+33] << 8 | table[channel+66];
    if (secure()) word += BYTE_CONFIG->delta;
    RF2_WRITE(13, word >> 16 & 255);
    RF2_WRITE(14, word >> 8 & 255);
    RF2_WRITE(15, word & 255);
}

void radio_two_sync(u32 reg, u32 value) {
    RF2_WRITE(reg, value);
    int ar = secure();
    RF2_WRITE(6, ar ? 12 : 4);
    RF2_WRITE(8, ar ? 0x40 : 0);
    RF2_WRITE(19, ar ? 0x42 : 0x22);
    radio_frequency(CH);
}

void radio_one_sync(u32 reg, u32 value) {
    RF1_WRITE(reg, value);
    int ar = secure();
    /* The sub-GHz module's three frequencies are local to this board.
     * Preserve them, its CRC and its native channel prefix. */
    RF1_WRITE(6, ar ? 13 : 5);
    RF1_WRITE(8, ar ? 0x44 : 0x45);
    RF1_WRITE(19, ar ? 0x43 : 0x23);
}

void radio_one_length(u32 reg, u32 value) { RF1_WRITE(reg, secure() ? 13 : value); }
void radio_two_length(u32 reg, u32 value) { RF2_WRITE(reg, secure() ? 12 : value); }
u32 radio_prepared(void) { return secure() ? 0 : BYTE(0x39); }

__attribute__((naked)) void radio_two_prepared(void) {
    __asm__ volatile("push {r4,lr}\n bl radio_prepared\n cmp r0,#26\n pop {r4,pc}");
}

static u32 address(void) { return bind_address(CH + 1, ID); }

static void receive(u8 *dest, unsigned n, unsigned prefix) {
    Reader read = prefix ? RF1_READ : RF2_READ;
    u8 *plain = dest + prefix;
    if (secure()) {
        /* Read into a larger aligned temporary. Never overflow the OEM FIFO. */
        struct { u8 pre[4]; Frame frame; } wire;
        u8 *start = (u8 *)&wire.frame - prefix;
        read(start, sizeof(Frame) + prefix);
        if (prefix) dest[0] = start[0];
        u32 data = prefix && start[0] != CH ? 0 :
            verify(&BYTE_CONFIG->shot, &wire.frame, address(), &RF->window, RF->tick);
        RF->alert = !data;
        for (unsigned i = 0; i < 4; ++i) plain[i] = data >> (8 * i);
    } else {
        read(dest, n);
    }
    if ((!prefix || dest[0] == CH) && WIRELESS == 1 && plain[0] == 0xa9 &&
        mode_byte(&RF->link, &BYTE_CONFIG->control, address(), RF->tick,
                  plain[1], plain[2], plain[3])) {
        plain[0] = 0;
    }
}
void radio_one_read(u8 *dest, u32 n) { receive(dest, n, 1); }
void radio_two_read(u8 *dest, u32 n) { receive(dest, n, 0); }

static void save_mode(u8 target) {
    u8 old = RECORD;
    u8 next = (BYTE(0x5aa) & 1) << 2 | (target == 2 ? 0xa2 : target);
    RECORD = next;
    ((Call)0x0801676d)(); /* rebuild the complete shared settings block */
    ((Call)0x08016739)();
    u32 page = *(volatile u32 *)0x200001e0;
    const volatile u8 *saved = (const volatile u8 *)(0x08008000u + 32 * page);
    if (page >= 350 || saved[29] != next || *(const volatile u32 *)saved != 0x4a3b2c1d) {
        RECORD = old;
        ((Call)0x0801676d)();
        return;
    }
    MODE = target;
    ((Call)0x08065931)(); /* reload RF2 and RF1 in the same foreground pass */
    BYTE(0x5a8) = 255;
}

void radio_task(void) {
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) : : "memory");
    ++RF->tick;
    if (WIRELESS != 1) RF->link.next = RF->link.pending = 0;
    u8 wanted = take_mode(&RF->link, address(), RF->tick, BYTE(0x39) || BYTE(0xc8));
    __asm__ volatile("msr primask,%0" : : "r"(mask) : "memory");
    if (wanted && wanted != MODE + 1 && (wanted != 3 || AR_ENABLED)) save_mode(wanted - 1);
    ((Call)0x0800d38d)();
}
