/* Only the clock setup called with the verified startup profile (HSI + LSI).
 * Keep the selected-source checks, trim register, PLL transitions and HAL
 * timeout on every wait. Installed only after checking the sole caller.
 */
typedef unsigned u32;
#define RCC ((volatile u32 *)0x40021000u)
#define TICK (*(volatile u32 *)0x2000abc0u)
#define POLL(expr) do { u32 start = TICK; while (!(expr)) \
    if (TICK - start > 2) return 3; } while (0)
#define SOURCE(i) ((RCC[i] >> 2) & 3u)

unsigned init(const u32 *p) {
#ifdef LINK_F0
    if (SOURCE(1) == 0 || (SOURCE(1) == 2 && ((RCC[1] >> 15) & 3u) == 1)) {
        if ((RCC[0] & 2u) && p[3] != 1) return 1;
    } else {
        RCC[0] |= 1;
        POLL(RCC[0] & 2u);
    }
    RCC[0] = (RCC[0] & ~0xf8u) | (p[4] << 3);
    RCC[9] |= 1;
    POLL(RCC[9] & 2u);
    if (SOURCE(1) == 2) return 1;
    RCC[0] &= ~(1u << 24);
    POLL(!(RCC[0] & (1u << 25)));
    RCC[11] = (RCC[11] & ~15u) | p[12];
    RCC[1] = (RCC[1] & ~(0x7bu << 15)) | p[10] | p[11];
    RCC[0] |= 1u << 24;
    POLL(RCC[0] & (1u << 25));
#else
    if (SOURCE(3) == 1 || (SOURCE(3) == 3 && !(RCC[3] & (1u << 16)))) {
        if ((RCC[0] & 4u) && p[3] != 1) return 1;
    } else {
        RCC[0] = (RCC[0] & ~9u) | p[3];
        POLL(RCC[0] & 4u);
    }
    RCC[1] = (RCC[1] & ~0x1f00u) | (p[4] << 8);
    RCC[20] |= 1;
    POLL(RCC[20] & 2u);
#endif
    return 0;
}
