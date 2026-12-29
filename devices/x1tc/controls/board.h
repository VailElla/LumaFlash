/* Statically bound X1T control boards. Numeric addresses are byte PCs. */
#ifdef X1C
#define MENU 0x2353
#define EDIT 0x23fb
#define CURSOR 0x232d
#define FIRST 16
#define CHANNEL 0x234f
#define ID 0x23a8
#define KEY 0x242f
#define GR 0x2430
#define TIMER 0x22fc
#define STATE 0x2469
#define MODE 0x23cf
#define FEC 0x238e
#define POWER 0x2404
#define DISP 0x231f
#define TABLE 0x239e
#define WIDTH 0x23a4
#define ROLE 0x23a7
#define SYNC 0x2367
#define BUSY 0x231d
#define CONTACT 0x23b8
#define RD 0x0f78
#define WR 0x0ff6
#define SEND 0xa858
#define TUNE 0xa7ae
#define CMD 0xa282
#define WAIT 0xa10c
#define SPI 0xa2e0
#define UNIT 8
#define TAG 0xb1
#elif defined(X1N)
#define MENU 0x2639
#define EDIT 0x270f
#define CURSOR 0x2613
#define FIRST 17
#define CHANNEL 0x2637
#define ID 0x26a5
#define KEY 0x2740
#define GR 0x2741
#define TIMER 0x2566
#define STATE 0x277a
#define MODE 0x26d5
#define FEC 0x268c
#define POWER 0x2715
#define DISP 0x25f0
#define TABLE 0x269a
#define WIDTH 0x26a1
#define ROLE 0x26a4
#define SYNC 0x2645
#define BUSY 0x25ed
#define CONTACT 0x26b4
#define RD 0x0b7c
#define WR 0x0bfa
#define SEND 0xb5e4
#define TUNE 0xb52a
#define CMD 0xb0a2
#define WAIT 0xaf24
#define SPI 0xb100
#define UNIT 6
#define TAG 0xb2
#else
#define MENU 0x21b1
#define EDIT 0x2245
#define CURSOR 0x2195
#define FIRST 17
#define CHANNEL 0x21b0
#define ID 0x21f4
#define KEY 0x2279
#define GR 0x227a
#define TIMER 0x2150
#define STATE 0x22b3
#define MODE 0x2221
#define FEC 0x21d9
#define POWER 0x224a
#define DISP 0x218b
#define TABLE 0x21e9
#define WIDTH 0x21ef
#define ROLE 0x21f2
#define SYNC 0x21bc
#define BUSY 0x2188
#define CONTACT 0x2210
#define RD 0x0ac4
#define WR 0x0b42
#define SEND 0x7df2
#define TUNE 0x7d38
#define CMD 0x78b0
#define WAIT 0x7732
#define SPI 0x790e
#define UNIT 6
#define TAG 0xb3
#endif
#define M(a) (*(volatile u8 *)(a))
#define radio_read ((u8 (*)(u8))(SPI/2))
#define command ((void (*)(u8))(CMD/2))
#define wait_us ((void (*)(u16))(WAIT/2))
#define tune ((void (*)(u8))(TUNE/2))
#define send ((void (*)(u8,u8,u8))(SEND/2))
#define read_byte ((u8 (*)(u8,u8))(RD/2))
#define write_byte ((void (*)(u8,u8,u8))(WR/2))
#define IRQ M(0x3f)

#if defined(X1C)
#define V2 0x23d8
#define FOCUS 0x2369
#define SEG 0x1ac2
#define GLASS2 0x1e08
#define UPPER 0x1e8e
#define LEFT 0x1f2c
#define RIGHT 0x1fd6
#elif defined(X1N)
#define V2 0x26df
#define FOCUS 0x264d
#define SEG 0x18ac
#define GLASS2 0x1c7e
#define UPPER 0x1b44
#define LEFT 0x1ba4
#define RIGHT 0x1c10
#else
#define GLASS2 0x100c
#endif
#define PAINT(fn) ((void (*)(u8,u8))((fn)/2))

/* Inverse of the native GR offset for an addressed group. */
#define NATIVE_ROW(group) (((group) - 10 - M(GR)) & 15)
