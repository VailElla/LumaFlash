/* The existing antireplay.py codec's block function is supplied by the
 * image builder. The control key is derived separately from the shot key.
 * Frame words are little endian and aligned even on Cortex-M0. */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef struct { u32 data, serial, tag; } Frame;
typedef void (*Block)(u32 *, const u32 *);
typedef struct { Block block; u32 k[4]; } Codec;
typedef struct {
    u32 last[4], candidate[4];
    u16 since[4];
} Window;

static inline u32 bind_address(u8 channel, u8 id) {
    return (u32)channel << 24 | (u32)id << 16 | 0xa55au;
}

static inline u32 transform(const Codec *c, Frame *frame, u32 address, int sending) {
    u32 x = frame->serial << 8 | frame->serial >> 24;
    u32 xy[2] = {x, address};
    c->block(xy, c->k);
    u32 value = frame->data ^ xy[1];
    xy[0] ^= sending ? value : frame->data;
    xy[1] ^= x;
    c->block(xy, c->k);
    u32 tag = xy[0] ^ xy[1];
    if (sending) {
        frame->tag = tag;
        frame->data = value;
    } else if (frame->tag != tag) {
        return 0;
    }
    return value;
}

static inline u32 verify(const Codec *c, Frame *f, u32 address, Window *w, u16 now) {
    u32 ctr = f->serial & 0xffffff, slot = f->serial >> 24 & 3;
    if (!ctr || ctr >= 0xffff00 || ctr <= w->last[slot]) return 0;
    u32 data = transform(c, f, address, 0);
    if (!data) return 0;
    if (ctr - w->last[slot] > 4096 &&
        (w->candidate[slot] + 1 != ctr || (u16)(now - w->since[slot]) > 5000)) {
        w->candidate[slot] = ctr;
        w->since[slot] = now;
        return 0;
    }
    w->last[slot] = ctr;
    w->candidate[slot] = 0;
    return data;
}

enum { LINK_FIRST = 0x70, LINK_SIZE = 12, LINK_ASSEMBLY = 120, LINK_EXPIRE = 750 };
typedef struct {
    Frame frame;
    u32 address;
    u32 sequence[4];
    u16 source[4];
    u16 started, pending_at;
    u8 next, pending, cursor, reserved;
    u32 pending_address;
} Link;

static inline int mode_byte(Link *s, const Codec *c, u32 address, u16 now,
                            u8 group, u8 key, u8 value) {
    u8 index = key - LINK_FIRST;
    if (group != 0x50 || index >= LINK_SIZE) return 0;
    if (!index) {
        s->next = 0;
        s->address = address;
        s->started = now;
    }
    if (s->next != index || address != s->address || (u16)(now - s->started) > LINK_ASSEMBLY) {
        s->next = 0;
        return 1;
    }
    ((u8 *)&s->frame)[s->next++] = value;
    if (s->next < LINK_SIZE) return 1;
    s->next = 0;
    u32 seq = s->frame.serial & 0xffffffu;
    if (s->frame.serial >> 26 || !seq || seq >= 0xffff00) return 1;
    u32 payload = transform(c, &s->frame, address, 0);
    u8 target = (payload >> 8) - 0x40;
    if ((u8)payload != 0x4c || target > 2) return 1;
    u16 sender = payload >> 16;
    unsigned i = 0;
    for (; i < 4; ++i)
        if (s->sequence[i] && s->source[i] == sender) break;
    if (i == 4) {
        i = s->cursor++ & 3;
        s->source[i] = sender;
    } else if (seq <= s->sequence[i]) return 1;
    s->sequence[i] = seq;
    s->pending_address = address;
    s->pending_at = s->started;
    s->pending = target + 1;
    return 1;
}

static inline u8 take_mode(Link *s, u32 address, u16 now, int busy) {
    if (s->pending_address != address || (u16)(now - s->pending_at) > LINK_EXPIRE)
        s->pending = 0;
    if (busy) return 0;
    u8 mode = s->pending;
    s->pending = 0;
    return mode;
}
