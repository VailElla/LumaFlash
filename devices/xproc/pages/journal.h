/* XPro-P has sixteen 120-byte records. Its startup scans backwards for
 * settings type 0x5c and compacts on every restart. Keep a different type
 * in an independent slot, monitor both erase sites and restore settings
 * first. Do not move the erase boundary or use any other sector. */
#define INDEX (*(volatile u8 *)0x200001c4u)
#define CACHE ((struct Bank *)0x20001d00u)
#define RECORD(i) ((const struct Bank *)(0x0801e000u+120u*(i)))
#define ERASE ((void (*)(void))0x08007221u)
#define NATIVE_SAVE ((void (*)(u32))0x0800b8a5u)
#define OPEN ((void (*)(void))0x08007df1u)
#define LOCK ((void (*)(void))0x08007d61u)
#define PROGRAM ((u32 (*)(u32,u32,u32,u32))0x08007d75u)

static const struct Bank *current(void) {
    for (u8 i = 16; i; --i) if (valid(RECORD(i-1))) return RECORD(i-1);
    return 0;
}
static u8 append(const struct Bank *p) {
    if (INDEX >= 15) return 0;
    const struct Bank *dst = RECORD(++INDEX);
    for (u8 i = 0; i < sizeof(*p); ++i)
        if (((Bytes)dst)[i] != 255) return 0;
    OPEN();
    /* Reserve even a failed slot and write its type word last. */
    for (u8 i = 4; ; i = (i+4)&63) {
        u32 value = *(const u32 *)((const u8 *)p+i);
        u32 address = (u32)dst+i;
        if (PROGRAM(2,address,value,0) || *(volatile u32 *)address != value) {
            LOCK();
            return 0;
        }
        if (!i) break;
    }
    LOCK();
    return 1;
}
void preserve_page(void) {
    const struct Bank *p = current();
    for (u8 i = 0; i < sizeof(*p); ++i)
        ((Bytes)CACHE)[i] = p ? ((Bytes)p)[i] : 0;
    ERASE();
}
void save_page(u32 index) {
    NATIVE_SAVE(index);
    if (!index && valid(CACHE) && CACHE->flags) append(CACHE);
    CACHE->marker = 0;
}
static u8 commit(const struct Board *b, const struct Bank *old, const struct Bank *p) {
    (void)b;
    (void)old;
    if (INDEX >= 15) {
        ERASE();
        INDEX = 0;
        NATIVE_SAVE(0);
        if (*(Bytes)RECORD(0) != 0x5c) return 0;
    }
    return append(p);
}
static void erase_banks(const struct Board *b) {
    const struct Bank *old = current();
    if (old && old->flags) {
        struct Bank temp;
        for (u8 i = 0; i < sizeof(temp); ++i) ((u8 *)&temp)[i] = 0;
        temp.marker = MARKER;
        temp.crc = checksum(&temp);
        commit(b,old,&temp);
    }
}
