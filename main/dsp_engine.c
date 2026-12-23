#include "dsp_engine.h"
#include "dsp_event_models.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* Built-in pre-trained melody signatures (measured from INMP441 recordings) */
static const earshot_melody_t k_melody_lg = {
    .configured   = true,
    .name         = "LG Appliance",
    .target_hz    = 1868,
    .min_pulse_ms = 100,
    .note_count   = 7,
    .note_hz      = { 1868, 1988, 1670, 1869, 1989, 1867, 2231 },
    .note_dur_ms  = {  336,  208,  208,  192,  112,  384,  368 },
    .note_gap_ms  = {    0,   64,  224,    0,    0,  112,  208 },
};

static const earshot_melody_t k_melody_samsung = {
    .configured   = true,
    .name         = "Samsung Appliance",
    .target_hz    = 2639,
    .min_pulse_ms = 100,
    .note_count   = 8,
    .note_hz      = { 2639, 1761, 2216, 2217, 1760, 2637, 2636, 2640 },
    .note_dur_ms  = {  160,  608,  176,  160,  496,  144,  144,  128 },
    .note_gap_ms  = {    0,   16,    0,  112,  160,   96,  144,  160 },
};

static const earshot_pattern_info_t k_pattern_table[EARSHOT_PAT_COUNT] = {
    [EARSHOT_PAT_SMOKE]       = { EARSHOT_PAT_SMOKE,       "smoke",         "Smoke Alarm (T3)",  true,  true,  NULL },
    [EARSHOT_PAT_CO]          = { EARSHOT_PAT_CO,          "co",            "CO Alarm (T4)",     true,  true,  NULL },
    [EARSHOT_PAT_DOORBELL]    = { EARSHOT_PAT_DOORBELL,    "doorbell",      "Doorbell Chime",    false, true,  NULL },
    [EARSHOT_PAT_LG_CHIME]    = { EARSHOT_PAT_LG_CHIME,    "lg_chime",      "LG Appliance",      false, true,  &k_melody_lg },
    [EARSHOT_PAT_SAMSUNG]     = { EARSHOT_PAT_SAMSUNG,     "samsung_chime", "Samsung Appliance", false, true,  &k_melody_samsung },
    [EARSHOT_PAT_GLASS_BREAK] = { EARSHOT_PAT_GLASS_BREAK, "glass_break",   "Glass Break",       true,  false, NULL },
    [EARSHOT_PAT_DOG_BARK]    = { EARSHOT_PAT_DOG_BARK,    "dog_bark",      "Dog Bark",          false, false, NULL },
    [EARSHOT_PAT_CUSTOM]      = { EARSHOT_PAT_CUSTOM,      "custom",        "Custom",            false, true,  NULL },
};

typedef struct {
    int bin_lo;   /* inclusive FFT bin for tonal peak search (62.5 Hz/bin) */
    int bin_hi;
} dsp_band_profile_t;

/* Per-detector tonal search bands: narrow alarms ignore <2.6 kHz speech/HVAC/washer noise. */
static const dsp_band_profile_t k_band_profiles[EARSHOT_PAT_COUNT] = {
    [EARSHOT_PAT_SMOKE]       = { 43, 61 },  /* 2687 .. 3812 Hz (UL 217 T3 piezo alarms) */
    [EARSHOT_PAT_CO]          = { 43, 61 },  /* 2687 .. 3812 Hz (UL 2034 T4 piezo alarms) */
    [EARSHOT_PAT_DOORBELL]    = {  7, 88 },  /*  437 .. 5500 Hz (keeps doorbell overtones at low SNR) */
    [EARSHOT_PAT_LG_CHIME]    = {  7, 88 },  /*  437 .. 5500 Hz */
    [EARSHOT_PAT_SAMSUNG]     = {  7, 88 },  /*  437 .. 5500 Hz */
    [EARSHOT_PAT_GLASS_BREAK] = {  7, 88 },  /* uses full event band 7..127 */
    [EARSHOT_PAT_DOG_BARK]    = {  7, 88 },  /* uses full event band 7..127 */
    [EARSHOT_PAT_CUSTOM]      = {  7, 88 },  /*  437 .. 5500 Hz */
};

static bool  s_tables_ready = false;
static float s_hann[DSP_FRAME_SAMPLES];
static float s_fft_re[DSP_FRAME_SAMPLES];
static float s_fft_im[DSP_FRAME_SAMPLES];

static void ensure_fft_tables(void)
{
    if (s_tables_ready) return;
    for (int i = 0; i < DSP_FRAME_SAMPLES; i++) {
        s_hann[i] = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i / (float)(DSP_FRAME_SAMPLES - 1)));
    }
    s_tables_ready = true;
}

