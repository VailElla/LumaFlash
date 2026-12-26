/**
 * @file app_main.c
 * @brief Godox X3 Pro 蓝牙协处理器主程序 (ESP-IDF v5.x + NimBLE 双角色架构)
 *
 * 硬件 4 线精准对接 X3 Pro STM32U599/5A9：
 *   - UART1 (115200 8N1) <-> X3 Pro USART2 (PA2 TX / PA3 RX)
 *   - GPIO_EN (高有效)    <-> X3 Pro PC3 (原版 BLE 电源使能)
 *   - GPIO_TRIG_OUT       <-> X3 Pro PA1 (EXTI1 上升沿硬件引闪触发)
 *
 * Peripheral 提供 0xFFF0 与 0xFEC0，后者校验一条完整的 U5 下行帧。
 * Central 保存至多 4 个灯具连接。Godox / Amaran 可走 Mesh Proxy 或 ADV，
 * 智云与斯丹德走 GATT，影器只走广播。协议编码与离线测试共用 bridge_dispatch.c。
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "bridge_dispatch.h"
#include "x3pro_bridge_proto.h"

static const char *TAG = "X3PRO_BLE_COPROC";

/* ========================================================================= */
/* 硬件引脚映射（按目标芯片自动匹配 ESP32-C3 / ESP32-S3，安全避开 Strapping 脚） */
/* ========================================================================= */

#if CONFIG_IDF_TARGET_ESP32C3
#define X3P_UART_PORT        UART_NUM_1
#define X3P_UART_TX_GPIO     GPIO_NUM_4   /* -> X3 Pro PA3 (USART2_RX) */
#define X3P_UART_RX_GPIO     GPIO_NUM_5   /* <- X3 Pro PA2 (USART2_TX) */
#define X3P_TRIG_OUT_GPIO    GPIO_NUM_6   /* -> X3 Pro PA1 (EXTI1 引闪脉冲) */
#define X3P_EN_SENSE_GPIO    GPIO_NUM_7   /* <- X3 Pro PC3 (可选使能状态监测) */
#else /* ESP32-S3 及其他默认配置 */
#define X3P_UART_PORT        UART_NUM_1
#define X3P_UART_TX_GPIO     GPIO_NUM_17  /* -> X3 Pro PA3 (USART2_RX) */
#define X3P_UART_RX_GPIO     GPIO_NUM_18  /* <- X3 Pro PA2 (USART2_TX) */
#define X3P_TRIG_OUT_GPIO    GPIO_NUM_19  /* -> X3 Pro PA1 (EXTI1 引闪脉冲) */
#define X3P_EN_SENSE_GPIO    GPIO_NUM_20  /* <- X3 Pro PC3 (可选使能状态监测) */
#endif

#define MAX_LIGHT_PEERS      4

/* ========================================================================= */
/* 蓝牙 UUID 定义                   */
/* ========================================================================= */

/* Godox引闪器原版 GATT Server (Peripheral) */
static const ble_uuid16_t k_uuid_svc_fff0 = BLE_UUID16_INIT(0xFFF0);
static const ble_uuid16_t k_uuid_chr_fff1 = BLE_UUID16_INIT(0xFFF1);
static const ble_uuid16_t k_uuid_chr_fff4 = BLE_UUID16_INIT(0xFFF4);
static const ble_uuid16_t k_uuid_svc_fec0 = BLE_UUID16_INIT(0xFEC0);
static const ble_uuid16_t k_uuid_chr_fec7 = BLE_UUID16_INIT(0xFEC7);
static const ble_uuid16_t k_uuid_chr_fec8 = BLE_UUID16_INIT(0xFEC8);

/* 常亮灯 GATT Client UUID (Central) */
static const ble_uuid16_t k_uuid_godox_proxy_svc = BLE_UUID16_INIT(0x1828);
static const ble_uuid16_t k_uuid_godox_proxy_in  = BLE_UUID16_INIT(0x2ADD);

static const ble_uuid16_t k_uuid_zhiyun_svc = BLE_UUID16_INIT(0xFEE9);
/* d44bc439-abfd-45a2-b575-925416129600 (little-endian 128-bit) */
static const ble_uuid128_t k_uuid_zhiyun_write = BLE_UUID128_INIT(
    0x00, 0x96, 0x12, 0x16, 0x54, 0x92, 0x75, 0xB5,
    0xA2, 0x45, 0xFD, 0xAB, 0x39, 0xC4, 0x4B, 0xD4
);

static const ble_uuid16_t k_uuid_sis_svc   = BLE_UUID16_INIT(0xA002);
static const ble_uuid16_t k_uuid_sis_write = BLE_UUID16_INIT(0xC304);

/* Nordic UART: 6E400001-B5A3-F393-E0A9-E50E24DCCA9E / 6E400002-... */
static const ble_uuid128_t k_uuid_nor_svc = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x01, 0x00, 0x40, 0x6E
);
static const ble_uuid128_t k_uuid_nor_write = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x02, 0x00, 0x40, 0x6E
);

