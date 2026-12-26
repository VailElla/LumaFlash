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
    x3p_batch_t batch;
    assert(x3p_bridge_route(&s_bridge, &item.frame, 0, &batch) == X3P_ACCEPTED);
    unsigned fragments = batch.count / 2;
    assert(fragments > 1);
    send_batch(&batch, &item);
    assert(writes == fragments && !adv[0].full);
    mtu = 23;
    send_batch(&batch, &item);
    assert(writes == fragments && adv[0].full);
    adv_job_t pending = adv[0].value.job;
    assert(pending.count == fragments && adv_is_current(&pending, 0));

    mtu = 64;
    adv[0].full = false;
    reconnect_on_write = true;
    send_batch(&batch, &item);
    assert(writes == fragments + 1 && !adv[0].full && !adv_is_current(&pending, 0));
    reconnect_on_write = false;
    send_batch(&batch, &item);
    assert(writes == fragments + 1 && !adv[0].full);
    item.peer_epoch = p->ready_epoch;
    send_batch(&batch, &item);
    assert(writes == 2 * fragments + 1 && !adv[0].full);
    s_link_epoch++;
    send_batch(&batch, &item);
    assert(writes == 2 * fragments + 1 && !adv[0].full);
    return 0;
}
