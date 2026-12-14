/*
 * Host-side C test harness compiling directly against main/dsp_engine.c.
 *
 * Build:
 *   gcc -O2 -Wall -Wextra -I main -o tests/dsp_harness tests/dsp_harness.c main/dsp_engine.c -lm
 *
 * Usage:
 *   ./tests/dsp_harness <pcm_16k_mono_s16le.raw> [--pattern <key>|all] [--sens 6] [--learn <train.raw>]
 *                       [--dump-events]   (glass_break/dog_bark: print each event's features)
 */
#include "dsp_engine.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static bool s_dump_events = false; /* --dump-events: one JSON line per closed event (training data) */

static bool run_single_pattern(const char *pcm_path, earshot_pattern_t pat, uint8_t sens,
                               const earshot_melody_t *custom_override,
                               int *triggers_out, uint16_t *trig_freq_out,
                               float *max_snr_out, uint16_t *dom_freq_out,
                               float *max_crest_out, float *max_hf_out)
{
    FILE *fp = fopen(pcm_path, "rb");
    if (!fp) {
        perror("fopen");
        return false;
    }

    dsp_engine_t eng;
    dsp_engine_init(&eng);
    dsp_engine_set_sensitivity(&eng, sens);
    if (custom_override) {
        eng.custom = *custom_override;
    }
    dsp_engine_set_pattern(&eng, pat);

    int16_t pcm[DSP_FRAME_SAMPLES];
    uint32_t now_ms = 0;
    int triggers = 0;
    uint16_t trig_freq = 0;
    float max_snr = 0.0f, max_crest = 0.0f, max_hf = 0.0f;
    uint16_t dom_freq = 0;

    /* The device never stops listening: after the clip, run 1.5 s of silence so detectors that
     * confirm on trailing quiet (doorbell) see the end of the event. */
    int tail_frames = 1500 / DSP_FRAME_MS;
    for (;;) {
        if (fread(pcm, sizeof(int16_t), DSP_FRAME_SAMPLES, fp) != DSP_FRAME_SAMPLES) {
            if (tail_frames-- <= 0) break;
            memset(pcm, 0, sizeof(pcm));
        }
        now_ms += DSP_FRAME_MS;
        dsp_frame_result_t res;
        dsp_frame_features_t feat;
        dsp_engine_process_frame(&eng, pcm, now_ms, &res, &feat);
        if (feat.snr_db > max_snr) { max_snr = feat.snr_db; dom_freq = feat.peak_hz; }
        if (feat.crest > max_crest) max_crest = feat.crest;
        if (feat.hf_ratio > max_hf) max_hf = feat.hf_ratio;
        if (res.triggered) {
            triggers++;
            trig_freq = res.trigger_freq_hz;
        }
        if (s_dump_events && res.event_ended) {
            printf("{\"event_ms\":%u,\"peak_db\":%.2f,\"score\":%.4f,\"feat\":[", now_ms, eng.ev.peak_db,
                   res.event_score);
            for (int k = 0; k < DSP_EV_NFEAT; k++) printf("%s%.6g", k ? "," : "", res.event_feat[k]);
            printf("]}\n");
        }
    }

    fclose(fp);
    if (triggers_out)  *triggers_out  = triggers;
    if (trig_freq_out) *trig_freq_out = trig_freq;
    if (max_snr_out)   *max_snr_out   = max_snr;
    if (dom_freq_out)  *dom_freq_out  = dom_freq;
    if (max_crest_out) *max_crest_out = max_crest;
    if (max_hf_out)    *max_hf_out    = max_hf;
    return true;
}

