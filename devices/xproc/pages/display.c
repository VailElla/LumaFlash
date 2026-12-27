/* The C/F/P LCD has the same four-row C.Fn layout and five-row group
 * columns as the original application. Keep its font, glyph primitives,
 * title/version, KEY, cursor, footer and scroll bar. Reuse one walker for
 * the repetitions instead of separate calls at each pixel position. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef volatile u8 *Bytes;
#define RAM(n) ((Bytes)(0x20000000u+(n)))
#define ROM(n) ((const u8 *)(0x08000000u+(n)))

extern void glyph(u32,u32,u32,u32);
extern void invert_menu(u32);
extern void standby(u32,u32,const u8 *,u32);
extern void beeper(u32,u32,u32,u32);
extern void lamp_icon(u32,u32,const u8 *,u32);

#if defined(MENU_P)
extern void p_key(u32,u32,u32,u32);
#define CURSOR 0x12e
#define SETTINGS 0xdf8
#define MIDDLE 4,87,0
#elif defined(MENU_F)
#define CURSOR 0x32
#define SETTINGS 0xdb8
#define MIDDLE 3,87,6
#else
#define CURSOR 0x3a
#define SETTINGS 0xcf8
#define MIDDLE 3,87,6
#endif

#define LINE(n) (224+(n))
static const u8 title[] = {LINE(17),15,12,22,64,25,15,32,49,0};
static const u8 labels[][40] = {
    {LINE(14),16,28,23,29,30,11,37,34, LINE(11),16,11,23,14,30,14,37,25,
     LINE(8),16,28,23,29,30,14,37,25, LINE(5),14,21,20,18,27,16,34,17,41,29,0},
    {LINE(14),16,28,23,34,30,23,38,12, LINE(11),14,16,21,27,28,24,35,30,42,25,
     LINE(8),19,21,26,12,33,13, LINE(5),14,28,21,17,28,24,35,24,42,29,0},
    {LINE(14),16,13,23,18,29,28,36,29, LINE(11),23,18,30,13, LINE(8),19,29,26,12,33,22,0},
};
static const u8 stby[] = {LINE(11),80,24,87,23,LINE(9),80,24,87,15,94,15,0};
static const u8 beep[] = {LINE(11),80,24,87,15,94,15,LINE(9),80,24,87,23,0};
static const u8 off[] = {LINE(11),80,24,87,15,94,15,0};
static const u8 light[] = {LINE(11),80,1,87,2,95,54,102,40,109,38,LINE(9),80,24,87,15,94,15,
                           LINE(7),80,24,87,23,0};
static const u8 sync[] = {LINE(11),80,18,87,23,LINE(9),80,24,87,30,94,29,0};
static const u8 group[] = {LINE(11),83,5,98,72,103,10,111,69,117,14,125,73,
                           LINE(9),80,1,87,6,98,72,103,0,111,69,117,15,125,73,0};
static const u8 shoot[] = {LINE(11),80,71,LINE(9),80,71,88,71,96,71,LINE(7),80,10,87,25,94,25,0};
static const u8 dist[] = {LINE(11),80,1,86,62,93,1,99,0,106,0,115,48,
                          LINE(9),80,0,87,62,94,3,101,0,115,48,0};
static const u8 tcm[] = {LINE(9),80,2,87,0,94,0,102,45,LINE(7),80,MIDDLE,94,0,102,45,
                         LINE(5),80,6,87,0,94,0,102,45,0};
static const u8 step[] = {LINE(9),96,64,99,0,107,72,112,0,119,64,121,1,128,73,0};
static const u8 *const options[] = {stby,beep,0,light,sync,group,0,shoot,dist,0,tcm,0};

static void text(const u8 *p) {
    u8 y = 0;
    while (*p) {
        u8 x = *p++;
        if (x >= LINE(0)) y = x-LINE(0);
#ifdef MENU_P
        else if (y == 8 && x == 33 && *p == 22) p_key(y,x,*p++,0);
#endif
        else glyph(y,x,*p++,0);
    }
}

static void fraction(u8 value) {
    /* Only the DfuSe STEP fields already contain both x/glyph lists. */
    if (value < 4) {
#ifdef MENU_P
        static const u8 ratios[][20] = {
            {77,1,83,68,89,1,96,2,103,8,111,72,116,0,123,64,126,255,0},
            {77,1,83,68,89,2,96,5,103,6,111,72,116,0,123,64,126,255,0},
        };
        const u8 *p = ratios[value & 1];
#elif defined(MENU_F)
        const u8 *p = ROM(0x3a60) + 20*(value & 1);
#else
        const u8 *p = ROM(0x3db4) + 20*(value & 1);
#endif
        for (; *p; p += 2) glyph(9,p[0],p[1] == 255 ? (value < 2 ? 3 : 1) : p[1],0);
        glyph(9,133,73,0);
    } else {
        glyph(9,89,value == 4 ? 3 : 2,0);
        text(step);
    }
}