/* ========================================================================= */
/* 全局状态与灯具连接池                                                       */
/* ========================================================================= */

typedef enum {
    PEER_BRAND_NONE        = 0,
    PEER_BRAND_GODOX_MESH  = X3P_BRAND_MASK_GODOX_MESH,
    PEER_BRAND_ZHIYUN_ZYBL = X3P_BRAND_MASK_ZHIYUN_ZYBL,
    PEER_BRAND_SIDANDE_SIS = X3P_BRAND_MASK_SIDANDE_SIS,
    PEER_BRAND_SIDANDE_NOR = X3P_BRAND_MASK_SIDANDE_NOR,
    PEER_BRAND_AMARAN      = X3P_BRAND_MASK_AMARAN_MESH
} peer_brand_t;

typedef struct {
    bool         in_use;
    bool         connected;
    peer_brand_t brand;
    bool         is_lcp;
    ble_addr_t   addr;
    uint16_t     conn_handle;
    uint16_t     svc_start_handle;
    uint16_t     svc_end_handle;
    uint16_t     write_val_handle;
    uint32_t     ready_epoch;
    char         name[20];
} light_peer_t;

/* Only the NimBLE task may touch s_peers. Publish complete, immutable
   snapshots for the dispatch task, including the disconnected state. */
static light_peer_t s_peers[MAX_LIGHT_PEERS];
static QueueHandle_t s_peer_routes[MAX_LIGHT_PEERS];

/* Peripheral 连接句柄与属性句柄 */
static uint8_t  s_own_addr_type = BLE_OWN_ADDR_PUBLIC;
static uint16_t s_app_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t s_fff4_val_handle = 0;
static uint16_t s_fec8_val_handle = 0;
static bool     s_fff4_notify_en = false;
static bool     s_fec8_notify_en = false;
static char     s_ble_name[10] = "GDBH-E32C";

/* UART arrival timestamps are captured before any slow BLE calls. */
static x3p_bridge_t s_bridge;
static uint32_t s_link_epoch, s_peer_epoch, s_app_epoch;
typedef struct {
    x3p_frame_t frame;
    uint32_t at_ms, link_epoch, peer_epoch, app_epoch;
} queued_frame_t;
static QueueHandle_t s_x3_evt_queue;

#define ADV_BRANDS 3
static const uint8_t k_adv_brands[ADV_BRANDS] = {
    X3P_BRAND_MASK_GODOX_MESH, X3P_BRAND_MASK_AMARAN_MESH, X3P_BRAND_MASK_INKEE_GC
};
typedef struct {
    uint32_t link_epoch, peer_epoch;
    uint8_t count;
    x3p_packet_t frames[4];
} adv_job_t;
static QueueHandle_t s_adv_queues[ADV_BRANDS];
static uint32_t s_proxy_epoch[ADV_BRANDS];

static uint32_t link_epoch(void) {
    return __atomic_load_n(&s_link_epoch, __ATOMIC_ACQUIRE);
}

static void set_app_link(uint16_t handle) {
    /* This peripheral receives FEC8 notifications. Losing it must not flush
       the X3 UART source or discard a queued restore for independent lamps. */
    s_app_conn_handle = handle;
    s_fff4_notify_en = false;
    s_fec8_notify_en = false;
    __atomic_add_fetch(&s_app_epoch, 1U, __ATOMIC_RELEASE);
}

static void publish_route(light_peer_t *peer) {
    uint32_t next = __atomic_load_n(&s_peer_epoch, __ATOMIC_RELAXED) + 1U;
    peer->ready_epoch = next;
    for (unsigned i = 0; i < ADV_BRANDS; ++i) {
        if (peer->brand == k_adv_brands[i]) {
            __atomic_store_n(&s_proxy_epoch[i], next, __ATOMIC_RELEASE);
        }
    }
    xQueueOverwrite(s_peer_routes[peer - s_peers], peer);
    __atomic_store_n(&s_peer_epoch, next, __ATOMIC_RELEASE);
}

/* 前向声明 */
static void start_peripheral_adv(void);
static void start_central_scan(void);
static int  gap_event_cb(struct ble_gap_event *event, void *arg);

/* ========================================================================= */
/* 硬件引脚驱动：PA1 引闪脉冲与 UART1 发送                                   */
/* ========================================================================= */

static void pulse_x3pro_trig_pa1(void) {
    /* 产生 ~2ms 上升沿脉冲驱动 X3 Pro PA1 (EXTI1) 立即触发 2.4GHz 引闪 */
    gpio_set_level(X3P_TRIG_OUT_GPIO, 1);
    esp_rom_delay_us(2000);
    gpio_set_level(X3P_TRIG_OUT_GPIO, 0);
}

static void uart_send_to_x3pro(const uint8_t *buf, size_t len) {
    if (buf && len > 0U) {
        uart_write_bytes(X3P_UART_PORT, (const char *)buf, len);
    }
}

