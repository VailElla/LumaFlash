/* Native group lists keep their own row arrays. Share only the final
 * addressed meter values with the validated shutter transaction. */
struct compact_reading {
    uint8_t value[5], fec[5], channel, id, protocol, sync;
};
struct compact_meter {
    struct compact_reading draft, last;
};
#define CM ((volatile struct compact_meter *)(K_IT30 ? 0x2001fe00u : 0x1000fd80u))
_Static_assert(sizeof(*CM) <= 32, "compact meter overflow");
