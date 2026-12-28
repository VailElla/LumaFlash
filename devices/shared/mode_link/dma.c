/* Fold six copies of the channel selector. The interrupt must sample ISR
 * again after each callback. A callback can even change the handle/channel.
 * Offsets and the half-transfer state belong to two different HAL ABIs.
 */
typedef unsigned u32;
typedef volatile u32 *Register;
typedef void (*Handler)(void *);
#define DMA ((Register)0x40020000u)
#ifdef LINK_F0
enum { LOCK = 32, COMPLETE = 40, HALF_STATE = 17 };
#else
enum { LOCK = 36, COMPLETE = 44, HALF_STATE = 5 };
#endif

static u32 flag(Register ch, u32 mask) {
    unsigned offset = 8;
    while (offset < 128 && ch != (Register)(0x40020000u + offset)) {
        offset += 20;
        mask <<= 4;
    }
    return mask;
}

void interrupt(void *handle) {
    volatile unsigned char *h = handle;
    Register error = (Register)(h + 56);
    for (unsigned bit = 8; bit >= 2; bit >>= 1) {
        u32 pending = DMA[0];
        Register channel = *(Register volatile *)h;
        if (!(pending & flag(channel, bit)) || !(*channel & bit)) continue;
        if (bit == 8 || !(*channel & 32)) *channel &= ~bit;
        DMA[1] = flag(*(Register volatile *)h, bit);
        if (bit != 4) {
            *error |= bit == 8;
            h[LOCK + 1] = bit == 8 ? 4 : 1;
            h[LOCK] = 0;
        } else h[LOCK + 1] = HALF_STATE;
        Handler fn = *(Handler volatile *)(h + COMPLETE + (bit == 2 ? 0 : bit));
        if (fn) fn(handle);
    }
}
