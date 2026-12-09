/*
 * Host-side C test harness matching main/audio_dsp.c algorithms.
 * Build: gcc -O2 -Wall -o dsp_harness dsp_harness.c -lm
 * Usage: ./dsp_harness <pcm_16k_mono_s16le.raw> [--sens 6] [--glass-crest 3.6] [--glass-hf 0.30] [--water-hf 0.28] [--water-ms 30000]
 */
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define SAMPLE_RATE_HZ    16000
#define FRAME_SAMPLES     320
#define FRAME_MS          20
#define NUM_GOERTZEL_BINS 14

static const uint16_t k_bin_freqs[NUM_GOERTZEL_BINS] = {
    523, 659, 784, 988, 1200, 1500, 2000, 2400, 2800, 3100, 3400, 3700, 4000, 4400
};
static float s_goertzel_coeff[NUM_GOERTZEL_BINS];

typedef struct {
    int   sensitivity;
    float glass_crest;
    float glass_hf;
    float water_hf;
    int   water_ms;
    float bark_zcr;
} dsp_params_t;

typedef struct {
    uint16_t peak_hz;
    float    snr_db;
    float    rms;
    float    crest;
    float    hf_ratio;
    float    zcr;
} frame_features_t;

static void init_goertzel(void)
{
    for (int i = 0; i < NUM_GOERTZEL_BINS; i++) {
        float omega = 2.0f * (float)M_PI * (float)k_bin_freqs[i] / (float)SAMPLE_RATE_HZ;
        s_goertzel_coeff[i] = 2.0f * cosf(omega);
    }
}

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
        float diff = x - prev_x;
        hf_energy += (double)diff * (double)diff * 0.25;
        if ((x >= 0.0f && prev_x < 0.0f) || (x < 0.0f && prev_x >= 0.0f)) zero_crossings++;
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
    out->snr_db = (float)(10.0 * log10((best_power + 1e-12) / (avg_energy * 0.01 + 1e-12)));
    out->rms = rms;
    out->crest = (rms > 1e-5f) ? (peak_abs / rms) : 1.0f;
    out->hf_ratio = (float)(hf_energy / total_energy);
    out->zcr = (float)zero_crossings / (float)n;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <raw_s16le_16k.pcm> [options]\n", argv[0]);
        return 2;
    }

    dsp_params_t p = {
        .sensitivity = 6,
        .glass_crest = 3.6f,
        .glass_hf    = 0.30f,
        .water_hf    = 0.28f,
        .water_ms    = 30000,
        .bark_zcr    = 0.35f,
    };

    for (int i = 2; i < argc - 1; i += 2) {
        if (strcmp(argv[i], "--sens") == 0) p.sensitivity = atoi(argv[i + 1]);
        else if (strcmp(argv[i], "--glass-crest") == 0) p.glass_crest = (float)atof(argv[i + 1]);
        else if (strcmp(argv[i], "--glass-hf") == 0) p.glass_hf = (float)atof(argv[i + 1]);
        else if (strcmp(argv[i], "--water-hf") == 0) p.water_hf = (float)atof(argv[i + 1]);
        else if (strcmp(argv[i], "--water-ms") == 0) p.water_ms = atoi(argv[i + 1]);
        else if (strcmp(argv[i], "--bark-zcr") == 0) p.bark_zcr = (float)atof(argv[i + 1]);
    }

    FILE *fp = fopen(argv[1], "rb");
    if (!fp) {
        perror("fopen");
        return 1;
    }

    init_goertzel();

    int16_t pcm[FRAME_SAMPLES];
    float noise_floor = 0.004f;
    uint32_t now_ms = 0;

    bool tone_on = false;
    uint32_t tone_start_ms = 0, last_pulse_end_ms = 0;
    uint16_t active_freq = 0;
    int t3_pulses = 0, t4_pulses = 0;

    uint16_t chime_f1 = 0;
    uint32_t chime_f1_end_ms = 0;

    bool glass_armed = false;
    uint32_t glass_arm_ms = 0, glass_shatter_ms = 0;

    uint32_t water_start_ms = 0, water_quiet_ms = 0;

    bool burst_on = false;
    uint32_t burst_start_ms = 0, bark_window_start_ms = 0;
    int bark_bursts = 0;

    bool smoke = false, co = false, glass = false, doorbell = false, water = false, bark = false;
    float max_snr = 0.0f, max_crest = 0.0f, max_hf = 0.0f;
    uint16_t dom_freq = 0;

    while (fread(pcm, sizeof(int16_t), FRAME_SAMPLES, fp) == FRAME_SAMPLES) {
        now_ms += FRAME_MS;
        frame_features_t f = {0};
        analyze_frame(pcm, FRAME_SAMPLES, &f);

        if (f.snr_db > max_snr) { max_snr = f.snr_db; dom_freq = f.peak_hz; }
        if (f.crest > max_crest) max_crest = f.crest;
        if (f.hf_ratio > max_hf) max_hf = f.hf_ratio;

        if (f.rms < noise_floor * 2.0f) {
            noise_floor = noise_floor * 0.98f + f.rms * 0.02f;
            if (noise_floor < 0.001f) noise_floor = 0.001f;
        }

        float sens_scale = 1.6f - (float)p.sensitivity * 0.08f;
        float thresh_db = 16.0f - (float)p.sensitivity * 0.8f;
        bool above_floor = (f.rms > noise_floor * (2.2f * sens_scale));
        bool is_tone = (f.snr_db >= thresh_db) && above_floor;

        if (is_tone && !tone_on) {
            tone_on = true;
            tone_start_ms = now_ms;
            active_freq = f.peak_hz;
        } else if (!is_tone && tone_on) {
            tone_on = false;
            uint32_t dur_ms = now_ms - tone_start_ms;
            uint32_t gap_ms = tone_start_ms - last_pulse_end_ms;
            last_pulse_end_ms = now_ms;

            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 300 && dur_ms <= 750) {
                t3_pulses = (gap_ms < 800) ? (t3_pulses + 1) : 1;
                if (t3_pulses >= 3) smoke = true;
            } else if (gap_ms > 2500) {
                t3_pulses = 0;
            }

            if (active_freq >= 2600 && active_freq <= 3800 && dur_ms >= 60 && dur_ms <= 220) {
                t4_pulses = (gap_ms < 350) ? (t4_pulses + 1) : 1;
                if (t4_pulses >= 4) co = true;
            } else if (gap_ms > 6000) {
                t4_pulses = 0;
            }

            if (active_freq >= 500 && active_freq <= 2200 && dur_ms >= 120 && dur_ms <= 1000) {
                if (chime_f1 > 0 && (tone_start_ms - chime_f1_end_ms) <= 600 &&
                    abs((int)active_freq - (int)chime_f1) >= 100) {
                    doorbell = true;
                    chime_f1 = 0;
                } else {
                    chime_f1 = active_freq;
                    chime_f1_end_ms = now_ms;
                }
            }
        }

        if (!glass_armed) {
            if (f.rms > noise_floor * (6.0f * sens_scale) && f.crest > p.glass_crest && f.hf_ratio > p.glass_hf) {
                glass_armed = true;
                glass_arm_ms = now_ms;
                glass_shatter_ms = 0;
            }
        } else {
            if ((now_ms - glass_arm_ms) > 700) {
                glass_armed = false;
            } else if (f.rms > noise_floor * (2.5f * sens_scale) && f.hf_ratio > (p.glass_hf + 0.05f) && f.snr_db < 10.0f) {
                glass_shatter_ms += FRAME_MS;
                if (glass_shatter_ms >= 140) {
                    glass = true;
                    glass_armed = false;
                }
            }
        }

        bool is_hiss = (f.rms > noise_floor * (2.2f * sens_scale)) &&
                       (f.hf_ratio > p.water_hf) && (f.snr_db < 9.0f) && (f.crest < 3.2f);
        if (is_hiss) {
            if (water_start_ms == 0) water_start_ms = now_ms;
            water_quiet_ms = 0;
            if ((int)(now_ms - water_start_ms) >= p.water_ms) water = true;
        } else if (water_start_ms > 0) {
            water_quiet_ms += FRAME_MS;
            if (water_quiet_ms >= 2000) water_start_ms = 0;
        }

        bool is_burst = (f.rms > noise_floor * (5.0f * sens_scale)) && (f.snr_db < 12.0f) && (f.zcr < p.bark_zcr);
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
                        bark = true;
                        bark_bursts = 0;
                    }
                }
            }
        }
    }

    fclose(fp);
    printf("{\"smoke\":%s,\"co\":%s,\"glass\":%s,\"doorbell\":%s,\"water\":%s,\"bark\":%s,"
           "\"max_snr_db\":%.1f,\"dom_freq_hz\":%u,\"max_crest\":%.2f,\"max_hf\":%.2f}\n",
           smoke ? "true" : "false", co ? "true" : "false", glass ? "true" : "false",
           doorbell ? "true" : "false", water ? "true" : "false", bark ? "true" : "false",
           max_snr, dom_freq, max_crest, max_hf);
    return 0;
}
