/* Receiver-side A9 extension for the older studio boards. One queue per
 * radio, including P2400. No access to the head or group tables. */
#include "codec.h"

typedef volatile u8 *Byte;
typedef volatile u32 *Word;
typedef struct {
    Link rx;
    u8 previous, initialized, target;
} State;
_Static_assert(sizeof(State) <= 64, "strobe state");
typedef struct {
    Codec key;
    State *s;
    Byte channel, id, role, mode, busy;
    Word tick;
    void (*sync)(unsigned);
    unsigned maximum;
#ifdef LINK_EEPROM
    unsigned (*read)(unsigned);
    void (*write)(unsigned, unsigned);
#elif defined(LINK_SNAPSHOT)
    void (*unlock)(void);
    unsigned (*program)(u32, u32, u32, u32);
    void (*lock)(void);
    u32 marker;
#else
    Byte dirty, slot, shadow;
    u32 start;
    u8 length, stride, count;
#endif
} Board;

static u32 address(const Board *b) {
    return bind_address(*b->channel+1, *b->id);
}

void receive(u8 group, u8 key, u8 value, const Board *b) {
    if (*b->role == 1 && *b->channel < 32 && *b->id <= 99)
        mode_byte(&b->s->rx, &b->key, address(b), *b->tick, group, key, value);
}

#ifdef LINK_SNAPSHOT
/* These three panels write 50 words at 0x0801e000 on power off. Keep a
 * checked temporary choice beyond those words in the same erase page.
 * A normal save naturally retires it. Never erase from a radio request. */
static unsigned journal(const Board *b, unsigned save) {
    /* Each attempt consumes a whole word. Locate the first empty word
     * in at most nine reads even when the page is nearly full. */
    Word base = (Word)0x0801e100, end = (Word)0x0801e800;
    unsigned lo = 0, hi = 448;
    while (lo < hi) {
        unsigned mid = (lo+hi) >> 1;
        if (base[mid] == 0xffffffffu) hi = mid;
        else lo = mid+1;
    }
    if (save) {
        Word p = base + lo;
        if (p >= end || *p != 0xffffffffu) return 0;
        u32 mark = b->marker ^ (0x01010101u * save);
        b->unlock();
        unsigned rc = b->program(2, (u32)p, mark, 0);
        b->lock();
        return !rc && *p == mark;
    }
    /* A torn final word never authorizes a different mode. */
    while (lo) {
        u32 raw = base[--lo];
        if (!raw) return 0;
        u32 v = raw ^ b->marker;
        u8 n = v;
        if (n && n <= 3 && v == n * 0x01010101u) return n;
    }
    return 0;
}
#endif

void service(const Board *b) {
    State *s = b->s;
#ifdef LINK_SNAPSHOT
    if (!s->initialized) {
        s->initialized = 1;
        unsigned last = journal(b, 0);
        if (last && last-1 <= b->maximum && last-1 != *b->mode) {
            *b->mode = last-1;
            b->sync(*b->id);
        }
    }
#elif !defined(LINK_EEPROM)
    /* The native append operation copies the encoded record to its
     * shadow before programming it. Check the selected slot afterwards. */
    if (s->previous && !*b->dirty) {
        unsigned index = *b->slot;
        Byte p = (Byte)(b->start + index * b->stride);
        unsigned i = 0;
        if (index < b->count)
            while (i < b->length && p[i] == b->shadow[i]) ++i;
        if (i != b->length && *b->mode == s->target) {
            *b->mode = s->previous-1;
            b->sync(*b->id);
        }
        s->previous = 0;
    }
#endif
    if (*b->role != 1) {
        s->rx.pending = s->rx.next = 0;
        return;
    }
    u32 mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
    unsigned n = take_mode(&s->rx, address(b), *b->tick, *b->busy);
    __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
    if (!n || n-1 > b->maximum || n-1 == *b->mode) return;
#ifdef LINK_EEPROM
    /* F8 occupies a byte of its own. The EEPROM driver is synchronous. */
    b->write(0x27, n-1);
    if (b->read(0x27) != n-1) return;
#elif defined(LINK_SNAPSHOT)
    if (!journal(b, n)) return;
#else
    if (!s->previous) s->previous = *b->mode + 1;
    s->target = n-1;
    *b->dirty = 1;
#endif
    *b->mode = n-1;
    b->sync(*b->id);
}
