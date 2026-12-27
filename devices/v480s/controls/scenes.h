/* The native settings sector is 4096 bytes on both capacity layouts.
 * It erases at ...f000, then stores up to 25 records of 80 bytes from
 * ...f800. Keep each earlier, erased 80-byte stride paired to exactly
 * one later record. Never issue an erase, unlock or extra settings poll.
 * A missing companion is a legacy record with no scenes. */
#ifndef LF_COMPACT_SCENES
#define LF_COMPACT_SCENES

typedef struct {
    u32 family;
    u8 rows[4][5][2];
    u32 check;
} SceneData;

typedef struct {
    SceneData data;
    u8 dirty, status;
} Memory;

#define BANK ((volatile Memory *)0x2005fcb0u)
_Static_assert(sizeof(SceneData) == 48 && sizeof(Memory) <= 64, "scene allocation");
enum { SC_SELECT, SC_WAIT, SC_OK, SC_RECALL, SC_EMPTY, SC_ERROR };

static u16 crc(const volatile u8 *p, unsigned n) {
    u16 v = 0xffff;
    while (n--) {
        v ^= *p++;
        for (unsigned j = 0; j < 8; ++j) v = (v >> 1) ^ ((v & 1) ? 0xa001 : 0);
    }
    return v;
}
static u16 check(const volatile SceneData *d) {
    return crc((const volatile u8 *)d, offsetof(SceneData,check));
}
static int valid(const volatile SceneData *d) {
    return d->family == HW->family && (u16)d->check == check(d);
}
static void clear_scenes(void) {
    BANK->data.family = 0;
    BANK->dirty = BANK->status = 0;
}
static volatile SceneData *paired(unsigned writing) {
    const volatile u8 *info = HW->dirty - 3;
    u32 page = W(info + 12), slot = info[1];
    if ((page != 0x080ff000 && page != 0x081ff000) || W(info+8) != page+2048 || slot >= 25)
        return 0;
    u32 target = page + 2048 + slot * 80;
    if (W(info+16) != target + (writing ? 80 : 0) || B(target) != 0x5a) return 0;
    for (unsigned j = 0; j < 80; ++j) if (B(target+j) != HW->record[j]) return 0;
    return (volatile SceneData *)(target - 2048);
}
void panel_restore(void) {
    clear_scenes();
    const volatile SceneData *src = paired(0);
    if (src && valid(src) && src->check >> 16 == crc(HW->record,80)) {
        for (unsigned j = 0; j < sizeof(*src); ++j)
            ((volatile u8 *)&BANK->data)[j] = ((const volatile u8 *)src)[j];
    }
    FN(HW->unpack,void,void)();
}
void panel_collect(volatile u8 *dest) {
    FN(HW->pack,void,volatile u8 *)(dest);
    if (dest == HW->record+80 && BANK->dirty == 1 && valid(&BANK->data)) {
        /* The compare loop immediately replaces its RAM shadow with
         * dest. Include a scene-only update even if all 80 bytes match. */
        HW->record[0] = dest[0] ^ 1;
    }
}
static int store(void) {
    volatile SceneData *v = &BANK->data;
    if (!valid(v)) return 0;
    volatile SceneData *dst = paired(1);
    if (!dst) return 0;
    for (unsigned j = 0; j < sizeof(*dst); ++j)
        if (((volatile u8 *)dst)[j] != 255) return 0;
    v->check = check(v) | ((u32)crc(HW->record,80) << 16);
    /* Commit the family marker last, even if both CRCs equal 0xffff.
     * Keep the native programming call and its
     * status clear inside the existing critical section. */
    for (unsigned offset = 4; offset <= sizeof(*dst); offset += 4) {
        unsigned j = offset == sizeof(*dst) ? 0 : offset;
        u32 word = 0;
        for (unsigned k = 0; k < 4; ++k) word |= (u32)((volatile u8 *)v)[j+k] << (8*k);
        if (word == 0xffffffffu) continue;
        FN(HW->status,void,unsigned)(0xd3);
        if (FN(HW->program,unsigned,unsigned,unsigned)((unsigned)dst+j,word) ||
            W((unsigned)dst+j) != word) return 0;
    }
    return valid(dst) && dst->check == v->check;
}
unsigned panel_finish(void) {
    if (BANK->data.family == HW->family) {
        int ok = store();
        if (!ok || BANK->dirty) BANK->status = ok ? SC_OK : SC_ERROR;
        BANK->dirty = !ok;
    }
    return FN(HW->finish,unsigned,void)();
}

static int row_ok(unsigned m, u8 v) {
    int n = (int8_t)v, lim = HW->first ? 18 : 24;
    if (m == TTL) return n >= -lim && n <= lim;
    if (m == MANUAL) return v <= max_power();
    return m == OFF && !v;
}
static int idle_scene(void) {
    /* The manual round retains a debounce timestamp after release. */
    unsigned phase = B(0x2005fcf4);
    return (phase == 0 || phase == 4 || phase == 5 || phase == 8)
        && !blocked() && S->network == network() && !(B(0x20000039) & 0x80);
}
static int scene(unsigned save) {
    if (!active() || !idle_scene() || S->slot >= 4) return SC_ERROR;
    if (!valid(&BANK->data)) {
        if (!save) return SC_EMPTY;
        clear_scenes();
        for (unsigned i = 0; i < sizeof(BANK->data.rows); ++i)
            ((volatile u8 *)BANK->data.rows)[i] = 255;
    }
    if (!save && BANK->dirty) return SC_ERROR;
    u8 fresh[5][2];
    volatile u8 (*row)[2] = BANK->data.rows[S->slot];
    unsigned changed_row = 0;
    for (unsigned i = HW->first; i < 5; ++i) {
        u8 m = save ? mode(i) : row[i][0];
        u8 val = !save ? row[i][1] : m == MANUAL ? HW->power[i] : m == TTL ? HW->fec[i] : 0;
        if (!save && i == HW->first && m == 255) return SC_EMPTY;
        if ((save && S->group[i].od) || !row_ok(m,val)) return SC_ERROR;
        fresh[i][0] = m;
        fresh[i][1] = val;
        if (m != row[i][0] || val != row[i][1]) changed_row = 1;
    }
    if (save && !changed_row && !BANK->dirty) return SC_OK;
    u32 status;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(status) :: "memory");
    if (!idle_scene()) {
        __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
        return SC_ERROR;
    }
    for (unsigned i = HW->first; i < 5; ++i) {
        u8 m = fresh[i][0], v = fresh[i][1];
        if (save) {
            row[i][0] = m;
            row[i][1] = v;
        } else {
            group_mode(i,m);
            if (m == MANUAL) HW->power[i] = v;
            else if (m == TTL) HW->fec[i] = v;
            S->group[i].jobs = S->group[i].od = 0;
        }
    }
    if (save) {
        BANK->data.family = HW->family;
        BANK->data.check = check(&BANK->data);
        BANK->dirty = 1;
    }
    changed();
    __asm__ volatile("msr primask,%0" :: "r"(status) : "memory");
    return save ? SC_WAIT : SC_RECALL;
}
#endif
