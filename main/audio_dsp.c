#include "audio_dsp.h"
#include "driver/i2s_std.h"
#include "driver/usb_serial_jtag.h"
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
#define FRAME_SAMPLES        256     /* 16 ms per frame, exact power-of-2 for 256-pt FFT (62.5 Hz/bin) */
#define FFT_BINS             (FRAME_SAMPLES / 2)
#define LEARN_TIMEOUT_MS     15000
#define EVENT_HOLD_MS        5000
#define WATER_HOLD_TRIG_MS   30000   /* 30s continuous hiss -> running water alert */

static i2s_chan_handle_t s_rx_chan = NULL;
static SemaphoreHandle_t s_lock = NULL;
static audio_dsp_state_t s_state = {0};
static audio_alarm_cb_t s_alarm_cb = NULL;
static audio_slot_cb_t  s_slot_cb = NULL;
static audio_learn_cb_t s_learn_cb = NULL;
static audio_event_cb_t s_event_cb = NULL;

static uint32_t s_learn_deadline_tick = 0;
static uint32_t s_learn_arm_tick = 0;
static volatile uint32_t s_mute_until_tick = 0;
static volatile uint16_t s_dump_frames = 0;
static uint32_t s_slot_clear_tick[EARSHOT_MAX_SLOTS] = {0};
static uint32_t s_doorbell_clear_tick = 0;
static uint32_t s_bark_clear_tick = 0;

static float s_hann[FRAME_SAMPLES];
static float s_fft_re[FRAME_SAMPLES];
static float s_fft_im[FRAME_SAMPLES];

static void init_fft_tables(void)
{
    for (int i = 0; i < FRAME_SAMPLES; i++) {
        s_hann[i] = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i / (float)(FRAME_SAMPLES - 1)));
    }
}

