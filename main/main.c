#include "esp_ota_ops.h"
#include <stdio.h>
#include "esp_log.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "audio_dsp.h"
#include "status_led.h"
#include "zigbee_node.h"
#include "radio_mode.h"
#include "wifi_node.h"
#include "http_api.h"
#include "ble_prov.h"

static const char *TAG = "EARSHOT_MAIN";

/* Target Hardware Pinout: Rev 1.0 PCBA & Seeed Studio XIAO ESP32-C6 */
#define PIN_I2S_BCLK    GPIO_NUM_0   /* D0 */
#define PIN_I2S_WS      GPIO_NUM_1   /* D1 */
#define PIN_I2S_SD      GPIO_NUM_2   /* D2 */
#define PIN_STATUS_RGB  GPIO_NUM_21  /* D3 */
#define PIN_BUTTON      GPIO_NUM_19  /* D8 */
#define PIN_BUZZER_PWM  GPIO_NUM_20  /* D9 */

static radio_mode_t s_radio_mode = RADIO_MODE_ZIGBEE;

static void play_melody(const earshot_melody_t *mel)
{
    if (mel && mel->configured && mel->note_count > 0) {
        uint32_t total_ms = 400;
        uint8_t nc = mel->note_count <= EARSHOT_MAX_NOTES ? mel->note_count : EARSHOT_MAX_NOTES;
        for (uint8_t i = 0; i < nc; i++) {
            total_ms += (mel->note_dur_ms[i] > 1500 ? 1500 : mel->note_dur_ms[i]);
            if (i > 0) total_ms += (mel->note_gap_ms[i] > 1500 ? 1500 : mel->note_gap_ms[i]);
        }
        audio_dsp_mute_ms(total_ms + 300);
        status_led_play_notes(mel->note_hz, mel->note_dur_ms, mel->note_gap_ms, nc);
    } else {
        audio_dsp_mute_ms(300);
        uint16_t h = 2400, d = 60, g = 0;
        status_led_play_notes(&h, &d, &g, 1);
    }
}

static void preview_active_pattern(void)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    const earshot_pattern_info_t *info = dsp_pattern_info(st.active_pattern);
    ESP_LOGI(TAG, "Previewing active pattern: %s (%s)", info->key, info->label);

    status_led_blink_count(LED_STATE_SLOT_SELECT, (uint8_t)(st.active_pattern + 1));

    if (st.active_pattern == EARSHOT_PAT_CUSTOM) {
        play_melody(&st.custom);
    } else if (info->melody) {
        play_melody(info->melody);
    } else if (st.active_pattern == EARSHOT_PAT_DOORBELL) {
        static const uint16_t hz[2]  = { 1318, 1046 };
        static const uint16_t dur[2] = { 220, 320 };
        static const uint16_t gap[2] = { 0, 80 };
        audio_dsp_mute_ms(950);
        status_led_play_notes(hz, dur, gap, 2);
    } else if (st.active_pattern == EARSHOT_PAT_SMOKE) {
        /* One UL 217 Temporal-3 cycle: 3 x (500 ms on, 500 ms off) */
        static const uint16_t hz[3]  = { 3150, 3150, 3150 };
        static const uint16_t dur[3] = { 500, 500, 500 };
        static const uint16_t gap[3] = { 0, 500, 500 };
        audio_dsp_mute_ms(2800);
        status_led_play_notes(hz, dur, gap, 3);
    } else if (st.active_pattern == EARSHOT_PAT_CO) {
        /* One UL 2034 Temporal-4 cycle: 4 x (100 ms on, 100 ms off) */
        static const uint16_t hz[4]  = { 3150, 3150, 3150, 3150 };
        static const uint16_t dur[4] = { 100, 100, 100, 100 };
        static const uint16_t gap[4] = { 0, 100, 100, 100 };
        audio_dsp_mute_ms(1000);
        status_led_play_notes(hz, dur, gap, 4);
    } else if (st.active_pattern == EARSHOT_PAT_GLASS_BREAK) {
        audio_dsp_mute_ms(1000);
        status_led_play_fx(BUZZER_FX_GLASS);
    } else if (st.active_pattern == EARSHOT_PAT_DOG_BARK) {
        audio_dsp_mute_ms(1500);
        status_led_play_fx(BUZZER_FX_BARK);
    }
}

static void on_detect(earshot_pattern_t pattern, bool active, uint16_t freq_hz)
{
    const earshot_pattern_info_t *info = dsp_pattern_info(pattern);
    ESP_LOGW(TAG, "DETECT [%s] %s (%u Hz)", info->key, active ? "ACTIVE" : "CLEARED", freq_hz);

    if (active) {
        if (info->is_alarm) {
            status_led_set_state(LED_STATE_ALARM);
        } else {
            status_led_set_state(LED_STATE_APPLIANCE_HIT);
        }
    } else {
        status_led_set_state(LED_STATE_IDLE);
    }

    if (s_radio_mode == RADIO_MODE_ZIGBEE) {
        zigbee_node_report_detection(pattern, active, freq_hz);
    }
}

static void on_learn_result(bool success, uint16_t learned_hz, uint8_t note_count)
{
    ESP_LOGI(TAG, "Custom learn %s (%u Hz, %u notes)", success ? "OK" : "TIMEOUT", learned_hz, note_count);
    if (success) {
        audio_dsp_state_t st = {0};
        audio_dsp_get_state(&st);
        status_led_blink_count(LED_STATE_LEARN_OK, 2);
        play_melody(&st.custom);
        if (s_radio_mode == RADIO_MODE_ZIGBEE) {
            zigbee_node_report_pattern(EARSHOT_PAT_CUSTOM);
        }
    } else {
        status_led_set_state(LED_STATE_IDLE);
    }
}

