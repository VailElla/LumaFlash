/* Four 16-position banks. Each row is seven bits: 0..100 manual,
 * 101..119 compensation in thirds, or 127 disabled. Retain the group
 * window and require a match before applying any field. */
struct Bank { u32 marker; u8 rows[56], flags, generation; u16 crc; };
_Static_assert(sizeof(struct Bank) == 64, "preset record");
#define MARKER 0x31585072u
static u16 checksum(const struct Bank *p) {
    u16 crc = 0xffff;
    for (u8 i = 4; i < 62; ++i) {
        crc ^= ((const u8 *)p)[i];
        for (u8 j = 0; j < 8; ++j) crc = crc>>1 ^ ((crc&1) ? 0xa001 : 0);
    }
    return crc;
}
static u8 valid(const struct Bank *p) {
    return p->marker == MARKER && p->crc == checksum(p);
}
#ifdef XPRO_P
#include "journal.h"
#else
#define FIRST ((const struct Bank *)0x08080080u)
static const struct Bank *current(void) {
    u8 left = valid(FIRST), right = valid(FIRST+1);
    if (left && (!right || (u8)(FIRST->generation-FIRST[1].generation) < 128)) return FIRST;
    return right ? FIRST+1 : 0;
}
static u8 put(const struct Board *b, u8 addr, u8 n) {
    Bytes data = (Bytes)0x08080000u;
    if (data[addr] != n) b->write(addr,n);
    return data[addr] == n;
}
static void erase_banks(const struct Board *b) {
    if (valid(FIRST)) put(b,128,0);
    if (valid(FIRST+1)) put(b,192,0);
}
static u8 commit(const struct Board *b, const struct Bank *old, const struct Bank *p) {
    u8 pos = old == FIRST ? 192 : 128;
    if (!put(b,pos,0)) return 0;
    for (u8 i = 1; i < 64; ++i)
        if (!put(b,pos+i,((const u8 *)p)[i])) return 0;
    return put(b,pos,MARKER&255);
}
#endif

static u8 fec(const struct Board *b, u8 n) {
#ifdef XPRO_C
    u8 x = n < 110 ? 110-n : n-110;
    u8 full = 0;
    (void)b;
    while (x >= 3) { x -= 3; full += 8; }
    x = full + (x == 1 ? 3 : x == 2 ? 5 : 0);
    return n < 110 ? -x : x;
#else
    (void)b;
    return (n-110)*2;
#endif
}

static u8 bank(const struct Board *b, u8 save) {
    u8 slot = S->slot, wide = b->prefs[5];
    if (slot >= 4 || wide > 1 || b->prefs[7] || (*b->multi & 3) == 2) return 0;
    struct Bank temp;
    const struct Bank *old = current();
    u8 bit = 1<<slot, width = bit<<4, row[16];
    if (!save && (!old || !(old->flags & bit) || !!(old->flags & width) != wide)) return 0;
    for (u8 i = 0; i < sizeof(temp); ++i) ((u8 *)&temp)[i] = old ? ((const u8 *)old)[i] : 0;
    u8 *data = temp.rows + 14*slot;
    Bytes live = b->prefs - 64;
    u8 step = b->prefs[2];
    u8 max = (*b->flags & b->mask & 2) ? 100 : (step <= 5 && (step & 1)) ? 80 : 70;
    u8 flags = (temp.flags & ~width) | bit | (wide ? width : 0);
    u8 changed = flags != temp.flags;
    for (u8 i = 0; i < 16; ++i) {
        u8 j = (i*7)>>3, shift = (i*7)&7;
        u16 pair = data[j];
        if (shift > 1) pair |= (u16)data[j+1]<<8;
        u8 v = (pair>>shift)&127;
        if (save) {
            u8 mode = live[i], n;
            if (!wide && (i < 10 || i > 14)) mode = 2;
            if (mode == 2) n = 127;
            else if (mode == 1 && live[16+i] <= max) n = live[16+i];
            else if (mode == 0 && i >= 10 && i <= 14) {
                for (n = 101; n < 120 && fec(b,n) != live[48+i]; ++n) { }
                if (n == 120) return 0;
            } else return 0;
            changed |= n != v;
            pair ^= (u16)(n^v)<<shift;
            data[j] = pair;
            if (shift > 1) data[j+1] = pair>>8;
        } else {
            if (v > max && v != 127 && !(v >= 101 && v <= 119 && i >= 10 && i <= 14)) return 0;
            row[i] = v;
        }
    }
    if (!ready(b)) return 0;
    if (save) {
        if (!changed) return 1;
        temp.flags = flags;
        temp.marker = MARKER;
        temp.generation++;
        temp.crc = checksum(&temp);
        return commit(b,old,&temp);
    }
    u32 irq;
    __asm__ volatile("mrs %0,primask\n\tcpsid i" : "=r"(irq) :: "memory");
    for (u8 i = 0; i < 16; ++i) {
        if (!wide && (i < 10 || i > 14)) continue;
        u8 v = row[i];
        live[i] = v == 127 ? 2 : v < 101;
        if (v < 101) live[16+i] = v;
        else if (v < 120) live[48+i] = fec(b,v);
        b->cache[i-16] = b->cache[i] = 253;
    }
    *b->timer = 1;
    /* Invalidate metering history belonging to the previous group table. */
    *(volatile u32 *)b->flags = *b->flags;
    __asm__ volatile("msr primask,%0" :: "r"(irq) : "memory");
    return 1;
}