u32 menu_fields(void) {
    u8 k = *RAM(CURSOR);
    if (k >= 12) return 0;
    u8 v = RAM(SETTINGS)[k];
    text(title);
    text(labels[k>>2]);
    if (k == 11) return 3;  /* existing KEY renderer */
    if (k == 0) standby(13,70,ROM(0xf7b3),0);
    if (k == 1) beeper(13,70,1,0);
    if (k == 10) lamp_icon(11,80,ROM(0xf71b),0);
    if (options[k]) text(options[k]);
    if (k == 2) {
        fraction(v);
        v = 1;
    }
    if (k == 6) {
        for (u8 i = 0; i < 3; ++i) {
            u8 j = v+i-1;
            if (j > 6) continue;
            if (j != 3) glyph(7+2*i,80,j < 3 ? 66 : 67,0);
            glyph(7+2*i,87,j < 3 ? 3-j : j-3,0);
        }
        v = 1;
    }
    if (k == 9) {
        if (!v) text(off);
        else {
            u8 tens = 0;
            while (v >= 10) { v -= 10; ++tens; }
            glyph(11,80,tens,0);
            glyph(11,87,v,0);
        }
        v = 0;
    }
    glyph(11-2*v,70,65,0);
    invert_menu(v);
    return k & 3;
}

#if !defined(MENU_P) && !defined(MENU_F)
extern void group_name(u32,u32,u32,u32);
extern void bulb(u32,u32,u32,u32);
extern void mode_label(u32,u32,u32,u32);
extern void multi_label(u32,u32,u32,u32);
extern void manual(u32,u32,u32,u32);
extern void compensation(u32,u32,u32,u32);
extern void zoom(u32,u32,u32,u32);
extern void multi_info(void);
extern void mark_group(u32);
extern void invert(Bytes,u8,u8,u8);
extern void footer(u32,u32,u32,u32,u32,u32,u32,u32,u32);

enum Caption { NONE, GR_MINUS, GR_PLUS, MOD, ZOOM, CH, SYNC, ALL, TIMES, HERTZ, GR };
static const u8 captions[][5] = {
    {255,255,255,255,255},{16,53,66,255,255},{16,53,67,255,255},{22,24,13,255,255},
    {35,48,62,12,17},{12,17,255,255,255},{28,34,23,12,255},{10,21,21,255,255},
    {29,44,48,40,54},{17,61,255,255,255},{16,53,255,255,255},
};
static void button(u8 x, u8 n) {
    const u8 *a = captions[n];
    footer(x,a[0],a[1],a[2],a[3],a[4],255,255,255);
}
static const u8 pages[5] = {14,12,9,7,4};
#define ACTIVE (*RAM(0x2f))
#define WIDE (RAM(0xcf8)[5] == 1)
#define MODE(i) (RAM(0xcb8)[i])
#define DETAIL (*RAM(0x2a) == 1)
#define MAP(i) (RAM(0x24)[i])
static void mark(u8 zoom_page) {
    u8 relative = ACTIVE-*RAM(0x2e);
    if (ACTIVE == 255 || relative >= 5) return;
    invert(RAM(0x298),relative,1,11);
    if (zoom_page) invert(RAM(0x298),relative,58,RAM(0x51)[ACTIVE] ? 24 : 31);
    else invert(RAM(0x298),relative,18,25);
}
void draw_groups(u32 multi) {
    u8 first = *RAM(0x2e);
    if (!multi) {
        *RAM(0x2e) = first &= 15;
        for (u8 i = 0; i < 5; ++i) MAP(i) = (first+i)&15;
    }
    for (u8 i = 0; i < 5; ++i)
        group_name(pages[i],3,multi ? first+i : MAP(i),i&1);
    if (*RAM(0x31) == 1)
        for (u8 i = 0; i < 5; ++i)
            bulb(pages[i],134,RAM(0xd14)[multi ? first+i : MAP(i)],i&1);
    if (!multi && WIDE) *RAM(0x2a) = 0;
    if (DETAIL) {
        for (u8 i = 0; i < 5; ++i) zoom(pages[i],20,RAM(0x51)[10+i],i&1);
        mark(1);
    } else if (multi) {
        for (u8 i = 0; i < 5; ++i) multi_label(pages[i],20,RAM(0xd04)[first+i],i&1);
        multi_info();
        mark(0);
    } else {
        for (u8 i = 0; i < 5; ++i) mode_label(pages[i],20,MODE(MAP(i)),i&1);
        for (u8 i = 0; i < 5; ++i) {
            u8 row = MAP(i), mode = MODE(row);
            if (!mode) compensation(pages[i],50,RAM(0xce8)[row],i&1);
            if (mode == 1) manual(pages[i],50,RAM(0xcc8)[row],i&1);
        }
        mark_group(ACTIVE);
    }
    if (ACTIVE != 255) {
        button(0,NONE);
        button(36,GR_MINUS);
        button(72,GR_PLUS);
        button(108,*RAM(0x31) == 1 ? MOD : NONE);
    } else if (multi) {
        button(0,ZOOM);
        button(108,MOD);
        button(36,DETAIL ? NONE : TIMES);
        button(72,DETAIL ? NONE : HERTZ);
    } else {
        button(0,WIDE ? CH : ZOOM);
        button(36,SYNC);
        button(72,DETAIL ? NONE : ALL);
        button(108,MOD);
    }
}

