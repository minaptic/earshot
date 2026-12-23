#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_mac.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_http_server.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "nvs_flash.h"
#include "driver/gpio.h"

static const char *TAG = "RECOVERY";

/* Seeed XIAO ESP32-C6. GPIO2 is the mic's I2S data line on EarShot, so recovery drives no LED:
 * it announces itself by SSID and on the USB serial log. */
#define PIN_BUTTON         GPIO_NUM_19   /* hold 3 s: boot the main app */
#define XIAO_RF_SW_EN_GPIO GPIO_NUM_3    /* active LOW: enable the RF switch */
#define XIAO_ANT_SEL_GPIO  GPIO_NUM_14   /* LOW: onboard ceramic antenna */
#define RECOVERY_IDLE_TIMEOUT_MS (5 * 60 * 1000)

static volatile bool s_ota_in_progress = false;

static const char *INDEX_HTML =
    "<!DOCTYPE html><html><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>EarShot Recovery</title>"
    "<style>body{font-family:sans-serif;max-width:480px;margin:40px auto;padding:0 16px;"
    "background:#111;color:#eee}h1{color:#4fd1c5}button,input[type=submit]{background:#4fd1c5;"
    "color:#111;border:none;padding:10px 18px;border-radius:6px;font-weight:bold;cursor:pointer}"
    ".card{background:#1e1e1e;padding:16px;border-radius:8px;margin:16px 0}</style></head>"
    "<body><h1>EarShot Recovery Loader</h1>"
    "<div class='card'><h3>Upload Main Firmware (ota_0)</h3>"
    "<form id='f'><input type='file' id='bin' accept='.bin' required><br><br>"
    "<button type='submit'>Flash &amp; Reboot</button></form>"
    "<p id='msg'></p></div>"
    "<div class='card'><button onclick=\"fetch('/boot',{method:'POST'}).then(r=>r.text()).then(t=>alert(t))\">"
    "Boot Main App (ota_0)</button></div>"
    "<script>document.getElementById('f').onsubmit=async e=>{"
    "e.preventDefault();const f=document.getElementById('bin').files[0];if(!f)return;"
    "const m=document.getElementById('msg');m.textContent='Uploading '+f.size+' bytes...';"
    "const r=await fetch('/ota',{method:'POST',body:f});"
    "m.textContent=await r.text();};</script></body></html>";

static esp_err_t root_get_handler(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html");
    return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t status_get_handler(httpd_req_t *req)
{
    const esp_partition_t *ota0 = esp_partition_find_first(
        ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
    esp_app_desc_t desc = {0};
    bool ota0_valid = (ota0 != NULL && esp_ota_get_partition_description(ota0, &desc) == ESP_OK);

    char buf[256];
    snprintf(buf, sizeof(buf),
             "{\"mode\":\"recovery\",\"ota0_present\":%s,\"ota0_version\":\"%s\"}",
             ota0_valid ? "true" : "false",
             ota0_valid ? desc.version : "");
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_send(req, buf, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t ota_post_handler(httpd_req_t *req)
{
    const esp_partition_t *ota0 = esp_partition_find_first(
        ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
    if (!ota0) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "ota_0 partition not found");
        return ESP_FAIL;
    }

    if (req->content_len <= 0 || req->content_len > (int)ota0->size) {
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid firmware size");
        return ESP_FAIL;
    }

    esp_ota_handle_t ota_handle = 0;
    esp_err_t err = esp_ota_begin(ota0, OTA_SIZE_UNKNOWN, &ota_handle);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_ota_begin failed: %s", esp_err_to_name(err));
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "esp_ota_begin failed");
        return ESP_FAIL;
    }

    char *buf = malloc(4096);
    if (!buf) {
        esp_ota_abort(ota_handle);
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Out of memory");
        return ESP_FAIL;
    }

    s_ota_in_progress = true;
    int remaining = req->content_len;
    int timeouts = 0;
    while (remaining > 0) {
        int to_read = remaining > 4096 ? 4096 : remaining;
        int received = httpd_req_recv(req, buf, to_read);
        if (received <= 0) {
            if (received == HTTPD_SOCK_ERR_TIMEOUT && ++timeouts < 3) {
                continue;
            }
            s_ota_in_progress = false;
            free(buf);
            esp_ota_abort(ota_handle);
            httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Receive timed out");
            return ESP_FAIL;
        }
        timeouts = 0;
        err = esp_ota_write(ota_handle, buf, received);
        if (err != ESP_OK) {
            s_ota_in_progress = false;
            free(buf);
            esp_ota_abort(ota_handle);
            httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "OTA write failed");
            return ESP_FAIL;
        }
        remaining -= received;
    }
    s_ota_in_progress = false;
    free(buf);

    err = esp_ota_end(ota_handle);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_ota_end failed: %s", esp_err_to_name(err));
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid firmware image");
        return ESP_FAIL;
    }

    err = esp_ota_set_boot_partition(ota0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_ota_set_boot_partition failed: %s", esp_err_to_name(err));
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Failed to set boot partition");
        return ESP_FAIL;
    }

    httpd_resp_sendstr(req, "OTA OK! Rebooting into ota_0...");
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
    return ESP_OK;
}

