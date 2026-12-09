#include "wifi_node.h"
#include <string.h>
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "nvs.h"
#include "mdns.h"

static const char *TAG = "WIFI_NODE";

#define NVS_WIFI_NS   "earshot_wifi"
#define NVS_KEY_SSID  "ssid"
#define NVS_KEY_PASS  "pass"

#define WIFI_CONNECTED_BIT BIT0
#define WIFI_FAIL_BIT      BIT1
#define MAX_STA_RETRIES    5

static EventGroupHandle_t s_wifi_eg = NULL;
static int s_retry_num = 0;
static wifi_node_status_t s_status = {0};

static void start_softap_fallback(void)
{
    if (s_status.ap_active) return;

    wifi_mode_t cur_mode = WIFI_MODE_NULL;
    esp_wifi_get_mode(&cur_mode);
    if (cur_mode == WIFI_MODE_STA) {
        esp_wifi_set_mode(WIFI_MODE_APSTA);
    } else if (cur_mode == WIFI_MODE_NULL) {
        esp_wifi_set_mode(WIFI_MODE_AP);
    }

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
    wifi_config_t ap_cfg = {
        .ap = {
            .channel = 1,
            .max_connection = 4,
            .authmode = WIFI_AUTH_OPEN,
        },
    };
    snprintf((char *)ap_cfg.ap.ssid, sizeof(ap_cfg.ap.ssid),
             "EarShot-Setup-%02X%02X", mac[4], mac[5]);
    ap_cfg.ap.ssid_len = strlen((char *)ap_cfg.ap.ssid);
    snprintf(s_status.ap_ssid, sizeof(s_status.ap_ssid), "%s", (char *)ap_cfg.ap.ssid);

    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_cfg));
    s_status.ap_active = true;
    ESP_LOGW(TAG, "SoftAP active: SSID=%s (http://192.168.4.1)", s_status.ap_ssid);
}

static void wifi_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        s_status.sta_connected = false;
        s_status.ip[0] = '\0';
        if (s_retry_num < MAX_STA_RETRIES) {
            s_retry_num++;
            ESP_LOGI(TAG, "STA disconnected, retry %d/%d...", s_retry_num, MAX_STA_RETRIES);
            esp_wifi_connect();
        } else {
            xEventGroupSetBits(s_wifi_eg, WIFI_FAIL_BIT);
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *event = (ip_event_got_ip_t *)data;
        snprintf(s_status.ip, sizeof(s_status.ip), IPSTR, IP2STR(&event->ip_info.ip));
        s_status.sta_connected = true;
        s_retry_num = 0;
        ESP_LOGI(TAG, "Wi-Fi STA connected! IP: %s", s_status.ip);
        xEventGroupSetBits(s_wifi_eg, WIFI_CONNECTED_BIT);
    }
}

static void start_mdns(void)
{
    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    snprintf(s_status.mdns_host, sizeof(s_status.mdns_host),
             "earshot-%02x%02x", mac[4], mac[5]);

    if (mdns_init() != ESP_OK) {
        ESP_LOGW(TAG, "mDNS init failed");
        return;
    }
    mdns_hostname_set(s_status.mdns_host);
    mdns_instance_name_set("EarShot");
    mdns_txt_item_t txt[] = {
        {"mode", "wifi"},
        {"device", "earshot"},
    };
    mdns_service_add("EarShot REST", "_earshot", "_tcp", 80, txt, 2);
    ESP_LOGI(TAG, "mDNS started: %s.local (_earshot._tcp port 80)", s_status.mdns_host);
}

static bool load_credentials(char *ssid, size_t ssid_len, char *pass, size_t pass_len)
{
    nvs_handle_t h;
    if (nvs_open(NVS_WIFI_NS, NVS_READONLY, &h) != ESP_OK) {
        return false;
    }
    esp_err_t e1 = nvs_get_str(h, NVS_KEY_SSID, ssid, &ssid_len);
    esp_err_t e2 = nvs_get_str(h, NVS_KEY_PASS, pass, &pass_len);
    nvs_close(h);
    if (e2 != ESP_OK) pass[0] = '\0';
    return (e1 == ESP_OK && ssid[0] != '\0');
}

