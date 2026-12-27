/* X1T-C has a 64 KiB program window. Replace repeated per-row screen
 * routines with a single renderer, keeping both original digit maps.
 * The preceding display hooks still handle extended power and OD. */
#define BLOCK(name) __attribute__((section("." #name),used))
#define SELECTION M(0x2370)
#define THREE M(0x23c6)
#define BLINK M(0x23d9)
#define WIDTH_NOW (M(0x235a) == 5 ? 5 : 3)
#define delay_one() ((void (*)(u16))(0x9b56/2))(1)
#define dot(a,b) PAINT(SEG)(a,b)
#define FSEG M(0x23e3)

BLOCK(groups) void group_label(u8 line) {
    u8 k = SELECTION, w = WIDTH_NOW, glass = M(V2), fixed = THREE;
    u8 selected = k;
    if (line < 1 || line > 3 || k >= w) goto end;
    if (fixed) {
        u8 m = M(FOCUS);
        if (k >= 3) selected -= 3;
        if (selected+1 == line && !BLINK && (m == 2 || m == 6 || (u8)(m-15) <= 2))
            goto end;
        k = line-1 + (k >= 3 ? 3 : 0);
        if (k >= w) goto end;
    } else {
        k += w+line-2;
        if (k >= w) k -= w;
        if (k >= w) k -= w;
    }
    k += 10;
    if (glass) {
        if (line == 1) PAINT(0x1b74)(k,0);
        else PAINT(0x1bdc)(k,line == 2 ? 0 : 3);
    } else {
        if (line == 1) ((void (*)(u8))(0x1d38/2))(k);
        else PAINT(0x1c44)(k,line == 2);
    }
end:
    if (fixed) delay_one();
    else if (glass == 1) dot(1,3);
}

BLOCK(off) void off(u8 line, u8 i) {
    if (THREE) {
        if (i >= 5) return;
        line = i >= 3 ? i-3 : i;
    } else if (--line >= 3) return;
    digits(line,18,18);
}

/* r22, r23 and r24 receive the left, right and fraction codes. */
struct DisplayPower { u8 a,b,f,pad; };
BLOCK(lookup) struct DisplayPower power_lookup(u8 raw) {
    struct DisplayPower d = {14,14,0,0};
    u8 fraction = raw & 7;
    if (fraction == 2) d.f = 7;
    else if (fraction == 5) d.f = 3;
    else if (fraction) return d;
    u8 stop = (raw+7)>>3;
    d.b = 16;
    if (stop < 4) {
        d.a = 1;
        while (stop--) d.a <<= 1;
    } else if (stop == 4) { d.a = 1; d.b = 6; }
    else if (stop == 5) { d.a = 3; d.b = 2; }
    else if (stop == 6) { d.a = 6; d.b = 4; }
    else if (stop == 7) { d.a = 2; d.b = 8; }
    else { d.a = 5; d.b = 6; }
    return d;
}

#define LOOKUP_ENTRY(name,a,b,f,dst) \
    BLOCK(name) __attribute__((naked)) void name(void) { \
        __asm__ volatile("mov r24,r30\n call power_lookup\n mov " #a ",r22\n" \
                         "mov " #b ",r23\n mov " #f ",r24\n jmp " #dst); \
    }
LOOKUP_ENTRY(normal_lookup,r17,r16,r15,0x3e22)
LOOKUP_ENTRY(fixed_lookup,r16,r15,r14,0x4172)

BLOCK(normal_merge) __attribute__((naked)) void normal_merge(void) {
    __asm__ volatile(
        "mov r24,r28\n mov r22,r17\n mov r20,r16\n mov r18,r15\n"
        "ldi r16,255\n push r14\n mov r14,r29\n call power_display\n pop r14\n"
        "pop r29\n pop r28\n pop r17\n pop r16\n pop r15\n ret");
}
BLOCK(fixed_merge) __attribute__((naked)) void fixed_merge(void) {
    __asm__ volatile(
        "mov r24,r28\n mov r22,r16\n mov r20,r15\n mov r18,r14\n"
        "mov r16,r17\n mov r14,r29\n call power_display\n"
        "pop r29\n pop r28\n pop r17\n pop r16\n pop r15\n pop r14\n ret");
}

static void indicator(u8 line) {
    dot(line == 2 ? 3 : line, M(V2) ? 6 : line ? 5 : 27);
}
BLOCK(display) void power_display(u8 line, u8 a, u8 b, u8 f, u8 idx, u8 raw) {
    u8 mode = M(FOCUS);
    if (--line > 2) goto done;
    if (M(0x23d6) == 1 || FSEG == 1) indicator(line);
    if (!BLINK) {
        if (mode == 15 || mode == 18) goto done;
        if (mode == 2 && (idx == 255 ? line == 1 : (idx >= 3 ? idx-3 : idx) == line))
            goto done;
    }
    u8 high = a == 2 && b == 8;
    if (M(V2)) {
        u8 col = 19-6*line;
        dot(0,col);
        if (high) PAINT(0x1e6a)(1,col);
        else if (a == 5 && b == 6) PAINT(0x1e6a)(2,col);
    } else {
        if (FSEG == 1) indicator(line);
        if (!line) {
            dot(3,24);
            if (high) dot(3,26);
        } else {
            u8 row = line == 1 ? 0 : 2;
            dot(row,6);
            if (high) dot(row+1,6);
            else if (row) PAINT(0x1b1a)(3,6);
        }
        raw &= 7;
        f = raw == 5 ? 3 : raw == 2 ? 7 : 0;
    }
    digits(line,a,b);
    if (f) fraction(line,0,f == 3);
done:
    delay_one();
}
