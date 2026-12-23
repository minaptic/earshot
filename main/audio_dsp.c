#include "audio_dsp.h"
#include "driver/i2s_std.h"
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "nvs.h"
#include <stdio.h>
#include <string.h>

static const char *TAG = "AUDIO_DSP";
static const char *NVS_NS = "earshot_dsp";

#define EVENT_HOLD_MS 5000

static i2s_chan_handle_t  s_rx_chan = NULL;
static SemaphoreHandle_t  s_lock = NULL;
static dsp_engine_t       s_eng;
static bool               s_mic_ready = false;
static bool               s_triggered = false;
static uint32_t           s_trigger_count = 0;
static uint16_t           s_trigger_freq_hz = 0;
static uint32_t           s_clear_tick = 0;
static audio_detect_cb_t  s_detect_cb = NULL;
static audio_learn_cb_t   s_learn_cb = NULL;

static volatile uint32_t  s_mute_until_tick = 0;
static volatile uint16_t  s_dump_frames = 0;

static void save_config_nvs(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_u8(h, "pat_v5", (uint8_t)s_eng.active_pattern);
        nvs_set_u8(h, "sens", s_eng.sensitivity);
        nvs_set_blob(h, "custom_v6", &s_eng.custom, sizeof(s_eng.custom));
        nvs_commit(h);
        nvs_close(h);
    }
}

static void load_config_nvs(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) == ESP_OK) {
        uint8_t pat = (uint8_t)EARSHOT_PAT_SMOKE;
        if (nvs_get_u8(h, "pat_v5", &pat) == ESP_OK && pat < EARSHOT_PAT_COUNT) {
            s_eng.active_pattern = (earshot_pattern_t)pat;
        }
        uint8_t sens = 6;
        if (nvs_get_u8(h, "sens", &sens) == ESP_OK && sens >= 1 && sens <= 10) {
            s_eng.sensitivity = sens;
        }
        size_t sz = sizeof(s_eng.custom);
        if (nvs_get_blob(h, "custom_v6", &s_eng.custom, &sz) != ESP_OK) {
            /* Migrate legacy v5 melody blob (trailing profile/cadence fields stay zero = melody) */
            sz = sizeof(s_eng.custom);
            nvs_get_blob(h, "custom_v5", &s_eng.custom, &sz);
        }
        nvs_close(h);
    }
}

static void dump_pcm_frame_b64(const int16_t *pcm, size_t samples)
{
    static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    static char line[720];
    const uint8_t *in = (const uint8_t *)pcm;
    size_t len = samples * sizeof(int16_t);
    size_t o = 0;
    line[o++] = 'P'; line[o++] = 'C'; line[o++] = 'M'; line[o++] = ':';
    for (size_t i = 0; i < len; i += 3) {
        uint32_t v = ((uint32_t)in[i]) << 16;
        if (i + 1 < len) v |= ((uint32_t)in[i + 1]) << 8;
        if (i + 2 < len) v |= (uint32_t)in[i + 2];
        line[o++] = tbl[(v >> 18) & 0x3F];
        line[o++] = tbl[(v >> 12) & 0x3F];
        line[o++] = (i + 1 < len) ? tbl[(v >> 6) & 0x3F] : '=';
        line[o++] = (i + 2 < len) ? tbl[v & 0x3F] : '=';
    }
    line[o++] = '\n';
    line[o] = '\0';
    usb_serial_jtag_write_bytes(line, o, pdMS_TO_TICKS(5));
}

