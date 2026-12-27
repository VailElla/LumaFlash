/* Extra space on the C variant is limited to LCD drawing routines.
 * The two font tables are packed from the specific input at build time. */
typedef unsigned char u8;
typedef unsigned int u32;
#define FB ((u8 *)0x20000298)
#define OFF ((const u8 *)0x0800eb29)
#define COL (OFF+79)

extern void glyph(u32,u32,u32,u32);
extern void digit(u32,u32,u32);
extern void fill(u32);
extern void flush(void);

static inline u32 offset(u32 k) {
    return OFF[k]+2*k;
}
static inline u32 width(u32 k) {
    return OFF[k+1]+2-OFF[k];
}

void footer_fields(u32 x, const u32 *chars) {
    int span = 0;
    for (u32 i=0; i<8; ++i) {
        if (chars[i]!=255) span += width(chars[i])+1;
    }
    u8 *fb = FB+x;
    int cursor = (36-span)/2;
    for (u32 i=0; i<8; ++i) {
        u32 k = chars[i];
        if (k == 255) continue;
        const u8 *col = COL+offset(k);
        for (u32 j = width(k); j; --j, ++cursor) {
            u8 v = *col++;
            fb[cursor+144] |= v>>6;
            fb[cursor] |= v<<2;
        }
        ++cursor;
    }
    for (u32 i=0; i<35; ++i) {
        fb[i+144] = ~(fb[i+144] | 224);
        fb[i] ^= 255;
    }
}

extern const u8 locked[], reset[];
void banner(u32 unused, u32 x) {
    (void)unused;
    const u8 *s = x == 51 ? locked : reset;
    for (u32 i=0; i<144; ++i) FB[i] = FB[144+i] = 0;
    while (*s != 255) {
        glyph(1,x,*s++,1);
        x += 7;
    }
    for (u32 i=0; i<144; ++i) {
        FB[144+i] ^= 31;
        FB[i] ^= 255;
    }
}

void radio_test(void) {
    static const u8 label[][2] = {{50,29},{57,14},{64,28},{71,29},{81,27},{88,15},{60,12},{67,17}};
    fill(0);
    for (u32 i=0; i<8; ++i) digit(i<6 ? 10:8,label[i][0],label[i][1]);
    u32 channel = *(volatile u8 *)0x2000002d+1;
    u32 tens=0;
    while (channel>=10) { channel-=10; ++tens; }
    digit(8,74,tens);
    digit(8,81,channel);
    flush();
}

void error_label(void) {
    static const u8 label[][2] = {
        {23,15},{30,44},{37,53},{44,48},{52,58},{60,36},{67,53},
        {74,40},{88,40},{95,53},{102,53},{109,50},{116,53},{123,64},
    };
    for (u32 i=0; i<14; ++i) digit(7,label[i][0],label[i][1]);
}
