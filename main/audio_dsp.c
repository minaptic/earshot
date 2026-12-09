#include "audio_dsp.h"
#include "driver/i2s_std.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "nvs.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *TAG = "AUDIO_DSP";
static const char *NVS_NS = "earshot_dsp";

#define SAMPLE_RATE_HZ       16000
#define FRAME_SAMPLES        320     /* 20 ms per frame */
#define NUM_GOERTZEL_BINS    14
#define LEARN_TIMEOUT_MS     15000
#define EVENT_HOLD_MS        5000
#define WATER_HOLD_TRIG_MS   30000   /* 30s continuous hiss -> running water alert */

/* Covers doorbell chimes (523-988 Hz), appliances (1.2-4.4 kHz), and UL 217/2034 (2.8-3.7 kHz) */
static const uint16_t k_bin_freqs[NUM_GOERTZEL_BINS] = {
    523, 659, 784, 988, 1200, 1500, 2000, 2400, 2800, 3100, 3400, 3700, 4000, 4400
};

static i2s_chan_handle_t s_rx_chan = NULL;
static SemaphoreHandle_t s_lock = NULL;
static audio_dsp_state_t s_state = {0};
static audio_alarm_cb_t s_alarm_cb = NULL;
static audio_slot_cb_t  s_slot_cb = NULL;
static audio_learn_cb_t s_learn_cb = NULL;
static audio_event_cb_t s_event_cb = NULL;

static uint32_t s_learn_deadline_tick = 0;
static uint32_t s_slot_clear_tick[EARSHOT_MAX_SLOTS] = {0};
static uint32_t s_doorbell_clear_tick = 0;
static uint32_t s_bark_clear_tick = 0;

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

typedef struct {
    uint16_t peak_hz;
    float    snr_db;
    float    rms;
    float    crest;
    float    hf_ratio;
    float    zcr;
} frame_features_t;

static void analyze_frame(const int16_t *pcm, size_t n, frame_features_t *out)
{
    double total_energy = 1e-9;
    double hf_energy = 0.0;
    float peak_abs = 0.0f;
    float prev_x = 0.0f;
    int zero_crossings = 0;

    for (size_t i = 0; i < n; i++) {
        float x = (float)pcm[i] / 32768.0f;
        float ax = fabsf(x);
        if (ax > peak_abs) peak_abs = ax;
        total_energy += (double)x * (double)x;

        /* Simple 1st-order difference (~high-pass > 2.5 kHz at 16 kHz) */
        float diff = x - prev_x;
        hf_energy += (double)diff * (double)diff * 0.25;
        if ((x >= 0.0f && prev_x < 0.0f) || (x < 0.0f && prev_x >= 0.0f)) {
            zero_crossings++;
        }
        prev_x = x;
    }

    double avg_energy = total_energy / (double)n;
    float rms = (float)sqrt(avg_energy);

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

    out->peak_hz = best_freq;
    out->snr_db = (float)(10.0 * log10((best_power + 1e-12) / (avg_energy * 0.05 + 1e-12)));
    out->rms = rms;
    out->crest = (rms > 1e-5f) ? (peak_abs / rms) : 1.0f;
    out->hf_ratio = (float)(hf_energy / total_energy);
    out->zcr = (float)zero_crossings / (float)n;
}

