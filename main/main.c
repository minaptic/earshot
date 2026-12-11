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

/* Target Hardware Pinout: Seeed Studio XIAO ESP32-C6 */
#define PIN_I2S_BCLK    GPIO_NUM_0   /* D0 */
#define PIN_I2S_WS      GPIO_NUM_1   /* D1 */
#define PIN_I2S_SD      GPIO_NUM_2   /* D2 */
#define PIN_STATUS_RGB  GPIO_NUM_21  /* D3 */
#define PIN_BUTTON      GPIO_NUM_19  /* D8 */
#define PIN_BUZZER_PWM  GPIO_NUM_20  /* D9 */

static radio_mode_t s_radio_mode = RADIO_MODE_ZIGBEE;
static int s_selected_slot = -1;

static void on_alarm(bool smoke, bool co, bool glass_break)
{
    ESP_LOGW(TAG, "ALARM EVENT: smoke=%d co=%d glass=%d", smoke, co, glass_break);
    status_led_set_state((smoke || co || glass_break) ? LED_STATE_ALARM : LED_STATE_IDLE);
    if (s_radio_mode == RADIO_MODE_ZIGBEE) {
        zigbee_node_report_alarm(smoke, co, glass_break);
    }
}

static void on_acoustic_event(bool doorbell, bool water_running, bool bark_alert)
{
    ESP_LOGI(TAG, "EVENT: doorbell=%d water=%d bark=%d", doorbell, water_running, bark_alert);
    if (doorbell || bark_alert) {
        status_led_set_state(LED_STATE_APPLIANCE_HIT);
    }
    if (s_radio_mode == RADIO_MODE_ZIGBEE) {
        zigbee_node_report_events(doorbell, water_running, bark_alert);
    }
}

static void play_slot_melody(int slot_idx)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    if (slot_idx >= 0 && slot_idx < EARSHOT_MAX_SLOTS && st.slots[slot_idx].note_count > 0) {
        earshot_slot_t *sl = &st.slots[slot_idx];
        uint32_t total_ms = 400;
        for (uint8_t i = 0; i < sl->note_count && i < EARSHOT_MAX_NOTES; i++) {
            total_ms += (sl->note_dur_ms[i] > 1500 ? 1500 : sl->note_dur_ms[i]);
            if (i > 0) total_ms += (sl->note_gap_ms[i] > 1500 ? 1500 : sl->note_gap_ms[i]);
        }
        audio_dsp_mute_ms(total_ms + 300);
        status_led_play_notes(sl->note_hz, sl->note_dur_ms, sl->note_gap_ms, sl->note_count);
    } else {
        audio_dsp_mute_ms(300);
        uint16_t h = 2400, d = 60, g = 0;
        status_led_play_notes(&h, &d, &g, 1);
    }
}

static void on_slot_trigger(int slot_idx, bool active, uint16_t freq_hz)
{
    ESP_LOGI(TAG, "Slot %d %s (%u Hz)", slot_idx, active ? "ACTIVE" : "CLEARED", freq_hz);
    if (active) {
        status_led_blink_count(LED_STATE_APPLIANCE_HIT, (uint8_t)(slot_idx + 1));
        play_slot_melody(slot_idx);
    }
    if (s_radio_mode == RADIO_MODE_ZIGBEE) {
        zigbee_node_report_slot(slot_idx, active, freq_hz);
    }
}

static void on_learn_result(int slot_idx, bool success, uint16_t learned_hz)
{
    ESP_LOGI(TAG, "Learn slot %d %s (%u Hz)", slot_idx, success ? "OK" : "TIMEOUT", learned_hz);
    if (success) {
        status_led_blink_count(LED_STATE_LEARN_OK, (uint8_t)(slot_idx + 1));
        play_slot_melody(slot_idx);
    } else {
        status_led_set_state(LED_STATE_IDLE);
    }
}

static void on_button_short(void)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    if (st.smoke_alarm || st.co_alarm || st.glass_break || st.water_running) {
        audio_dsp_clear_alarms();
        return;
    }
    if (st.learning) {
        audio_dsp_cancel_learn();
        status_led_set_state(LED_STATE_IDLE);
        return;
    }
    /* Cycle through user slots 0..3 with CYAN blinks + melody preview if occupied */
    s_selected_slot = (s_selected_slot + 1) % EARSHOT_MAX_SLOTS;
    ESP_LOGI(TAG, "Selected slot %d (occupied=%d, notes=%u)",
             s_selected_slot, st.slots[s_selected_slot].enabled, st.slots[s_selected_slot].note_count);
    status_led_blink_count(LED_STATE_SLOT_SELECT, (uint8_t)(s_selected_slot + 1));
    if (st.slots[s_selected_slot].enabled && st.slots[s_selected_slot].note_count > 0) {
        play_slot_melody(s_selected_slot);
    }
}

static void on_button_med(void)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    if (st.learning) return;

    int target_slot = s_selected_slot;
    if (target_slot < 0 || target_slot >= EARSHOT_MAX_SLOTS) {
        target_slot = 0;
        for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
            if (!st.slots[i].enabled) {
                target_slot = i;
                break;
            }
        }
        s_selected_slot = target_slot;
    }
    ESP_LOGI(TAG, "Entering LEARN mode for slot %d", target_slot);
    status_led_set_state(LED_STATE_LEARNING);
    audio_dsp_start_learn(target_slot, NULL);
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
            play_slot_melody(0);
        } else if (n > 0 && c == 'S') {
            audio_dsp_state_t st = {0};
            audio_dsp_get_state(&st);
            char buf[160];
            int len = snprintf(buf, sizeof(buf), "DSP floor=%.1fdBFS last=%uHz snr=%.1fdB learn=%d\n",
                               st.noise_floor_dbfs, st.last_freq_hz, st.last_snr_db, st.learning);
            usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
            for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
                earshot_slot_t *sl = &st.slots[i];
                len = snprintf(buf, sizeof(buf), "SLOT %d [%s] en=%d notes=%u trig=%lu\n",
                               i, sl->name, sl->enabled, sl->note_count, (unsigned long)sl->trigger_count);
                usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
                for (int k = 0; k < sl->note_count && k < EARSHOT_MAX_NOTES; k++) {
                    len = snprintf(buf, sizeof(buf), "  n%d: %uHz dur=%ums gap=%ums\n",
                                   k + 1, sl->note_hz[k], sl->note_dur_ms[k], sl->note_gap_ms[k]);
                    usb_serial_jtag_write_bytes(buf, len, pdMS_TO_TICKS(20));
                }
            }
        }
    }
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
    audio_dsp_init(PIN_I2S_BCLK, PIN_I2S_WS, PIN_I2S_SD,
                   on_alarm, on_slot_trigger, on_learn_result, on_acoustic_event);
    xTaskCreate(serial_cmd_task, "ser_cmd", 4096, NULL, 2, NULL);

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