esp_err_t wifi_node_init(void)
{
    s_wifi_eg = xEventGroupCreate();

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, &wifi_event_handler, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, &wifi_event_handler, NULL, NULL));

    char ssid[33] = {0};
    char pass[65] = {0};
    bool has_creds = load_credentials(ssid, sizeof(ssid), pass, sizeof(pass));

    if (has_creds) {
        snprintf(s_status.ssid, sizeof(s_status.ssid), "%s", ssid);
        wifi_config_t sta_cfg = {0};
        size_t slen = strnlen(ssid, sizeof(sta_cfg.sta.ssid));
        size_t plen = strnlen(pass, sizeof(sta_cfg.sta.password));
        memcpy(sta_cfg.sta.ssid, ssid, slen);
        memcpy(sta_cfg.sta.password, pass, plen);
        sta_cfg.sta.threshold.authmode = (pass[0] != '\0') ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;

        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_cfg));
        ESP_ERROR_CHECK(esp_wifi_start());

        ESP_LOGI(TAG, "Connecting to Wi-Fi SSID: %s ...", ssid);
        EventBits_t bits = xEventGroupWaitBits(
            s_wifi_eg, WIFI_CONNECTED_BIT | WIFI_FAIL_BIT,
            pdFALSE, pdFALSE, pdMS_TO_TICKS(15000));

        if (!(bits & WIFI_CONNECTED_BIT)) {
            ESP_LOGW(TAG, "STA connection failed/timed out, enabling SoftAP setup fallback");
            start_softap_fallback();
        }
    } else {
        ESP_LOGI(TAG, "No Wi-Fi credentials in NVS — starting SoftAP setup mode");
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
        ESP_ERROR_CHECK(esp_wifi_start());
        start_softap_fallback();
    }

    start_mdns();
    return ESP_OK;
}

void wifi_node_get_status(wifi_node_status_t *out)
{
    if (out) {
        *out = s_status;
    }
}

esp_err_t wifi_node_save_credentials(const char *ssid, const char *password)
{
    if (!ssid || ssid[0] == '\0') return ESP_ERR_INVALID_ARG;
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_WIFI_NS, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    err = nvs_set_str(h, NVS_KEY_SSID, ssid);
    if (err == ESP_OK) {
        err = nvs_set_str(h, NVS_KEY_PASS, password ? password : "");
    }
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    ESP_LOGI(TAG, "Saved Wi-Fi credentials for SSID=%s", ssid);
    return err;
}

esp_err_t wifi_node_connect_new(const char *ssid, const char *password, int timeout_ms)
{
    esp_err_t err = wifi_node_save_credentials(ssid, password);
    if (err != ESP_OK) return err;

    snprintf(s_status.ssid, sizeof(s_status.ssid), "%s", ssid);
    s_status.sta_connected = false;
    s_status.ip[0] = '\0';
    s_retry_num = 0;
    xEventGroupClearBits(s_wifi_eg, WIFI_CONNECTED_BIT | WIFI_FAIL_BIT);

    wifi_mode_t cur_mode = WIFI_MODE_NULL;
    esp_wifi_get_mode(&cur_mode);
    if (cur_mode == WIFI_MODE_AP) {
        esp_wifi_set_mode(WIFI_MODE_APSTA);
    } else if (cur_mode == WIFI_MODE_NULL) {
        esp_wifi_set_mode(WIFI_MODE_STA);
    }

    wifi_config_t sta_cfg = {0};
    size_t slen = strnlen(ssid, sizeof(sta_cfg.sta.ssid));
    size_t plen = password ? strnlen(password, sizeof(sta_cfg.sta.password)) : 0;
    memcpy(sta_cfg.sta.ssid, ssid, slen);
    if (plen > 0) memcpy(sta_cfg.sta.password, password, plen);
    sta_cfg.sta.threshold.authmode = (plen > 0) ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;

    esp_wifi_disconnect();
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_cfg));
    esp_wifi_connect();

    EventBits_t bits = xEventGroupWaitBits(
        s_wifi_eg, WIFI_CONNECTED_BIT | WIFI_FAIL_BIT,
        pdFALSE, pdFALSE, pdMS_TO_TICKS(timeout_ms > 0 ? timeout_ms : 15000));

    if (bits & WIFI_CONNECTED_BIT) {
        if (s_status.ap_active) {
            esp_wifi_set_mode(WIFI_MODE_STA);
            s_status.ap_active = false;
        }
        return ESP_OK;
    }
    return ESP_FAIL;
}

