/* Cleared with the volatile panel prefix on boot and factory reset. */
struct ContinuousSlot {
    u16 hue;
    u8 dim, power, mode, cct, sat, pending;
};
struct Continuous {
    struct ContinuousSlot slots[4];
    u8 enabled, slot, bound, seq, next, written, crc;
};