static void notify_app_fec8(const uint8_t *data, size_t len, uint32_t epoch) {
    if (epoch != __atomic_load_n(&s_app_epoch, __ATOMIC_ACQUIRE) ||
        s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE || !s_fec8_notify_en || !data || len == 0U) {
        return;
    }
    struct os_mbuf *om = ble_hs_mbuf_from_flat(data, (uint16_t)len);
    if (om) {
        ble_gatts_notify_custom(s_app_conn_handle, s_fec8_val_handle, om);
    }
}

static void notify_app_fff4(const char *ascii_msg) {
    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE || !s_fff4_notify_en || !ascii_msg) {
        return;
    }
    struct os_mbuf *om = ble_hs_mbuf_from_flat(ascii_msg, (uint16_t)strlen(ascii_msg));
    if (om) {
        ble_gatts_notify_custom(s_app_conn_handle, s_fff4_val_handle, om);
    }
}

/* ========================================================================= */
/* Mesh (AD Type 0x2A) / INKEE (AD Type 0xFF) 突发广播                     */
/* ========================================================================= */

static void adv_bearer_burst(const uint8_t *adv_ad, size_t adv_len) {
    if (!adv_ad || adv_len == 0U || adv_len > 31U) {
        return;
    }
    /* 短暂停掉可连接广播，广播一个 AD 元素 60ms，然后立即恢复 Peripheral 广播 */
    ble_gap_adv_stop();

    if (ble_gap_adv_set_data(adv_ad, (int)adv_len) == 0) {
        struct ble_gap_adv_params adv_params;
        memset(&adv_params, 0, sizeof(adv_params));
        adv_params.conn_mode = BLE_GAP_CONN_MODE_NON;
        adv_params.disc_mode = BLE_GAP_DISC_MODE_NON;
        adv_params.itvl_min = BLE_GAP_ADV_FAST_INTERVAL1_MIN; /* ~20ms */
        adv_params.itvl_max = BLE_GAP_ADV_FAST_INTERVAL1_MIN;
        if (ble_gap_adv_start(s_own_addr_type, NULL, 60, &adv_params, gap_event_cb, NULL) == 0) {
            vTaskDelay(pdMS_TO_TICKS(65));
            ble_gap_adv_stop();
        }
    }

    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        start_peripheral_adv();
    }
}

/* An event for a previous Proxy session must not be replayed as an
   advertisement when the connection changes halfway through a batch. */
static bool adv_is_current(const adv_job_t *job, unsigned i) {
    return job->link_epoch == link_epoch() &&
           (k_adv_brands[i] == X3P_BRAND_MASK_INKEE_GC ||
            (int32_t)(job->peer_epoch - __atomic_load_n(&s_proxy_epoch[i], __ATOMIC_ACQUIRE)) >= 0);
}

/* A slow advertising burst must not hold up GATT writes, ACKs or the next
   restore edge. Keep only the newest pending command for each ADV brand. */
static void adv_task(void *param) {
    (void)param;
    adv_job_t job;
    while (true) {
        bool served = false;
        for (unsigned i = 0; i < ADV_BRANDS; ++i) {
            if (xQueueReceive(s_adv_queues[i], &job, 0) != pdTRUE) continue;
            served = true;
            for (unsigned j = 0; j < job.count && adv_is_current(&job, i); ++j) {
                if (uxQueueMessagesWaiting(s_adv_queues[i])) break;
                adv_bearer_burst(job.frames[j].bytes, job.frames[j].len);
            }
        }
        if (!served) vTaskDelay(pdMS_TO_TICKS(10));
    }
}

/* One accepted event per command. In-window copies may reach a newly ready
   connection, but must reuse the original Mesh sequence and never restart ADV. */
typedef struct {
    x3p_batch_t batch;
    uint32_t peer_epoch[MAX_LIGHT_PEERS];
    unsigned delivered;
    uint16_t zhiyun_cct;
} delivery_t;

static delivery_t s_delivery[2];  /* B8 and BA */
static struct { uint32_t epoch; uint16_t cct; } s_zy_state[MAX_LIGHT_PEERS];
static uint32_t s_dispatch_epoch;

