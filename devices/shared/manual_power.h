/* Relative manual requests, in tenths of a stop below 1/1. A smaller
 * number is brighter. The caller owns group mode, enable and validity.
 * Retirements and malformed bytes must never become firing values. */
#ifndef LF_MANUAL_POWER_H
#define LF_MANUAL_POWER_H

enum { LF_LOWEST = 130, LF_BOOST = 254, LF_OFF = 255 };

static inline unsigned lf_manual(unsigned code, unsigned floor, int overdrive) {
    if (code == LF_BOOST) return overdrive ? LF_BOOST : 0;
    if (code > LF_LOWEST) return LF_OFF;
    return code > floor ? floor : code;
}

static inline int lf_in_range(unsigned code, unsigned floor, int overdrive) {
    return code != LF_OFF && code == lf_manual(code, floor, overdrive);
}

#endif
