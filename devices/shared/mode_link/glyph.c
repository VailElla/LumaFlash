/* LVGL first resolves the code point with the board's native bitmap
 * callback. Its original cmap, metrics and fallback remain in control.
 * Each literal/run stream produces exactly one verified 4-bpp glyph. */
#include <stdint.h>
typedef uint8_t u8;
typedef const u8 *(*Lookup)(const void *, unsigned);

const u8 *bitmap(const void *font, unsigned ch, Lookup lookup, u8 *pixels) {
    const u8 *src = lookup(font, ch);
    if (!src) return 0;
    u8 *out = pixels;
    while (*src) {
        unsigned token = *src++;
        unsigned length = token & 127;
        if (!length || length > 2048u - (unsigned)(out - pixels)) return 0;
        if (token & 128) {
            u8 value = *src++;
            do *out++ = value; while (--length);
        } else {
            do *out++ = *src++; while (--length);
        }
    }
    return pixels;
}
