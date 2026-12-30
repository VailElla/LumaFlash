/* HAL_TIM_IRQHandler. The checked 350 profiles have empty callbacks
 * for all four CC channels. Preserve each SR/DIER/CCMR access and
 * channel marker, in order, including simultaneous and disabled flags. */
typedef volatile unsigned *Registers;
void interrupt(Registers *handle) {
#ifdef LINK_F0
    volatile unsigned char *channel = (volatile unsigned char *)handle + 24;
#else
    volatile unsigned char *channel = (volatile unsigned char *)handle + 20;
#endif
    unsigned bit;
    for (bit = 2; bit <= 16; bit <<= 1) {
        Registers timer = *handle;
        if ((timer[4] & bit) && (timer[3] & bit)) {
            timer[4] = ~bit;
            *channel = bit >> 1;
            (void)(*handle)[bit >= 8 ? 7 : 6];
            *channel = 0;
        }
    }
#ifdef LINK_F0
    unsigned flags = 0x20408001;
#else
    unsigned flags = 0x4001;
#endif
    do {
        Registers timer = *handle;
        bit = flags & 255;
        if ((timer[4] & bit) && (timer[3] & bit)) timer[4] = ~bit;
        flags >>= 8;
    } while (flags);
}
