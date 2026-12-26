/* Host exercise of the CORE command handler, timer, queue and real encoders.
   Use a non-recursive mutex and a controllable queue to expose ordering bugs. */
#include <assert.h>
#include "ble_engine.c"

static ble_work_msg_t queue[32];
static unsigned count, writes, fires, uart_tx;
static bool locked, full;
static uint8_t last[32];
static uint16_t last_conn, last_len;
static flash_sync_cfg_t saved;
static size_t saved_len;

BaseType_t xSemaphoreTake(SemaphoreHandle_t mux, TickType_t wait) {
    assert(mux == s_mux && (wait == 0 || wait == portMAX_DELAY));
    assert(!locked);
    locked = true;
    return pdTRUE;
}

BaseType_t xSemaphoreGive(SemaphoreHandle_t mux) {
    assert(mux == s_mux && locked);
    locked = false;
    return pdTRUE;
}

BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t wait) {
    assert(q == s_work_q && !wait);
    if (full) return pdFALSE;
    assert(count < sizeof(queue) / sizeof(*queue));
    queue[count++] = *(const ble_work_msg_t *)item;
    return pdTRUE;
}

static void drain(void) {
    for (unsigned i = 0; i < count; ++i) dispatch_light_work(&queue[i]);
    count = 0;
    assert(!locked);
}

static void ticks(unsigned n) {
    while (n--) tick_5ms_cb(NULL);
}

int ble_gattc_write_no_rsp_flat(uint16_t conn, uint16_t attr, const void *data, uint16_t len) {
    assert(!locked && attr == 81 && data && len <= sizeof(last));
    memcpy(last, data, len);
    last_len = len;
    last_conn = conn;
    ++writes;
    return 0;
}

int ble_gattc_write_flat(uint16_t conn, uint16_t attr, const void *data, uint16_t len, void *cb, void *arg) {
    assert(!cb && !arg);
    return ble_gattc_write_no_rsp_flat(conn, attr, data, len);
}

static void expect_sis(unsigned n, uint16_t conn, uint8_t dim, uint16_t kelvin) {
    uint8_t expected[32];
    size_t len = sis_encode_cct(dim, kelvin, 0, false, expected, sizeof(expected));
    assert(writes == n && last_conn == conn && last_len == len && !memcmp(last, expected, len));
}

esp_err_t nvs_open(const char *name, int mode, nvs_handle_t *h) {
    assert(!strcmp(name, NVS_NAMESPACE) && mode == NVS_READWRITE);
    *h = 1;
    return ESP_OK;
}
esp_err_t nvs_get_blob(nvs_handle_t h, const char *key, void *out, size_t *len) {
    assert(h == 1);
    if (strcmp(key, NVS_KEY_FLASH) || !saved_len) return ESP_ERR_NOT_FOUND;
    assert(*len >= saved_len);
    memcpy(out, &saved, saved_len);
    *len = saved_len;
    return ESP_OK;
}
esp_err_t nvs_set_blob(nvs_handle_t h, const char *key, const void *value, size_t len) {
    assert(h == 1 && !strcmp(key, NVS_KEY_FLASH) && len == sizeof(saved));
    memcpy(&saved, value, len);
    saved_len = len;
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t h) { assert(h == 1); return ESP_OK; }
void nvs_close(nvs_handle_t h) { assert(h == 1); }
int64_t esp_timer_get_time(void) { return 500000; }
dongle_mode_t dongle_get_mode(void) { return DONGLE_MODE_USB_CLI; }
void dongle_get_uart_stats(x3_uart_stats_t *out) { memset(out, 0, sizeof(*out)); }
void dongle_uart_send_raw(const uint8_t *data, size_t len) { assert(data && len); ++uart_tx; }
void dongle_notify_flash_activity(void) { ++fires; }
void dongle_notify_ble_tx_activity(void) {}
int ble_gap_terminate(uint16_t conn, uint8_t reason) { (void)conn; (void)reason; return 0; }
struct os_mbuf *ble_hs_mbuf_from_flat(const void *data, uint16_t len) { (void)data; (void)len; return NULL; }
int ble_gatts_notify_custom(uint16_t conn, uint16_t attr, struct os_mbuf *om) {
    (void)conn; (void)attr; (void)om;
    return 0;
}
int ble_gap_adv_stop(void) { return 0; }
int ble_gap_adv_set_data(const uint8_t *data, int len) { (void)data; (void)len; return -1; }
int ble_gap_adv_set_fields(const struct ble_hs_adv_fields *fields) { (void)fields; return -1; }
int ble_gap_adv_start(uint8_t type, const ble_addr_t *addr, int32_t dur, const struct ble_gap_adv_params *params,
                      ble_gap_event_fn cb, void *arg) {
    (void)type; (void)addr; (void)dur; (void)params; (void)cb; (void)arg;
    return -1;
}