static void dsp_task(void *arg)
{
    int32_t raw_buf[FRAME_SAMPLES];
    int16_t pcm_buf[FRAME_SAMPLES];

    float noise_floor = 0.004f;

    /* Tone / cadence state */
    bool tone_on = false;
    uint32_t tone_start_ms = 0;
    uint32_t last_pulse_end_ms = 0;
    uint16_t active_freq = 0;
    int t3_pulses = 0;
    int t4_pulses = 0;

    /* Doorbell 2-tone state */
    uint16_t chime_f1 = 0;
    uint32_t chime_f1_end_ms = 0;

    /* Glass break 2-stage state */
    bool glass_armed = false;
    uint32_t glass_arm_ms = 0;
    uint32_t glass_shatter_ms = 0;

    /* Running water hiss state */
    uint32_t water_start_ms = 0;
    uint32_t water_quiet_ms = 0;

    /* Bark burst state */
    bool burst_on = false;
    uint32_t burst_start_ms = 0;
    uint32_t bark_window_start_ms = 0;
    int bark_bursts = 0;

    while (1) {
        size_t bytes_read = 0;
        esp_err_t err = i2s_channel_read(s_rx_chan, raw_buf, sizeof(raw_buf), &bytes_read, pdMS_TO_TICKS(100));
        uint32_t now_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;

        /* Expire pulsed states & learn timeout */
        bool ev_changed = false;
        xSemaphoreTake(s_lock, portMAX_DELAY);
        for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
            if (s_state.slots[i].active && (int32_t)(xTaskGetTickCount() - s_slot_clear_tick[i]) >= 0) {
                s_state.slots[i].active = false;
                if (s_slot_cb) s_slot_cb(i, false, s_state.slots[i].target_hz);
            }
        }
        if (s_state.doorbell && (int32_t)(xTaskGetTickCount() - s_doorbell_clear_tick) >= 0) {
            s_state.doorbell = false;
            ev_changed = true;
        }
        if (s_state.bark_alert && (int32_t)(xTaskGetTickCount() - s_bark_clear_tick) >= 0) {
            s_state.bark_alert = false;
            ev_changed = true;
        }
        if (s_state.learning && (int32_t)(xTaskGetTickCount() - s_learn_deadline_tick) >= 0) {
            int slot = s_state.learning_slot;
            s_state.learning = false;
            s_state.learning_slot = -1;
            xSemaphoreGive(s_lock);
            if (s_learn_cb) s_learn_cb(slot, false, 0);
        } else {
            bool db = s_state.doorbell, wr = s_state.water_running, bk = s_state.bark_alert;
            xSemaphoreGive(s_lock);
            if (ev_changed && s_event_cb) s_event_cb(db, wr, bk);
        }

        if (err != ESP_OK || bytes_read < sizeof(raw_buf)) {
            continue;
        }

        for (int i = 0; i < FRAME_SAMPLES; i++) {
            pcm_buf[i] = (int16_t)(raw_buf[i] >> 16);
        }

        frame_features_t f = {0};
        analyze_frame(pcm_buf, FRAME_SAMPLES, &f);

        /* Adaptive noise floor tracks quiet frames slowly */
        if (f.rms < noise_floor * 2.0f) {
            noise_floor = noise_floor * 0.98f + f.rms * 0.02f;
            if (noise_floor < 0.001f) noise_floor = 0.001f;
        }

        xSemaphoreTake(s_lock, portMAX_DELAY);
        float sens_scale = 1.6f - (float)s_state.sensitivity * 0.08f; /* 0.8 .. 1.52 */
        float thresh_db = 16.0f - (float)s_state.sensitivity * 0.8f;
        s_state.last_freq_hz = f.peak_hz;
        s_state.last_snr_db = f.snr_db;
        s_state.noise_floor_dbfs = 20.0f * log10f(noise_floor + 1e-6f);

        bool above_floor = (f.rms > noise_floor * (2.2f * sens_scale));
        bool is_tone = (f.snr_db >= thresh_db) && above_floor;

        /* --- 1. Tonal Pulses: Learn Mode, Smoke T3, CO T4, Appliances, Doorbell --- */
        if (is_tone && !tone_on) {
            tone_on = true;
            tone_start_ms = now_ms;
            active_freq = f.peak_hz;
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

            /* UL 217 T3 Smoke */
            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 300 && dur_ms <= 750) {
                t3_pulses = (gap_ms < 800) ? (t3_pulses + 1) : 1;
                if (t3_pulses >= 3 && !s_state.smoke_alarm) {
                    s_state.smoke_alarm = true;
                    bool co = s_state.co_alarm, gl = s_state.glass_break;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 217 T3 SMOKE ALARM (%u Hz)", active_freq);
                    if (s_alarm_cb) s_alarm_cb(true, co, gl);
                    continue;
                }
            } else if (gap_ms > 2500) {
                t3_pulses = 0;
            }

            /* UL 2034 T4 CO */
            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 60 && dur_ms <= 220) {
                t4_pulses = (gap_ms < 350) ? (t4_pulses + 1) : 1;
                if (t4_pulses >= 4 && !s_state.co_alarm) {
                    s_state.co_alarm = true;
                    bool sm = s_state.smoke_alarm, gl = s_state.glass_break;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 2034 T4 CO ALARM (%u Hz)", active_freq);
                    if (s_alarm_cb) s_alarm_cb(sm, true, gl);
                    continue;
                }
            } else if (gap_ms > 6000) {
                t4_pulses = 0;
            }

            /* 2-Tone Doorbell Chime (500-2200 Hz, 2 distinct notes < 600 ms apart) */
            if (active_freq >= 500 && active_freq <= 2200 && dur_ms >= 120 && dur_ms <= 1000) {
                if (chime_f1 > 0 && (tone_start_ms - chime_f1_end_ms) <= 600 &&
                    abs((int)active_freq - (int)chime_f1) >= 100) {
                    s_state.doorbell = true;
                    s_state.doorbell_count++;
                    s_doorbell_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
                    chime_f1 = 0;
                    ESP_LOGI(TAG, "Doorbell 2-tone chime detected (%u Hz -> %u Hz)", chime_f1, active_freq);
                    if (s_event_cb) s_event_cb(true, s_state.water_running, s_state.bark_alert);
                } else {
                    chime_f1 = active_freq;
                    chime_f1_end_ms = now_ms;
                }
            }

            /* Learned Appliance Slots */
            for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
                earshot_slot_t *sl = &s_state.slots[i];
                if (!sl->enabled) continue;
                int diff = abs((int)active_freq - (int)sl->target_hz);
                if (diff <= sl->tolerance_hz && dur_ms >= sl->min_pulse_ms) {
                    sl->active = true;
                    sl->trigger_count++;
                    s_slot_clear_tick[i] = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
                    if (s_slot_cb) s_slot_cb(i, true, active_freq);
                }
            }
        }

        /* --- 2. Glass Break (Stage 1: Impulse + Stage 2: Broadband HF Shatter) --- */
        if (!glass_armed) {
            if (f.rms > noise_floor * (6.0f * sens_scale) && f.crest > 3.6f && f.hf_ratio > 0.30f) {
                glass_armed = true;
                glass_arm_ms = now_ms;
                glass_shatter_ms = 0;
            }
        } else {
            if ((now_ms - glass_arm_ms) > 700) {
                glass_armed = false;
            } else if (f.rms > noise_floor * (2.5f * sens_scale) && f.hf_ratio > 0.35f && f.snr_db < 10.0f) {
                glass_shatter_ms += 20;
                if (glass_shatter_ms >= 140 && !s_state.glass_break) {
                    s_state.glass_break = true;
                    glass_armed = false;
                    bool sm = s_state.smoke_alarm, co = s_state.co_alarm;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "GLASS BREAK DETECTED (HF ratio=%.2f)", f.hf_ratio);
                    if (s_alarm_cb) s_alarm_cb(sm, co, true);
                    continue;
                }
            }
        }

        /* --- 3. Sustained Running Water / Leak Hiss --- */
        bool is_hiss = (f.rms > noise_floor * (2.2f * sens_scale)) &&
                       (f.hf_ratio > 0.28f) && (f.snr_db < 9.0f) && (f.crest < 3.2f);
        if (is_hiss) {
            if (water_start_ms == 0) water_start_ms = now_ms;
            water_quiet_ms = 0;
            if (!s_state.water_running && (now_ms - water_start_ms) >= WATER_HOLD_TRIG_MS) {
                s_state.water_running = true;
                ESP_LOGW(TAG, "SUSTAINED RUNNING WATER / HISS DETECTED");
                if (s_event_cb) s_event_cb(s_state.doorbell, true, s_state.bark_alert);
            }
        } else if (water_start_ms > 0) {
            water_quiet_ms += 20;
            if (water_quiet_ms >= 2000) {
                water_start_ms = 0;
                if (s_state.water_running) {
                    s_state.water_running = false;
                    if (s_event_cb) s_event_cb(s_state.doorbell, false, s_state.bark_alert);
                }
            }
        }

        /* --- 4. Dog Bark / Sharp Vocalization Bursts --- */
        bool is_burst = (f.rms > noise_floor * (5.0f * sens_scale)) && (f.snr_db < 12.0f) && (f.zcr < 0.35f);
        if (is_burst && !burst_on) {
            burst_on = true;
            burst_start_ms = now_ms;
        } else if (!is_burst && burst_on) {
            burst_on = false;
            uint32_t bdur = now_ms - burst_start_ms;
            if (bdur >= 80 && bdur <= 400) {
                if (bark_bursts == 0 || (now_ms - bark_window_start_ms) > 4000) {
                    bark_window_start_ms = now_ms;
                    bark_bursts = 1;
                } else {
                    bark_bursts++;
                    if (bark_bursts >= 3) {
                        bark_bursts = 0;
                        s_state.bark_alert = true;
                        s_state.bark_count++;
                        s_bark_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
                        ESP_LOGI(TAG, "Dog bark / loud burst pattern detected");
                        if (s_event_cb) s_event_cb(s_state.doorbell, s_state.water_running, true);
                    }
                }
            }
        }

        xSemaphoreGive(s_lock);
    }
}