static esp_err_t boot_post_handler(httpd_req_t *req)
{
    const esp_partition_t *ota0 = esp_partition_find_first(
        ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
    esp_app_desc_t desc = {0};
    if (!ota0 || esp_ota_get_partition_description(ota0, &desc) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "No valid app in ota_0");
        return ESP_FAIL;
    }
    esp_err_t err = esp_ota_set_boot_partition(ota0);
    if (err != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Failed to set boot partition");
        return ESP_FAIL;
    }
    httpd_resp_sendstr(req, "Rebooting into ota_0...");
    vTaskDelay(pdMS_TO_TICKS(300));
    esp_restart();
    return ESP_OK;
}

static void start_http_server(void)
{
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.stack_size = 6144;
    config.lru_purge_enable = true;
    httpd_handle_t server = NULL;
    if (httpd_start(&server, &config) == ESP_OK) {
        httpd_uri_t root = {.uri = "/", .method = HTTP_GET, .handler = root_get_handler};
        httpd_uri_t status = {.uri = "/status", .method = HTTP_GET, .handler = status_get_handler};
        httpd_uri_t ota = {.uri = "/ota", .method = HTTP_POST, .handler = ota_post_handler};
        httpd_uri_t boot = {.uri = "/boot", .method = HTTP_POST, .handler = boot_post_handler};
        httpd_register_uri_handler(server, &root);
        httpd_register_uri_handler(server, &status);
        httpd_register_uri_handler(server, &ota);
        httpd_register_uri_handler(server, &boot);
        ESP_LOGI(TAG, "Recovery HTTP server started on http://192.168.4.1/");
    }
}

static void start_softap(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);

    wifi_config_t wifi_cfg = {
        .ap = {
            .channel = 1,
            .max_connection = 4,
            .authmode = WIFI_AUTH_OPEN,
        },
    };
    snprintf((char *)wifi_cfg.ap.ssid, sizeof(wifi_cfg.ap.ssid),
             "EarShot-Recovery-%02X%02X", mac[4], mac[5]);
    wifi_cfg.ap.ssid_len = strlen((char *)wifi_cfg.ap.ssid);

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &wifi_cfg));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "SoftAP started: SSID=%s (open)", wifi_cfg.ap.ssid);
}

void app_main(void)
{
    ESP_LOGW(TAG, "=== EARSHOT FACTORY RECOVERY LOADER ===");

    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    gpio_config_t rf_cfg = {
        .pin_bit_mask = (1ULL << XIAO_RF_SW_EN_GPIO) | (1ULL << XIAO_ANT_SEL_GPIO),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&rf_cfg);
    gpio_set_level(XIAO_RF_SW_EN_GPIO, 0);
    gpio_set_level(XIAO_ANT_SEL_GPIO, 0);

    gpio_config_t btn_cfg = {
        .pin_bit_mask = (1ULL << PIN_BUTTON),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&btn_cfg);

    start_softap();
    start_http_server();

    int hold_ms = 0;
    int idle_ms = 0;
    while (1) {
        if (s_ota_in_progress) {
            idle_ms = 0;
        } else {
            idle_ms += 500;
            if (idle_ms >= RECOVERY_IDLE_TIMEOUT_MS) {
                const esp_partition_t *ota0 = esp_partition_find_first(
                    ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
                esp_app_desc_t desc = {0};
                if (ota0 && esp_ota_get_partition_description(ota0, &desc) == ESP_OK) {
                    ESP_LOGW(TAG, "Recovery idle timeout (5 min) — rebooting into ota_0");
                    esp_ota_set_boot_partition(ota0);
                    esp_restart();
                }
                idle_ms = 0;
            }
        }

        if (gpio_get_level(PIN_BUTTON) == 0) {
            hold_ms += 500;
            if (hold_ms >= 3000) {
                const esp_partition_t *ota0 = esp_partition_find_first(
                    ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
                esp_app_desc_t desc = {0};
                if (ota0 && esp_ota_get_partition_description(ota0, &desc) == ESP_OK) {
                    ESP_LOGI(TAG, "Button held 3s — booting ota_0");
                    esp_ota_set_boot_partition(ota0);
                    esp_restart();
                }
                hold_ms = 0;
            }
        } else {
            hold_ms = 0;
        }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}