static void send_batch(delivery_t *event, const queued_frame_t *src, bool first) {
    const x3p_batch_t *batch = &event->batch;
    unsigned via_proxy = 0;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        light_peer_t peer;
        if (xQueuePeek(s_peer_routes[i], &peer, 0) != pdTRUE || !peer.connected || !peer.write_val_handle ||
            (int32_t)(src->peer_epoch - peer.ready_epoch) < 0) continue;
        if ((event->delivered & (1U << i)) && event->peer_epoch[i] == peer.ready_epoch) continue;
        event->peer_epoch[i] = peer.ready_epoch;
        event->delivered |= 1U << i;
        uint16_t conn = peer.conn_handle, attr = peer.write_val_handle;
        unsigned brand = peer.brand;
        bool skip_cct = brand == PEER_BRAND_ZHIYUN_ZYBL && src->frame.cmd == X3P_CMD_EVENT_FLASH_PULSE &&
            event->zhiyun_cct && s_zy_state[i].epoch == peer.ready_epoch &&
            s_zy_state[i].cct == event->zhiyun_cct;
        bool sent = false, matched = false;
        for (unsigned j = 0; j < batch->count; ++j) {
            const x3p_packet_t *p = &batch->packets[j];
            if (p->brand != brand || p->transport == X3P_ADV) continue;
            if (brand == PEER_BRAND_SIDANDE_SIS && peer.is_lcp != (p->transport == X3P_GATT_LCP)) continue;
            matched = true;
            if (skip_cct) {  /* A nonzero pulse CCT is always encoded before brightness. */
                skip_cct = false;
                continue;
            }
            light_peer_t current;
            if (src->link_epoch != link_epoch() || xQueuePeek(s_peer_routes[i], &current, 0) != pdTRUE ||
                !current.connected || current.ready_epoch != peer.ready_epoch ||
                p->len + 3U > ble_att_mtu(conn)) {
                sent = false;
                break;
            }
            int rc = brand == PEER_BRAND_ZHIYUN_ZYBL
                ? ble_gattc_write_flat(conn, attr, p->bytes, p->len, NULL, NULL)
                : ble_gattc_write_no_rsp_flat(conn, attr, p->bytes, p->len);
            if (rc) {
                ESP_LOGW(TAG, "GATT write failed: %d", rc);
                sent = false;
                break;
            }
            sent = true;
        }
        if (brand == PEER_BRAND_ZHIYUN_ZYBL && matched) {
            s_zy_state[i].epoch = peer.ready_epoch;
            s_zy_state[i].cct = sent ? event->zhiyun_cct : 0;
        }
        if (sent) via_proxy |= brand;
    }
    if (!first) return;
    for (unsigned i = 0; i < ADV_BRANDS; ++i) {
        if (via_proxy & k_adv_brands[i]) continue;
        adv_job_t job = {.link_epoch = src->link_epoch, .peer_epoch = src->peer_epoch};
        if (!adv_is_current(&job, i)) continue;
        for (unsigned j = 0; j < batch->count; ++j) {
            const x3p_packet_t *p = &batch->packets[j];
            if (p->transport == X3P_ADV && p->brand == k_adv_brands[i] && job.count < 4U) {
                job.frames[job.count++] = *p;
            }
        }
        if (job.count) xQueueOverwrite(s_adv_queues[i], &job);
    }
}

static int route_uplink(const queued_frame_t *src) {
    if (src->link_epoch != link_epoch()) return X3P_INVALID;
    if (s_dispatch_epoch != src->link_epoch) {
        x3p_bridge_reset_link(&s_bridge);
        memset(s_delivery, 0, sizeof(s_delivery));
        memset(s_zy_state, 0, sizeof(s_zy_state));
        s_dispatch_epoch = src->link_epoch;
    }
    /* Cache a complete batch. CCT suppression is a per-connection decision. */
    s_bridge.zhiyun_cct = 0;
    x3p_batch_t batch = {0};
    int result = x3p_bridge_route(&s_bridge, &src->frame, src->at_ms, &batch);
    if (result == X3P_INVALID || src->frame.is_ack) return result;
    bool pulse = src->frame.cmd == X3P_CMD_EVENT_FLASH_PULSE;
    if (!pulse && src->frame.cmd != X3P_CMD_EVENT_TIMELINE_DRIVE) return result;
    delivery_t *event = &s_delivery[pulse ? 0 : 1];
    if (result == X3P_ACCEPTED) {
        event->batch = batch;
        event->delivered = 0;
        event->zhiyun_cct = s_bridge.zhiyun_cct;
    }
    if (event->batch.count) send_batch(event, src, result == X3P_ACCEPTED);
    return result;
}

/* ========================================================================= */
/* Peripheral GATT Server 回调 (0xFFF0 + 0xFEC0 控制通道)                 */
/* ========================================================================= */

static int gatt_svr_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                              struct ble_gatt_access_ctxt *ctxt, void *arg) {
    (void)conn_handle;
    (void)attr_handle;
    (void)arg;
    if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR) {
        return 0;
    }

    uint8_t rx[64];
    uint16_t rx_len = 0;
    int rc = ble_hs_mbuf_to_flat(ctxt->om, rx, sizeof(rx) - 1U, &rx_len);
    if (rc != 0 || rx_len == 0U) {
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }

    const ble_uuid_t *uuid = ctxt->chr->uuid;
    if (ble_uuid_cmp(uuid, &k_uuid_chr_fff1.u) == 0) {
        rx[rx_len] = '\0';
        const char *str = (const char *)rx;
        if (strstr(str, ",Test") != NULL) {
            ESP_LOGI(TAG, "App 0xFFF1 Test Fire -> 触发 PA1 硬件脉冲");
            pulse_x3pro_trig_pa1();
        } else if (strstr(str, ",Psub,") != NULL) {
            ESP_LOGI(TAG, "App 0xFFF1 密码认证通过 -> 回复 PWOK");
            notify_app_fff4("PWOK,250000000000");
        } else if (strstr(str, ",Sync") != NULL) {
            ESP_LOGD(TAG, "App 0xFFF1 Sync 收到");
        }
        return 0;
    }

    if (ble_uuid_cmp(uuid, &k_uuid_chr_fec7.u) == 0) {
        /* A write is one complete frame. Never forward a truncated frame,
           a second hidden frame, a bad CRC or an uplink event to the U5. */
        if (!x3p_valid_downlink(rx, rx_len)) {
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }
        uart_send_to_x3pro(rx, rx_len);
        return 0;
    }
    return 0;
}

