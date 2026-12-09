#include "audio_dsp.h"
#include "driver/i2s_std.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "nvs.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static const char *TAG = "AUDIO_DSP";
static const char *NVS_NS = "earshot_dsp";

#define SAMPLE_RATE_HZ      16000
#define FRAME_SAMPLES       320     /* 20 ms per frame */
#define NUM_GOERTZEL_BINS   10
#define LEARN_TIMEOUT_MS    15000
#define SLOT_ACTIVE_HOLD_MS 5000

static const uint16_t k_bin_freqs[NUM_GOERTZEL_BINS] = {
    1000, 1500, 2000, 2400, 2800, 3100, 3400, 3700, 4000, 4400
};

static i2s_chan_handle_t s_rx_chan = NULL;
static SemaphoreHandle_t s_lock = NULL;
static audio_dsp_state_t s_state = {0};
static audio_alarm_cb_t s_alarm_cb = NULL;
static audio_slot_cb_t  s_slot_cb = NULL;
static audio_learn_cb_t s_learn_cb = NULL;

static uint32_t s_learn_deadline_tick = 0;
static uint32_t s_slot_clear_tick[EARSHOT_MAX_SLOTS] = {0};

static float s_goertzel_coeff[NUM_GOERTZEL_BINS];

static void init_goertzel_coeffs(void)
{
    for (int i = 0; i < NUM_GOERTZEL_BINS; i++) {
        float omega = 2.0f * (float)M_PI * (float)k_bin_freqs[i] / (float)SAMPLE_RATE_HZ;
        s_goertzel_coeff[i] = 2.0f * cosf(omega);
    }
}

static void save_slots_nvs(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_blob(h, "slots", s_state.slots, sizeof(s_state.slots));
        nvs_set_u8(h, "sens", s_state.sensitivity);
        nvs_commit(h);
        nvs_close(h);
    }
}

static void load_slots_nvs(void)
{
    s_state.sensitivity = 6;
    for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
        snprintf(s_state.slots[i].name, EARSHOT_SLOT_NAME_LEN, "Appliance %d", i + 1);
        s_state.slots[i].tolerance_hz = 250;
        s_state.slots[i].min_pulse_ms = 80;
    }

    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) == ESP_OK) {
        size_t sz = sizeof(s_state.slots);
        if (nvs_get_blob(h, "slots", s_state.slots, &sz) == ESP_OK) {
            for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
                s_state.slots[i].active = false;
            }
        }
        uint8_t sens = 6;
        if (nvs_get_u8(h, "sens", &sens) == ESP_OK && sens >= 1 && sens <= 10) {
            s_state.sensitivity = sens;
        }
        nvs_close(h);
    }
}

static void analyze_frame(const int16_t *pcm, size_t n, uint16_t *out_freq, float *out_snr_db)
{
    double total_energy = 1e-6;
    for (size_t i = 0; i < n; i++) {
        double s = (double)pcm[i] / 32768.0;
        total_energy += s * s;
    }
    double avg_energy = total_energy / (double)n;

    double best_power = 0.0;
    uint16_t best_freq = 0;
    for (int b = 0; b < NUM_GOERTZEL_BINS; b++) {
        float coeff = s_goertzel_coeff[b];
        float q1 = 0.0f, q2 = 0.0f;
        for (size_t i = 0; i < n; i++) {
            float x = (float)pcm[i] / 32768.0f;
            float q0 = coeff * q1 - q2 + x;
            q2 = q1;
            q1 = q0;
        }
        double p = (double)(q1 * q1 + q2 * q2 - coeff * q1 * q2) / ((double)n * (double)n);
        if (p > best_power) {
            best_power = p;
            best_freq = k_bin_freqs[b];
        }
    }

    double snr = 10.0 * log10((best_power + 1e-12) / (avg_energy * 0.05 + 1e-12));
    *out_freq = best_freq;
    *out_snr_db = (float)snr;
}