static void dsp_task(void *arg)
{
    int32_t raw_buf[DSP_FRAME_SAMPLES];
    int16_t pcm_buf[DSP_FRAME_SAMPLES];
    uint32_t boot_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;

    while (1) {
        size_t bytes_read = 0;
        esp_err_t err = i2s_channel_read(s_rx_chan, raw_buf, sizeof(raw_buf), &bytes_read, pdMS_TO_TICKS(500));
        uint32_t now_tick = xTaskGetTickCount();
        uint32_t now_ms = now_tick * portTICK_PERIOD_MS;

        /* Expire pulsed (non-alarm) triggers */
        bool cleared = false;
        earshot_pattern_t cleared_pat = EARSHOT_PAT_SMOKE;
        uint16_t cleared_freq = 0;

        xSemaphoreTake(s_lock, portMAX_DELAY);
        const earshot_pattern_info_t *info = dsp_pattern_info(s_eng.active_pattern);
        if (s_triggered && !info->is_alarm && (int32_t)(now_tick - s_clear_tick) >= 0) {
            s_triggered = false;
            cleared = true;
            cleared_pat = s_eng.active_pattern;
            cleared_freq = s_trigger_freq_hz;
        }
        xSemaphoreGive(s_lock);

        if (cleared && s_detect_cb) {
            s_detect_cb(cleared_pat, false, cleared_freq);
        }

        if (err != ESP_OK || bytes_read < sizeof(raw_buf)) {
            static uint32_t s_err_log_ms = 0;
            if ((now_ms - s_err_log_ms) >= 2000) {
                s_err_log_ms = now_ms;
                ESP_LOGW(TAG, "i2s_channel_read err=%s bytes=%u", esp_err_to_name(err), (unsigned)bytes_read);
            }
            continue;
        }

        for (int i = 0; i < DSP_FRAME_SAMPLES; i++) {
            pcm_buf[i] = (int16_t)(raw_buf[i] >> 16);
        }

        if (s_dump_frames > 0) {
            dump_pcm_frame_b64(pcm_buf, DSP_FRAME_SAMPLES);
            s_dump_frames--;
            if (s_dump_frames == 0) {
                const char end_msg[] = "PCM:END\n";
                usb_serial_jtag_write_bytes(end_msg, sizeof(end_msg) - 1, pdMS_TO_TICKS(5));
                esp_log_level_set("*", ESP_LOG_INFO);
            }
        }

        if ((now_ms - boot_ms) < 1500) continue;
        if ((int32_t)(now_tick - s_mute_until_tick) < 0) {
            xSemaphoreTake(s_lock, portMAX_DELAY);
            s_eng.tone_on = false;
            xSemaphoreGive(s_lock);
            continue;
        }

        dsp_frame_result_t res = {0};
        dsp_frame_features_t feat = {0};
        earshot_pattern_t pat_snapshot = EARSHOT_PAT_SMOKE;
        bool should_notify_trigger = false;

        xSemaphoreTake(s_lock, portMAX_DELAY);
        dsp_engine_process_frame(&s_eng, pcm_buf, now_ms, &res, &feat);
        pat_snapshot = s_eng.active_pattern;

        if (s_eng.learning) {
            static uint32_t s_last_dbg_ms = 0;
            if ((now_ms - s_last_dbg_ms) >= 500) {
                s_last_dbg_ms = now_ms;
                float thresh_db = 18.0f - (float)s_eng.sensitivity * 0.65f;
                ESP_LOGI(TAG, "LEARN: rms=%.4f floor=%.4f peak=%uHz tonal=%.1fdB (thresh=%.1fdB)",
                         feat.rms, s_eng.noise_floor, feat.peak_hz, feat.tonal_db, thresh_db);
            }
        }

        if (res.learn_complete) {
            s_triggered = false;
            save_config_nvs();
        } else if (res.triggered) {
            const earshot_pattern_info_t *pinfo = dsp_pattern_info(pat_snapshot);
            if (!pinfo->is_alarm || !s_triggered) {
                s_triggered = true;
                s_trigger_count++;
                s_trigger_freq_hz = res.trigger_freq_hz;
                if (!pinfo->is_alarm) {
                    s_clear_tick = now_tick + pdMS_TO_TICKS(EVENT_HOLD_MS);
                }
                should_notify_trigger = true;
            }
        }
        xSemaphoreGive(s_lock);

        if (res.note_learned) {
            ESP_LOGI(TAG, "LEARN note %u/%u: %u Hz (%u ms, gap %u ms)",
                     res.learn_note_idx, EARSHOT_MAX_NOTES,
                     res.last_note_hz, res.last_note_dur_ms, res.last_note_gap_ms);
        }
        if (res.learn_complete) {
            ESP_LOGI(TAG, "Learned custom pattern: %u notes (first=%u Hz)",
                     res.learned_note_count, res.learned_freq_hz);
            if (s_learn_cb) s_learn_cb(true, res.learned_freq_hz, res.learned_note_count);
        } else if (res.learn_timeout) {
            ESP_LOGW(TAG, "Learn mode timed out");
            if (s_learn_cb) s_learn_cb(false, 0, 0);
        } else if (should_notify_trigger) {
            const earshot_pattern_info_t *pinfo = dsp_pattern_info(pat_snapshot);
            ESP_LOGW(TAG, "DETECTED [%s] (%u Hz)", pinfo->label, res.trigger_freq_hz);
            if (s_detect_cb) s_detect_cb(pat_snapshot, true, res.trigger_freq_hz);
        }
    }
}

