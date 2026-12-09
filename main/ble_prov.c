#include "ble_prov.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/timers.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_system.h"
#include "cJSON.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"
#include "radio_mode.h"
#include "wifi_node.h"

static const char *TAG = "BLE_PROV";

static uint8_t s_own_addr_type;
static uint16_t s_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t s_status_val_handle = 0;
static char s_adv_name[24] = "EarShot-BLE";
static bool s_ble_synced = false;
static bool s_adv_window_active = true;
static TimerHandle_t s_adv_timer = NULL;

/* Service: 4fafc201-1fb5-459e-8fcc-c5c9c331914b (little-endian for NimBLE) */
static const ble_uuid128_t UUID_SVC = BLE_UUID128_INIT(
    0x4b, 0x91, 0x31, 0xc3, 0xc9, 0xc5, 0xcc, 0x8f,
    0x9e, 0x45, 0xb5, 0x1f, 0x01, 0xc2, 0xaf, 0x4f
);

/* Status: beb5483e-36e1-4688-b7f5-ea07361b26a8 */
static const ble_uuid128_t UUID_CHR_STATUS = BLE_UUID128_INIT(
    0xa8, 0x26, 0x1b, 0x36, 0x07, 0xea, 0xf5, 0xb7,
    0x88, 0x46, 0xe1, 0x36, 0x3e, 0x48, 0xb5, 0xbe
);

/* Wi-Fi Scan: beb5483e-36e1-4688-b7f5-ea07361b26a9 */
static const ble_uuid128_t UUID_CHR_SCAN = BLE_UUID128_INIT(
    0xa9, 0x26, 0x1b, 0x36, 0x07, 0xea, 0xf5, 0xb7,
    0x88, 0x46, 0xe1, 0x36, 0x3e, 0x48, 0xb5, 0xbe
);

/* Wi-Fi Provision: beb5483e-36e1-4688-b7f5-ea07361b26aa */
static const ble_uuid128_t UUID_CHR_WIFI = BLE_UUID128_INIT(
    0xaa, 0x26, 0x1b, 0x36, 0x07, 0xea, 0xf5, 0xb7,
    0x88, 0x46, 0xe1, 0x36, 0x3e, 0x48, 0xb5, 0xbe
);

/* Radio Mode: beb5483e-36e1-4688-b7f5-ea07361b26ab */
static const ble_uuid128_t UUID_CHR_MODE = BLE_UUID128_INIT(
    0xab, 0x26, 0x1b, 0x36, 0x07, 0xea, 0xf5, 0xb7,
    0x88, 0x46, 0xe1, 0x36, 0x3e, 0x48, 0xb5, 0xbe
);

static void ble_app_advertise(void);

static int build_status_json(char *buf, size_t len, const char *err_msg, bool rebooting)
{
    wifi_node_status_t ws = {0};
    wifi_node_get_status(&ws);
    return snprintf(buf, len,
        "{\"device_type\":\"earshot\",\"radio\":\"%s\",\"wifi\":%s,\"ssid\":\"%s\",\"ip\":\"%s\",\"mdns\":\"%s.local\",\"err\":\"%s\",\"rebooting\":%s}",
        radio_mode_to_str(radio_mode_get()),
        ws.sta_connected ? "true" : "false",
        ws.ssid,
        ws.ip,
        ws.mdns_host[0] ? ws.mdns_host : "earshot",
        err_msg ? err_msg : "",
        rebooting ? "true" : "false");
}

static void notify_status_payload(const char *err_msg, bool rebooting)
{
    if (s_conn_handle == BLE_HS_CONN_HANDLE_NONE || s_status_val_handle == 0) return;
    char buf[240];
    int n = build_status_json(buf, sizeof(buf), err_msg, rebooting);
    if (n <= 0) return;
    struct os_mbuf *om = ble_hs_mbuf_from_flat(buf, n);
    if (om) {
        ble_gatts_notify_custom(s_conn_handle, s_status_val_handle, om);
    }
}

void ble_prov_notify_status(void)
{
    notify_status_payload(NULL, false);
}

typedef struct {
    char ssid[33];
    char pass[65];
} prov_req_t;

