/* The short TTL face uses the same alphabet/stream as it32/lighting.
 * The shared LVGL scratch above the initial MSP is 256 bytes on both
 * bodies. The original renderer uses one bitmap per glyph. */
#include <stdint.h>
typedef uint8_t u8;
typedef const u8 *(*Get)(const void *, unsigned);

const u8 *compact(const void *font, unsigned cp, Get lookup, const u8 *alphabet) {
    const u8 *in = lookup(font, cp);
    if (!in || in < alphabet + 112 || in >= alphabet + 8192) return 0;
    const u8 *end = in + 1 + *in;
    ++in;
    if (end > alphabet + 8192) return 0;
    u8 *out = (u8 *)0x2001fbc0u;
    unsigned used = 0;
    while (in < end) {
        unsigned token = *in++;
        unsigned n = token < 112 ? 1 : token < 128 ? token - 111 :
                     token < 192 ? (token & 31) + 2 : token - 189;
        if (used + n > 242) return 0;
        if (token < 112) out[used++] = alphabet[token];
        else if (token < 128) {
            if (in + n > end) return 0;
            while (n--) out[used++] = *in++;
        } else if (token < 192) {
            while (n--) out[used++] = token < 160 ? 0 : 255;
        } else {
            if (in == end) return 0;
            unsigned back = *in++;
            if (!back || back > used) return 0;
            while (n--) { out[used] = out[used - back]; ++used; }
        }
    }
    return out;
}