static void fft_256(float *re, float *im)
{
    int j = 0;
    for (int i = 0; i < DSP_FRAME_SAMPLES; i++) {
        if (i < j) {
            float tr = re[i]; re[i] = re[j]; re[j] = tr;
            float ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
        int m = DSP_FRAME_SAMPLES >> 1;
        while (m >= 1 && j >= m) { j -= m; m >>= 1; }
        j += m;
    }
    for (int len = 2; len <= DSP_FRAME_SAMPLES; len <<= 1) {
        float ang = -2.0f * (float)M_PI / (float)len;
        float wlen_r = cosf(ang), wlen_i = sinf(ang);
        for (int i = 0; i < DSP_FRAME_SAMPLES; i += len) {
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

const earshot_pattern_info_t *dsp_pattern_info(earshot_pattern_t pat)
{
    if (pat < 0 || pat >= EARSHOT_PAT_COUNT) {
        return &k_pattern_table[EARSHOT_PAT_SMOKE];
    }
    return &k_pattern_table[pat];
}

bool dsp_pattern_from_key(const char *key, earshot_pattern_t *out)
{
    if (!key || !out) return false;
    for (int i = 0; i < EARSHOT_PAT_COUNT; i++) {
        if (strcmp(k_pattern_table[i].key, key) == 0) {
            *out = (earshot_pattern_t)i;
            return true;
        }
    }
    /* Friendly aliases */
    if (strcmp(key, "lg") == 0)      { *out = EARSHOT_PAT_LG_CHIME;    return true; }
    if (strcmp(key, "samsung") == 0) { *out = EARSHOT_PAT_SAMSUNG;     return true; }
    if (strcmp(key, "glass") == 0)   { *out = EARSHOT_PAT_GLASS_BREAK; return true; }
    if (strcmp(key, "bark") == 0)    { *out = EARSHOT_PAT_DOG_BARK;    return true; }
    return false;
}

const char *dsp_profile_key(earshot_profile_type_t profile)
{
    switch (profile) {
    case EARSHOT_PROFILE_CADENCE: return "cadence";
    case EARSHOT_PROFILE_MELODY:
    default:                      return "melody";
    }
}

const char *dsp_profile_label(earshot_profile_type_t profile)
{
    switch (profile) {
    case EARSHOT_PROFILE_CADENCE: return "Repeating Beep / Alarm";
    case EARSHOT_PROFILE_MELODY:
    default:                      return "Appliance Melody / Chime";
    }
}

bool dsp_profile_from_key(const char *key, earshot_profile_type_t *out)
{
    if (!key || !out) return false;
    if (strcmp(key, "melody") == 0 || strcmp(key, "chime") == 0) {
        *out = EARSHOT_PROFILE_MELODY;
        return true;
    }
    if (strcmp(key, "cadence") == 0 || strcmp(key, "beep") == 0 || strcmp(key, "alarm") == 0) {
        *out = EARSHOT_PROFILE_CADENCE;
        return true;
    }
    return false;
}

void dsp_engine_reset_detectors(dsp_engine_t *eng)
{
    if (!eng) return;
    eng->tone_on = false;
    eng->tone_start_ms = 0;
    eng->last_pulse_end_ms = 0;
    eng->active_freq = 0;
    eng->freq_ema = 0.0f;
    eng->pending_freq = 0;
    eng->pending_cnt = 0;
    eng->off_cnt = 0;
    eng->note_pitch_cnt = 0;
    eng->tone_peak_rms = 0.0f;
    eng->dip_min_rms = 0.0f;
    eng->dip_start_ms = 0;
    eng->in_dip = false;

    eng->t3_pulses = 0;
    eng->t3_freq = 0;
    eng->t4_pulses = 0;
    eng->t4_freq = 0;
    eng->chime_f1 = 0;
    eng->chime_f1_end_ms = 0;
    eng->chime_pending = false;
    eng->melody_match_idx = 0;
    eng->melody_match_hits = 0;
    eng->melody_last_end_ms = 0;
    eng->custom_cad_pulses = 0;
    eng->custom_cad_freq = 0;
    memset(&eng->ev, 0, sizeof(eng->ev));
}

void dsp_engine_init(dsp_engine_t *eng)
{
    if (!eng) return;
    ensure_fft_tables();
    memset(eng, 0, sizeof(*eng));
    eng->active_pattern = EARSHOT_PAT_SMOKE;
    eng->sensitivity = 6;
    eng->noise_floor = 0.005f;
    eng->noise_floor_dbfs = -46.0f;
    snprintf(eng->custom.name, EARSHOT_PATTERN_NAME_LEN, "Custom");
    eng->custom.min_pulse_ms = 80;
}

void dsp_engine_set_pattern(dsp_engine_t *eng, earshot_pattern_t pat)
{
    if (!eng || pat < 0 || pat >= EARSHOT_PAT_COUNT) return;
    eng->active_pattern = pat;
    dsp_engine_reset_detectors(eng);
}

void dsp_engine_set_sensitivity(dsp_engine_t *eng, uint8_t sensitivity)
{
    if (!eng) return;
    if (sensitivity < 1) sensitivity = 1;
    if (sensitivity > 10) sensitivity = 10;
    eng->sensitivity = sensitivity;
}

void dsp_engine_start_learn_profile(dsp_engine_t *eng, uint32_t now_ms, const char *name,
                                    earshot_profile_type_t profile)
{
    if (!eng) return;
    if (name && name[0]) {
        snprintf(eng->custom.name, EARSHOT_PATTERN_NAME_LEN, "%s", name);
    }
    dsp_engine_reset_detectors(eng);
    eng->learning = true;
    eng->learn_profile = (profile < EARSHOT_PROFILE_COUNT) ? (uint8_t)profile : (uint8_t)EARSHOT_PROFILE_MELODY;
    eng->learn_notes = 0;
    eng->learn_last_end_ms = now_ms;
    eng->learn_arm_ms = now_ms + DSP_LEARN_ARM_MS;
    eng->learn_deadline_ms = now_ms + DSP_LEARN_TIMEOUT_MS;
}

void dsp_engine_start_learn(dsp_engine_t *eng, uint32_t now_ms, const char *name)
{
    dsp_engine_start_learn_profile(eng, now_ms, name, EARSHOT_PROFILE_MELODY);
}

void dsp_engine_cancel_learn(dsp_engine_t *eng)
{
    if (!eng) return;
    eng->learning = false;
    eng->learn_notes = 0;
    dsp_engine_reset_detectors(eng);
}

static void dsp_analyze_frame_band(const int16_t *pcm, size_t n, dsp_frame_features_t *out,
                                   int bin_lo, int bin_hi)
{
    ensure_fft_tables();
    if (bin_lo < 7) bin_lo = 7;
    if (bin_hi > 88) bin_hi = 88;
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

        /* 1st-order difference (~high-pass > 2.5 kHz at 16 kHz) */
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

    /* Search pattern-specific tonal band (62.5 Hz/bin) */
    double best_power = 0.0;
    double sum_bin_power = 1e-12;
    int best_bin = bin_lo;
    for (int b = bin_lo; b <= bin_hi; b++) {
        double p = (double)s_fft_re[b] * (double)s_fft_re[b] +
                   (double)s_fft_im[b] * (double)s_fft_im[b];
        sum_bin_power += p;
        if (p > best_power) {
            best_power = p;
            best_bin = b;
        }
    }
    double avg_bin_power = sum_bin_power / (double)(bin_hi - bin_lo + 1);

    /* Log-magnitude parabolic interpolation (exact for Hann-windowed sinusoids) */
    float interp_bin = (float)best_bin;
    if (best_bin > bin_lo && best_bin < bin_hi) {
        float pL = s_fft_re[best_bin - 1] * s_fft_re[best_bin - 1] +
                   s_fft_im[best_bin - 1] * s_fft_im[best_bin - 1] + 1e-12f;
        float pC = (float)best_power + 1e-12f;
        float pR = s_fft_re[best_bin + 1] * s_fft_re[best_bin + 1] +
                   s_fft_im[best_bin + 1] * s_fft_im[best_bin + 1] + 1e-12f;
        float lL = logf(pL), lC = logf(pC), lR = logf(pR);
        float denom = (lL - 2.0f * lC + lR);
        if (fabsf(denom) > 1e-6f) {
            float delta = 0.5f * (lL - lR) / denom;
            if (delta > -0.5f && delta < 0.5f) interp_bin += delta;
        }
    }

    out->peak_hz = (uint16_t)(interp_bin * ((float)DSP_SAMPLE_RATE_HZ / (float)DSP_FRAME_SAMPLES) + 0.5f);
    double lobe_power = 0.0;
    int lobe_bins = 0;
    for (int b = best_bin - 2; b <= best_bin + 2; b++) {
        if (b < bin_lo || b > bin_hi) continue;
        lobe_power += (double)s_fft_re[b] * (double)s_fft_re[b] + (double)s_fft_im[b] * (double)s_fft_im[b];
        lobe_bins++;
    }
    int rest_bins = (bin_hi - bin_lo + 1) - lobe_bins;
    double rest_power = (sum_bin_power - lobe_power) / (double)(rest_bins > 1 ? rest_bins : 1);
    out->tonal_db = (float)(10.0 * log10((best_power + 1e-12) / (rest_power + 1e-12)));
    out->snr_db = (float)(10.0 * log10((best_power + 1e-12) / (avg_bin_power + 1e-12)));
    if (best_bin == bin_lo || best_bin == bin_hi) {
        out->snr_db = 0.0f;
        out->tonal_db = 0.0f;
    }
    out->rms = rms;
    out->crest = (rms > 1e-5f) ? (peak_abs / rms) : 1.0f;
    out->hf_ratio = (float)(hf_energy / total_energy);
    out->zcr = (float)zero_crossings / (float)n;

    /* Spectral shape for the event detectors: bins 7..DSP_EV_BIN_HI (437 Hz..7.94 kHz), wider than the
     * tonal search band; glass break carries ~40% of its energy above 5.5 kHz. Comb may read +1 bin. */
    double band = 1e-15, cent = 0.0, hf = 0.0, logsum = 0.0;
    static float pw[DSP_EV_BIN_HI + 2];   /* static: keep it off the 6 KB audio task stack */
    for (int b = 7; b <= DSP_EV_BIN_HI + 1; b++) {
        pw[b] = s_fft_re[b] * s_fft_re[b] + s_fft_im[b] * s_fft_im[b];
    }
    for (int b = 7; b <= DSP_EV_BIN_HI; b++) {
        band += pw[b];
        cent += (double)pw[b] * (double)b * 62.5;
        if (b >= 40) hf += pw[b];                    /* 40 * 62.5 = 2500 Hz */
        logsum += log((double)pw[b] + 1e-15);
    }
    out->band_power  = (float)band;
    out->centroid_hz = (float)(cent / band);
    out->hf_frac     = (float)(hf / band);
    const double nbins = (double)(DSP_EV_BIN_HI - 7 + 1);
    out->flatness    = (float)(exp(logsum / nbins) / (band / nbins));
    float best_h = 0.0f;
    uint16_t best_f0 = 0;
    for (int f0b = 5; f0b <= 19; f0b++) {           /* f0 312..1187 Hz */
        double comb = 0.0;
        int harmonics = 0;
        for (int k = f0b; k <= DSP_EV_BIN_HI; k += f0b) {
            if (k < 7) continue;
            for (int j = (k - 1 < 7 ? 7 : k - 1); j <= k + 1; j++) comb += pw[j];
            harmonics++;
        }
        if (harmonics < 2) continue;
        float r = (float)(comb / band);
        if (r > best_h) { best_h = r; best_f0 = (uint16_t)(f0b * 62.5f); }
    }
    out->harmonicity = best_h;
    out->f0_hz = best_f0;
}

void dsp_analyze_frame(const int16_t *pcm, size_t n, dsp_frame_features_t *out)
{
    dsp_analyze_frame_band(pcm, n, out, 7, 88);
}

static void finalize_learn(dsp_engine_t *eng, dsp_frame_result_t *res)
{
    earshot_melody_t *m = &eng->custom;
    m->configured = true;
    m->profile = eng->learn_profile;
    m->note_count = eng->learn_notes;
    m->target_hz = eng->learn_hz[0];
    m->min_pulse_ms = (uint16_t)(eng->learn_dur[0] > 150 ? 100 : 80);
    m->cadence_on_ms = 0;
    m->cadence_off_ms = 0;
    m->cadence_pulses = 0;
    m->band_lo_hz = 0;
    m->band_hi_hz = 0;
    for (int n = 0; n < eng->learn_notes; n++) {
        m->note_hz[n] = eng->learn_hz[n];
        m->note_dur_ms[n] = eng->learn_dur[n];
        m->note_gap_ms[n] = eng->learn_gap[n];
    }
    if (m->profile == EARSHOT_PROFILE_CADENCE && eng->learn_notes >= 2) {
        m->target_hz = median_u16(eng->learn_hz, eng->learn_notes);
        m->cadence_on_ms = median_u16(eng->learn_dur, eng->learn_notes);
        m->cadence_off_ms = median_u16(&eng->learn_gap[1], eng->learn_notes - 1);
        if (m->cadence_off_ms < 40) m->cadence_off_ms = 40;
        m->cadence_pulses = eng->learn_notes > 6 ? 6 : eng->learn_notes;
        m->min_pulse_ms = (uint16_t)(m->cadence_on_ms * 55 / 100);
        if (m->min_pulse_ms < 40) m->min_pulse_ms = 40;
        uint16_t half_bw = (uint16_t)((uint32_t)m->target_hz * 12 / 100);
        if (half_bw < 250) half_bw = 250;
        m->band_lo_hz = (m->target_hz > half_bw + 437) ? (uint16_t)(m->target_hz - half_bw) : 437;
        m->band_hi_hz = (m->target_hz + half_bw < 5500) ? (uint16_t)(m->target_hz + half_bw) : 5500;
    } else if (m->profile == EARSHOT_PROFILE_CADENCE) {
        /* Fallback if only 1 beep captured */
        m->profile = EARSHOT_PROFILE_MELODY;
    }
    res->learn_complete = true;
    res->learned_freq_hz = m->target_hz;
    res->learned_note_count = m->note_count;

    eng->learn_notes = 0;
    eng->learning = false;
    eng->active_pattern = EARSHOT_PAT_CUSTOM;
    dsp_engine_reset_detectors(eng);
}

static bool melody_freq_matches(uint16_t freq, uint16_t exp_hz)
{
    /* Match fundamental or 2nd/sub-octave harmonic within +/-3.5%: piezo buzzers
     * flip dominant harmonic across mic/enclosure responses (e.g. Samsung E6 1320 vs E7 2639 Hz). */
    const uint16_t targets[3] = { exp_hz, (uint16_t)(exp_hz / 2), (uint16_t)(exp_hz * 2) };
    for (int i = 0; i < 3; i++) {
        uint16_t t = targets[i];
        if (t < 400 || t > 7000) continue;
        uint16_t tol = (uint16_t)((uint32_t)t * 35 / 1000);
        if (tol < 45) tol = 45;
        if (tol > 95) tol = 95;
        if (abs((int)freq - (int)t) <= tol) return true;
    }
    return false;
}

static bool match_melody_note(dsp_engine_t *eng, const earshot_melody_t *mel,
                              uint16_t saved_freq, uint32_t orig_start_ms,
                              uint32_t end_ms, uint32_t dur_ms)
{
    if (!mel || !mel->configured) return false;
    uint8_t ncount = (mel->note_count >= 1 && mel->note_count <= EARSHOT_MAX_NOTES) ? mel->note_count : 1;
    uint8_t idx = eng->melody_match_idx;

    if (idx > 0) {
        uint32_t expected_gap = mel->note_gap_ms[idx];
        uint32_t max_gap = expected_gap * 2 + 600;
        if (max_gap < 1200) max_gap = 1200;
        if ((orig_start_ms - eng->melody_last_end_ms) > max_gap) {
            idx = 0;
            eng->melody_match_idx = 0;
            eng->melody_match_hits = 0;
        }
    }

    uint16_t exp_hz = mel->note_hz[idx] ? mel->note_hz[idx] : mel->target_hz;
    uint16_t exp_dur = mel->note_dur_ms[idx] ? mel->note_dur_ms[idx] : mel->min_pulse_ms;
    uint32_t min_d = (exp_dur * 30) / 100;
    uint32_t max_d = (exp_dur * 250) / 100 + 120;
    if (min_d < 60) min_d = 60;

    bool matched = (melody_freq_matches(saved_freq, exp_hz) && dur_ms >= min_d && dur_ms <= max_d);
    bool skip_matched = false;
    uint8_t max_skips = (ncount >= 6) ? 2 : (ncount >= 4 ? 1 : 0);
    if (!matched && max_skips > 0 && (idx + 1) < ncount && (eng->melody_match_hits + max_skips > idx)) {
        uint16_t next_hz = mel->note_hz[idx + 1] ? mel->note_hz[idx + 1] : mel->target_hz;
        if (melody_freq_matches(saved_freq, next_hz) && dur_ms >= 60) {
            skip_matched = true;
        }
    }

    if (matched || skip_matched) {
        eng->melody_last_end_ms = end_ms;
        eng->melody_match_hits++;
        idx += skip_matched ? 2 : 1;
        uint8_t req_hits = (ncount >= 6) ? (ncount - 2) : ((ncount >= 4) ? (ncount - 1) : ncount);
        if (idx >= ncount || eng->melody_match_hits >= req_hits) {
            eng->melody_match_idx = 0;
            eng->melody_match_hits = 0;
            return true;
        }
        eng->melody_match_idx = idx;
    } else if (idx > 0) {
        uint16_t prev_hz = mel->note_hz[idx - 1] ? mel->note_hz[idx - 1] : mel->target_hz;
        if (melody_freq_matches(saved_freq, prev_hz)) {
            eng->melody_last_end_ms = end_ms;
        } else {
            uint16_t f0 = mel->note_hz[0] ? mel->note_hz[0] : mel->target_hz;
            if (melody_freq_matches(saved_freq, f0)) {
                eng->melody_match_idx = 1;
                eng->melody_match_hits = 1;
                eng->melody_last_end_ms = end_ms;
            } else {
                eng->melody_match_idx = 0;
                eng->melody_match_hits = 0;
            }
        }
    }
    return false;
}

/* ---------------- Event detectors (glass break, dog bark) ----------------
 * Feature order (must match tests/train_event_models.py FEATURES):
 *  0 ln(duration ms)   1 attack dB      2 centroid kHz   3 hf_frac        4 flatness
 *  5 harmonicity       6 median tonal   7 max crest      8 ln(decay dB/s + 1)
 *  9 front energy share (first 96 ms)  10 drop dB (peak - last 3 frames)  11 level std dB
 * 12 onsets inside (+6 dB jumps)       13 median voiced f0 kHz  14 voiced f0 slope kHz/s
 * 15 voiced fraction (harmonicity > 0.6)
 */
static void event_add_frame(dsp_event_t *ev, const dsp_frame_features_t *f, float db)
{
    uint16_t i = ev->frames;
    float prev = (i == 0) ? ev->pre_db : ev->prev_db;
    if (i < 3 && db - prev > ev->attack) ev->attack = db - prev;
    if (i > 0 && db - prev > 6.0f) ev->n_onsets++;
    if (i == 0 || db > ev->peak_db) { ev->peak_db = db; ev->peak_idx = i; }
    ev->last_db[2] = ev->last_db[1];
    ev->last_db[1] = ev->last_db[0];
    ev->last_db[0] = db;
    double w = (double)f->band_power;
    ev->w_sum  += w;
    ev->w_cent += w * f->centroid_hz;
    ev->w_hf   += w * f->hf_frac;
    ev->w_flat += w * f->flatness;
    ev->w_harm += w * f->harmonicity;
    double en = pow(10.0, db / 10.0);
    ev->en_sum += en;
    if (i < 6) ev->en_front += en;
    ev->db_sum += db;
    ev->db_sq  += (double)db * db;
    if (f->crest > ev->crest_max) ev->crest_max = f->crest;
    if (i < DSP_EV_MAX_FRAMES) {
        float tq = f->tonal_db * 4.0f;
        ev->tonal_q[i] = (uint8_t)(tq < 0.0f ? 0 : (tq > 255.0f ? 255 : tq + 0.5f));
    }
    if (f->harmonicity > 0.6f) {
        if (ev->n_voiced < DSP_EV_MAX_FRAMES) ev->f0_q[ev->n_voiced] = (uint8_t)(f->f0_hz / 62.5f + 0.5f);
        double t = i * (DSP_FRAME_MS / 1000.0), fz = f->f0_hz;
        ev->n_voiced++;
        ev->v_t += t; ev->v_tt += t * t; ev->v_f += fz; ev->v_tf += t * fz;
    }
    ev->prev_db = db;
    ev->frames++;
}

/* Median of quantised values via counting sort (numpy median: mean of the middle two) */
static float median_q(const uint8_t *q, uint16_t n, float scale)
{
    if (n == 0) return 0.0f;
    if (n > DSP_EV_MAX_FRAMES) n = DSP_EV_MAX_FRAMES;
    uint16_t hist[256] = {0};
    for (uint16_t i = 0; i < n; i++) hist[q[i]]++;
    uint16_t lo_rank = (n - 1) / 2, hi_rank = n / 2, seen = 0;
    int lo = -1, hi = -1;
    for (int v = 0; v < 256 && hi < 0; v++) {
        seen += hist[v];
        if (lo < 0 && seen > lo_rank) lo = v;
        if (seen > hi_rank) hi = v;
    }
    return 0.5f * (float)(lo + hi) * scale;
}

static void event_features(const dsp_event_t *ev, float *x)
{
    float n = (float)ev->frames;
    float dur = n * DSP_FRAME_MS;
    float tail_frames = (float)(ev->frames - 1 - ev->peak_idx) * DSP_FRAME_MS;
    float decay = (ev->peak_db - ev->last_db[0]) / (tail_frames > DSP_FRAME_MS ? tail_frames : DSP_FRAME_MS) * 1000.0f;
    int nlast = ev->frames < 3 ? ev->frames : 3;
    float last_mean = 0.0f;
    for (int k = 0; k < nlast; k++) last_mean += ev->last_db[k];
    last_mean /= (float)nlast;
    float mean_db = (float)(ev->db_sum / n);
    float var = (float)(ev->db_sq / n) - mean_db * mean_db;
    float slope = 0.0f;
    if (ev->n_voiced >= 3) {
        double nv = ev->n_voiced, den = nv * ev->v_tt - ev->v_t * ev->v_t;
        if (den > 1e-12) slope = (float)((nv * ev->v_tf - ev->v_t * ev->v_f) / den);
    }
    x[0]  = logf(dur);
    x[1]  = ev->attack;
    x[2]  = (float)(ev->w_cent / ev->w_sum) / 1000.0f;
    x[3]  = (float)(ev->w_hf / ev->w_sum);
    x[4]  = (float)(ev->w_flat / ev->w_sum);
    x[5]  = (float)(ev->w_harm / ev->w_sum);
    x[6]  = median_q(ev->tonal_q, ev->frames, 0.25f);
    x[7]  = ev->crest_max;
    x[8]  = logf((decay > 0.0f ? decay : 0.0f) + 1.0f);
    x[9]  = (float)(ev->en_front / ev->en_sum);
    x[10] = ev->peak_db - last_mean;
    x[11] = sqrtf(var > 0.0f ? var : 0.0f);
    x[12] = (float)ev->n_onsets;
    x[13] = median_q(ev->f0_q, ev->n_voiced, 62.5f) / 1000.0f;
    x[14] = slope / 1000.0f;
    x[15] = (float)ev->n_voiced / n;
}

static float model_score(const dsp_event_model_t *m, const float *x)
{
    float s = 0.0f;
    for (uint16_t t = 0; t < m->n_trees; t++) {
        const dsp_tree_node_t *nd = &m->nodes[m->roots[t]];
        while (nd->feat >= 0) nd = &m->nodes[x[nd->feat] <= nd->thr ? nd->left : nd->right];
        s += nd->value;
    }
    return s * m->learn_rate;
}

/* Track events frame by frame; on the frame an event closes, score it. Returns true on a hit.
 * A single quiet frame inside an event is kept (as in the training prototype); two end it. */
static bool event_frame(dsp_engine_t *eng, const dsp_frame_features_t *f, dsp_frame_result_t *res,
                        const dsp_event_model_t *model)
{
    dsp_event_t *ev = &eng->ev;
    float db = 20.0f * log10f(f->rms / eng->noise_floor + 1e-9f);
    if (!ev->on) {
        if (db >= DSP_EV_ON_DB) {
            float pre = ev->prev_db;
            memset(ev, 0, sizeof(*ev));
            ev->on = true;
            ev->pre_db = pre;
            event_add_frame(ev, f, db);
        } else {
            ev->prev_db = db;
        }
        return false;
    }
    if (db < DSP_EV_OFF_DB) {
        if (++ev->off_cnt < 2) {
            eng->ev_pending = *f;           /* maybe part of the event: decide on the next frame */
            eng->ev_pending_db = db;
            return false;
        }
        event_features(ev, res->event_feat);
        res->event_ended = true;
        res->event_score = model_score(model, res->event_feat);
        float thr = model->threshold + (6.0f - (float)eng->sensitivity) * 0.25f;
        ev->on = false;
        ev->prev_db = db;
        return res->event_score > thr;
    }
    if (ev->off_cnt == 1) event_add_frame(ev, &eng->ev_pending, eng->ev_pending_db);
    ev->off_cnt = 0;
    event_add_frame(ev, f, db);
    return false;
}

/*
 * 2nd-order Butterworth high-pass ahead of all analysis. The I2S MEMS path carries strong
 * sub-100 Hz energy (pressure swells, handling, HVAC); per-frame DC removal can't cancel a
 * 10-30 Hz swing across a 16 ms frame, so it leaked into the 437 Hz bin and passed the
 * tone gate, filling the gaps between alarm beeps and doorbell notes with false notes.
 */
static void input_highpass(dsp_engine_t *eng, const int16_t *in, int16_t *out, size_t n)
{
    static bool  ready = false;
    static float b0, b1, b2, a1, a2;
    if (!ready) {
        float w0 = 2.0f * (float)M_PI * (float)DSP_HPF_CUTOFF_HZ / (float)DSP_SAMPLE_RATE_HZ;
        float cw = cosf(w0), alpha = sinf(w0) / (2.0f * 0.70710678f);
        float a0 = 1.0f + alpha;
        b0 = (1.0f + cw) * 0.5f / a0;
        b1 = -(1.0f + cw) / a0;
        b2 = b0;
        a1 = -2.0f * cw / a0;
        a2 = (1.0f - alpha) / a0;
        ready = true;
    }
    for (size_t i = 0; i < n; i++) {
        float x = (float)in[i];
        float y = b0 * x + b1 * eng->hpf_x1 + b2 * eng->hpf_x2 - a1 * eng->hpf_y1 - a2 * eng->hpf_y2;
        eng->hpf_x2 = eng->hpf_x1;
        eng->hpf_x1 = x;
        eng->hpf_y2 = eng->hpf_y1;
        eng->hpf_y1 = y;
        if (y > 32767.0f) y = 32767.0f;
        if (y < -32768.0f) y = -32768.0f;
        out[i] = (int16_t)lrintf(y);
    }
}

void dsp_engine_process_frame(dsp_engine_t *eng, const int16_t *pcm_in, uint32_t now_ms,
                              dsp_frame_result_t *res, dsp_frame_features_t *feat_out)
{
    int16_t pcm[DSP_FRAME_SAMPLES];
    input_highpass(eng, pcm_in, pcm, DSP_FRAME_SAMPLES);

    memset(res, 0, sizeof(*res));

    /* Check learn completion (trailing silence) or timeout first */
    if (eng->learning) {
        if (eng->learn_notes > 0 && (now_ms - eng->learn_last_end_ms) >= DSP_LEARN_SILENCE_END_MS) {
            finalize_learn(eng, res);
            return;
        }
        if ((int32_t)(now_ms - eng->learn_deadline_ms) >= 0) {
            eng->learn_notes = 0;
            eng->learning = false;
            res->learn_timeout = true;
            dsp_engine_reset_detectors(eng);
            return;
        }
    }

    dsp_frame_features_t f = {0};
    int bin_lo = 7, bin_hi = 88;
    if (!eng->learning && eng->active_pattern >= 0 && eng->active_pattern < EARSHOT_PAT_COUNT) {
        bin_lo = k_band_profiles[eng->active_pattern].bin_lo;
        bin_hi = k_band_profiles[eng->active_pattern].bin_hi;
        if (eng->active_pattern == EARSHOT_PAT_CUSTOM && eng->custom.configured) {
            uint16_t lo_hz = eng->custom.band_lo_hz;
            uint16_t hi_hz = eng->custom.band_hi_hz;
            if ((lo_hz == 0 || hi_hz <= lo_hz) &&
                eng->custom.profile == EARSHOT_PROFILE_CADENCE && eng->custom.target_hz >= 437) {
                uint16_t half_bw = (uint16_t)((uint32_t)eng->custom.target_hz * 12 / 100);
                if (half_bw < 250) half_bw = 250;
                lo_hz = (eng->custom.target_hz > half_bw + 437) ? (uint16_t)(eng->custom.target_hz - half_bw) : 437;
                hi_hz = (eng->custom.target_hz + half_bw < 5500) ? (uint16_t)(eng->custom.target_hz + half_bw) : 5500;
            }
            if (lo_hz > 0 && hi_hz > lo_hz) {
                bin_lo = (int)(lo_hz / 62.5f);
                bin_hi = (int)((hi_hz + 62.4f) / 62.5f);
                if (bin_lo < 7) bin_lo = 7;
                if (bin_hi > 88) bin_hi = 88;
                if (bin_hi <= bin_lo) { bin_lo = 7; bin_hi = 88; }
            }
        }
    }
    dsp_analyze_frame_band(pcm, DSP_FRAME_SAMPLES, &f, bin_lo, bin_hi);
    if (feat_out) *feat_out = f;

    /* Adaptive noise floor tracks quiet non-tonal frames only */
    if (f.snr_db < 12.0f && f.rms < eng->noise_floor * 2.0f) {
        eng->noise_floor = eng->noise_floor * 0.98f + f.rms * 0.02f;
        if (eng->noise_floor < 0.0002f) eng->noise_floor = 0.0002f;
    }

    eng->last_freq_hz = f.peak_hz;
    eng->last_snr_db = f.snr_db;
    eng->last_rms = f.rms;
    eng->noise_floor_dbfs = 20.0f * log10f(eng->noise_floor + 1e-6f);

    float sens_scale = 1.6f - (float)eng->sensitivity * 0.08f; /* 0.80 .. 1.52 */
    float thresh_db  = 18.0f - (float)eng->sensitivity * 0.65f; /* 14.1 dB @ sens=6 */

    const earshot_pattern_info_t *info = dsp_pattern_info(eng->active_pattern);

    /* --- Non-tonal detectors (Glass Break, Dog Bark) --- */
    if (!eng->learning && !info->is_tonal) {
        const dsp_event_model_t *model = (eng->active_pattern == EARSHOT_PAT_GLASS_BREAK)
                                             ? &k_glass_model : &k_bark_model;
        if (event_frame(eng, &f, res, model)) {
            res->triggered = true;
            res->trigger_freq_hz = (uint16_t)(res->event_feat[2] * 1000.0f + 0.5f); /* event centroid */
        }
        return;
    }

    /* --- Tonal note segmentation (Learn Mode, Smoke, CO, Doorbell, LG, Samsung, Custom) --- */
    bool above_floor = (f.rms >= 0.0015f);
    bool is_tone = (f.tonal_db >= thresh_db) && above_floor;

    bool note_ended = false;
    bool legato_restart = false;
    uint32_t end_ms = now_ms;
    uint16_t ended_freq = eng->active_freq;
    uint16_t next_freq = f.peak_hz;

    if (is_tone && !eng->tone_on) {
        eng->tone_on = true;
        eng->tone_start_ms = now_ms;
        eng->active_freq = f.peak_hz;
        eng->freq_ema = (float)f.peak_hz;
        eng->pending_cnt = 0;
        eng->off_cnt = 0;
        eng->note_pitch_cnt = 0;
        eng->note_pitches[eng->note_pitch_cnt++] = f.peak_hz;
        eng->tone_peak_rms = f.rms;
        eng->dip_min_rms = f.rms;
        eng->dip_start_ms = now_ms;
        eng->in_dip = false;
    } else if (is_tone && eng->tone_on) {
        eng->off_cnt = 0;
        if (f.rms > eng->tone_peak_rms) eng->tone_peak_rms = f.rms;
        if (!eng->in_dip && f.rms < eng->tone_peak_rms * 0.38f) {
            eng->in_dip = true;
            eng->dip_min_rms = f.rms;
            eng->dip_start_ms = now_ms;
        } else if (eng->in_dip && f.rms < eng->dip_min_rms) {
            eng->dip_min_rms = f.rms;
        }

        float shift_thresh = eng->freq_ema * 0.045f;
        if (shift_thresh < 40.0f) shift_thresh = 40.0f;
        if (fabsf((float)f.peak_hz - eng->freq_ema) >= shift_thresh) {
            if (abs((int)f.peak_hz - (int)eng->pending_freq) <= 65) {
                eng->pending_cnt++;
            } else {
                eng->pending_freq = f.peak_hz;
                eng->pending_cnt = 1;
            }
            if (eng->pending_cnt >= 2) {
                if ((now_ms - eng->tone_start_ms) >= 90 && eng->note_pitch_cnt >= 3) {
                    note_ended = true;
                    legato_restart = true;
                    end_ms = (eng->in_dip && eng->dip_start_ms > eng->tone_start_ms + 60) ? eng->dip_start_ms : now_ms;
                    ended_freq = (eng->note_pitch_cnt > 0) ? median_u16(eng->note_pitches, eng->note_pitch_cnt)
                                                           : (uint16_t)(eng->freq_ema + 0.5f);
                    next_freq = f.peak_hz;
                    eng->pending_cnt = 0;
                } else {
                    eng->active_freq = f.peak_hz;
                    eng->freq_ema = (float)f.peak_hz;
                    eng->note_pitch_cnt = 0;
                    eng->note_pitches[eng->note_pitch_cnt++] = eng->pending_freq;
                    eng->note_pitches[eng->note_pitch_cnt++] = f.peak_hz;
                    eng->tone_peak_rms = f.rms;
                    eng->dip_min_rms = f.rms;
                    eng->in_dip = false;
                    eng->pending_cnt = 0;
                }
            }
        } else {
            eng->pending_cnt = 0;
            if (!eng->in_dip && eng->note_pitch_cnt < 64) {
                eng->note_pitches[eng->note_pitch_cnt++] = f.peak_hz;
            }
            eng->freq_ema = eng->freq_ema * 0.75f + (float)f.peak_hz * 0.25f;
            eng->active_freq = (uint16_t)(eng->freq_ema + 0.5f);

            if (eng->in_dip && f.rms >= eng->dip_min_rms * 1.8f && f.rms >= 0.0025f &&
                (now_ms - eng->tone_start_ms) >= 120) {
                note_ended = true;
                legato_restart = true;
                end_ms = (eng->dip_start_ms > eng->tone_start_ms + 60) ? eng->dip_start_ms : now_ms;
                ended_freq = (eng->note_pitch_cnt > 0) ? median_u16(eng->note_pitches, eng->note_pitch_cnt)
                                                       : (uint16_t)(eng->freq_ema + 0.5f);
                next_freq = f.peak_hz;
            }
        }
    } else if (!is_tone && eng->tone_on) {
        eng->off_cnt++;
        if (eng->off_cnt >= 2) {
            eng->tone_on = false;
            eng->pending_cnt = 0;
            eng->off_cnt = 0;
            note_ended = true;
            end_ms = (eng->in_dip && eng->dip_start_ms > eng->tone_start_ms + 60) ? eng->dip_start_ms : now_ms;
            ended_freq = (eng->note_pitch_cnt > 0) ? median_u16(eng->note_pitches, eng->note_pitch_cnt)
                                                   : (uint16_t)(eng->freq_ema + 0.5f);
        }
    }

    /* Doorbell: a ding-dong stands alone. Confirm once DSP_CHIME_QUIET_MS pass with no new real
     * note (cancelled in the DOORBELL rule below); a melody (LG/Samsung end-of-cycle, music)
     * carries on and cancels the match. */
    if (eng->chime_pending) {
        if (!eng->tone_on && (now_ms - eng->chime_pending_end_ms) >= DSP_CHIME_QUIET_MS) {
            eng->chime_pending = false;
            res->triggered = true;
            res->trigger_freq_hz = eng->chime_pending_hz;
        }
    }

    if (!note_ended) return;

    uint32_t orig_start_ms = eng->tone_start_ms;
    uint32_t dur_ms = (end_ms > orig_start_ms) ? (end_ms - orig_start_ms) : (now_ms - orig_start_ms);
    uint32_t gap_ms = orig_start_ms - eng->last_pulse_end_ms;
    eng->last_pulse_end_ms = end_ms;
    uint16_t saved_freq = ended_freq;
    float saved_rms = eng->tone_peak_rms;

    if (legato_restart) {
        eng->tone_start_ms = now_ms;
        eng->active_freq = next_freq;
        eng->freq_ema = (float)next_freq;
        eng->note_pitch_cnt = 0;
        eng->note_pitches[eng->note_pitch_cnt++] = next_freq;
        eng->tone_peak_rms = f.rms;
        eng->dip_min_rms = f.rms;
        eng->dip_start_ms = now_ms;
        eng->in_dip = false;
    } else {
        eng->active_freq = saved_freq;
    }

    /* Learn Mode: capture notes for the single Custom pattern */
    if (eng->learning) {
        uint32_t min_learn_dur = (eng->learn_profile == EARSHOT_PROFILE_CADENCE) ? 50 : 90;
        if ((int32_t)(now_ms - eng->learn_arm_ms) >= 0 &&
            dur_ms >= min_learn_dur && saved_freq >= 600 && saved_rms >= 0.0018f) {
            if (eng->learn_notes < EARSHOT_MAX_NOTES) {
                eng->learn_hz[eng->learn_notes] = saved_freq;
                eng->learn_dur[eng->learn_notes] = (uint16_t)(dur_ms > 5000 ? 5000 : dur_ms);
                uint16_t g = (eng->learn_notes == 0)
                                 ? 0
                                 : (uint16_t)(orig_start_ms > eng->learn_last_end_ms
                                                  ? (orig_start_ms - eng->learn_last_end_ms)
                                                  : 0);
                if (eng->learn_notes > 0 && g < 35 &&
                    abs((int)saved_freq - (int)eng->learn_hz[eng->learn_notes - 1]) < 40) {
                    g = 35;
                }
                eng->learn_gap[eng->learn_notes] = g;
                eng->learn_last_end_ms = end_ms;
                eng->learn_notes++;

                res->note_learned = true;
                res->learn_note_idx = eng->learn_notes;
                res->last_note_hz = saved_freq;
                res->last_note_dur_ms = eng->learn_dur[eng->learn_notes - 1];
                res->last_note_gap_ms = g;
            }
            if (eng->learn_notes >= EARSHOT_MAX_NOTES) {
                finalize_learn(eng, res);
            }
        }
        return;
    }

    /* Run ONLY the active tonal pattern detector */
    switch (eng->active_pattern) {
    case EARSHOT_PAT_SMOKE:
        if (saved_freq >= 2900 && saved_freq <= 3600 && dur_ms >= 300 && dur_ms <= 750) {
            if (eng->t3_pulses > 0 && gap_ms >= 250 && gap_ms <= 800 &&
                abs((int)saved_freq - (int)eng->t3_freq) <= 60) {
                eng->t3_pulses++;
            } else {
                eng->t3_pulses = 1;
                eng->t3_freq = saved_freq;
            }
            if (eng->t3_pulses >= 3) {
                eng->t3_pulses = 0;
                res->triggered = true;
                res->trigger_freq_hz = saved_freq;
            }
        } else if (gap_ms > 2500) {
            eng->t3_pulses = 0;
        }
        break;

    case EARSHOT_PAT_CO:
        if (saved_freq >= 2900 && saved_freq <= 3600 && dur_ms >= 70 && dur_ms <= 160) {
            if (eng->t4_pulses > 0 && gap_ms >= 50 && gap_ms <= 160 &&
                abs((int)saved_freq - (int)eng->t4_freq) <= 60) {
                eng->t4_pulses++;
            } else {
                eng->t4_pulses = 1;
                eng->t4_freq = saved_freq;
            }
            if (eng->t4_pulses >= 4) {
                eng->t4_pulses = 0;
                res->triggered = true;
                res->trigger_freq_hz = saved_freq;
            }
        } else if (gap_ms > 6000) {
            eng->t4_pulses = 0;
        }
        break;

    case EARSHOT_PAT_DOORBELL: {
        /* 2-tone descending "ding-dong" chime: 600-2200 Hz, >= 15% downward interval (minor 3rd+),
         * < 600 ms gap, then DSP_CHIME_QUIET_MS without another real note.
         * Level gate is relative to the room floor (was an absolute 0.025 RMS, ~88 dB SPL at the
         * ICS-43434, which a real chime across a room never reaches). Its 0.0020 floor matches the
         * appliance-chime gates; speech is rejected by the tone gate and the two-note shape. */
        float chime_gate = fmaxf(0.0020f, eng->noise_floor * 3.0f * sens_scale);
        /* A real note after the "dong" (not a short/quiet decay blip) means it was a melody */
        if (eng->chime_pending && orig_start_ms > eng->chime_pending_end_ms &&
            dur_ms >= 90 && saved_rms >= chime_gate) {
            eng->chime_pending = false;
        }
        if (saved_freq >= 600 && saved_freq <= 2200 && dur_ms >= 180 && dur_ms <= 1000 &&
            saved_rms >= chime_gate) {
            if (eng->chime_f1 > 0 && (orig_start_ms - eng->chime_f1_end_ms) <= 600 &&
                eng->chime_f1 > saved_freq &&
                (uint32_t)eng->chime_f1 * 100 >= (uint32_t)saved_freq * 115) {
                eng->chime_f1 = 0;
                eng->chime_pending = true;
                eng->chime_pending_hz = saved_freq;
                eng->chime_pending_end_ms = end_ms;
            } else {
                eng->chime_f1 = saved_freq;
                eng->chime_f1_end_ms = end_ms;
            }
        }
        break;
    }

    case EARSHOT_PAT_LG_CHIME:
    case EARSHOT_PAT_SAMSUNG:
        if (dur_ms >= 90 && saved_rms >= 0.0020f && info->melody) {
            if (match_melody_note(eng, info->melody, saved_freq, orig_start_ms, end_ms, dur_ms)) {
                res->triggered = true;
                res->trigger_freq_hz = saved_freq;
            }
        }
        break;

    case EARSHOT_PAT_CUSTOM:
        if (!eng->custom.configured || saved_rms < 0.0020f) break;
        if (eng->custom.profile == EARSHOT_PROFILE_CADENCE) {
            uint16_t tgt = eng->custom.target_hz;
            uint16_t on_ms = eng->custom.cadence_on_ms > 0 ? eng->custom.cadence_on_ms : 200;
            uint16_t off_ms = eng->custom.cadence_off_ms > 0 ? eng->custom.cadence_off_ms : 200;
            uint8_t req = (eng->custom.cadence_pulses >= 2 && eng->custom.cadence_pulses <= 8)
                              ? eng->custom.cadence_pulses
                              : 3;
            uint16_t ftol = (uint16_t)((uint32_t)tgt * 5 / 100);
            if (ftol < 60) ftol = 60;
            uint32_t dur_lo = (uint32_t)on_ms * 55 / 100;
            if (dur_lo < 40) dur_lo = 40;
            uint32_t dur_hi = (uint32_t)on_ms * 165 / 100;
            if (dur_hi < dur_lo + 80) dur_hi = dur_lo + 80;
            uint32_t gap_lo = (uint32_t)off_ms * 45 / 100;
            if (gap_lo < 30) gap_lo = 30;
            uint32_t gap_hi = (uint32_t)off_ms * 185 / 100;
            if (gap_hi < gap_lo + 100) gap_hi = gap_lo + 100;
            uint32_t reset_gap = (uint32_t)off_ms * 4;
            if (reset_gap < 2500) reset_gap = 2500;

            if (tgt > 0 && abs((int)saved_freq - (int)tgt) <= ftol &&
                dur_ms >= dur_lo && dur_ms <= dur_hi) {
                if (eng->custom_cad_pulses > 0 && gap_ms >= gap_lo && gap_ms <= gap_hi &&
                    abs((int)saved_freq - (int)eng->custom_cad_freq) <= 60) {
                    eng->custom_cad_pulses++;
                } else {
                    eng->custom_cad_pulses = 1;
                    eng->custom_cad_freq = saved_freq;
                }
                if (eng->custom_cad_pulses >= req) {
                    eng->custom_cad_pulses = 0;
                    res->triggered = true;
                    res->trigger_freq_hz = saved_freq;
                }
            } else if (gap_ms > reset_gap) {
                eng->custom_cad_pulses = 0;
            }
        } else if (dur_ms >= 90) {
            if (match_melody_note(eng, &eng->custom, saved_freq, orig_start_ms, end_ms, dur_ms)) {
                res->triggered = true;
                res->trigger_freq_hz = saved_freq;
            }
        }
        break;

    default:
        break;
    }
}
