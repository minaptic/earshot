#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DSP_SAMPLE_RATE_HZ         16000
#define DSP_FRAME_SAMPLES          256     /* 16 ms @ 16 kHz (exact power-of-2 FFT: 62.5 Hz/bin) */
#define DSP_FRAME_MS               16
#define EARSHOT_MAX_NOTES          12
#define EARSHOT_PATTERN_NAME_LEN   24
#define DSP_LEARN_TIMEOUT_MS       15000
#define DSP_LEARN_ARM_MS           300
#define DSP_LEARN_SILENCE_END_MS   1800
#define DSP_CHIME_QUIET_MS         700     /* doorbell: trailing silence after "dong" before it counts */
#define DSP_HPF_CUTOFF_HZ          300     /* input high-pass: strips mic/room rumble below the 437 Hz search band */
#define DSP_EV_ON_DB        12.0f
#define DSP_EV_OFF_DB        6.0f
#define DSP_EV_MAX_FRAMES  320      /* 5.1 s; longer events keep running sums, medians use the first 320 */
#define DSP_EV_BIN_HI     127   /* event-feature band top: 127 * 62.5 = 7937 Hz (FFT has bins 0..128) */
#define DSP_EV_NFEAT        16

typedef enum {
    EARSHOT_PAT_SMOKE       = 0,  /* UL 217 T3 Smoke Alarm */
    EARSHOT_PAT_CO          = 1,  /* UL 2034 T4 CO Alarm */
    EARSHOT_PAT_DOORBELL    = 2,  /* 2-Tone Doorbell Chime */
    EARSHOT_PAT_LG_CHIME    = 3,  /* LG Appliance End-of-Cycle Chime */
    EARSHOT_PAT_SAMSUNG     = 4,  /* Samsung Appliance End-of-Cycle Chime */
    EARSHOT_PAT_GLASS_BREAK = 5,  /* Glass Break (impulse + HF shatter) */
    EARSHOT_PAT_DOG_BARK    = 6,  /* Dog Bark (loud mid-band bursts) */
    EARSHOT_PAT_CUSTOM      = 7,  /* Single user-learned custom pattern */
    EARSHOT_PAT_COUNT       = 8,
} earshot_pattern_t;

typedef enum {
    EARSHOT_PROFILE_MELODY  = 0,  /* Multi-note appliance jingle / chime */
    EARSHOT_PROFILE_CADENCE = 1,  /* Single-pitch repeating beep / alarm (narrow FFT band) */
    EARSHOT_PROFILE_COUNT   = 2,
} earshot_profile_type_t;

typedef struct {
    bool     configured;
    char     name[EARSHOT_PATTERN_NAME_LEN];
    uint16_t target_hz;
    uint16_t min_pulse_ms;
    uint8_t  note_count;
    uint16_t note_hz[EARSHOT_MAX_NOTES];
    uint16_t note_dur_ms[EARSHOT_MAX_NOTES];
    uint16_t note_gap_ms[EARSHOT_MAX_NOTES];
    /* Profile & cadence parameters (zero-initialized = melody) */
    uint8_t  profile;          /* earshot_profile_type_t */
    uint16_t cadence_on_ms;    /* nominal pulse duration (ms) */
    uint16_t cadence_off_ms;   /* nominal inter-pulse gap (ms) */
    uint8_t  cadence_pulses;   /* pulses required to trigger (2..8) */
    uint16_t band_lo_hz;       /* optional narrow FFT band lower bound (0 = auto) */
    uint16_t band_hi_hz;       /* optional narrow FFT band upper bound (0 = auto) */
} earshot_melody_t;

typedef struct {
    earshot_pattern_t       id;
    const char             *key;
    const char             *label;
    bool                    is_alarm;  /* Latching safety alert vs pulsed event */
    bool                    is_tonal;  /* Uses tonal note/cadence detector */
    const earshot_melody_t *melody;    /* Non-NULL for built-in melody presets */
} earshot_pattern_info_t;

typedef struct {
    uint16_t peak_hz;
    float    snr_db;    /* peak vs whole-band mean (caps near 17 dB): non-tonal detectors, floor tracking */
    float    tonal_db;  /* peak vs band outside its main lobe (true tone SNR): the tone gate */
    float    rms;
    float    crest;
    float    hf_ratio;
    float    zcr;
    /* Spectral shape over the 437-5500 Hz search band (bins 7..88), for the event detectors */
    float    band_power;  /* sum of Hann-windowed bin powers */
    float    centroid_hz;
    float    hf_frac;     /* share of band power at >= 2500 Hz */
    float    flatness;    /* geometric / arithmetic mean of bin powers: 1 = noise, ~0 = tone */
    float    harmonicity; /* best harmonic-comb share of band power, f0 312-1187 Hz */
    uint16_t f0_hz;       /* f0 of that comb */
} dsp_frame_features_t;

typedef struct {
    bool     triggered;
    uint16_t trigger_freq_hz;
    bool     learn_complete;
    bool     learn_timeout;
    uint16_t learned_freq_hz;
    uint8_t  learned_note_count;
    bool     note_learned;
    uint8_t  learn_note_idx;
    uint16_t last_note_hz;
    uint16_t last_note_dur_ms;
    uint16_t last_note_gap_ms;
    /* Event detectors (glass break, dog bark): set on the frame an event closes */
    bool     event_ended;
    float    event_feat[DSP_EV_NFEAT];
    float    event_score;
} dsp_frame_result_t;