static void dsp_task(void *arg)
{
    int32_t raw_buf[FRAME_SAMPLES];
    int16_t pcm_buf[FRAME_SAMPLES];

    bool tone_on = false;
    uint32_t tone_start_ms = 0;
    uint32_t last_pulse_end_ms = 0;
    uint16_t active_freq = 0;
    int t3_pulses = 0;
    int t4_pulses = 0;

    while (1) {
        size_t bytes_read = 0;
        esp_err_t err = i2s_channel_read(s_rx_chan, raw_buf, sizeof(raw_buf), &bytes_read, pdMS_TO_TICKS(100));
        uint32_t now_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;

        /* Expire active appliance slot pulses */
        xSemaphoreTake(s_lock, portMAX_DELAY);
        for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
            if (s_state.slots[i].active && (int32_t)(xTaskGetTickCount() - s_slot_clear_tick[i]) >= 0) {
                s_state.slots[i].active = false;
                if (s_slot_cb) s_slot_cb(i, false, s_state.slots[i].target_hz);
            }
        }
        if (s_state.learning && (int32_t)(xTaskGetTickCount() - s_learn_deadline_tick) >= 0) {
            int slot = s_state.learning_slot;
            s_state.learning = false;
            s_state.learning_slot = -1;
            xSemaphoreGive(s_lock);
            if (s_learn_cb) s_learn_cb(slot, false, 0);
        } else {
            xSemaphoreGive(s_lock);
        }

        if (err != ESP_OK || bytes_read < sizeof(raw_buf)) {
            continue;
        }

        /* Convert 24-bit left-justified I2S 32-bit slot to 16-bit PCM */
        for (int i = 0; i < FRAME_SAMPLES; i++) {
            pcm_buf[i] = (int16_t)(raw_buf[i] >> 16);
        }

        uint16_t peak_hz = 0;
        float snr_db = 0.0f;
        analyze_frame(pcm_buf, FRAME_SAMPLES, &peak_hz, &snr_db);

        xSemaphoreTake(s_lock, portMAX_DELAY);
        float thresh_db = 16.0f - (float)s_state.sensitivity * 0.8f; /* 8.0 .. 15.2 dB */
        s_state.last_freq_hz = peak_hz;
        s_state.last_snr_db = snr_db;
        bool is_tone = (snr_db >= thresh_db);

        if (is_tone && !tone_on) {
            tone_on = true;
            tone_start_ms = now_ms;
            active_freq = peak_hz;
        } else if (!is_tone && tone_on) {
            tone_on = false;
            uint32_t dur_ms = now_ms - tone_start_ms;
            uint32_t gap_ms = tone_start_ms - last_pulse_end_ms;
            last_pulse_end_ms = now_ms;

            if (s_state.learning && dur_ms >= 60 && s_state.learning_slot >= 0) {
                int slot = s_state.learning_slot;
                s_state.slots[slot].enabled = true;
                s_state.slots[slot].target_hz = active_freq;
                s_state.slots[slot].tolerance_hz = 250;
                s_state.slots[slot].min_pulse_ms = (uint16_t)(dur_ms > 120 ? 80 : 50);
                s_state.learning = false;
                s_state.learning_slot = -1;
                save_slots_nvs();
                xSemaphoreGive(s_lock);
                ESP_LOGI(TAG, "Learned slot %d '%s' @ %u Hz (%lu ms)",
                         slot, s_state.slots[slot].name, active_freq, (unsigned long)dur_ms);
                if (s_learn_cb) s_learn_cb(slot, true, active_freq);
                continue;
            }

            /* Check UL 217 T3 Smoke (~500ms pulse in 2.6-3.8 kHz) */
            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 300 && dur_ms <= 750) {
                t3_pulses = (gap_ms < 800) ? (t3_pulses + 1) : 1;
                if (t3_pulses >= 3 && !s_state.smoke_alarm) {
                    s_state.smoke_alarm = true;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 217 T3 SMOKE ALARM DETECTED (%u Hz)", active_freq);
                    if (s_alarm_cb) s_alarm_cb(true, s_state.co_alarm);
                    continue;
                }
            } else if (gap_ms > 2500) {
                t3_pulses = 0;
            }

            /* Check UL 2034 T4 CO (~100ms pulse in 2.6-3.8 kHz) */
            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 60 && dur_ms <= 220) {
                t4_pulses = (gap_ms < 350) ? (t4_pulses + 1) : 1;
                if (t4_pulses >= 4 && !s_state.co_alarm) {
                    s_state.co_alarm = true;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 2034 T4 CO ALARM DETECTED (%u Hz)", active_freq);
                    if (s_alarm_cb) s_alarm_cb(s_state.smoke_alarm, true);
                    continue;
                }
            } else if (gap_ms > 6000) {
                t4_pulses = 0;
            }

            /* Check learned appliance slots */
            for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
                earshot_slot_t *sl = &s_state.slots[i];
                if (!sl->enabled) continue;
                int diff = abs((int)active_freq - (int)sl->target_hz);
                if (diff <= sl->tolerance_hz && dur_ms >= sl->min_pulse_ms) {
                    sl->active = true;
                    sl->trigger_count++;
                    s_slot_clear_tick[i] = xTaskGetTickCount() + pdMS_TO_TICKS(SLOT_ACTIVE_HOLD_MS);
                    if (s_slot_cb) s_slot_cb(i, true, active_freq);
                }
            }
        }
        xSemaphoreGive(s_lock);
    }
}

