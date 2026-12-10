#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define EARSHOT_MAX_SLOTS       4
#define EARSHOT_MAX_NOTES       8
#define EARSHOT_SLOT_NAME_LEN   24

typedef struct {
    bool     enabled;
    char     name[EARSHOT_SLOT_NAME_LEN];
    uint16_t target_hz;
    uint16_t tolerance_hz;
    uint16_t min_pulse_ms;
    uint8_t  note_count;
    uint16_t note_hz[EARSHOT_MAX_NOTES];
    uint16_t note_dur_ms[EARSHOT_MAX_NOTES];
    uint16_t note_gap_ms[EARSHOT_MAX_NOTES];
    uint32_t trigger_count;
    bool     active;
} earshot_slot_t;

typedef struct {
    bool     mic_ready;
    bool     smoke_alarm;
    bool     co_alarm;
    bool     glass_break;
    bool     doorbell;
    bool     water_running;
    bool     bark_alert;
    uint32_t doorbell_count;
    uint32_t bark_count;
    bool     learning;
    int      learning_slot;
    uint16_t last_freq_hz;
    float    last_snr_db;
    float    noise_floor_dbfs;
    uint8_t  sensitivity; /* 1 (low) .. 10 (high), default 6 */
    earshot_slot_t slots[EARSHOT_MAX_SLOTS];
} audio_dsp_state_t;

typedef void (*audio_alarm_cb_t)(bool smoke, bool co, bool glass_break);
typedef void (*audio_slot_cb_t)(int slot_idx, bool active, uint16_t freq_hz);
typedef void (*audio_learn_cb_t)(int slot_idx, bool success, uint16_t learned_hz);
typedef void (*audio_event_cb_t)(bool doorbell, bool water_running, bool bark_alert);

esp_err_t audio_dsp_init(int bclk_gpio, int ws_gpio, int sd_gpio,
                         audio_alarm_cb_t alarm_cb,
                         audio_slot_cb_t slot_cb,
                         audio_learn_cb_t learn_cb,
                         audio_event_cb_t event_cb);

void audio_dsp_get_state(audio_dsp_state_t *out);
esp_err_t audio_dsp_start_learn(int slot_idx, const char *name);
void audio_dsp_cancel_learn(void);
esp_err_t audio_dsp_configure_slot(int slot_idx, bool enabled, const char *name,
                                   uint16_t target_hz, uint16_t min_pulse_ms);
esp_err_t audio_dsp_delete_slot(int slot_idx);
void audio_dsp_clear_alarms(void);
void audio_dsp_set_sensitivity(uint8_t sensitivity);
void audio_dsp_mute_ms(uint32_t ms);

/* Bench test helper: simulates alarms, slots, or Tier-1 acoustic events */
void audio_dsp_simulate_event(const char *kind, int slot_idx);