static void fft_256(float *re, float *im)
{
    /* Bit-reversal permutation */
    int j = 0;
    for (int i = 0; i < FRAME_SAMPLES; i++) {
        if (i < j) {
            float tr = re[i]; re[i] = re[j]; re[j] = tr;
            float ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
        int m = FRAME_SAMPLES >> 1;
        while (m >= 1 && j >= m) { j -= m; m >>= 1; }
        j += m;
    }
    /* Cooley-Tukey radix-2 DIT */
    for (int len = 2; len <= FRAME_SAMPLES; len <<= 1) {
        float ang = -2.0f * (float)M_PI / (float)len;
        float wlen_r = cosf(ang), wlen_i = sinf(ang);
        for (int i = 0; i < FRAME_SAMPLES; i += len) {
            float wr = 1.0f, wi = 0.0f;
            int half = len >> 1;
            for (int k = 0; k < half; k++) {
                int u = i + k, v = u + half;
                float tr = re[v] * wr - im[v] * wi;
                float ti = re[v] * wi + im[v] * wr;
                re[v] = re[u] - tr; im[v] = im[u] - ti;
                re[u] += tr;        im[u] += ti;
                float nwr = wr * wlen_r - wi * wlen_i;
                wi = wr * wlen_i + wi * wlen_r;
                wr = nwr;
            }
        }
    }
}

static void save_slots_nvs(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_blob(h, "slots_v4", s_state.slots, sizeof(s_state.slots));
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
        s_state.slots[i].tolerance_hz = 125;
        s_state.slots[i].min_pulse_ms = 80;
    }

    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) == ESP_OK) {
        size_t sz = sizeof(s_state.slots);
        if (nvs_get_blob(h, "slots_v4", s_state.slots, &sz) == ESP_OK) {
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
    /* Remove MEMS DC offset before computing RMS/ZCR/crest */
    double sum = 0.0;
    for (size_t i = 0; i < n; i++) {
        sum += (double)pcm[i];
    }
    float dc_mean = (float)(sum / (double)n) / 32768.0f;

    double total_energy = 1e-9;
    double hf_energy = 0.0;
    float peak_abs = 0.0f;
    float prev_x = 0.0f;
    int zero_crossings = 0;

    for (size_t i = 0; i < n; i++) {
        float x = ((float)pcm[i] / 32768.0f) - dc_mean;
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

        s_fft_re[i] = x * s_hann[i];
        s_fft_im[i] = 0.0f;
    }

    double avg_energy = total_energy / (double)n;
    float rms = (float)sqrt(avg_energy);

    fft_256(s_fft_re, s_fft_im);

    /* Search 437 Hz .. 5500 Hz (bins 7 .. 88 at 62.5 Hz/bin) */
    double best_power = 0.0;
    double sum_bin_power = 1e-12;
    int best_bin = 0;
    for (int b = 7; b <= 88; b++) {
        double p = (double)s_fft_re[b] * (double)s_fft_re[b] + (double)s_fft_im[b] * (double)s_fft_im[b];
        sum_bin_power += p;
        if (p > best_power) {
            best_power = p;
            best_bin = b;
        }
    }
    double avg_bin_power = sum_bin_power / (double)(88 - 7 + 1);

    /* Log-magnitude parabolic interpolation (exact for Hann-windowed sinusoids) */
    float interp_bin = (float)best_bin;
    if (best_bin > 7 && best_bin < 88) {
        float pL = s_fft_re[best_bin - 1] * s_fft_re[best_bin - 1] + s_fft_im[best_bin - 1] * s_fft_im[best_bin - 1] + 1e-12f;
        float pC = (float)best_power + 1e-12f;
        float pR = s_fft_re[best_bin + 1] * s_fft_re[best_bin + 1] + s_fft_im[best_bin + 1] * s_fft_im[best_bin + 1] + 1e-12f;
        float lL = logf(pL), lC = logf(pC), lR = logf(pR);
        float denom = (lL - 2.0f * lC + lR);
        if (fabsf(denom) > 1e-6f) {
            float delta = 0.5f * (lL - lR) / denom;
            if (delta > -0.5f && delta < 0.5f) interp_bin += delta;
        }
    }

    out->peak_hz = (uint16_t)(interp_bin * ((float)SAMPLE_RATE_HZ / (float)FRAME_SAMPLES) + 0.5f);
    out->snr_db = (float)(10.0 * log10((best_power + 1e-12) / (avg_bin_power + 1e-12)));
    out->rms = rms;
    out->crest = (rms > 1e-5f) ? (peak_abs / rms) : 1.0f;
    out->hf_ratio = (float)(hf_energy / total_energy);
    out->zcr = (float)zero_crossings / (float)n;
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

static uint16_t median_u16(const uint16_t *src, uint8_t cnt)
{
    if (cnt == 0) return 0;
    uint8_t start = (cnt >= 6) ? 2 : 0; /* Trim initial attack/glide frames */
    uint8_t n = cnt - start;
    uint16_t tmp[64];
    if (n > 64) n = 64;
    for (uint8_t i = 0; i < n; i++) tmp[i] = src[start + i];
    for (uint8_t i = 1; i < n; i++) {
        uint16_t key = tmp[i];
        int j = (int)i - 1;
        while (j >= 0 && tmp[j] > key) {
            tmp[j + 1] = tmp[j];
            j--;
        }
        tmp[j + 1] = key;
    }
    return tmp[n / 2];
}

static void dsp_task(void *arg)
{
    int32_t raw_buf[FRAME_SAMPLES];
    int16_t pcm_buf[FRAME_SAMPLES];

    float noise_floor = 0.01f;
    uint32_t boot_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;

    /* Tone / cadence state */
    bool tone_on = false;
    uint32_t tone_start_ms = 0;
    uint32_t last_pulse_end_ms = 0;
    uint16_t active_freq = 0;
    float    freq_ema = 0.0f;
    uint16_t pending_freq = 0;
    uint8_t  pending_cnt = 0;
    uint8_t  off_cnt = 0;
    uint16_t note_pitches[64];
    uint8_t  note_pitch_cnt = 0;
    float tone_peak_rms = 0.0f;
    float dip_min_rms = 0.0f;
    uint32_t dip_start_ms = 0;
    bool  in_dip = false;
    int t3_pulses = 0;
    uint16_t t3_freq = 0;
    int t4_pulses = 0;
    uint16_t t4_freq = 0;

    /* Multi-note learn capture & per-slot sequence matcher */
    uint8_t  learn_notes = 0;
    uint16_t learn_hz[EARSHOT_MAX_NOTES] = {0};
    uint16_t learn_dur[EARSHOT_MAX_NOTES] = {0};
    uint16_t learn_gap[EARSHOT_MAX_NOTES] = {0};
    uint32_t learn_last_end_ms = 0;
    uint8_t  slot_match_idx[EARSHOT_MAX_SLOTS] = {0};
    uint8_t  slot_match_hits[EARSHOT_MAX_SLOTS] = {0};
    uint32_t slot_last_end_ms[EARSHOT_MAX_SLOTS] = {0};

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
        esp_err_t err = i2s_channel_read(s_rx_chan, raw_buf, sizeof(raw_buf), &bytes_read, pdMS_TO_TICKS(500));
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
        if (s_state.learning && learn_notes > 0 && (now_ms - learn_last_end_ms) >= 1800) {
            int slot = s_state.learning_slot;
            earshot_slot_t *sl = &s_state.slots[slot];
            sl->enabled = true;
            sl->note_count = learn_notes;
            sl->target_hz = learn_hz[0];
            sl->tolerance_hz = 125;
            sl->min_pulse_ms = (uint16_t)(learn_dur[0] > 150 ? 100 : 80);
            for (int n = 0; n < learn_notes; n++) {
                sl->note_hz[n] = learn_hz[n];
                sl->note_dur_ms[n] = learn_dur[n];
                sl->note_gap_ms[n] = learn_gap[n];
            }
            uint16_t f0 = sl->target_hz;
            uint8_t nc = learn_notes;
            learn_notes = 0;
            s_state.learning = false;
            s_state.learning_slot = -1;
            save_slots_nvs();
            xSemaphoreGive(s_lock);
            ESP_LOGI(TAG, "Learned slot %d '%s': %u notes (first=%u Hz, %u ms)",
                     slot, sl->name, nc, f0, sl->note_dur_ms[0]);
            if (s_learn_cb) s_learn_cb(slot, true, f0);
            continue;
        }
        if (s_state.learning && (int32_t)(xTaskGetTickCount() - s_learn_deadline_tick) >= 0) {
            int slot = s_state.learning_slot;
            learn_notes = 0;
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
            static uint32_t s_err_log_ms = 0;
            if ((now_ms - s_err_log_ms) >= 2000) {
                s_err_log_ms = now_ms;
                ESP_LOGW(TAG, "i2s_channel_read err=%s bytes=%u", esp_err_to_name(err), (unsigned)bytes_read);
            }
            continue;
        }

        for (int i = 0; i < FRAME_SAMPLES; i++) {
            pcm_buf[i] = (int16_t)(raw_buf[i] >> 16);
        }

        if (s_dump_frames > 0) {
            dump_pcm_frame_b64(pcm_buf, FRAME_SAMPLES);
            s_dump_frames--;
            if (s_dump_frames == 0) {
                const char end_msg[] = "PCM:END\n";
                usb_serial_jtag_write_bytes(end_msg, sizeof(end_msg) - 1, pdMS_TO_TICKS(5));
            }
        }

        frame_features_t f = {0};
        analyze_frame(pcm_buf, FRAME_SAMPLES, &f);

        /* Adaptive noise floor tracks quiet non-tonal frames only */
        if (f.snr_db < 12.0f && f.rms < noise_floor * 2.0f) {
            noise_floor = noise_floor * 0.98f + f.rms * 0.02f;
            if (noise_floor < 0.0005f) noise_floor = 0.0005f;
        }
        if ((now_ms - boot_ms) < 1500) continue;
        if ((int32_t)(xTaskGetTickCount() - s_mute_until_tick) < 0) {
            tone_on = false;
            continue;
        }

        xSemaphoreTake(s_lock, portMAX_DELAY);
        float sens_scale = 1.6f - (float)s_state.sensitivity * 0.08f; /* 0.8 .. 1.52 */
        /* 82-bin FFT peak-to-avg SNR: pure tone ~17-19 dB, speech vowels ~10-13 dB */
        float thresh_db = 18.0f - (float)s_state.sensitivity * 0.65f; /* 14.1 dB @ sens=6 */
        s_state.last_freq_hz = f.peak_hz;
        s_state.last_snr_db = f.snr_db;
        s_state.noise_floor_dbfs = 20.0f * log10f(noise_floor + 1e-6f);

        /* FFT peak-to-avg SNR (>=14.1 dB) already rejects broadband room/HVAC noise;
         * only require a small absolute floor so silent ADC thermal noise doesn't trigger. */
        bool above_floor = (f.rms >= 0.0015f);
        bool is_tone = (f.snr_db >= thresh_db) && above_floor;

        if (s_state.learning) {
            static uint32_t s_last_dbg_ms = 0;
            if ((now_ms - s_last_dbg_ms) >= 500) {
                s_last_dbg_ms = now_ms;
                ESP_LOGI(TAG, "LEARN: rms=%.4f floor=%.4f peak=%uHz snr=%.1fdB (thresh=%.1fdB)",
                         f.rms, noise_floor, f.peak_hz, f.snr_db, thresh_db);
            }
        }

        /* --- 1. Tonal Pulses: Learn Mode, Smoke T3, CO T4, Appliances, Doorbell --- */
        bool note_ended = false;
        bool legato_restart = false;
        uint32_t end_ms = now_ms;
        uint16_t ended_freq = active_freq;
        uint16_t next_freq = f.peak_hz;
        if (is_tone && !tone_on) {
            tone_on = true;
            tone_start_ms = now_ms;
            active_freq = f.peak_hz;
            freq_ema = (float)f.peak_hz;
            pending_cnt = 0;
            off_cnt = 0;
            note_pitch_cnt = 0;
            note_pitches[note_pitch_cnt++] = f.peak_hz;
            tone_peak_rms = f.rms;
            dip_min_rms = f.rms;
            dip_start_ms = now_ms;
            in_dip = false;
        } else if (is_tone && tone_on) {
            off_cnt = 0;
            if (f.rms > tone_peak_rms) tone_peak_rms = f.rms;
            /* Track amplitude dip onset so trailing breath gaps aren't absorbed into note duration */
            if (!in_dip && f.rms < tone_peak_rms * 0.38f) {
                in_dip = true;
                dip_min_rms = f.rms;
                dip_start_ms = now_ms;
            } else if (in_dip && f.rms < dip_min_rms) {
                dip_min_rms = f.rms;
            }

            /* Detect legato pitch change (>= 4.5% relative shift — catches musical half-steps at 5.95%) */
            float shift_thresh = freq_ema * 0.045f;
            if (shift_thresh < 40.0f) shift_thresh = 40.0f;
            if (fabsf((float)f.peak_hz - freq_ema) >= shift_thresh) {
                if (abs((int)f.peak_hz - (int)pending_freq) <= 65) {
                    pending_cnt++;
                } else {
                    pending_freq = f.peak_hz;
                    pending_cnt = 1;
                }
                if (pending_cnt >= 2) {
                    if ((now_ms - tone_start_ms) >= 90 && note_pitch_cnt >= 3) {
                        note_ended = true;
                        legato_restart = true;
                        end_ms = (in_dip && dip_start_ms > tone_start_ms + 60) ? dip_start_ms : now_ms;
                        ended_freq = (note_pitch_cnt > 0) ? median_u16(note_pitches, note_pitch_cnt) : (uint16_t)(freq_ema + 0.5f);
                        next_freq = f.peak_hz;
                        pending_cnt = 0;
                    } else {
                        /* Discard 1-2 frame attack overtone/transient and lock onto steady pitch */
                        active_freq = f.peak_hz;
                        freq_ema = (float)f.peak_hz;
                        note_pitch_cnt = 0;
                        note_pitches[note_pitch_cnt++] = pending_freq;
                        note_pitches[note_pitch_cnt++] = f.peak_hz;
                        tone_peak_rms = f.rms;
                        dip_min_rms = f.rms;
                        in_dip = false;
                        pending_cnt = 0;
                    }
                }
            } else {
                pending_cnt = 0;
                if (!in_dip && note_pitch_cnt < 64) {
                    note_pitches[note_pitch_cnt++] = f.peak_hz;
                }
                /* Smoothly refine EMA within the same note */
                freq_ema = freq_ema * 0.75f + (float)f.peak_hz * 0.25f;
                active_freq = (uint16_t)(freq_ema + 0.5f);

                /* Detect same-pitch re-articulation (e.g. repeated E-E-E notes via breath dip) */
                if (in_dip && f.rms >= dip_min_rms * 1.8f && f.rms >= 0.0025f && (now_ms - tone_start_ms) >= 120) {
                    note_ended = true;
                    legato_restart = true;
                    end_ms = (dip_start_ms > tone_start_ms + 60) ? dip_start_ms : now_ms;
                    ended_freq = (note_pitch_cnt > 0) ? median_u16(note_pitches, note_pitch_cnt) : (uint16_t)(freq_ema + 0.5f);
                    next_freq = f.peak_hz;
                }
            }
        } else if (!is_tone && tone_on) {
            off_cnt++;
            if (off_cnt >= 2) {
                tone_on = false;
                pending_cnt = 0;
                off_cnt = 0;
                note_ended = true;
                end_ms = (in_dip && dip_start_ms > tone_start_ms + 60) ? dip_start_ms : now_ms;
                ended_freq = (note_pitch_cnt > 0) ? median_u16(note_pitches, note_pitch_cnt) : (uint16_t)(freq_ema + 0.5f);
            }
        }

        if (note_ended) {
            uint32_t orig_start_ms = tone_start_ms;
            uint32_t dur_ms = (end_ms > orig_start_ms) ? (end_ms - orig_start_ms) : (now_ms - orig_start_ms);
            uint32_t gap_ms = orig_start_ms - last_pulse_end_ms;
            last_pulse_end_ms = end_ms;
            uint16_t saved_freq = ended_freq;
            float saved_rms = tone_peak_rms;
            if (legato_restart) {
                tone_start_ms = now_ms;
                active_freq = next_freq;
                freq_ema = (float)next_freq;
                note_pitch_cnt = 0;
                note_pitches[note_pitch_cnt++] = next_freq;
                tone_peak_rms = f.rms;
                dip_min_rms = f.rms;
                dip_start_ms = now_ms;
                in_dip = false;
            }
            active_freq = legato_restart ? next_freq : saved_freq;

            if (s_state.learning) {
                if ((int32_t)(xTaskGetTickCount() - s_learn_arm_tick) >= 0 &&
                    dur_ms >= 90 && saved_freq >= 750 && saved_rms >= 0.0018f && s_state.learning_slot >= 0) {
                    if (learn_notes < EARSHOT_MAX_NOTES) {
                        learn_hz[learn_notes] = saved_freq;
                        learn_dur[learn_notes] = (uint16_t)(dur_ms > 5000 ? 5000 : dur_ms);
                        uint16_t g = (learn_notes == 0) ? 0 : (uint16_t)(orig_start_ms > learn_last_end_ms ? (orig_start_ms - learn_last_end_ms) : 0);
                        if (learn_notes > 0 && g < 35 && abs((int)saved_freq - (int)learn_hz[learn_notes - 1]) < 40) {
                            g = 35; /* Audible articulation between repeated same-pitch notes */
                        }
                        learn_gap[learn_notes] = g;
                        learn_last_end_ms = end_ms;
                        learn_notes++;
                        ESP_LOGI(TAG, "LEARN note %u/%u: %u Hz (%lu ms, gap %u ms)",
                                 learn_notes, EARSHOT_MAX_NOTES, saved_freq, (unsigned long)dur_ms, learn_gap[learn_notes - 1]);
                    }
                    if (learn_notes >= EARSHOT_MAX_NOTES) {
                        int slot = s_state.learning_slot;
                        earshot_slot_t *sl = &s_state.slots[slot];
                        sl->enabled = true;
                        sl->note_count = learn_notes;
                        sl->target_hz = learn_hz[0];
                        sl->tolerance_hz = 125;
                        sl->min_pulse_ms = (uint16_t)(learn_dur[0] > 150 ? 100 : 80);
                        for (int n = 0; n < learn_notes; n++) {
                            sl->note_hz[n] = learn_hz[n];
                            sl->note_dur_ms[n] = learn_dur[n];
                            sl->note_gap_ms[n] = learn_gap[n];
                        }
                        uint16_t f0 = sl->target_hz;
                        learn_notes = 0;
                        s_state.learning = false;
                        s_state.learning_slot = -1;
                        save_slots_nvs();
                        xSemaphoreGive(s_lock);
                        ESP_LOGI(TAG, "Learned slot %d '%s': %u notes (first=%u Hz)", slot, sl->name, sl->note_count, f0);
                        if (s_learn_cb) s_learn_cb(slot, true, f0);
                        continue;
                    }
                }
                /* Never run alarm/slot detectors while in Learn Mode */
                xSemaphoreGive(s_lock);
                continue;
            }

            /* UL 217 T3 Smoke (3 identical-pitch pulses: 500ms ON / 500ms OFF, 2.9-3.6 kHz) */
            if (saved_freq >= 2900 && saved_freq <= 3600 && dur_ms >= 300 && dur_ms <= 750) {
                if (t3_pulses > 0 && gap_ms >= 250 && gap_ms <= 800 && abs((int)saved_freq - (int)t3_freq) <= 60) {
                    t3_pulses++;
                } else {
                    t3_pulses = 1;
                    t3_freq = saved_freq;
                }
                if (t3_pulses >= 3 && !s_state.smoke_alarm) {
                    s_state.smoke_alarm = true;
                    bool co = s_state.co_alarm, gl = s_state.glass_break;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 217 T3 SMOKE ALARM (%u Hz)", saved_freq);
                    if (s_alarm_cb) s_alarm_cb(true, co, gl);
                    continue;
                }
            } else if (gap_ms > 2500) {
                t3_pulses = 0;
            }

            /* UL 2034 T4 CO (4 identical-pitch pulses: 100ms ON / 100ms OFF, 2.9-3.6 kHz) */
            if (saved_freq >= 2900 && saved_freq <= 3600 && dur_ms >= 70 && dur_ms <= 160) {
                if (t4_pulses > 0 && gap_ms >= 50 && gap_ms <= 160 && abs((int)saved_freq - (int)t4_freq) <= 60) {
                    t4_pulses++;
                } else {
                    t4_pulses = 1;
                    t4_freq = saved_freq;
                }
                if (t4_pulses >= 4 && !s_state.co_alarm) {
                    s_state.co_alarm = true;
                    bool sm = s_state.smoke_alarm, gl = s_state.glass_break;
                    xSemaphoreGive(s_lock);
                    ESP_LOGW(TAG, "UL 2034 T4 CO ALARM (%u Hz)", saved_freq);
                    if (s_alarm_cb) s_alarm_cb(sm, true, gl);
                    continue;
                }
            } else if (gap_ms > 6000) {
                t4_pulses = 0;
            }

            /* 2-Tone Doorbell Chime (600-2200 Hz, 2 distinct steady notes < 600 ms apart) */
            if (saved_freq >= 600 && saved_freq <= 2200 && dur_ms >= 180 && dur_ms <= 1000 && saved_rms >= 0.025f) {
                if (chime_f1 > 0 && (orig_start_ms - chime_f1_end_ms) <= 600 &&
                    abs((int)saved_freq - (int)chime_f1) >= 100) {
                    uint16_t prev_f1 = chime_f1;
                    s_state.doorbell = true;
                    s_state.doorbell_count++;
                    s_doorbell_clear_tick = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
                    chime_f1 = 0;
                    ESP_LOGI(TAG, "Doorbell 2-tone chime detected (%u Hz -> %u Hz)", prev_f1, saved_freq);
                    if (s_event_cb) s_event_cb(true, s_state.water_running, s_state.bark_alert);
                } else {
                    chime_f1 = saved_freq;
                    chime_f1_end_ms = end_ms;
                }
            }

            /* Learned Appliance Slots (multi-note / multi-pulse cadence + 1-skip tolerant matcher) */
            if (dur_ms >= 90 && saved_rms >= 0.0020f) {
                for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
                    earshot_slot_t *sl = &s_state.slots[i];
                    if (!sl->enabled) continue;
                    uint8_t ncount = (sl->note_count >= 1 && sl->note_count <= EARSHOT_MAX_NOTES) ? sl->note_count : 1;
                    uint8_t idx = slot_match_idx[i];

                    if (idx > 0) {
                        uint32_t expected_gap = sl->note_gap_ms[idx];
                        uint32_t max_gap = (expected_gap * 2 + 600);
                        if (max_gap < 1200) max_gap = 1200;
                        if ((orig_start_ms - slot_last_end_ms[i]) > max_gap) {
                            idx = 0;
                            slot_match_idx[i] = 0;
                            slot_match_hits[i] = 0;
                        }
                    }

                    uint16_t exp_hz = sl->note_hz[idx] ? sl->note_hz[idx] : sl->target_hz;
                    uint16_t exp_dur = sl->note_dur_ms[idx] ? sl->note_dur_ms[idx] : sl->min_pulse_ms;
                    uint32_t min_d = (exp_dur * 30) / 100;
                    uint32_t max_d = (exp_dur * 250) / 100 + 120;
                    if (min_d < 60) min_d = 60;
                    /* 3.5% pitch tolerance (~65 Hz @ 1900 Hz): wider than pitch jitter, narrower than a 5.95% semitone */
                    uint16_t tol = (uint16_t)((uint32_t)exp_hz * 35 / 1000);
                    if (tol < 45) tol = 45;
                    if (tol > 95) tol = 95;

                    bool matched = (abs((int)saved_freq - (int)exp_hz) <= tol && dur_ms >= min_d && dur_ms <= max_d);
                    /* Allow skipping up to 1-2 quiet/dropped notes in longer melodies */
                    bool skip_matched = false;
                    uint8_t max_skips = (ncount >= 6) ? 2 : (ncount >= 4 ? 1 : 0);
                    if (!matched && max_skips > 0 && (idx + 1) < ncount && (slot_match_hits[i] + max_skips > idx)) {
                        uint16_t next_hz = sl->note_hz[idx + 1] ? sl->note_hz[idx + 1] : sl->target_hz;
                        if (abs((int)saved_freq - (int)next_hz) <= tol && dur_ms >= 60) {
                            skip_matched = true;
                        }
                    }

                    if (matched || skip_matched) {
                        slot_last_end_ms[i] = end_ms;
                        slot_match_hits[i]++;
                        idx += skip_matched ? 2 : 1;
                        uint8_t req_hits = (ncount >= 6) ? (ncount - 2) : ((ncount >= 4) ? (ncount - 1) : ncount);
                        if (idx >= ncount || slot_match_hits[i] >= req_hits) {
                            slot_match_idx[i] = 0;
                            slot_match_hits[i] = 0;
                            sl->active = true;
                            sl->trigger_count++;
                            s_slot_clear_tick[i] = xTaskGetTickCount() + pdMS_TO_TICKS(EVENT_HOLD_MS);
                            xSemaphoreGive(s_lock);
                            if (s_slot_cb) s_slot_cb(i, true, saved_freq);
                            goto next_frame;
                        } else {
                            slot_match_idx[i] = idx;
                        }
                    } else if (idx > 0) {
                        uint16_t prev_hz = sl->note_hz[idx - 1] ? sl->note_hz[idx - 1] : sl->target_hz;
                        if (abs((int)saved_freq - (int)prev_hz) <= tol) {
                            slot_last_end_ms[i] = end_ms;
                        } else {
                            uint16_t f0 = sl->note_hz[0] ? sl->note_hz[0] : sl->target_hz;
                            if (abs((int)saved_freq - (int)f0) <= tol) {
                                slot_match_idx[i] = 1;
                                slot_match_hits[i] = 1;
                                slot_last_end_ms[i] = end_ms;
                            } else {
                                slot_match_idx[i] = 0;
                                slot_match_hits[i] = 0;
                            }
                        }
                    }
                }
            }
        }

        /* Never run Glass Break, Water, or Bark detectors during Learn Mode */
        if (s_state.learning) {
            xSemaphoreGive(s_lock);
            continue;
        }

        /* --- 2. Glass Break (Stage 1: Loud Sharp HF Impulse + Stage 2: Broadband HF Shatter) --- */
        if (!glass_armed) {
            if (f.rms >= 0.08f && f.rms > noise_floor * (12.0f * sens_scale) && f.crest > 4.5f && f.hf_ratio > 0.42f) {
                glass_armed = true;
                glass_arm_ms = now_ms;
                glass_shatter_ms = 0;
            }
        } else {
            if ((now_ms - glass_arm_ms) > 700) {
                glass_armed = false;
            } else if (f.rms >= 0.025f && f.rms > noise_floor * (4.0f * sens_scale) && f.hf_ratio > 0.40f && f.snr_db < 10.0f) {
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

        /* --- 4. Dog Bark (Loud mid-band sharp bursts; rejects footsteps zcr<0.08 and normal speech) --- */
        bool is_burst = (f.rms >= 0.08f) && (f.rms > noise_floor * (12.0f * sens_scale)) &&
                        (f.crest > 3.0f) && (f.snr_db < 12.0f) && (f.zcr >= 0.08f && f.zcr <= 0.30f);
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
    next_frame:
        ;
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
    init_fft_tables();
    load_slots_nvs();

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = 6;
    chan_cfg.dma_frame_num = FRAME_SAMPLES;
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
    xTaskCreate(dsp_task, "audio_dsp", 6144, NULL, 6, NULL);
    ESP_LOGI(TAG, "I2S MEMS DSP started (16kHz, 256-pt FFT + Glass/Doorbell/Water/Bark)");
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
    s_learn_arm_tick = xTaskGetTickCount() + pdMS_TO_TICKS(300);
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

void audio_dsp_mute_ms(uint32_t ms)
{
    uint32_t until = xTaskGetTickCount() + pdMS_TO_TICKS(ms);
    if ((int32_t)(until - s_mute_until_tick) > 0) {
        s_mute_until_tick = until;
    }
}

void audio_dsp_dump_pcm(uint16_t frames)
{
    s_dump_frames = frames;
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