static void wifi_connect_task(void *arg)
{
    prov_req_t *req = (prov_req_t *)arg;
    if (radio_mode_get() != RADIO_MODE_WIFI) {
        wifi_node_save_credentials(req->ssid, req->pass);
        radio_mode_set(RADIO_MODE_WIFI);
        notify_status_payload(NULL, true);
        free(req);
        vTaskDelay(pdMS_TO_TICKS(400));
        esp_restart();
        vTaskDelete(NULL);
        return;
    }

    esp_err_t err = wifi_node_connect_new(req->ssid, req->pass, 15000);
    free(req);
    if (err == ESP_OK) {
        notify_status_payload(NULL, false);
    } else {
        notify_status_payload("Wi-Fi connect failed (check password)", false);
    }
    vTaskDelete(NULL);
}

static void mode_switch_task(void *arg)
{
    radio_mode_t target = (radio_mode_t)(intptr_t)arg;
    radio_mode_set(target);
    notify_status_payload(NULL, true);
    vTaskDelay(pdMS_TO_TICKS(400));
    esp_restart();
    vTaskDelete(NULL);
}

static int gatt_chr_access(uint16_t conn_handle, uint16_t attr_handle,
                           struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    const ble_uuid_t *uuid = ctxt->chr->uuid;

    if (ble_uuid_cmp(uuid, &UUID_CHR_STATUS.u) == 0 && ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        char buf[240];
        int n = build_status_json(buf, sizeof(buf), NULL, false);
        os_mbuf_append(ctxt->om, buf, n);
        return 0;
    }

    if (ble_uuid_cmp(uuid, &UUID_CHR_SCAN.u) == 0 && ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        char *buf = malloc(224);
        if (!buf) return BLE_ATT_ERR_INSUFFICIENT_RES;
        int n = 0;
        if (radio_mode_get() == RADIO_MODE_WIFI) {
            n = wifi_node_scan_aps(buf, 224);
        } else {
            n = snprintf(buf, 224, "[]");
        }
        os_mbuf_append(ctxt->om, buf, n);
        free(buf);
        return 0;
    }

    if (ble_uuid_cmp(uuid, &UUID_CHR_WIFI.u) == 0 && ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint16_t len = OS_MBUF_PKTLEN(ctxt->om);
        if (len == 0 || len > 200) return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        char raw[201] = {0};
        ble_hs_mbuf_to_flat(ctxt->om, raw, len, NULL);

        cJSON *root = cJSON_Parse(raw);
        if (!root) return BLE_ATT_ERR_UNLIKELY;
        cJSON *ssid = cJSON_GetObjectItem(root, "ssid");
        cJSON *pass = cJSON_GetObjectItem(root, "pass");
        if (!cJSON_IsString(ssid) || ssid->valuestring[0] == '\0') {
            cJSON_Delete(root);
            return BLE_ATT_ERR_UNLIKELY;
        }
        prov_req_t *req = calloc(1, sizeof(prov_req_t));
        if (!req) {
            cJSON_Delete(root);
            return BLE_ATT_ERR_INSUFFICIENT_RES;
        }
        snprintf(req->ssid, sizeof(req->ssid), "%s", ssid->valuestring);
        if (cJSON_IsString(pass)) {
            snprintf(req->pass, sizeof(req->pass), "%s", pass->valuestring);
        }
        cJSON_Delete(root);
        xTaskCreate(wifi_connect_task, "ble_wifi_conn", 4096, req, 5, NULL);
        return 0;
    }

    if (ble_uuid_cmp(uuid, &UUID_CHR_MODE.u) == 0 && ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint16_t len = OS_MBUF_PKTLEN(ctxt->om);
        if (len == 0 || len > 64) return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        char raw[65] = {0};
        ble_hs_mbuf_to_flat(ctxt->om, raw, len, NULL);
        radio_mode_t target = RADIO_MODE_WIFI;
        if (strstr(raw, "zigbee")) {
            target = RADIO_MODE_ZIGBEE;
        } else if (strstr(raw, "wifi")) {
            target = RADIO_MODE_WIFI;
        } else {
            return BLE_ATT_ERR_UNLIKELY;
        }
        xTaskCreate(mode_switch_task, "ble_mode_sw", 3072, (void *)(intptr_t)target, 5, NULL);
        return 0;
    }

    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_svc_def gatt_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &UUID_SVC.u,
        .characteristics = (struct ble_gatt_chr_def[]){
            {
                .uuid = &UUID_CHR_STATUS.u,
                .access_cb = gatt_chr_access,
                .val_handle = &s_status_val_handle,
                .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY,
            },
            {
                .uuid = &UUID_CHR_SCAN.u,
                .access_cb = gatt_chr_access,
                .flags = BLE_GATT_CHR_F_READ,
            },
            {
                .uuid = &UUID_CHR_WIFI.u,
                .access_cb = gatt_chr_access,
                .flags = BLE_GATT_CHR_F_WRITE,
            },
            {
                .uuid = &UUID_CHR_MODE.u,
                .access_cb = gatt_chr_access,
                .flags = BLE_GATT_CHR_F_WRITE,
            },
            { 0 }
        },
    },
    { 0 }
};

