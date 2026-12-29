/* XR / XRS carousel. The board supplies its own RGB565 rectangle writer.
 * Packed five-row glyphs keep the code position-independent. */
typedef void (*Fill)(unsigned, unsigned, unsigned, unsigned, unsigned);
static void letter(Fill fill, unsigned x, unsigned y, unsigned bits, unsigned color) {
    for (unsigned row=0; row<5; row++, y+=4)
        for (unsigned col=0; col<3; col++, bits<<=1)
            if (bits & 040000)
                fill(x+4*col, y, x+4*col+3, y+3, color);
}

void paint(Fill fill, unsigned standard) {
    const unsigned white = 0xffff, orange = 0xfd20;
    fill(0, 15, 159, 79, 0);
    letter(fill, 34, 19, 072222, white);  /* TTL RX */
    letter(fill, 50, 19, 072222, white);
    letter(fill, 66, 19, 044447, white);
    letter(fill, 90, 19, 065655, white);
    letter(fill, 106, 19, 055255, white);
    if (standard) {
        letter(fill, 58, 49, 074717, orange); /* STD */
        letter(fill, 74, 49, 072222, orange);
        letter(fill, 90, 49, 065556, orange);
    } else {
        letter(fill, 50, 49, 025755, orange); /* AUTO */
        letter(fill, 66, 49, 055557, orange);
        letter(fill, 82, 49, 072222, orange);
        letter(fill, 98, 49, 075557, orange);
    }
}