static const struct ble_gatt_svc_def k_gatt_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_uuid_svc_fff0.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &k_uuid_chr_fff1.u,
                .access_cb = gatt_svr_access_cb,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP,
            },
            {
                .uuid = &k_uuid_chr_fff4.u,
                .access_cb = gatt_svr_access_cb,
                .val_handle = &s_fff4_val_handle,
                .flags = BLE_GATT_CHR_F_NOTIFY,
            },
            {0}
        }
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_uuid_svc_fec0.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &k_uuid_chr_fec7.u,
                .access_cb = gatt_svr_access_cb,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP,
            },
            {
                .uuid = &k_uuid_chr_fec8.u,
                .access_cb = gatt_svr_access_cb,
                .val_handle = &s_fec8_val_handle,
                .flags = BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_INDICATE,
            },
            {0}
        }
    },
    {0}
};

/* ========================================================================= */
/* Central GATT 特征发现与自动连接常亮灯                               */
/* ========================================================================= */

static light_peer_t *find_peer_by_conn(uint16_t conn_handle) {
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && s_peers[i].conn_handle == conn_handle) {
            return &s_peers[i];
        }
    }
    return NULL;
}

static int gatt_chr_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_chr *chr, void *arg) {
    (void)arg;
    light_peer_t *peer = find_peer_by_conn(conn_handle);
    if (!peer) return 0;
    if (error->status != 0 || !chr) {
        /* EDONE without a matching characteristic is an unusable connection.
           Free the slot via the normal disconnect path and resume scanning. */
        if (error->status != BLE_HS_EDONE || !peer->write_val_handle) {
            ble_gap_terminate(conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        }
        return 0;
    }
    const ble_uuid_t *target_uuid = NULL;
    if (peer->brand == PEER_BRAND_GODOX_MESH || peer->brand == PEER_BRAND_AMARAN) {
        target_uuid = &k_uuid_godox_proxy_in.u;
    } else if (peer->brand == PEER_BRAND_ZHIYUN_ZYBL) {
        target_uuid = &k_uuid_zhiyun_write.u;
    } else if (peer->brand == PEER_BRAND_SIDANDE_SIS) {
        target_uuid = &k_uuid_sis_write.u;
    } else if (peer->brand == PEER_BRAND_SIDANDE_NOR) {
        target_uuid = &k_uuid_nor_write.u;
    }
    if (target_uuid && ble_uuid_cmp(&chr->uuid.u, target_uuid) == 0) {
        peer->write_val_handle = chr->val_handle;
        publish_route(peer);
        ESP_LOGI(TAG, "灯具 [%s] 写句柄已就绪: handle=0x%04X", peer->name, chr->val_handle);
    }
    return 0;
}

static int gatt_svc_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_svc *service, void *arg) {
    (void)arg;
    light_peer_t *peer = find_peer_by_conn(conn_handle);
    if (!peer) {
        return 0;
    }
    if (error->status == 0 && service) {
        peer->svc_start_handle = service->start_handle;
        peer->svc_end_handle = service->end_handle;
    } else if (error->status == BLE_HS_EDONE && peer->svc_start_handle != 0) {
        if (ble_gattc_disc_all_chrs(conn_handle, peer->svc_start_handle, peer->svc_end_handle,
                                     gatt_chr_disc_cb, NULL) != 0) {
            ble_gap_terminate(conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        }
    } else {
        ble_gap_terminate(conn_handle, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

static void discover_service(light_peer_t *peer) {
    const ble_uuid_t *svc = NULL;
    switch (peer->brand) {
        case PEER_BRAND_GODOX_MESH:
        case PEER_BRAND_AMARAN: svc = &k_uuid_godox_proxy_svc.u; break;
        case PEER_BRAND_ZHIYUN_ZYBL: svc = &k_uuid_zhiyun_svc.u; break;
        case PEER_BRAND_SIDANDE_SIS: svc = &k_uuid_sis_svc.u; break;
        case PEER_BRAND_SIDANDE_NOR: svc = &k_uuid_nor_svc.u; break;
        default: break;
    }
    if (!svc || ble_gattc_disc_svc_by_uuid(peer->conn_handle, svc, gatt_svc_disc_cb, NULL) != 0) {
        ble_gap_terminate(peer->conn_handle, BLE_ERR_REM_USER_CONN_TERM);
    }
}

static int mtu_done(uint16_t conn, const struct ble_gatt_error *error, uint16_t mtu, void *arg) {
    (void)error;
    (void)mtu;
    (void)arg;
    light_peer_t *peer = find_peer_by_conn(conn);
    /* Small writes still work when negotiation is unavailable. send_batch
       checks the effective MTU before writing, allowing a Mesh ADV fallback. */
    if (peer && peer->connected) discover_service(peer);
    return 0;
}

static void try_connect_discovered_light(const struct ble_gap_disc_desc *disc) {
    struct ble_hs_adv_fields fields;
    if (ble_hs_adv_parse_fields(&fields, disc->data, disc->length_data) != 0) {
        return;
    }
    if (!fields.name || fields.name_len == 0) {
        return;
    }

    char name[20] = {0};
    size_t copy_len = (fields.name_len < sizeof(name) - 1U) ? fields.name_len : (sizeof(name) - 1U);
    memcpy(name, fields.name, copy_len);

    peer_brand_t brand = PEER_BRAND_NONE;
    bool is_lcp = false;
    if (strcmp(name, "GD_LED") == 0) {
        brand = PEER_BRAND_GODOX_MESH;
    } else if (strncmp(name, "amaran", 6) == 0 || strncmp(name, "Amaran", 6) == 0 ||
               strncmp(name, "Aputure", 7) == 0 || strncmp(name, "Pano", 4) == 0) {
        brand = PEER_BRAND_AMARAN;
    } else if (strncmp(name, "PL", 2) == 0) {
        brand = PEER_BRAND_ZHIYUN_ZYBL;
    } else if (strncmp(name, "SIS", 3) == 0) {
        brand = PEER_BRAND_SIDANDE_SIS;
        is_lcp = (copy_len >= 9U && strncmp(&name[3], "FS", 2) == 0 && strncmp(&name[6], "LCP", 3) == 0);
    } else if (strncmp(name, "Nor_Photo", 9) == 0) {
        brand = PEER_BRAND_SIDANDE_NOR;
    } else {
        return;
    }

    int free_slot = -1;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && memcmp(&s_peers[i].addr, &disc->addr, sizeof(ble_addr_t)) == 0) {
            return; /* 已在连接池中 */
        }
        if (!s_peers[i].in_use && free_slot < 0) {
            free_slot = i;
        }
    }
    if (free_slot < 0) {
        return;
    }

    ble_gap_disc_cancel();
    memset(&s_peers[free_slot], 0, sizeof(light_peer_t));
    s_peers[free_slot].in_use = true;
    s_peers[free_slot].brand = brand;
    s_peers[free_slot].is_lcp = is_lcp;
    s_peers[free_slot].addr = disc->addr;
    s_peers[free_slot].conn_handle = BLE_HS_CONN_HANDLE_NONE;
    memcpy(s_peers[free_slot].name, name, sizeof(name));

    ESP_LOGI(TAG, "发现灯具 [%s] (brand=%d), 发起 Central 连接...", name, (int)brand);
    if (ble_gap_connect(s_own_addr_type, &disc->addr, 5000, NULL, gap_event_cb, &s_peers[free_slot]) != 0) {
        s_peers[free_slot].in_use = false;
        start_central_scan();
    }
}

/* ========================================================================= */
/* GAP 事件处理（统一管理 Peripheral + Central 双角色）                       */
/* ========================================================================= */

static int gap_event_cb(struct ble_gap_event *event, void *arg) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            try_connect_discovered_light(&event->disc);
            return 0;

        case BLE_GAP_EVENT_CONNECT:
            if (arg != NULL) {
                /* Central 连接到常亮灯 */
                light_peer_t *peer = (light_peer_t *)arg;
                if (event->connect.status == 0) {
                    peer->connected = true;
                    peer->conn_handle = event->connect.conn_handle;
                    /* Mesh Proxy and some GATT writes exceed the default
                       ATT payload. Discover only after the MTU transaction. */
                    if (ble_gattc_exchange_mtu(peer->conn_handle, mtu_done, NULL) != 0) {
                        discover_service(peer);
                    }
                } else {
                    peer->in_use = false;
                }
                start_central_scan();
            } else {
                /* Peripheral: 手机 App / PC 网关连接上来 */
                if (event->connect.status == 0) {
                    set_app_link(event->connect.conn_handle);
                    ESP_LOGI(TAG, "上位机/Godox Flash App 已连接 (handle=%u)", s_app_conn_handle);
                } else {
                    start_peripheral_adv();
                }
            }
            return 0;

        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == s_app_conn_handle) {
                set_app_link(BLE_HS_CONN_HANDLE_NONE);
                ESP_LOGI(TAG, "上位机已断开，恢复 Peripheral 广播");
                start_peripheral_adv();
            } else {
                light_peer_t *peer = find_peer_by_conn(event->disconnect.conn.conn_handle);
                if (peer) {
                    ESP_LOGI(TAG, "灯具 [%s] 已断开，释放槽位", peer->name);
                    peer->connected = false;
                    peer->write_val_handle = 0;
                    publish_route(peer);  /* invalidate this brand before releasing its slot */
                    memset(peer, 0, sizeof(*peer));
                    start_central_scan();
                }
            }
            return 0;

        case BLE_GAP_EVENT_SUBSCRIBE:
            if (event->subscribe.attr_handle == s_fff4_val_handle) {
                s_fff4_notify_en = (event->subscribe.cur_notify != 0);
            } else if (event->subscribe.attr_handle == s_fec8_val_handle) {
                s_fec8_notify_en = (event->subscribe.cur_notify != 0 || event->subscribe.cur_indicate != 0);
            }
            return 0;

        default:
            return 0;
    }
}

