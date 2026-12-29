#ifndef LUMAFLASH_MANUAL_DETENTS_H
#define LUMAFLASH_MANUAL_DETENTS_H

#include "manual_power.h"

/*
 * Return the next remote M attenuation. Use plain lvalues for dim, v, step
 * and limit; the board supplies its current floor and a lazy Boost check.
 * Keeping this in each native detent leaf preserves its register allocation
 * and existing firmware bank layout, with one shared behavior definition.
 */
#define LF_RETURN_MANUAL_DETENT(dim, v, step, limit, boost_enabled) do { \
    if ((step)!=1 && (step)!=3 && (step)!=10) return (v); \
    if ((v)==LF_OFF) return LF_OFF; \
    if ((v)==LF_BOOST) return (dim)?0:(v); \
    if ((v)>LF_LOWEST) return LF_OFF; \
    if ((v)>(limit)) return (dim)?(v):(limit); \
    if (!(dim) && !(v)) return (boost_enabled)?LF_BOOST:0; \
    if ((dim) && (v)==(limit)) return (v); \
    if ((step)==3) { \
        do { \
            (v)+=(dim)?1:-1; \
        } while ((v) && (v)<(limit) && (v)%10 && (v)%10!=3 && (v)%10!=7); \
    } else if (dim) { \
        (v)+=(step); \
        if ((v)>(limit)) (v)=(limit); \
    } else (v)=(step)>(v)?0:(v)-(step); \
    return (v); \
} while (0)
#endif