static int ble_gap_event(struct ble_gap_event *event, void *arg)
{
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            s_conn_handle = event->connect.conn_handle;
            ESP_LOGI(TAG, "BLE client connected (handle=%d)", s_conn_handle);
        } else {
            ble_app_advertise();
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        ESP_LOGI(TAG, "BLE client disconnected");
        s_conn_handle = BLE_HS_CONN_HANDLE_NONE;
        if (s_adv_window_active) {
            ble_app_advertise();
        }
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        if (s_adv_window_active) {
            ble_app_advertise();
        }
        break;
    default:
        break;
    }
    return 0;
}

static void ble_app_advertise(void)
{
    struct ble_hs_adv_fields fields = {0};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.name = (uint8_t *)s_adv_name;
    fields.name_len = strlen(s_adv_name);
    fields.name_is_complete = 1;
    ble_gap_adv_set_fields(&fields);

    struct ble_hs_adv_fields rsp = {0};
    rsp.uuids128 = (ble_uuid128_t *)&UUID_SVC;
    rsp.num_uuids128 = 1;
    rsp.uuids128_is_complete = 1;
    ble_gap_adv_rsp_set_fields(&rsp);

    struct ble_gap_adv_params adv_params = {0};
    adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    /* Relaxed interval (500ms) for smooth Wi-Fi / Zigbee coexistence */
    adv_params.itvl_min = 800;
    adv_params.itvl_max = 1000;
    ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &adv_params, ble_gap_event, NULL);
}

static void adv_timer_cb(TimerHandle_t timer)
{
    s_adv_window_active = false;
    if (s_conn_handle == BLE_HS_CONN_HANDLE_NONE && ble_gap_adv_active()) {
        ble_gap_adv_stop();
        ESP_LOGI(TAG, "BLE advertising window expired (stopped)");
    } else {
        ESP_LOGI(TAG, "BLE advertising window expired (will stop on disconnect)");
    }
}

void ble_prov_start_window(int duration_sec)
{
    if (duration_sec <= 0) duration_sec = 300;
    s_adv_window_active = true;
    if (s_adv_timer) {
        xTimerChangePeriod(s_adv_timer, pdMS_TO_TICKS(duration_sec * 1000), 0);
        xTimerStart(s_adv_timer, 0);
    }
    if (s_ble_synced && s_conn_handle == BLE_HS_CONN_HANDLE_NONE && !ble_gap_adv_active()) {
        ble_app_advertise();
        ESP_LOGI(TAG, "BLE advertising window opened (%d s) as %s", duration_sec, s_adv_name);
    }
}

static void ble_on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    s_ble_synced = true;
    if (s_adv_window_active) {
        ble_app_advertise();
        ESP_LOGI(TAG, "BLE advertising as %s (5 min window)", s_adv_name);
    }
}

static void nimble_host_task(void *param)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

esp_err_t ble_prov_init(void)
{
    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_BT);
    snprintf(s_adv_name, sizeof(s_adv_name), "EarShot-%02X%02X", mac[4], mac[5]);

    if (!s_adv_timer) {
        s_adv_timer = xTimerCreate("ble_adv_win", pdMS_TO_TICKS(300000), pdFALSE, NULL, adv_timer_cb);
    }
    s_adv_window_active = true;
    if (s_adv_timer) {
        xTimerStart(s_adv_timer, 0);
    }

    esp_err_t err = nimble_port_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nimble_port_init failed: %s", esp_err_to_name(err));
        return err;
    }

    ble_hs_cfg.sync_cb = ble_on_sync;
    ble_att_set_preferred_mtu(256);

    ble_svc_gap_init();
    ble_svc_gatt_init();
    ble_svc_gap_device_name_set(s_adv_name);

    int rc = ble_gatts_count_cfg(gatt_svcs);
    if (rc != 0) return ESP_FAIL;
    rc = ble_gatts_add_svcs(gatt_svcs);
    if (rc != 0) return ESP_FAIL;

    nimble_port_freertos_init(nimble_host_task);
    return ESP_OK;
}
