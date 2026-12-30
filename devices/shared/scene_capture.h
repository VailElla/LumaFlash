/* Only for capturing live lighting rows. Stored scenes are always
 * validated as written, including inactive rows and cached fields. */
#pragma once
#include <stdint.h>

static inline uint8_t lf_scene_power(uint8_t value, int manual, int allowed,
                                     uint8_t fallback) {
    /* A TTL or OFF row may remember a manual value from before LOW or
     * overdrive was disabled. Never clamp a live manual request here. */
    return !manual && !allowed ? fallback : value;
}

static inline uint8_t lf_scene_lamp(uint8_t value, int enabled) {
    /* The high bit enables the lamp. OFF can have no remembered level. */
    return !enabled && value < 10 ? 10 : value;
}

static inline uint8_t lf_scene_zoom(uint8_t mm, uint8_t automatic,
                                    int valid_stop, uint8_t fallback) {
    /* In AUTO the camera owns this byte. Keep usable manual stops. */
    return automatic == 1 && !valid_stop ? fallback : mm;
}

static inline uint8_t lf_scene_mode(uint8_t mode, uint8_t flags,
                                    unsigned index, unsigned ttl_count) {
    /* Reducing the TTL limit can leave the old mode on a disabled row.
     * Keep it disabled. Never convert an armed TTL row to manual. */
    return mode == 1 && !(flags & 0x40) && index >= ttl_count ? 0 : mode;
}