static void start_peripheral_adv(void) {
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.name = (uint8_t *)s_ble_name;
    fields.name_len = (uint8_t)strlen(s_ble_name);
    fields.name_is_complete = 1;
    fields.uuids16 = (ble_uuid16_t[]) { BLE_UUID16_INIT(0xFFF0), BLE_UUID16_INIT(0xFEC0) };
    fields.num_uuids16 = 2;
    fields.uuids16_is_complete = 1;

    if (ble_gap_adv_set_fields(&fields) != 0) {
        return;
    }
    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &adv_params, gap_event_cb, NULL);
}

static void start_central_scan(void) {
    struct ble_gap_disc_params disc_params;
    memset(&disc_params, 0, sizeof(disc_params));
    disc_params.passive = 0;
    /* The scan runs indefinitely. Retain advertisements from a lamp that
       disappeared and came back with the same address. */
    disc_params.filter_duplicates = 0;
    disc_params.itvl = 0x0060;
    disc_params.window = 0x0030;
    ble_gap_disc(s_own_addr_type, BLE_HS_FOREVER, &disc_params, gap_event_cb, NULL);
}

static void ble_on_sync(void) {
    uint8_t addr_val[6] = {0};
    if (ble_hs_id_infer_auto(0, &s_own_addr_type) == 0 &&
        ble_hs_id_copy_addr(s_own_addr_type, addr_val, NULL) == 0) {
        snprintf(s_ble_name, sizeof(s_ble_name), "GDBH-%02X%02X", addr_val[1], addr_val[0]);
    }
    ble_svc_gap_device_name_set(s_ble_name);
    ESP_LOGI(TAG, "NimBLE 就绪, 蓝牙名: %s", s_ble_name);
    start_peripheral_adv();
    start_central_scan();
}