int wifi_node_scan_aps(char *json_buf, size_t buf_len)
{
    if (!json_buf || buf_len < 4) return 0;

    wifi_mode_t cur_mode = WIFI_MODE_NULL;
    if (esp_wifi_get_mode(&cur_mode) != ESP_OK || cur_mode == WIFI_MODE_NULL) {
        return snprintf(json_buf, buf_len, "[]");
    }
    if (cur_mode == WIFI_MODE_AP) {
        esp_wifi_set_mode(WIFI_MODE_APSTA);
    }

    wifi_scan_config_t scan_cfg = {
        .show_hidden = false,
        .scan_type = WIFI_SCAN_TYPE_ACTIVE,
        .scan_time.active = { .min = 30, .max = 90 },
    };
    if (esp_wifi_scan_start(&scan_cfg, true) != ESP_OK) {
        return snprintf(json_buf, buf_len, "[]");
    }

    uint16_t ap_num = 8;
    wifi_ap_record_t *recs = calloc(ap_num, sizeof(wifi_ap_record_t));
    if (!recs) {
        return snprintf(json_buf, buf_len, "[]");
    }
    if (esp_wifi_scan_get_ap_records(&ap_num, recs) != ESP_OK) {
        free(recs);
        return snprintf(json_buf, buf_len, "[]");
    }

    size_t pos = 0;
    pos += snprintf(json_buf + pos, buf_len - pos, "[");
    int count = 0;
    for (int i = 0; i < ap_num && count < 8; i++) {
        if (recs[i].ssid[0] == '\0') continue;
        bool dup = false;
        for (int j = 0; j < i; j++) {
            if (strcmp((char *)recs[i].ssid, (char *)recs[j].ssid) == 0) {
                dup = true;
                break;
            }
        }
        if (dup) continue;

        /* Escape quotes/backslashes in SSID */
        char esc[68];
        size_t ei = 0;
        for (size_t k = 0; recs[i].ssid[k] && ei < sizeof(esc) - 2; k++) {
            char c = (char)recs[i].ssid[k];
            if (c == '"' || c == '\\') esc[ei++] = '\\';
            esc[ei++] = c;
        }
        esc[ei] = '\0';

        int need = snprintf(NULL, 0, "%s{\"s\":\"%s\",\"r\":%d}", count ? "," : "", esc, recs[i].rssi);
        if (pos + need + 2 >= buf_len) break;
        pos += snprintf(json_buf + pos, buf_len - pos, "%s{\"s\":\"%s\",\"r\":%d}", count ? "," : "", esc, recs[i].rssi);
        count++;
    }
    pos += snprintf(json_buf + pos, buf_len - pos, "]");
    free(recs);
    return (int)pos;
}

esp_err_t wifi_node_clear_credentials(void)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_WIFI_NS, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    nvs_erase_all(h);
    err = nvs_commit(h);
    nvs_close(h);
    ESP_LOGW(TAG, "Cleared Wi-Fi credentials from NVS");
    return err;
}
