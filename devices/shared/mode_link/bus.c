/* The two 350-C boot callers select HSI, unity bus dividers, zero
 * additional latency, and LSI as the RTC source. The lookup and SysTick
 * configuration calls stay board-native. All MMIO is volatile. */
typedef unsigned u32;
static inline volatile u32 *controller(void) {
    volatile u32 *base = (volatile u32 *)0x40021000u;
    __asm__("" : "+r"(base));
    return base;
}
#define RCC controller()
#define PWR (*(volatile u32 *)0x40007000u)
#define FLASH (*(volatile u32 *)0x40022000u)
#define TICK (*(volatile u32 *)0x2000abc0u)
#define SPEED (*(volatile u32 *)0x2000abe0u)
#define POLL(expr, limit) do { u32 start = TICK; while (!(expr)) \
    if (TICK - start > (limit)) return 3; } while (0)

unsigned peripheral(void) {
    (void)RCC[0];
    RCC[14] |= 1u << 28;
    PWR |= 1u << 8;
    POLL(PWR & (1u << 8), 100);
    if ((RCC[20] & 0x30000u) != 0x20000u) {
        u32 keep = RCC[20] & ~0x30000u;
        RCC[20] |= 1u << 19;
        RCC[20] &= ~(1u << 19);
        RCC[20] = keep;
        if (keep & (1u << 9)) POLL(RCC[20] & (1u << 9), 5000);
        RCC[0] &= ~0x300000u;
        RCC[20] = (RCC[20] & ~0x30000u) | 0x20000u;
    }
    return 0;
}

unsigned bus(void) {
    (void)FLASH;
    RCC[3] &= ~0xf0u;
    if (!(RCC[0] & 4)) return 1;
    RCC[3] = (RCC[3] & ~3u) | 1;
    POLL((RCC[3] & 12) == 4, 5000);
    (void)FLASH;
    FLASH &= ~1u;
    if (FLASH & 1u) return 1;
    RCC[3] &= ~0x700u;
    RCC[3] &= ~0x3800u;
    u32 hz = ((u32 (*)(void))0x0800abb1u)();
    SPEED = hz >> ((const unsigned char *)0x0800aba0u)[(RCC[3] >> 4) & 15];
    ((void (*)(u32))0x0800ab91u)(0);
    return 0;
}
