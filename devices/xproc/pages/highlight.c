/* Invert the same 11/25/60-column fields in each of five LCD rows.
 * Odd positions have two pages. Even positions span three pages. */
typedef unsigned char u8;
typedef volatile u8 *Bytes;
struct Screen { Bytes fb, first, selected, modes, focus, map; };

static void invert(Bytes fb, u8 index, u8 col, u8 count) {
    Bytes p = fb + (14-5*(index>>1))*144 + col;
    if (index & 1) p -= 3*144;
    for (u8 i = 0; i < count; ++i, ++p) {
        if (index & 1) {
            p[0] ^= 255;
            p[-144] ^= 248;
        } else {
            p[0] ^= 15;
            p[-144] ^= 255;
            p[-288] ^= 128;
        }
    }
}
void highlight_rows(u8 group, const struct Screen *s) {
    if (group != 255) {
        u8 first = *s->first;
        u8 row = group-first+(group < first ? 16 : 0);
        if (row < 5) {
            invert(s->fb,row,1,11);
            invert(s->fb,row,18,25);
            if (s->modes[*s->selected] != 2) invert(s->fb,row,48,60);
        }
    }
    if (*s->focus == 25) {
        for (u8 i = 0; i < 5; ++i)
            if (s->modes[s->map[i]] != 2) invert(s->fb,i,48,60);
    }
}