esp_err_t audio_dsp_init(int bclk_gpio, int ws_gpio, int sd_gpio,
                         audio_alarm_cb_t alarm_cb,
                         audio_slot_cb_t slot_cb,
                         audio_learn_cb_t learn_cb,
                         audio_event_cb_t event_cb)
{
    s_lock = xSemaphoreCreateMutex();
    s_alarm_cb = alarm_cb;
    s_slot_cb = slot_cb;
    s_learn_cb = learn_cb;
    s_event_cb = event_cb;
    init_goertzel_coeffs();
    load_slots_nvs();

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    esp_err_t err = i2s_new_channel(&chan_cfg, NULL, &s_rx_chan);
    if (err != ESP_OK) return err;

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
    if (err == ESP_OK) err = i2s_channel_enable(s_rx_chan);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "I2S mic init warning (%s) - simulated events still work", esp_err_to_name(err));
        s_state.mic_ready = false;
        return err;
    }

    s_state.mic_ready = true;
    xTaskCreate(dsp_task, "audio_dsp", 4096, NULL, 6, NULL);
    ESP_LOGI(TAG, "I2S MEMS DSP started (16kHz, 14-bin Goertzel + Glass/Doorbell/Water/Bark)");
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
    if (name && name[0]) snprintf(s_state.slots[slot_idx].name, EARSHOT_SLOT_NAME_LEN, "%s", name);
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
    bool had_alarm = s_state.smoke_alarm || s_state.co_alarm || s_state.glass_break;
    s_state.smoke_alarm = false;
    s_state.co_alarm = false;
    s_state.glass_break = false;
    s_state.water_running = false;
    xSemaphoreGive(s_lock);
    if (had_alarm && s_alarm_cb) s_alarm_cb(false, false, false);
    if (s_event_cb) s_event_cb(s_state.doorbell, false, s_state.bark_alert);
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
        bool co = s_state.co_alarm, gl = s_state.glass_break;
        xSemaphoreGive(s_lock);
        if (s_alarm_cb) s_alarm_cb(true, co, gl);
    } else if (strcmp(kind, "co") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.co_alarm = true;
        bool sm = s_state.smoke_alarm, gl = s_state.glass_break;
        xSemaphoreGive(s_lock);
        if (s_alarm_cb) s_alarm_cb(sm, true, gl);
    } else if (strcmp(kind, "glass") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.glass_break = true;
        bool sm = s_state.smoke_alarm, co = s_state.co_alarm;
        xSemaphoreGive(s_lock);
        if (s_alarm_cb) s_alarm_cb(sm, co, true);
    } else if (strcmp(kind, "doorbell") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.doorbell = true;
        s_state.doorbell_count++;
        s_doorbell_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
        bool wr = s_state.water_running, bk = s_state.bark_alert;
        xSemaphoreGive(s_lock);
        if (s_event_cb) s_event_cb(true, wr, bk);
    } else if (strcmp(kind, "water") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.water_running = true;
        bool db = s_state.doorbell, bk = s_state.bark_alert;
        xSemaphoreGive(s_lock);
        if (s_event_cb) s_event_cb(db, true, bk);
    } else if (strcmp(kind, "bark") == 0) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.bark_alert = true;
        s_state.bark_count++;
        s_bark_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
        bool db = s_state.doorbell, wr = s_state.water_running;
        xSemaphoreGive(s_lock);
        if (s_event_cb) s_event_cb(db, wr, true);
    } else if (strcmp(kind, "slot") == 0 && slot_idx >= 0 && slot_idx < EARSHOT_MAX_SLOTS) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_state.slots[slot_idx].enabled = true;
        if (s_state.slots[slot_idx].target_hz == 0) s_state.slots[slot_idx].target_hz = 3100;
        s_state.slots[slot_idx].active = true;
        s_state.slots[slot_idx].trigger_count++;
        s_slot_clear_tick[slot_idx] = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
        uint16_t f = s_state.slots[slot_idx].target_hz;
        xSemaphoreGive(s_lock);
        if (s_slot_cb) s_slot_cb(slot_idx, true, f);
    }
}
