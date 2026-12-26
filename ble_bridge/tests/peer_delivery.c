/* Exercise the real NimBLE callbacks and dispatch path with single-slot
   FreeRTOS mailboxes. No BLE stack or physical UART is opened. */
#include <assert.h>
#include "app_main.c"

typedef struct {
    size_t size;
    bool full;
    union { light_peer_t peer; adv_job_t job; } value;
} mailbox_t;

static mailbox_t routes[MAX_LIGHT_PEERS], adv[ADV_BRANDS];
static unsigned writes, disconnects, mtu = 64;
static bool reconnect_on_write;
static queued_frame_t received[8];
static unsigned queued;

BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t wait) {
    assert(q == s_x3_evt_queue && wait == pdMS_TO_TICKS(10) && queued < 8);
    received[queued++] = *(const queued_frame_t *)item;
    return pdTRUE;
}

BaseType_t xQueueOverwrite(QueueHandle_t q, const void *item) {
    mailbox_t *box = q;
    assert(box->size <= sizeof(box->value));
    memcpy(&box->value, item, box->size);
    box->full = true;
    return pdTRUE;
}

BaseType_t xQueuePeek(QueueHandle_t q, void *item, TickType_t wait) {
    mailbox_t *box = q;
    assert(!wait);
    if (!box->full) return 0;
    memcpy(item, &box->value, box->size);
    return pdTRUE;
}

uint16_t ble_att_mtu(uint16_t ch) {
    assert(ch == 42);
    return mtu;
}

int ble_gap_terminate(uint16_t ch, uint8_t reason) {
    assert(ch == 42 && reason == BLE_ERR_REM_USER_CONN_TERM);
    disconnects++;
    return 0;
}

int ble_uuid_cmp(const ble_uuid_t *a, const ble_uuid_t *b) {
    return a->type == 16 && b->type == 16 &&
           ((const ble_uuid16_t *)a)->value == ((const ble_uuid16_t *)b)->value ? 0 : -1;
}

int ble_gattc_write_no_rsp_flat(uint16_t ch, uint16_t attr, const void *data, uint16_t len) {
    assert(ch == 42 && attr == 81 && data && len && len + 3U <= mtu);
    writes++;
    if (reconnect_on_write) {
        /* Same numeric connection and attribute handles, new session. */
        s_peers[0].connected = false;
        publish_route(&s_peers[0]);
        s_peers[0].connected = true;
        publish_route(&s_peers[0]);
    }
    return 0;
}

int ble_gattc_write_flat(uint16_t ch, uint16_t attr, const void *data, uint16_t len, void *cb, void *arg) {
    (void)cb;
    (void)arg;
    return ble_gattc_write_no_rsp_flat(ch, attr, data, len);
}