static void nimble_host_task(void *param) {
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

/* ========================================================================= */
/* UART1 接收任务 & 五品牌事件扇出任务                                       */
/* ========================================================================= */

/* Track the arrival of every possible header in the parser's bounded suffix.
   A corrupt outer frame can expose several different inner frame starts. */
#define RX_HISTORY (4U + X3P_PARSER_MAX_PAYLOAD)
typedef struct {
    x3p_uart_parser_t parser;
    uint32_t epoch, next;
    struct { uint32_t peers, app, ms; } history[RX_HISTORY];
} uart_input_t;

static void receive_byte(uart_input_t *rx, uint8_t byte, uint32_t at_ms) {
    uint32_t epoch = link_epoch();
    if (rx->epoch != epoch) {
        rx->epoch = epoch;
        x3p_uart_parser_init(&rx->parser, X3P_ROLE_COPROCESSOR);
    }
    rx->history[rx->next].peers = __atomic_load_n(&s_peer_epoch, __ATOMIC_ACQUIRE);
    rx->history[rx->next].app = __atomic_load_n(&s_app_epoch, __ATOMIC_ACQUIRE);
    rx->history[rx->next].ms = at_ms;
    rx->next = (rx->next + 1U) % RX_HISTORY;
    queued_frame_t item = {0};
    bool ready = x3p_uart_parser_feed_byte(&rx->parser, byte, &item.frame);
    for (; ready; ready = x3p_uart_parser_drain(&rx->parser, &item.frame)) {
        if (rx->epoch != link_epoch()) return;
        if (item.frame.cmd == X3P_CMD_MODULE_CTRL && item.frame.len == 1U &&
            (item.frame.payload[0] == 5U || item.frame.payload[0] == 6U)) {
            rx->epoch = __atomic_add_fetch(&s_link_epoch, 1, __ATOMIC_RELEASE);
        }
        unsigned size = item.frame.is_ack ? 2U : item.frame.len + 4U;
        unsigned end = rx->next + RX_HISTORY - rx->parser.pos;
        item.peer_epoch = rx->history[(end - size) % RX_HISTORY].peers;
        item.app_epoch = rx->history[(end - size) % RX_HISTORY].app;
        item.at_ms = rx->history[(end - 1U) % RX_HISTORY].ms;
        item.link_epoch = rx->epoch;
        if (xQueueSend(s_x3_evt_queue, &item, pdMS_TO_TICKS(10)) != pdTRUE) {
            ESP_LOGW(TAG, "UART event queue full");
        }
    }
}

static void uart_rx_task(void *param) {
    (void)param;
    uart_input_t rx = {0};
    x3p_uart_parser_init(&rx.parser, X3P_ROLE_COPROCESSOR);
    uint8_t byte;
    while (true) {
        if (uart_read_bytes(X3P_UART_PORT, &byte, 1, pdMS_TO_TICKS(10)) == 1) {
            receive_byte(&rx, byte, (uint32_t)(esp_timer_get_time() / 1000));
        }
    }
}

static void bridge_dispatch_task(void *param) {
    (void)param;
    uint8_t tx_buf[X3P_PARSER_MAX_PAYLOAD + 4U];
    queued_frame_t item;
    while (true) {
        if (xQueueReceive(s_x3_evt_queue, &item, portMAX_DELAY) != pdTRUE || item.link_epoch != link_epoch()) {
            continue;
        }
        x3p_frame_t frame = item.frame;
        if (route_uplink(&item) != X3P_ACCEPTED) continue;
        if (frame.is_ack) {
            size_t n = x3p_uart_encode_ack(frame.cmd, tx_buf, sizeof(tx_buf));
            notify_app_fec8(tx_buf, n, item.app_epoch);
            continue;
        }

        if (frame.cmd == X3P_CMD_MODULE_CTRL && frame.len == 1U) {
            if (frame.payload[0] == 0x06U) {
                /* X3 Pro 开机轮询查名 (F0 E1 01 06 04) -> 回复 0xC1 9B 名称 */
                size_t n = x3p_uart_encode_c1_name(s_ble_name, tx_buf, sizeof(tx_buf));
                uart_send_to_x3pro(tx_buf, n);
            } else if (frame.payload[0] == 0x05U) {
                /* X3 Pro 重置绑定 (F0 E1 01 05 E6) -> 回 2B 确认 F0 E1 */
                size_t n = x3p_uart_encode_ack(X3P_CMD_MODULE_CTRL, tx_buf, sizeof(tx_buf));
                uart_send_to_x3pro(tx_buf, n);
                if (s_app_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
                    ble_gap_terminate(s_app_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
                }
            }
            continue;
        }

        /* 先将完整扩展上报帧同步给手机/上位机 (0xFEC8 Notify) */
        size_t enc_n = x3p_uart_encode_frame(frame.cmd, frame.payload, frame.len, tx_buf, sizeof(tx_buf));
        if (enc_n > 0U) {
            notify_app_fec8(tx_buf, enc_n, item.app_epoch);
        }

    }
}

void app_main(void) {
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    }

    x3p_bridge_init(&s_bridge);

    /* 2. 初始化硬件 GPIO：TRIG_OUT (PA1) 与 EN_SENSE (PC3) */
    gpio_config_t out_cfg = {
        .pin_bit_mask = (1ULL << X3P_TRIG_OUT_GPIO),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&out_cfg);
    gpio_set_level(X3P_TRIG_OUT_GPIO, 0);

    gpio_config_t in_cfg = {
        .pin_bit_mask = (1ULL << X3P_EN_SENSE_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&in_cfg);

    /* 3. 初始化 UART1 (115200 8N1) 对接 X3 Pro USART2 (PA2/PA3) */
    uart_config_t uart_cfg = {
        .baud_rate = X3P_UART_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(X3P_UART_PORT, 512, 512, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(X3P_UART_PORT, &uart_cfg));
    ESP_ERROR_CHECK(uart_set_pin(X3P_UART_PORT, X3P_UART_TX_GPIO, X3P_UART_RX_GPIO, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));

    /* 4. 创建跨任务队列并初始化 NimBLE 双角色协议栈 */
    s_x3_evt_queue = xQueueCreate(16, sizeof(queued_frame_t));
    for (unsigned i = 0; i < MAX_LIGHT_PEERS; ++i) {
        s_peer_routes[i] = xQueueCreate(1, sizeof(light_peer_t));
        if (!s_peer_routes[i]) return;
    }
    for (unsigned i = 0; i < ADV_BRANDS; ++i) {
        s_adv_queues[i] = xQueueCreate(1, sizeof(adv_job_t));
        if (!s_adv_queues[i]) return;
    }
    if (!s_x3_evt_queue) return;
    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = ble_on_sync;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(k_gatt_svcs));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(k_gatt_svcs));

    xTaskCreate(uart_rx_task, "x3p_uart_rx", 3072, NULL, 12, NULL);
    xTaskCreate(bridge_dispatch_task, "x3p_dispatch", 6144, NULL, 10, NULL);
    xTaskCreate(adv_task, "x3p_adv", 3072, NULL, 9, NULL);
    nimble_port_freertos_init(nimble_host_task);

    ESP_LOGI(TAG, "X3 Pro 五品牌蓝牙协处理器启动完成 (UART1=%d bps)", X3P_UART_BAUD);
}