esp_err_t audio_dsp_init(int bclk_gpio, int ws_gpio, int sd_gpio,
                         audio_detect_cb_t detect_cb,
                         audio_learn_cb_t learn_cb)
{
    s_lock = xSemaphoreCreateMutex();
    s_detect_cb = detect_cb;
    s_learn_cb = learn_cb;
    dsp_engine_init(&s_eng);
    load_config_nvs();

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = 6;
    chan_cfg.dma_frame_num = DSP_FRAME_SAMPLES;
    esp_err_t err = i2s_new_channel(&chan_cfg, NULL, &s_rx_chan);
    if (err != ESP_OK) return err;

    i2s_std_config_t std_cfg = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(DSP_SAMPLE_RATE_HZ),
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
        s_mic_ready = false;
        return err;
    }

    s_mic_ready = true;
    xTaskCreate(dsp_task, "audio_dsp", 6144, NULL, 6, NULL);
    ESP_LOGI(TAG, "Audio DSP started (16kHz, 256-pt FFT, active=%s)",
             dsp_pattern_info(s_eng.active_pattern)->key);
    return ESP_OK;
}

void audio_dsp_get_state(audio_dsp_state_t *out)
{
    if (!out) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    out->mic_ready        = s_mic_ready;
    out->active_pattern   = s_eng.active_pattern;
    out->triggered        = s_triggered;
    out->trigger_count    = s_trigger_count;
    out->learning         = s_eng.learning;
    out->last_freq_hz     = s_eng.last_freq_hz;
    out->last_snr_db      = s_eng.last_snr_db;
    out->noise_floor_dbfs = s_eng.noise_floor_dbfs;
    out->sensitivity      = s_eng.sensitivity;
    out->custom           = s_eng.custom;
    xSemaphoreGive(s_lock);
}

esp_err_t audio_dsp_set_pattern(earshot_pattern_t pattern)
{
    if (pattern < 0 || pattern >= EARSHOT_PAT_COUNT) return ESP_ERR_INVALID_ARG;
    bool was_triggered = false;
    earshot_pattern_t prev_pat = EARSHOT_PAT_SMOKE;

    xSemaphoreTake(s_lock, portMAX_DELAY);
    was_triggered = s_triggered;
    prev_pat = s_eng.active_pattern;
    s_triggered = false;
    s_trigger_count = 0;
    dsp_engine_set_pattern(&s_eng, pattern);
    save_config_nvs();
    xSemaphoreGive(s_lock);

    ESP_LOGI(TAG, "Active pattern set to '%s'", dsp_pattern_info(pattern)->key);
    if (was_triggered && s_detect_cb) {
        s_detect_cb(prev_pat, false, 0);
    }
    return ESP_OK;
}