static bool train_custom_from_file(const char *pcm_path, uint8_t sens, earshot_melody_t *out)
{
    FILE *fp = fopen(pcm_path, "rb");
    if (!fp) {
        perror("fopen(learn)");
        return false;
    }

    dsp_engine_t eng;
    dsp_engine_init(&eng);
    dsp_engine_set_sensitivity(&eng, sens);
    dsp_engine_start_learn(&eng, 0, "Trained");

    int16_t pcm[DSP_FRAME_SAMPLES];
    uint32_t now_ms = 0;
    bool completed = false;

    while (fread(pcm, sizeof(int16_t), DSP_FRAME_SAMPLES, fp) == DSP_FRAME_SAMPLES) {
        now_ms += DSP_FRAME_MS;
        dsp_frame_result_t res;
        dsp_engine_process_frame(&eng, pcm, now_ms, &res, NULL);
        if (res.learn_complete) {
            completed = true;
            break;
        }
    }

    /* Feed trailing silence so learn finalizes cleanly at EOF */
    if (!completed && eng.learning && eng.learn_notes > 0) {
        int16_t silence[DSP_FRAME_SAMPLES] = {0};
        for (int i = 0; i < 150 && !completed; i++) {
            now_ms += DSP_FRAME_MS;
            dsp_frame_result_t res;
            dsp_engine_process_frame(&eng, silence, now_ms, &res, NULL);
            if (res.learn_complete) completed = true;
        }
    }

    fclose(fp);
    if (completed && out) {
        *out = eng.custom;
    }
    return completed;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <raw_s16le_16k.pcm> [--pattern <key>|all] [--sens 6] [--learn <train.raw>] [--dump-events]\n", argv[0]);
        return 2;
    }

    const char *pcm_path = argv[1];
    const char *pattern_arg = "all";
    const char *learn_path = NULL;
    uint8_t sens = 6;

    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--dump-events") == 0) s_dump_events = true;
    }
    for (int i = 2; i < argc - 1; i += 2) {
        if (strcmp(argv[i], "--dump-events") == 0) { i--; continue; }
        if (strcmp(argv[i], "--pattern") == 0) {
            pattern_arg = argv[i + 1];
        } else if (strcmp(argv[i], "--sens") == 0) {
            sens = (uint8_t)atoi(argv[i + 1]);
        } else if (strcmp(argv[i], "--learn") == 0) {
            learn_path = argv[i + 1];
        }
    }

    earshot_melody_t learned = {0};
    bool has_learned = false;
    if (learn_path) {
        has_learned = train_custom_from_file(learn_path, sens, &learned);
        if (!has_learned) {
            fprintf(stderr, "Failed to learn custom pattern from %s\n", learn_path);
            return 3;
        }
    }

    if (strcmp(pattern_arg, "all") == 0) {
        printf("{");
        float max_snr = 0.0f, max_crest = 0.0f, max_hf = 0.0f;
        uint16_t dom_freq = 0;
        for (int i = 0; i < EARSHOT_PAT_COUNT; i++) {
            const earshot_pattern_info_t *info = dsp_pattern_info((earshot_pattern_t)i);
            int trigs = 0;
            uint16_t tf = 0;
            if (!run_single_pattern(pcm_path, (earshot_pattern_t)i, sens,
                                    has_learned ? &learned : NULL,
                                    &trigs, &tf, &max_snr, &dom_freq, &max_crest, &max_hf)) {
                return 1;
            }
            printf("\"%s\":%s,", info->key, trigs > 0 ? "true" : "false");
        }
        printf("\"max_snr_db\":%.1f,\"dom_freq_hz\":%u,\"max_crest\":%.2f,\"max_hf\":%.2f",
               max_snr, dom_freq, max_crest, max_hf);
        if (has_learned) {
            printf(",\"learned_notes\":%u", learned.note_count);
        }
        printf("}\n");
        return 0;
    }

    earshot_pattern_t pat = EARSHOT_PAT_SMOKE;
    if (!dsp_pattern_from_key(pattern_arg, &pat)) {
        fprintf(stderr, "Unknown pattern: %s\n", pattern_arg);
        return 2;
    }

    int trigs = 0;
    uint16_t tf = 0, dom_freq = 0;
    float max_snr = 0.0f, max_crest = 0.0f, max_hf = 0.0f;
    if (!run_single_pattern(pcm_path, pat, sens, has_learned ? &learned : NULL,
                            &trigs, &tf, &max_snr, &dom_freq, &max_crest, &max_hf)) {
        return 1;
    }
    const earshot_pattern_info_t *info = dsp_pattern_info(pat);
    printf("{\"pattern\":\"%s\",\"triggered\":%s,\"trigger_count\":%d,\"trigger_freq_hz\":%u,"
           "\"max_snr_db\":%.1f,\"dom_freq_hz\":%u,\"max_crest\":%.2f,\"max_hf\":%.2f}\n",
           info->key, trigs > 0 ? "true" : "false", trigs, tf,
           max_snr, dom_freq, max_crest, max_hf);
    return 0;
}
