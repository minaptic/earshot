#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "dsp_engine.h"

typedef struct {
    bool              mic_ready;
    earshot_pattern_t active_pattern;
    bool              triggered;
    uint32_t          trigger_count;
    bool              learning;
    uint16_t          last_freq_hz;
    float             last_snr_db;
    float             noise_floor_dbfs;
    uint8_t           sensitivity; /* 1 (low) .. 10 (high), default 6 */
    earshot_melody_t  custom;
} audio_dsp_state_t;

typedef void (*audio_detect_cb_t)(earshot_pattern_t pattern, bool active, uint16_t freq_hz);
typedef void (*audio_learn_cb_t)(bool success, uint16_t learned_hz, uint8_t note_count);

esp_err_t audio_dsp_init(int bclk_gpio, int ws_gpio, int sd_gpio,
                         audio_detect_cb_t detect_cb,
                         audio_learn_cb_t learn_cb);

void audio_dsp_get_state(audio_dsp_state_t *out);
esp_err_t audio_dsp_set_pattern(earshot_pattern_t pattern);
esp_err_t audio_dsp_start_learn(const char *name);
esp_err_t audio_dsp_start_learn_profile(const char *name, earshot_profile_type_t profile);
void audio_dsp_cancel_learn(void);
esp_err_t audio_dsp_configure_custom(const char *name, uint16_t target_hz, uint16_t min_pulse_ms);
esp_err_t audio_dsp_set_custom_plugin(const earshot_melody_t *plugin, bool activate);
void audio_dsp_clear_custom(void);
void audio_dsp_clear_alert(void);
void audio_dsp_set_sensitivity(uint8_t sensitivity);
void audio_dsp_mute_ms(uint32_t ms);

/* Bench test helpers */
void audio_dsp_simulate_trigger(earshot_pattern_t pattern);
void audio_dsp_dump_pcm(uint16_t frames);