esp_err_t audio_dsp_start_learn_profile(const char *name, earshot_profile_type_t profile)
{
    uint32_t now_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    dsp_engine_start_learn_profile(&s_eng, now_ms, name, profile);
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

esp_err_t audio_dsp_start_learn(const char *name)
{
    return audio_dsp_start_learn_profile(name, EARSHOT_PROFILE_MELODY);
}

void audio_dsp_cancel_learn(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    dsp_engine_cancel_learn(&s_eng);
    xSemaphoreGive(s_lock);
}

esp_err_t audio_dsp_configure_custom(const char *name, uint16_t target_hz, uint16_t min_pulse_ms)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (name && name[0]) {
        snprintf(s_eng.custom.name, EARSHOT_PATTERN_NAME_LEN, "%s", name);
    }
    if (target_hz > 0) {
        s_eng.custom.configured = true;
        s_eng.custom.target_hz = target_hz;
        if (s_eng.custom.note_count == 0) {
            s_eng.custom.note_count = 1;
            s_eng.custom.note_hz[0] = target_hz;
            s_eng.custom.note_dur_ms[0] = min_pulse_ms > 0 ? min_pulse_ms : 150;
            s_eng.custom.note_gap_ms[0] = 0;
        }
    }
    if (min_pulse_ms > 0) {
        s_eng.custom.min_pulse_ms = min_pulse_ms;
    }
    save_config_nvs();
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

esp_err_t audio_dsp_set_custom_plugin(const earshot_melody_t *plugin, bool activate)
{
    if (!plugin) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_eng.custom = *plugin;
    s_eng.custom.configured = true;
    if (s_eng.custom.name[0] == '\0') {
        snprintf(s_eng.custom.name, EARSHOT_PATTERN_NAME_LEN, "Custom");
    }
    if (s_eng.custom.note_count > EARSHOT_MAX_NOTES) {
        s_eng.custom.note_count = EARSHOT_MAX_NOTES;
    }
    if (activate) {
        s_triggered = false;
        s_trigger_count = 0;
        dsp_engine_set_pattern(&s_eng, EARSHOT_PAT_CUSTOM);
    } else if (s_eng.active_pattern == EARSHOT_PAT_CUSTOM) {
        dsp_engine_reset_detectors(&s_eng);
    }
    save_config_nvs();
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

void audio_dsp_clear_custom(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    memset(&s_eng.custom, 0, sizeof(s_eng.custom));
    snprintf(s_eng.custom.name, EARSHOT_PATTERN_NAME_LEN, "Custom");
    s_eng.custom.min_pulse_ms = 80;
    if (s_eng.active_pattern == EARSHOT_PAT_CUSTOM) {
        s_triggered = false;
    }
    save_config_nvs();
    xSemaphoreGive(s_lock);
}

void audio_dsp_clear_alert(void)
{
    bool had = false;
    earshot_pattern_t pat = EARSHOT_PAT_SMOKE;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    had = s_triggered;
    pat = s_eng.active_pattern;
    s_triggered = false;
    xSemaphoreGive(s_lock);
    if (had && s_detect_cb) {
        s_detect_cb(pat, false, 0);
    }
}

void audio_dsp_set_sensitivity(uint8_t sensitivity)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    dsp_engine_set_sensitivity(&s_eng, sensitivity);
    save_config_nvs();
    xSemaphoreGive(s_lock);
}

void audio_dsp_mute_ms(uint32_t ms)
{
    uint32_t until = xTaskGetTickCount() + pdMS_TO_TICKS(ms);
    if ((int32_t)(until - s_mute_until_tick) > 0) {
        s_mute_until_tick = until;
    }
}

void audio_dsp_dump_pcm(uint16_t frames)
{
    if (frames > 0) {
        esp_log_level_set("*", ESP_LOG_NONE);
    }
    s_dump_frames = frames;
}

void audio_dsp_simulate_trigger(earshot_pattern_t pattern)
{
    if (pattern < 0 || pattern >= EARSHOT_PAT_COUNT) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        pattern = s_eng.active_pattern;
        xSemaphoreGive(s_lock);
    }
    const earshot_pattern_info_t *info = dsp_pattern_info(pattern);
    uint16_t freq = 3100;

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (pattern == EARSHOT_PAT_CUSTOM && s_eng.custom.target_hz > 0) {
        freq = s_eng.custom.target_hz;
    } else if (info->melody && info->melody->target_hz > 0) {
        freq = info->melody->target_hz;
    } else if (pattern == EARSHOT_PAT_DOORBELL) {
        freq = 1046;
    }
    s_triggered = true;
    s_trigger_count++;
    s_trigger_freq_hz = freq;
    if (!info->is_alarm) {
        s_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
    }
    xSemaphoreGive(s_lock);

    if (s_detect_cb) {
        s_detect_cb(pattern, true, freq);
    }
}