esp_err_t audio_dsp_init(int bclk_gpio, int ws_gpio, int sd_gpio,
                         audio_alarm_cb_t alarm_cb,
                         audio_slot_cb_t slot_cb,
                         audio_learn_cb_t learn_cb)
{
    s_lock = xSemaphoreCreateMutex();
    s_alarm_cb = alarm_cb;
    s_slot_cb = slot_cb;
    s_learn_cb = learn_cb;
    init_goertzel_coeffs();
    load_slots_nvs();

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    esp_err_t err = i2s_new_channel(&chan_cfg, NULL, &s_rx_chan);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "i2s_new_channel failed: %s", esp_err_to_name(err));
        return err;
    }

    i2s_std_config_t std_cfg = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(SAMPLE_RATE_HZ),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = bclk_gpio,
            .ws   = ws_gpio,
            .dout = I2S_GPIO_UNUSED,
            .din  = sd_gpio,
            .invert_flags = { .mclk_inv = false, .bclk_inv = false, .ws_inv = false },
        },
    };
    std_cfg.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT;

    err = i2s_channel_init_std_mode(s_rx_chan, &std_cfg);
    if (err == ESP_OK) {
        err = i2s_channel_enable(s_rx_chan);
    }
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "I2S mic init warning (%s) - simulated events still work", esp_err_to_name(err));
        s_state.mic_ready = false;
        return err;
    }

    s_state.mic_ready = true;
    xTaskCreate(dsp_task, "audio_dsp", 4096, NULL, 6, NULL);
    ESP_LOGI(TAG, "I2S MEMS DSP started (16kHz, BCLK=%d WS=%d SD=%d)", bclk_gpio, ws_gpio, sd_gpio);
    return ESP_OK;
}

void audio_dsp_get_state(audio_dsp_state_t *out)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    *out = s_state;
    xSemaphoreGive(s_lock);
}

esp_err_t audio_dsp_start_learn(int slot_idx, const char *name)
{
    if (slot_idx < 0 || slot_idx >= EARSHOT_MAX_SLOTS) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (name && name[0]) {
        snprintf(s_state.slots[slot_idx].name, EARSHOT_SLOT_NAME_LEN, "%s", name);
    }
    s_state.learning = true;
    s_state.learning_slot = slot_idx;
    s_learn_deadline_tick = xTaskGetTickCount() + pdMS_TO_TICKS(LEARN_TIMEOUT_MS);
    xSemaphoreGive(s_lock);
    ESP_LOGI(TAG, "Listening for beep to learn slot %d ('%s')...", slot_idx, s_state.slots[slot_idx].name);
    return ESP_OK;
}

void audio_dsp_cancel_learn(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_state.learning = false;
    s_state.learning_slot = -1;
    xSemaphoreGive(s_lock);
}

esp_err_t audio_dsp_configure_slot(int slot_idx, bool enabled, const char *name,
                                   uint16_t target_hz, uint16_t min_pulse_ms)
{
    if (slot_idx < 0 || slot_idx >= EARSHOT_MAX_SLOTS) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_state.slots[slot_idx].enabled = enabled;
    if (name && name[0]) {
        snprintf(s_state.slots[slot_idx].name, EARSHOT_SLOT_NAME_LEN, "%s", name);
    }
    if (target_hz > 0) s_state.slots[slot_idx].target_hz = target_hz;
    if (min_pulse_ms > 0) s_state.slots[slot_idx].min_pulse_ms = min_pulse_ms;
    save_slots_nvs();
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

esp_err_t audio_dsp_delete_slot(int slot_idx)
{
    if (slot_idx < 0 || slot_idx >= EARSHOT_MAX_SLOTS) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_state.slots[slot_idx].enabled = false;
    s_state.slots[slot_idx].active = false;
    s_state.slots[slot_idx].target_hz = 0;
    s_state.slots[slot_idx].trigger_count = 0;
    snprintf(s_state.slots[slot_idx].name, EARSHOT_SLOT_NAME_LEN, "Appliance %d", slot_idx + 1);
    save_slots_nvs();
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

void audio_dsp_clear_alarms(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    bool had_alarm = s_state.smoke_alarm || s_state.co_alarm;
    s_state.smoke_alarm = false;
    s_state.co_alarm = false;
    xSemaphoreGive(s_lock);
    if (had_alarm && s_alarm_cb) s_alarm_cb(false, false);
}

void audio_dsp_set_sensitivity(uint8_t sensitivity)
{
    if (sensitivity < 1) sensitivity = 1;
    if (sensitivity > 10) sensitivity = 10;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_state.sensitivity = sensitivity;
    save_slots_nvs();
    xSemaphoreGive(s_lock);
}

void audio_dsp_simulate_event(const char *kind, int slot_idx)
{
    if (!kind) return;
    if (strcmp(kind, "smoke") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.smoke_alarm = true;
        xSemaphoreGive(s_lock);
        if (s_alarm_cb) s_alarm_cb(true, s_state.co_alarm);
    } else if (strcmp(kind, "co") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.co_alarm = true;
        xSemaphoreGive(s_lock);
        if (s_alarm_cb) s_alarm_cb(s_state.smoke_alarm, true);
    } else if (strcmp(kind, "slot") == 0 && slot_idx >= 0 && slot_idx < EARSHOT_MAX_SLOTS) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.slots[slot_idx].enabled = true;
        if (s_state.slots[slot_idx].target_hz == 0) s_state.slots[slot_idx].target_hz = 3100;
        s_state.slots[slot_idx].active = true;
        s_state.slots[slot_idx].trigger_count++;
        s_slot_clear_tick[slot_idx] = xTaskGetTickCount() + pdMS_TO_TICKS(SLOT_ACTIVE_HOLD_MS);
        uint16_t f = s_state.slots[slot_idx].target_hz;
        xSemaphoreGive(s_lock);
        if (s_slot_cb) s_slot_cb(slot_idx, true, f);
    }
}
