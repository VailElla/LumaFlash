/* Three external rows. On Canon the local head shares A's enable bit.
 * Use the dial's native pointers and the final, already compensated A9. */
/* A9 runs inside the shutter bracket. D5 commits in its ISR and the
 * foreground converter takes PRIMASK before reading a completed slot. */
#define LF_TCM_MEM
#include "../tcm.h"
typedef uint8_t *Byte;
typedef struct {
    Byte state, index, blink, mode, groups, flags, over, busy, meter, cache, pending, channel, id;
    void (*segment)(unsigned, unsigned);
    void (*digit)(unsigned, unsigned);
} Board;
typedef struct {
    const Board *b;
    unsigned (*dial)(unsigned);
    struct lf_tcm_profile scale;
    uint8_t row;
} Binding;
static inline const Binding *board(void) {
    const Binding *r = (const Binding *)0x0800abc0u;
    __asm__ volatile("" : "+r"(r));
    return r;
}

#define S ((struct lf_tcm *)0x20000b60u)
#ifdef LINK_CANON
#define FIRST 0
#define FEC 20
#else
#define FIRST 1
#define FEC 17
#endif
static inline int active(Byte g, unsigned i) {
    return !g[FIRST + i] && (!FIRST || g[21 + i]);
}

void capture(void) {
    const Board *b = board()->b;
    Byte g = b->groups, f = b->cache + 6;
    if (b->index[1] != 3) return;
    unsigned group = f[1], key = f[2], i = group - 10;
    if (key == 0xb3 && group == 80 && (*b->meter & 15) == 10)
        lf_tcm_begin(S);
    unsigned use = i < 3 && active(g,i);
    lf_tcm_frame(S, group, key, f[3], *b->channel, *b->id, *b->flags & 1,
                 use, use ? g[FEC+i] : 0);
}

void commit(void) {
    const Board *b = board()->b;
    lf_tcm_main(S, *b->channel, *b->id, *b->flags & 1,
                b->groups + FIRST, 0, b->groups + FEC);
}

#ifdef LINK_CANON
__attribute__((noinline))
#else
static inline
#endif
void project(const Board *b, const Binding *r) {
        Byte g = b->groups;
        unsigned status;
        __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(status) :: "memory");
#if defined(LINK_CANON) || defined(LINK_TEN)
            const struct lf_tcm_profile scale = {FIRST ? 10 : 8, r->scale.normal, r->scale.high};
#else
            const struct lf_tcm_profile scale = r->scale;
#endif
        for (int i = 0; i < 3; ++i) {
            int n = lf_tcm_take(S, i, *b->channel, *b->id, *b->flags & 1,
                                g[FEC+i], &scale, 1, *b->flags & 4 ? 100 : 70);
            if (n < 0 || !active(g, i)) continue;
            unsigned v = lf_tcm_ticks(n, FIRST ? 6 : 8);
#ifdef LINK_CANON
            g[10+i] = v > 56 ? 56 : (v+7)&~7;
            b->cache[i-3] = 253;
#else
            unsigned base = 0;
            while (base < 42 && base + 2 <= v) base += 6;
            g[9+i] = base;
#endif
            b->cache[i] = 253;
            b->over[i+1] = 0;
            lf_tcm_lock(g+FIRST+i, g+5+i, 1, v);
            *b->pending = 1;
        }
        __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
}

unsigned convert(unsigned action) {
    const Binding *r = board();
    const Board *b = r->b;
    if (*b->index != r->row || b->index[1] != 3) return r->dial(action);
    if (action == 3) {
        b->segment(0,15);
        b->digit(21,17);
        b->digit(12,15);
        if (b->index[-1] != 1 || b->blink[1]) {
            b->digit(0,13);
            b->digit(!!S->last.mask,11);
        }
    } else if (action == 1 && !*b->busy && !b->busy[2] && !(*b->meter & 8)) {
        project(b, r);
    }
    return 1;
}