int main(void) {
    for (unsigned i = 0; i < MAX_LIGHT_PEERS; ++i) {
        routes[i].size = sizeof(light_peer_t);
        s_peer_routes[i] = &routes[i];
    }
    for (unsigned i = 0; i < ADV_BRANDS; ++i) {
        adv[i].size = sizeof(adv_job_t);
        s_adv_queues[i] = &adv[i];
    }
    light_peer_t *p = &s_peers[0];
    *p = (light_peer_t){.in_use = true, .connected = true, .brand = PEER_BRAND_GODOX_MESH, .conn_handle = 42};
    struct ble_gatt_error done = {.status = BLE_HS_EDONE}, ok = {.status = 0};
    gatt_chr_disc_cb(42, &done, NULL, NULL);
    assert(disconnects == 1);
    struct ble_gatt_chr chr = {.val_handle = 81, .uuid = {.u16 = k_uuid_godox_proxy_in}};
    s_peer_epoch = UINT32_MAX - 1U;  /* reconnect below crosses the counter wrap */
    gatt_chr_disc_cb(42, &ok, &chr, NULL);
    gatt_chr_disc_cb(42, &done, NULL, NULL);
    assert(disconnects == 1 && p->write_val_handle == 81);

    x3p_bridge_init(&s_bridge);
    queued_frame_t item = {.peer_epoch = p->ready_epoch, .frame = {
        .cmd = 0xb8, .len = 9, .payload = {9, 1, PEER_BRAND_GODOX_MESH, 10, 100, 56, 12, 0, 1}}};
    assert(route_uplink(&item) == X3P_ACCEPTED);
    unsigned fragments = s_delivery[0].batch.count / 2;
    assert(fragments > 1);
    assert(writes == fragments && !adv[0].full);
    /* An unrelated disconnect, even at epoch wrap, must not re-fire F7. */
    s_peers[1].brand = PEER_BRAND_SIDANDE_SIS;
    publish_route(&s_peers[1]);
    item.peer_epoch = s_peer_epoch;
    item.at_ms = 1;
    assert(route_uplink(&item) == X3P_DUPLICATE);
    assert(writes == fragments && !adv[0].full && s_bridge.godox_seq == 0x100U + fragments);
    set_app_link(123);
    set_app_link(BLE_HS_CONN_HANDLE_NONE);
    assert(s_app_epoch != item.app_epoch && link_epoch() == item.link_epoch);
    assert(route_uplink(&item) == X3P_DUPLICATE && writes == fragments);
    mtu = 23;
    item.at_ms = 20;
    assert(route_uplink(&item) == X3P_ACCEPTED);
    assert(writes == fragments && adv[0].full);
    adv_job_t pending = adv[0].value.job;
    assert(pending.count == fragments && adv_is_current(&pending, 0));

    mtu = 64;
    adv[0].full = false;
    reconnect_on_write = true;
    item.at_ms = 40;
    assert(route_uplink(&item) == X3P_ACCEPTED);
    assert(writes == fragments + 1 && !adv[0].full && !adv_is_current(&pending, 0));
    reconnect_on_write = false;
    assert(route_uplink(&item) == X3P_DUPLICATE);
    assert(writes == fragments + 1 && !adv[0].full);
    item.peer_epoch = p->ready_epoch;
    assert(route_uplink(&item) == X3P_DUPLICATE);
    assert(writes == 2 * fragments + 1 && !adv[0].full);
    assert(s_bridge.godox_seq == 0x100U + 3U * fragments);
    s_link_epoch++;
    assert(route_uplink(&item) == X3P_INVALID);
    assert(writes == 2 * fragments + 1 && !adv[0].full);

    /* CRC recovery exposes ACK and the 13-byte restore without another byte.
       Reuse the same physical handle between the header and the CRC. */
    uart_input_t rx = {0};
    uint8_t stream[18] = {0xf0, 0xba, 14, 0xf0, 0xb6};
    uint8_t restore[] = {9, 0, PEER_BRAND_ZHIYUN_ZYBL, 10, 25, 56, 12, 0, 1};
    assert(x3p_uart_encode_frame(0xb8, restore, 9, stream + 5, 13) == 13);
    assert(x3p_crc8_maxim(stream, 17) != stream[17]);
    p->brand = PEER_BRAND_ZHIYUN_ZYBL;
    publish_route(p);
    uint32_t old = p->ready_epoch;
    for (unsigned i = 0; i < sizeof(stream); ++i) {
        if (i == 6) publish_route(p);
        receive_byte(&rx, stream[i], 100 + i);
    }
    assert(queued == 2 && received[0].frame.is_ack && received[0].at_ms == 104);
    assert(received[1].frame.cmd == 0xb8 && received[1].peer_epoch == old && received[1].at_ms == 117);
    unsigned before = writes;
    assert(route_uplink(&received[1]) == X3P_ACCEPTED && writes == before);
    item = received[1];
    item.peer_epoch = p->ready_epoch;
    assert(route_uplink(&item) == X3P_DUPLICATE && writes == before + 2);
    publish_route(&s_peers[1]);
    item.peer_epoch = s_peer_epoch;
    item.at_ms++;
    assert(route_uplink(&item) == X3P_DUPLICATE && writes == before + 2);
    item.at_ms += 20;
    assert(route_uplink(&item) == X3P_ACCEPTED && writes == before + 3);
    s_link_epoch++;
    item.link_epoch = s_link_epoch;
    assert(route_uplink(&item) == X3P_ACCEPTED && writes == before + 5);

    /* A full 64-byte run of identical BA crosses the header history wrap. */
    uint8_t step[16], payload[12] = {0, PEER_BRAND_ZHIYUN_ZYBL, 10, 1, 40, 32};
    assert(x3p_uart_encode_frame(0xba, payload, 12, step, sizeof(step)) == sizeof(step));
    for (unsigned i = 0; i < 64; ++i) receive_byte(&rx, step[i % 16], 200 + 5 * (i / 16));
    assert(queued == 6);
    for (unsigned i = 2; i < queued; ++i) {
        assert(received[i].at_ms == 200 + (i - 2) * 5 && received[i].peer_epoch == s_peer_epoch);
        assert(route_uplink(&received[i]) == X3P_ACCEPTED);
    }
    assert(writes == before + 13);
    return 0;
}