static bool host(uint8_t cmd, const uint8_t *p, uint8_t n) {
    x3p_frame_t frame;
    uint8_t raw[20];
    size_t len = x3p_uart_encode_frame(cmd, p, n, raw, sizeof(raw));
    assert(len && x3p_decode_host_write(raw, len, &frame));
    return ble_engine_handle_host_cmd_frame(&frame, false, false);
}

#define HOST(cmd, ...) host(cmd, (uint8_t[]){__VA_ARGS__}, sizeof((uint8_t[]){__VA_ARGS__}))

static void bindings(void) {
    for (unsigned i = 0; i < 2; ++i) {
        s_peers[i] = (ble_light_peer_t){.connected = true, .brand = BRAND_SIDANDE_SIS, .conn_handle = 42 + i,
                                       .write_val_handle = 81};
        s_peers[i].addr.val[0] = 1 + i;
        s_bindings[i] = (light_group_binding_t){.valid = true, .brand = BRAND_SIDANDE_SIS, .gid = X3P_GID_A + i,
                                              .sync_policy = SYNC_POLICY_HYBRID_BOTH};
        s_bindings[i].mac[0] = 1 + i;
    }
    s_groups[0].kelvin = 3400;
    s_groups[0].flash_kelvin = 6100;
    s_groups[0].dim = 80;
}

static void test_pulse(void) {
    load_defaults_and_nvs();
    assert(s_flash_cfg.sync_gid == X3P_GID_ALL);
    assert(HOST(0xb0, 7, 8, 1));
    assert(HOST(0xb5, 3, 0, 100, 56, 25, 27, 1, X3P_GID_A));
    assert(HOST(0xb5, 3, 0, 100, 56, 25, 27, 1)); /* short update preserves group */
    assert(saved.sync_gid == X3P_GID_A);
    size_t current = saved_len;
    saved_len = offsetof(flash_sync_cfg_t, sync_gid);
    load_defaults_and_nvs();
    assert(s_flash_cfg.sync_gid == X3P_GID_ALL && s_flash_cfg.pulse_ms == 15);
    saved_len = current;
    load_defaults_and_nvs();
    assert(s_flash_cfg.sync_gid == X3P_GID_A);
    bindings();
    assert(HOST(0xb2, 0, 0, 0, 0, 0, 1));
    assert(count == 1 && queue[0].u.flash_evt.gid == X3P_GID_A && queue[0].u.flash_evt.brand_mask == 8);
    /* Reconfigure before even the rising edge reaches the worker. */
    assert(HOST(0xb5, 1, 0, 90, 80, 5, 95, 0, X3P_GID_B));
    assert(HOST(0xb0, 7, 4, 1));
    s_groups[0].dim = 20;
    s_groups[0].kelvin = 7000;
    s_bindings[0].gid = X3P_GID_B;
    ble_engine_trigger_flash_pulse(0);
    assert(count == 1);
    drain();
    expect_sis(1, 42, 80, 6100);
    ticks(2);
    assert(!count && ble_engine_is_flashing());
    full = true;
    ticks(1);
    full = false;
    assert(!count && ble_engine_is_flashing());
    ticks(1);
    assert(count == 1);
    x3p_evt_flash_pulse_t fall = queue[0].u.flash_evt;
    assert(!fall.phase && fall.gid == X3P_GID_A && fall.brand_mask == 8 && fall.dim == 25 &&
           fall.cct_100k == 27 && fall.pulse_ticks == 3 && fall.fire_cmd == 9);
    ble_engine_handle_x3_frame(&(x3p_frame_t){ .cmd = 0xe1, .len = 1, .payload = {6} });
    drain();
    expect_sis(2, 42, 20, 3400);
    assert(!ble_engine_is_flashing() && fires == 1);
    assert(!HOST(0xb5, 0xe9, 3, 80, 56, 0, 56, 1, X3P_GID_ALL));
    assert(s_flash_cfg.sync_gid == X3P_GID_B);
}

