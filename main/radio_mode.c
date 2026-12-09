#include "radio_mode.h"
#include "nvs.h"
#include "esp_log.h"

static const char *TAG = "RADIO_MODE";
#define NVS_NS  "earshot_sys"
#define NVS_KEY "radio_mode"

radio_mode_t radio_mode_get(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) != ESP_OK) {
        return RADIO_MODE_ZIGBEE;
    }
    uint8_t val = 0;
    esp_err_t err = nvs_get_u8(h, NVS_KEY, &val);
    nvs_close(h);
    if (err != ESP_OK || val > RADIO_MODE_WIFI) {
        return RADIO_MODE_ZIGBEE;
    }
    return (radio_mode_t)val;
}

esp_err_t radio_mode_set(radio_mode_t mode)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NS, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    err = nvs_set_u8(h, NVS_KEY, (uint8_t)mode);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    ESP_LOGI(TAG, "Saved radio_mode=%s (%d)", radio_mode_to_str(mode), (int)mode);
    return err;
}

const char *radio_mode_to_str(radio_mode_t mode)
{
    return (mode == RADIO_MODE_WIFI) ? "wifi" : "zigbee";
}