static void on_button_short(void)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    if (st.triggered) {
        audio_dsp_clear_alert();
        return;
    }
    if (st.learning) {
        audio_dsp_cancel_learn();
        status_led_set_state(LED_STATE_IDLE);
        return;
    }
    preview_active_pattern();
}

static void on_button_med(void)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    if (st.learning) return;

    ESP_LOGI(TAG, "Entering LEARN mode for custom pattern");
    status_led_set_state(LED_STATE_LEARNING);
    audio_dsp_start_learn(NULL);
    ble_prov_start_window(300);
}

static void on_button_long(void)
{
    audio_dsp_cancel_learn();
    status_led_set_rgb(96, 0, 128);
    vTaskDelay(pdMS_TO_TICKS(400));
    status_led_set_rgb(0, 0, 0);
    if (s_radio_mode == RADIO_MODE_ZIGBEE) {
        zigbee_node_factory_reset();
    } else {
        wifi_node_clear_credentials();
        esp_restart();
    }
}

static void serial_cmd_task(void *arg)
{
    usb_serial_jtag_driver_config_t cfg = {
        .rx_buffer_size = 256,
        .tx_buffer_size = 2048,
    };
    usb_serial_jtag_driver_install(&cfg);
    uint8_t c = 0;
    while (1) {
        int n = usb_serial_jtag_read_bytes(&c, 1, pdMS_TO_TICKS(100));
        if (n > 0 && c == 'R') {
            audio_dsp_mute_ms(10200);
            status_led_set_state(LED_STATE_LEARNING);
            printf("PCM:BEGIN\n");
            fflush(stdout);
            audio_dsp_dump_pcm(625); /* 10.0s @ 16 kHz */
            vTaskDelay(pdMS_TO_TICKS(10200));
            status_led_set_state(LED_STATE_IDLE);
        } else if (n > 0 && c == 'P') {
            preview_active_pattern();
        } else if (n > 0 && c >= '0' && c < (uint8_t)('0' + EARSHOT_PAT_COUNT)) {
            /* '0'..'7': select the active pattern by index (same path as POST /api/pattern) */
            earshot_pattern_t pat = (earshot_pattern_t)(c - '0');
            audio_dsp_set_pattern(pat);
            char buf[64];
            int len = snprintf(buf, sizeof(buf), "PATTERN %s(%d)\n", dsp_pattern_info(pat)->key, (int)pat);
            usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
        } else if (n > 0 && c == 'S') {
            audio_dsp_state_t st = {0};
            audio_dsp_get_state(&st);
            const earshot_pattern_info_t *info = dsp_pattern_info(st.active_pattern);
            char buf[192];
            int len = snprintf(buf, sizeof(buf),
                               "DSP pattern=%s(%d) trig=%d count=%lu floor=%.1fdBFS last=%uHz snr=%.1fdB sens=%u learn=%d\n",
                               info->key, (int)st.active_pattern, st.triggered, (unsigned long)st.trigger_count,
                               st.noise_floor_dbfs, st.last_freq_hz, st.last_snr_db, st.sensitivity, st.learning);
            usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));

            len = snprintf(buf, sizeof(buf), "CUSTOM [%s] configured=%d notes=%u\n",
                           st.custom.name, st.custom.configured, st.custom.note_count);
            usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
            for (int k = 0; k < st.custom.note_count && k < EARSHOT_MAX_NOTES; k++) {
                len = snprintf(buf, sizeof(buf), "  n%d: %uHz dur=%ums gap=%ums\n",
                               k + 1, st.custom.note_hz[k], st.custom.note_dur_ms[k], st.custom.note_gap_ms[k]);
                usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
            }
        }
    }
}

/* Rollback: an image that hasn't run cleanly for this long gets no "valid" mark, so the bootloader
 * falls back to the factory recovery loader on its next reset. Kept well past init on purpose:
 * Zigbee faults (stale zb_storage) fire after app_main has returned. */
#define APP_VALID_AFTER_MS 30000

static void mark_valid_task(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS(APP_VALID_AFTER_MS));
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
        state == ESP_OTA_IMG_PENDING_VERIFY) {
        ESP_LOGI(TAG, "Up %d s: marking this image valid", APP_VALID_AFTER_MS / 1000);
        esp_ota_mark_app_valid_cancel_rollback();
    }
    vTaskDelete(NULL);
}

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    }
    gpio_install_isr_service(0);

    ESP_ERROR_CHECK(status_led_init(PIN_STATUS_RGB, PIN_BUTTON, PIN_BUZZER_PWM,
                                    on_button_short, on_button_med, on_button_long));
    audio_dsp_init(PIN_I2S_BCLK, PIN_I2S_WS, PIN_I2S_SD, on_detect, on_learn_result);
    xTaskCreate(serial_cmd_task, "ser_cmd", 4096, NULL, 2, NULL);
    xTaskCreate(mark_valid_task, "app_valid", 3072, NULL, 1, NULL);

    s_radio_mode = radio_mode_get();
    ESP_LOGI(TAG, "EarShot booting in %s mode", radio_mode_to_str(s_radio_mode));

    ESP_ERROR_CHECK(ble_prov_init());
    if (s_radio_mode == RADIO_MODE_WIFI) {
        ESP_ERROR_CHECK(wifi_node_init());
        ESP_ERROR_CHECK(http_api_init());
    } else {
        ESP_ERROR_CHECK(zigbee_node_init());
    }
}