typedef void (*Draw)(u32,u32,u32,u32);
extern void digit_odd(u32,u32,u32,u32);
extern void digit_even(u32,u32,u32,u32);
extern void digit_large(u32,u32,u32,u32);
extern void digit_medium(u32,u32,u32,u32);
#define DIGIT (odd ? digit_odd : digit_even)
static void dash(u8 y, u8 x, u8 on, u8 odd) {
    Draw put = DIGIT;
    put(y,x+3,on ? 24 : 62,odd);
    put(y,x+10,on ? 23 : 62,odd);
}
void mode_label(u32 y,u32 x,u32 mode,u32 odd) {
    Draw put = DIGIT;
    if (!mode) {
        put(y,x,29,odd);
        put(y,x+7,29,odd);
        put(y,x+14,21,odd);
    } else if (mode == 1) put(y,x+7,22,odd);
    else if (mode == 2) dash(y,x,0,odd);
}
void multi_label(u32 y,u32 x,u32 mode,u32 odd) {
    dash(y,x,mode != 0,odd);
}
void compensation(u32 y,u32 x,u32 v,u32 odd) {
    u8 large = odd == 2;
    Draw put = large ? digit_large : DIGIT;
    u8 n = v > 127 ? -v : v, part = n&7;
    if (n > 24 || (part && part != 3 && part != 5)) n = part = 0;
    if (v) put(y,x,large ? (n == v ? 11 : 10) : (n == v ? 66 : 67),odd);
    put(y,x+(large ? 15 : 10),n>>3,odd);
    put(y,x+(large ? 29 : 17),large ? 12 : 64,odd);
    put(y,x+(large ? 36 : 20),part == 5 ? 7 : part,odd);
}
static const u8 zoom_auto[] = {35,50,50,48,10,30,29,24};
static void invert_large(Bytes p, u8 width) {
    while (width--) {
        p[0] ^= 127;
        p[-144] ^= 255;
        p[-288] ^= 128;
        ++p;
    }
}
void zoom(u32 y,u32 x,u32 v,u32 odd) {
    u8 large = odd == 2;
    Draw put = odd == 1 ? digit_odd : digit_even;
    for (u8 i = 0; i < 4; ++i) put(y,x+7*i,zoom_auto[i],odd);
    if (v == 0) {
        for (u8 i = 0; i < 4; ++i) put(y,x+(large ? 33 : 40)+7*i,zoom_auto[4+i],odd);
    } else {
        u8 hundreds=0,tens=0;
        while (v >= 100) { ++hundreds; v -= 100; }
        while (v >= 10) { ++tens; v -= 10; }
        if (large) {
            u8 column = x+33;
            if (hundreds) { digit_medium(y,column,hundreds,0); column += 10; }
            digit_medium(y,column,tens,0);
            digit_medium(y,column+10,v,0);
            put(y,x+66,48,0);
            put(y,x+74,48,0);
        } else {
            if (hundreds) put(y,x+40,hundreds,odd);
            put(y,x+47,tens,odd);
            put(y,x+54,v,odd);
        }
    }
    if (large && *RAM(0x37) == 1) invert_large(RAM(0x298)+144*y+x+31,32);
}