static void test_source_epoch(void) {
    bindings();
    x3p_frame_t b8 = {.cmd = 0xb8, .len = 9, .payload = {9, 1, 8, 10, 90, 56, 5, 0, 1}};
    x3p_frame_t ba = {.cmd = 0xba, .len = 12, .payload = {0, 8, 10, 1, 67, 40}};
    s_x3_epoch = UINT32_MAX;
    for (uint8_t op = 5; op <= 6; ++op) {
        ble_engine_handle_x3_frame(&b8);
        ble_engine_handle_x3_frame(&ba);
        assert(count == 2 && queue[0].from_x3 && queue[1].from_x3);
        ble_engine_handle_x3_frame(&(x3p_frame_t){.cmd = 0xe1, .len = 1, .payload = {op}});
        drain();
        assert(writes == 2 && fires == 1);
    }
    ble_engine_handle_x3_frame(&b8);
    ble_engine_handle_x3_frame(&b8);
    ble_engine_handle_x3_frame(&ba);
    assert(count == 2);
    drain();
    expect_sis(4, 42, 67, 4000);
    assert(fires == 2 && uart_tx == 3);
    /* The BA changed group A after FIRE. RESTORE uses the earlier steady
       state (80% times the 5% baseline), including its original binding. */
    s_bindings[0].gid = X3P_GID_B;
    b8.payload[1] = 0;
    b8.payload[4] = 0;
    ble_engine_handle_x3_frame(&b8);
    drain();
    expect_sis(5, 42, 4, 3400);
    bindings();
}

static void test_program(void) {
    writes = 0;
    assert(HOST(0xb0, 5, 0, 0));
    assert(HOST(0xb1, 0, 10, 1, 66, 65, 1));
    assert(HOST(0xb1, 0, 80, 1, 66, 65, 1));
    assert(HOST(0xb2, 0, 0, 0, 0, 0, 1));
    assert(!count && !s_flash_cfg.brand_mask && !s_live_state.brand_mask);
    assert(HOST(0xb3, 0, 0, 10, 1, 50, 56, 0, 0, 0, 1, 0, 2));
    assert(HOST(0xb4, 1, 255, 1, 1));
    ticks(256);
    assert(!count && s_tl_status.running && s_tl_status.total_steps == 1 && !s_tl_steps[0].brand_mask);
    ble_engine_trigger_flash_pulse(0);
    ticks(1);
    assert(!s_tl_status.running && !count);

    assert(HOST(0xb0, 5, 8, 0));
    assert(HOST(0xb3, 0, 8, 10, 1, 62, 56, 0, 0, 0, 1, 0, 3));
    assert(HOST(0xb3, 1, 8, 11, 1, 75, 40, 0, 0, 0, 3, 0, 0));
    assert(HOST(0xb4, 1, 255, 1, 2));
    ticks(100);
    drain();
    expect_sis(1, 42, 62, 5600);
    assert(HOST(0xb4, 2, 0, 9, 1));
    assert(s_tl_status.paused && s_tl_status.total_steps == 2 && s_tl_status.loop_cnt == 1);
    ble_engine_trigger_flash_pulse(0);
    assert(HOST(0xb4, 1));
    ticks(10);
    assert(!count && s_tl_status.cur_step == 0);
    assert(HOST(0xb2, 0, 0, 0, 0, 0, 1));
    ticks(1);
    drain();
    expect_sis(2, 43, 75, 4000);
    ticks(1);
    assert(HOST(0xb4, 2));
    ticks(5);
    assert(s_tl_status.step_elapsed_ticks == 1);
    assert(HOST(0xb4, 1));
    ticks(2);
    assert(!s_tl_status.running && !count);

    assert(HOST(0xb3, 0, 8, 10, 1, 61, 30, 0, 0, 0, 1, 0, 0));
    assert(!HOST(0xb3, 0, 8, 10, 1, 99, 56, 0, 0, 0, 80, 0, 1));
    assert(HOST(0xb4, 1, 255, 1, 1));
    ticks(20);
    assert(count == 1 && !s_tl_status.running && queue[0].u.tl_evt.dim == 61);
    drain();
    assert(HOST(0xb4, 1, 255, 2, 1));
    ticks(3);
    assert(count == 2 && !s_tl_status.running);
    drain();
    assert(HOST(0xb4, 1, 255, 255, 1));
    for (int i = 0; i < 260; ++i) {
        drain();
        ticks(1);
        assert(s_tl_status.running && s_tl_status.loop_cnt == 255 && count == 1);
    }
    drain();
    assert(HOST(0xb0, 4, 8, 0));
    ticks(2);
    assert(!s_tl_status.running && !count);
}

int main(void) {
    s_mux = &locked;
    s_work_q = queue;
    test_pulse();
    test_source_epoch();
    test_program();
    return 0;
}