/* Boosted depth-2 trees over an event's feature vector (generated: main/dsp_event_models.h) */
typedef struct {
    int8_t   feat;      /* -1 = leaf */
    float    thr;       /* go left if x[feat] <= thr */
    uint16_t left, right;
    float    value;     /* leaf value */
} dsp_tree_node_t;

typedef struct {
    const dsp_tree_node_t *nodes;
    const uint16_t        *roots;
    uint16_t               n_trees;
    float                  learn_rate;
    float                  threshold;   /* score threshold at sensitivity 6 */
} dsp_event_model_t;

/* One acoustic event: frames at least DSP_EV_ON_DB over the noise floor, ended by 2 frames
 * under DSP_EV_OFF_DB. Running sums give the per-event feature vector at the end. */

typedef struct {
    bool     on;
    uint16_t frames, off_cnt;
    float    prev_db;             /* dB over floor of the frame before the current one */
    float    pre_db;              /* frame before onset */
    float    attack;              /* max frame-to-frame rise over the first 3 frames */
    float    peak_db, last_db[3];
    uint16_t peak_idx;
    double   w_sum, w_cent, w_hf, w_flat, w_harm;   /* band-power weighted */
    double   en_sum, en_front;    /* 10^(dB/10) sums; front = first 6 frames */
    double   db_sum, db_sq;
    uint16_t n_onsets;
    float    crest_max;
    uint16_t n_voiced;
    double   v_t, v_tt, v_f, v_tf; /* voiced f0 regression sums (t in s) */
    uint8_t  tonal_q[DSP_EV_MAX_FRAMES];  /* tonal_db quantised to 0.25 dB, for the median */
    uint8_t  f0_q[DSP_EV_MAX_FRAMES];     /* voiced f0 / 62.5 Hz, for the median */
} dsp_event_t;

typedef struct {
    /* Configuration */
    earshot_pattern_t active_pattern;
    uint8_t           sensitivity; /* 1 (low) .. 10 (high), default 6 */
    earshot_melody_t  custom;

    /* Input high-pass (2nd-order Butterworth) state, carried across frames */
    float             hpf_x1, hpf_x2, hpf_y1, hpf_y2;

    /* Live telemetry */
    float             noise_floor;
    float             noise_floor_dbfs;
    uint16_t          last_freq_hz;
    float             last_snr_db;
    float             last_rms;

    /* Learn mode state */
    bool              learning;
    uint8_t           learn_profile; /* earshot_profile_type_t */
    uint32_t          learn_arm_ms;
    uint32_t          learn_deadline_ms;
    uint8_t           learn_notes;
    uint16_t          learn_hz[EARSHOT_MAX_NOTES];
    uint16_t          learn_dur[EARSHOT_MAX_NOTES];
    uint16_t          learn_gap[EARSHOT_MAX_NOTES];
    uint32_t          learn_last_end_ms;

    /* Tonal note segmentation state */
    bool              tone_on;
    uint32_t          tone_start_ms;
    uint32_t          last_pulse_end_ms;
    uint16_t          active_freq;
    float             freq_ema;
    uint16_t          pending_freq;
    uint8_t           pending_cnt;
    uint8_t           off_cnt;
    uint16_t          note_pitches[64];
    uint8_t           note_pitch_cnt;
    float             tone_peak_rms;
    float             dip_min_rms;
    uint32_t          dip_start_ms;
    bool              in_dip;

    /* Pattern-specific detector state (only the active one is used) */
    int               t3_pulses;
    uint16_t          t3_freq;
    int               t4_pulses;
    uint16_t          t4_freq;
    uint16_t          chime_f1;
    uint32_t          chime_f1_end_ms;
    bool              chime_pending;      /* ding-dong matched, waiting for trailing silence */
    uint16_t          chime_pending_hz;
    uint32_t          chime_pending_end_ms;
    uint8_t           melody_match_idx;
    uint8_t           melody_match_hits;
    uint32_t          melody_last_end_ms;
    uint8_t           custom_cad_pulses;
    uint16_t          custom_cad_freq;
    dsp_event_t       ev;           /* acoustic event tracker (glass break, dog bark) */
    dsp_frame_features_t ev_pending; /* one quiet frame held until we know the event goes on */
    float             ev_pending_db;
} dsp_engine_t;

const earshot_pattern_info_t *dsp_pattern_info(earshot_pattern_t pat);
bool dsp_pattern_from_key(const char *key, earshot_pattern_t *out);
const char *dsp_profile_key(earshot_profile_type_t profile);
const char *dsp_profile_label(earshot_profile_type_t profile);
bool dsp_profile_from_key(const char *key, earshot_profile_type_t *out);

void dsp_engine_init(dsp_engine_t *eng);
void dsp_engine_reset_detectors(dsp_engine_t *eng);
void dsp_engine_set_pattern(dsp_engine_t *eng, earshot_pattern_t pat);
void dsp_engine_set_sensitivity(dsp_engine_t *eng, uint8_t sensitivity);

void dsp_engine_start_learn(dsp_engine_t *eng, uint32_t now_ms, const char *name);
void dsp_engine_start_learn_profile(dsp_engine_t *eng, uint32_t now_ms, const char *name,
                                    earshot_profile_type_t profile);
void dsp_engine_cancel_learn(dsp_engine_t *eng);

void dsp_analyze_frame(const int16_t *pcm, size_t n, dsp_frame_features_t *out);
void dsp_engine_process_frame(dsp_engine_t *eng, const int16_t *pcm, uint32_t now_ms,
                              dsp_frame_result_t *res, dsp_frame_features_t *feat_out);

#ifdef __cplusplus
}
#endif