/* Two-page column bitmaps. The footer's last icon uses XOR. */
static void icon(u32 y,u32 x,const u8 *src,u32 width) {
    Bytes p = RAM(0x298)+144*y+x;
    while (width--) {
        p[0] |= src[0];
        p[-144] |= src[1];
        ++p;
        src += 2;
    }
}
void radio_icon(u32 y,u32 x,u32 show) {
    if (show) icon(y,x,ROM(0xfc2a),12);
}
void battery_icon(u32 y,u32 x,u32 bar) {
    icon(y,x,ROM(0xfb88)+18*bar,8);
}
void speaker(u32 y,u32 x) { icon(y,x,ROM(0xfb76),9); }
void status_icon(u32 y,u32 x) { icon(y,x,ROM(0xfc42),16); }
void hot_icon(u32 y,u32 x) { icon(y,x,ROM(0xfbf0),13); }
void fast_icon(u32 y,u32 x) { icon(y,x,ROM(0xfc0a),16); }
void footer_icon(void) {
    Bytes p = RAM(0x298)+120;
    for (u8 i = 0; i < 16; ++i) {
        p[144+i] ^= ROM(0xfbd0)[2*i];
        p[i] ^= ROM(0xfbd0)[2*i+1];
    }
}
void lamp_icon(u32 y,u32 x,const u8 *src,u32 style) {
    (void)src; (void)style;
    icon(y,x,ROM(0xfc82),16);
}
void standby(u32 y,u32 x,const u8 *src,u32 style) {
    (void)src; (void)style;
    icon(y,x,ROM(0xfc62),16);
}
void bulb(u32 y,u32 x,u32 n,u32 odd) {
    if (n == 1) DIGIT(y,x,70,odd);
}

extern void big_letter(u32,u32,u32,u32);
extern void big_manual(u32,u32,u32);
extern void big_mode(u32,u32,u32);
static void border(u8 g) {
    big_letter(14,2,g,0);
    Bytes p = RAM(0x298)+12*144;
    p[288] = p[303] = 127;
    p[144] = p[159] = 255;
    p[0] = p[15] = 128;
    for (u8 i = 1; i < 15; ++i) {
        p[288+i] ^= 128;
        p[i] ^= 64;
    }
    if (*RAM(0x37) == 24) invert_large(p+289,14);
}
void single_group(void) {
    u8 g = *RAM(0x2e);
    if (*RAM(0x31) == 1) bulb(14,134,RAM(0xd14)[g],0);
    border(g);
    big_mode(14,25,MODE(g));
    if (!MODE(g)) compensation(10,20,RAM(0xce8)[g],2);
    if (MODE(g) == 1) big_manual(10,20,RAM(0xcc8)[g]);
    if (!WIDE) zoom(4,0,RAM(0x51)[g],2);
    button(0,WIDE ? CH : ZOOM);
    button(36,SYNC);
    button(72,GR);
    button(108,*RAM(0x37) == 24 && *RAM(0x31) != 1 ? NONE : MOD);
}
u32 fill_screen(u32 value) {
    Bytes p = RAM(0x298);
    for (u32 i = 0; i < 18*144; ++i) p[i] = value;
    return value;
}

extern void times_unit(u32,u32,u32);
extern void hz_unit(u32,u32,u32);
static const u8 times_text[][2] = {{80,29},{85,44},{87,48},{91,40},{96,54}};
/* The multi power field and its table remain in the original routine.
 * Share just the decimal readout, units and selection frames. */
void times_hz(void) {
    Bytes fb = RAM(0x298);
    for (u8 i = 0; i < 2; ++i) {
        u8 hundreds = 0, tens = 0, n = RAM(0x2b)[i];
        if (!n) RAM(0x2b)[i] = n = 1;
        while (n >= 100) { ++hundreds; n -= 100; }
        while (n >= 10) { ++tens; n -= 10; }
        Draw digit = i ? digit_odd : digit_even;
        u8 y = i ? 7 : 9;
        if (hundreds) digit(y,55,hundreds,0);
        if (hundreds || tens) digit(y,62,tens,0);
        digit(y,69,n,0);
        if (i) {
            hz_unit(6,80,17);
            hz_unit(6,86,61);
        } else {
            for (u8 j = 0; j < 5; ++j) times_unit(8,times_text[j][0],times_text[j][1]);
        }
        if (*RAM(0x37) == 4-i) invert(fb,i+2,53,24);
    }
    invert(fb,0,50,55);
    for (u8 x = 50; x < 105; ++x) fb[576+x] |= 128;
    for (u8 y = 5; y < 14; ++y) fb[144*y+49] = fb[144*y+105] = 255;
    fb[14*144+49] |= 7;
    fb[14*144+105] |= 7;
}
#endif
