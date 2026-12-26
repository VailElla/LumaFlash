/* Shared by the ESP-IDF application and the host C99 loopback. */
#ifndef X3P_BRIDGE_DISPATCH_H
#define X3P_BRIDGE_DISPATCH_H

#include "brand_ble_encoders.h"
#include "x3pro_bridge_proto.h"

enum { X3P_GATT, X3P_PROXY, X3P_ADV, X3P_GATT_LCP };

typedef struct {
    uint8_t brand;      /* one X3P_BRAND_MASK_* bit */
    uint8_t transport;
    uint8_t len;
    uint8_t bytes[31];  /* longest output is a complete advertising element */
} x3p_packet_t;

/* Two Mesh bearers per fragment, both SIS variants for mixed fleets. */
#define X3P_MAX_PACKETS (2 * 4 + 2 + 2 + 6 + 2 + 3)
typedef struct {
    uint8_t count;
    x3p_packet_t packets[X3P_MAX_PACKETS];
} x3p_batch_t;

typedef struct {
    godox_mesh_ctx_t godox;
    godox_mesh_ctx_t amaran;
    uint32_t godox_seq, amaran_seq;
    uint16_t zhiyun_seq, zhiyun_cct;
    uint8_t inkee_seq;
    bool godox_v3_flash;
    x3p_recent_t recent[5]; /* B8, B9, BA, BB, BC */
} x3p_bridge_t;

/* Initialize once at boot. A link change invalidates partial/observed state,
   never the network sequence numbers. Override demo mesh contexts before use. */
X3P_API void x3p_bridge_init(x3p_bridge_t *bridge);
X3P_API void x3p_bridge_reset_link(x3p_bridge_t *bridge);
X3P_API int x3p_bridge_route(x3p_bridge_t *bridge, const x3p_frame_t *frame,
                             uint32_t arrival_ms, x3p_batch_t *out);

#endif
