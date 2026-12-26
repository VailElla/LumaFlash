/* Additional ESP-IDF declarations for the CORE adapter host and target checks. */
#pragma once
#include <stdbool.h>
#include "esp_err.h"
#include "host/ble_hs.h"
#include "freertos/FreeRTOS.h"

#define ESP_FAIL (-1)
#define ESP_ERR_INVALID_ARG 1
#define ESP_ERR_INVALID_STATE 2
#define ESP_ERR_NO_MEM 3
#define ESP_ERR_NOT_FOUND 4
#define ESP_ERR_TIMEOUT 5
#define ESP_LOG_INFO 3
#define ESP_LOG_ERROR 1
void esp_log_level_set(const char *, int);
uint32_t esp_get_free_heap_size(void);

typedef void *esp_timer_handle_t;
typedef struct { void (*callback)(void *); const char *name; } esp_timer_create_args_t;
esp_err_t esp_timer_create(const esp_timer_create_args_t *, esp_timer_handle_t *);
esp_err_t esp_timer_start_periodic(esp_timer_handle_t, uint64_t);

#define NVS_READWRITE 1
typedef uint32_t nvs_handle_t;
esp_err_t nvs_open(const char *, int, nvs_handle_t *);
esp_err_t nvs_get_blob(nvs_handle_t, const char *, void *, size_t *);
esp_err_t nvs_set_blob(nvs_handle_t, const char *, const void *, size_t);
esp_err_t nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);

typedef void *SemaphoreHandle_t;
typedef void *TaskHandle_t;
SemaphoreHandle_t xSemaphoreCreateMutex(void);
BaseType_t xSemaphoreTake(SemaphoreHandle_t, TickType_t);
BaseType_t xSemaphoreGive(SemaphoreHandle_t);
#define pdFALSE 0
#define portYIELD_FROM_ISR() ((void)0)
void vTaskNotifyGiveFromISR(TaskHandle_t, BaseType_t *);
uint32_t ulTaskNotifyTake(BaseType_t, TickType_t);
void vTaskDelete(TaskHandle_t);

#define BLE_GAP_EVENT_DISC_COMPLETE 4
struct ble_gap_conn_params {
    uint16_t scan_itvl, scan_window, itvl_min, itvl_max, latency, supervision_timeout, min_ce_len, max_ce_len;
};
int ble_gattc_disc_all_svcs(uint16_t, int (*)(uint16_t, const struct ble_gatt_error *,
                                            const struct ble_gatt_svc *, void *), void *);

#define IRAM_ATTR
#define GPIO_NUM_9 9
#define GPIO_NUM_12 12
#define GPIO_NUM_13 13
#define GPIO_PULLDOWN_DISABLE 0
#define GPIO_PULLUP_ENABLE 1
#define GPIO_INTR_NEGEDGE 2
int gpio_get_level(int);
esp_err_t gpio_reset_pin(int);
esp_err_t gpio_pullup_en(int);
esp_err_t gpio_install_isr_service(int);
esp_err_t gpio_isr_handler_add(int, void (*)(void *), void *);
esp_err_t uart_flush_input(int);
typedef struct { size_t tx_buffer_size, rx_buffer_size; } usb_serial_jtag_driver_config_t;
typedef struct { bool dp_pu, dp_pd, dm_pu, dm_pd; } usb_serial_jtag_pull_override_vals_t;
bool usb_serial_jtag_is_connected(void);
bool usb_serial_jtag_is_driver_installed(void);
esp_err_t usb_serial_jtag_driver_install(const usb_serial_jtag_driver_config_t *);
esp_err_t usb_serial_jtag_driver_uninstall(void);
esp_err_t usb_serial_jtag_wait_tx_done(TickType_t);
int usb_serial_jtag_write_bytes(const void *, size_t, TickType_t);
int usb_serial_jtag_read_bytes(void *, size_t, TickType_t);
void usb_serial_jtag_vfs_use_nonblocking(void);
void usb_serial_jtag_ll_phy_enable_pad(bool);
void usb_serial_jtag_ll_phy_enable_pull_override(const usb_serial_jtag_pull_override_vals_t *);
void usb_serial_jtag_ll_phy_disable_pull_override(void);
void usb_serial_jtag_ll_phy_set_defaults(void);
