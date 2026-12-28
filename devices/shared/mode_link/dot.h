/* V1 / V860 dial panels. The caller owns the original 72 byte record,
 * the existing 20 byte scene trailer and its settings writer. The two
 * remaining words are an opt-in marker and its complement, written last. */
struct LinkRadio {
    Codec key;
    Bytes mode, fifo;
    volatile u32 *clock;
    void (*sync)(u32);
    u16 board;
    u8 station, profiles;
};
_Static_assert(sizeof(struct LinkRadio) == 40, "mode profile");
struct LinkState {
    Link rx;
    Frame frame;
    u32 edited, slice, sequence;
    u16 source;
    u8 enabled, queued, channel, id, profile, index;
    u8 previous, target, active, dirty, stored;
};
_Static_assert(sizeof(struct LinkState) <= 176, "mode workspace");
#define LINK_RAM ((struct LinkState *)0x20001750u)
#define RADIO(b) ((const struct LinkRadio *)((b) + 1))

#ifdef V860_G3
#define CH_OFF 6
#else
#define CH_OFF 5
#endif

static unsigned channel(const struct Board *b) {
#ifdef V860_G3
    (void)b;
    return *(Bytes)0x2000048eu + 1;
#else
    return b->settings[CH_OFF] + 1;
#endif
}
static unsigned radio_id(const struct Board *b) {
    return b->settings[CH_OFF + 1] & 127;
}
static u32 marker(const struct Board *b) {
    return b->tag ^ 0x6d6f6465u;
}
static void reset_link(void) {
    volatile u8 *p = (Bytes)LINK_RAM;
    for (unsigned i = 0; i < sizeof(*LINK_RAM); i++) p[i] = 0;
}
static void read_link(const struct Board *b, u32 addr) {
    const volatile u32 *p = (volatile u32 *)(addr + 92);
    LINK_RAM->stored = LINK_RAM->enabled = p[0] == marker(b) && p[1] == ~p[0];
}
static unsigned save_link(const struct Board *b, u32 addr) {
    struct LinkState *s = LINK_RAM;
    const volatile u32 *p = (volatile u32 *)(addr + 92);
    if (p[0] != 0xffffffffu || p[1] != 0xffffffffu) return 0;
    if (s->enabled) {
        u32 tag = marker(b);
        if (b->program(2, addr + 92, tag, 0) || p[0] != tag ||
            b->program(2, addr + 96, ~tag, 0) || p[1] != ~tag) return 0;
    }
    s->stored = s->enabled;
    s->dirty = 0;
    return 1;
}

static void committed(const struct Board *b, unsigned ok) {
    struct LinkState *s = LINK_RAM;
    const struct LinkRadio *r = RADIO(b);
    if (!ok && s->dirty) {
        s->enabled = s->stored;
        s->dirty = 0;
        s->queued = 0;
    }
    if (!ok && s->previous && *r->mode == s->target) {
        *r->mode = s->previous - 1;
        r->sync(radio_id(b));
    }
    s->previous = 0;
}

/* Called only on an actual dial edit. The stock code stores a KEY
 * detent immediately after returning from our menu dispatcher. */
static void arm_link(const struct Board *b, unsigned action) {
    const struct LinkRadio *r = RADIO(b);
    struct LinkState *s = LINK_RAM;
    unsigned n = *r->mode;
    if (action == DM_PLUS) n = (n+1 == r->profiles) ? 0 : n+1;
    if (action == DM_MINUS) n = n ? n-1 : r->profiles-1u;
    s->queued = s->enabled && *b->role == 3 ? n+1 : 0;
    s->channel = channel(b);
    s->id = radio_id(b);
    s->edited = *r->clock;
    s->profile = 0;
    s->previous = 0;
}
static unsigned occupied(const struct Board *b) {
    return *b->busy || *b->irq || *b->hold || *b->shot || *b->guard;
}
void mode_rx(u32 group, u32 key, u32 value) {
    const struct Board *b = binding();
    const struct LinkRadio *r = RADIO(b);
    struct LinkState *s = LINK_RAM;
    if (*b->role == 4 && channel(b) <= 32 && radio_id(b) <= 99) {
        mode_byte(&s->rx, &r->key, bind_address(channel(b), radio_id(b)), *r->clock,
                  group, key, value);
    }
}

static void mode_service(const struct Board *b) {
    struct LinkState *s = LINK_RAM;
    const struct LinkRadio *r = RADIO(b);
    if (s->active) return;
    unsigned role = *b->role, ch = channel(b), id = radio_id(b);
    u32 now = *r->clock;
    if (role != 4) s->rx.pending = s->rx.next = 0;
    if (role != 3) s->queued = s->profile = 0;
    if (role == 4) {
        u32 mask;
        __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(mask) :: "memory");
        unsigned n = take_mode(&s->rx, bind_address(ch,id), now, occupied(b));
        __asm__ volatile("msr primask,%0" :: "r"(mask) : "memory");
        if (n && n <= r->profiles && n-1 != *r->mode) {
            if (!s->previous) s->previous = *r->mode + 1;
            s->target = n-1;
            *r->mode = n-1;
            r->sync(id);
            *b->pending = 1;
        }
        return;
    }
    if (!s->queued) return;
    unsigned current = *r->mode;
    u32 age = now - s->edited;
    if (!s->enabled || s->queued != current+1 || s->queued > r->profiles ||
        s->channel != ch || s->id != id || ch > 32 || id > 99 ||
        age > LINK_EXPIRE || s->sequence >= 0xffff00 ||
        (s->profile && now - s->slice > LINK_ASSEMBLY)) {
        s->queued = s->profile = 0;
        return;
    }
    if (age < 100 || occupied(b)) return;
    s->active = 1;
    if (!s->profile) {
        if (!s->sequence) s->source = r->board ^ s->edited ^ (r->station << 14);
        s->frame.data = ((u32)s->source << 16) | ((0x3fu + s->queued) << 8) | 0x4c;
        s->frame.serial = ++s->sequence | ((u32)r->station << 24);
        transform(&r->key, &s->frame, bind_address(ch,id), 1);
        s->profile = r->profiles;
        s->index = 0;
        s->slice = now;
    }
    unsigned carrier = s->profile - 1;
    u8 saved[4];
    for (unsigned i=0; i<4; i++) saved[i] = r->fifo[i];
    if (carrier != current) {
        *r->mode = carrier;
        r->sync(id);
    }
    for (unsigned n=0; n<3 && !occupied(b); n++) {
        unsigned i = s->index;
        if (carrier == 2 && i) i--;
        b->send(0x50, LINK_FIRST + i, ((u8 *)&s->frame)[i]);
        if (++s->index == LINK_SIZE + (carrier == 2)) {
            s->index = 0;
            s->slice = now;
            if (!--s->profile) s->queued = 0;
            break;
        }
    }
    if (carrier != current) {
        *r->mode = current;
        r->sync(id);
    }
    for (unsigned i=0; i<4; i++) r->fifo[i] = saved[i];
    s->active = 0;
}
