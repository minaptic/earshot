#include "http_api.h"
#include "audio_dsp.h"
#include "radio_mode.h"
#include "wifi_node.h"
#include "cJSON.h"
#include "esp_app_desc.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#include <stdlib.h>
#include <string.h>

static const char *TAG = "HTTP_API";

static esp_err_t send_json(httpd_req_t *req, cJSON *root)
{
    char *str = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (!str) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "JSON encode failed");
        return ESP_FAIL;
    }
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    esp_err_t err = httpd_resp_send(req, str, HTTPD_RESP_USE_STRLEN);
    cJSON_free(str);
    return err;
}

static cJSON *read_json_body(httpd_req_t *req)
{
    if (req->content_len <= 0 || req->content_len > 2048) {
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid body length");
        return NULL;
    }
    char *buf = malloc(req->content_len + 1);
    if (!buf) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Out of memory");
        return NULL;
    }
    int received = 0;
    while (received < req->content_len) {
        int r = httpd_req_recv(req, buf + received, req->content_len - received);
        if (r <= 0) {
            if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
            free(buf);
            httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Body read failed");
            return NULL;
        }
        received += r;
    }
    buf[received] = '\0';
    cJSON *root = cJSON_Parse(buf);
    free(buf);
    if (!root) httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    return root;
}

static bool parse_pattern_json(cJSON *item, earshot_pattern_t *out)
{
    if (!item || !out) return false;
    if (cJSON_IsString(item)) {
        return dsp_pattern_from_key(item->valuestring, out);
    }
    if (cJSON_IsNumber(item) && item->valueint >= 0 && item->valueint < EARSHOT_PAT_COUNT) {
        *out = (earshot_pattern_t)item->valueint;
        return true;
    }
    return false;
}

static cJSON *build_custom_json(const earshot_melody_t *m, bool include_schema)
{
    cJSON *custom = cJSON_CreateObject();
    if (include_schema) {
        cJSON_AddStringToObject(custom, "schema", "earshot.plugin.v1");
    }
    cJSON_AddBoolToObject(custom, "configured", m->configured);
    cJSON_AddStringToObject(custom, "profile", dsp_profile_key((earshot_profile_type_t)m->profile));
    cJSON_AddStringToObject(custom, "name", m->name);
    cJSON_AddNumberToObject(custom, "target_hz", m->target_hz);
    cJSON_AddNumberToObject(custom, "min_pulse_ms", m->min_pulse_ms);
    if (m->band_lo_hz > 0 && m->band_hi_hz > m->band_lo_hz) {
        cJSON_AddNumberToObject(custom, "band_lo_hz", m->band_lo_hz);
        cJSON_AddNumberToObject(custom, "band_hi_hz", m->band_hi_hz);
    }
    if (m->profile == EARSHOT_PROFILE_CADENCE) {
        cJSON *cad = cJSON_CreateObject();
        cJSON_AddNumberToObject(cad, "on_ms", m->cadence_on_ms);
        cJSON_AddNumberToObject(cad, "off_ms", m->cadence_off_ms);
        cJSON_AddNumberToObject(cad, "pulses", m->cadence_pulses);
        cJSON_AddItemToObject(custom, "cadence", cad);
    }
    cJSON_AddNumberToObject(custom, "note_count", m->note_count);
    cJSON *notes = cJSON_CreateArray();
    uint8_t nc = m->note_count <= EARSHOT_MAX_NOTES ? m->note_count : EARSHOT_MAX_NOTES;
    for (uint8_t n = 0; n < nc; n++) {
        cJSON *no = cJSON_CreateObject();
        cJSON_AddNumberToObject(no, "hz", m->note_hz[n]);
        cJSON_AddNumberToObject(no, "dur_ms", m->note_dur_ms[n]);
        cJSON_AddNumberToObject(no, "gap_ms", m->note_gap_ms[n]);
        cJSON_AddItemToArray(notes, no);
    }
    cJSON_AddItemToObject(custom, "notes", notes);
    return custom;
}

static esp_err_t handle_get_status(httpd_req_t *req)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    wifi_node_status_t ws = {0};
    wifi_node_get_status(&ws);
    const esp_app_desc_t *app = esp_app_get_description();
    const earshot_pattern_info_t *active = dsp_pattern_info(st.active_pattern);

    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "device_type", "earshot");
    cJSON_AddStringToObject(root, "fw_version", app ? app->version : "0.2.0");
    cJSON_AddStringToObject(root, "radio_mode", radio_mode_to_str(radio_mode_get()));
    cJSON_AddBoolToObject(root, "wifi_connected", ws.sta_connected);
    cJSON_AddBoolToObject(root, "ap_active", ws.ap_active);
    cJSON_AddStringToObject(root, "ssid", ws.ssid);
    cJSON_AddStringToObject(root, "ap_ssid", ws.ap_ssid);
    cJSON_AddStringToObject(root, "ip", ws.ip);
    cJSON_AddStringToObject(root, "mdns", ws.mdns_host);

    cJSON_AddBoolToObject(root, "mic_ready", st.mic_ready);
    cJSON_AddStringToObject(root, "active_pattern", active->key);
    cJSON_AddNumberToObject(root, "active_pattern_id", (int)st.active_pattern);
    cJSON_AddStringToObject(root, "active_pattern_label", active->label);
    cJSON_AddBoolToObject(root, "triggered", st.triggered);
    cJSON_AddNumberToObject(root, "trigger_count", st.trigger_count);
    cJSON_AddBoolToObject(root, "learning", st.learning);
    cJSON_AddNumberToObject(root, "last_freq_hz", st.last_freq_hz);
    cJSON_AddNumberToObject(root, "last_snr_db", st.last_snr_db);
    cJSON_AddNumberToObject(root, "noise_floor_dbfs", st.noise_floor_dbfs);
    cJSON_AddNumberToObject(root, "sensitivity", st.sensitivity);

    cJSON_AddItemToObject(root, "custom", build_custom_json(&st.custom, false));

    cJSON *profiles = cJSON_CreateArray();
    for (int i = 0; i < EARSHOT_PROFILE_COUNT; i++) {
        cJSON *pr = cJSON_CreateObject();
        cJSON_AddStringToObject(pr, "key", dsp_profile_key((earshot_profile_type_t)i));
        cJSON_AddStringToObject(pr, "label", dsp_profile_label((earshot_profile_type_t)i));
        cJSON_AddBoolToObject(pr, "learn_supported", true);
        cJSON_AddItemToArray(profiles, pr);
    }
    cJSON_AddItemToObject(root, "profiles", profiles);

    cJSON *patterns = cJSON_CreateArray();
    for (int i = 0; i < EARSHOT_PAT_COUNT; i++) {
        const earshot_pattern_info_t *p = dsp_pattern_info((earshot_pattern_t)i);
        cJSON *po = cJSON_CreateObject();
        cJSON_AddNumberToObject(po, "id", i);
        cJSON_AddStringToObject(po, "key", p->key);
        cJSON_AddStringToObject(po, "label",
                                (i == EARSHOT_PAT_CUSTOM && st.custom.name[0]) ? st.custom.name : p->label);
        cJSON_AddBoolToObject(po, "is_alarm", p->is_alarm);
        cJSON_AddBoolToObject(po, "is_tonal", p->is_tonal);
        cJSON_AddBoolToObject(po, "available", (i != EARSHOT_PAT_CUSTOM) || st.custom.configured);
        cJSON_AddItemToArray(patterns, po);
    }
    cJSON_AddItemToObject(root, "patterns", patterns);

    return send_json(req, root);
}

static esp_err_t handle_post_pattern(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;

    cJSON *j_pat = cJSON_GetObjectItem(body, "pattern");
    earshot_pattern_t pat = EARSHOT_PAT_SMOKE;
    if (!parse_pattern_json(j_pat, &pat)) {
        cJSON_Delete(body);
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid or missing pattern");
        return ESP_FAIL;
    }
    cJSON_Delete(body);

    audio_dsp_set_pattern(pat);
    const earshot_pattern_info_t *info = dsp_pattern_info(pat);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    cJSON_AddStringToObject(res, "active_pattern", info->key);
    cJSON_AddNumberToObject(res, "active_pattern_id", (int)pat);
    return send_json(req, res);
}

static esp_err_t handle_post_learn(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_cancel = cJSON_GetObjectItem(body, "cancel");
    if (cJSON_IsBool(j_cancel) && cJSON_IsTrue(j_cancel)) {
        audio_dsp_cancel_learn();
    } else {
        cJSON *j_name = cJSON_GetObjectItem(body, "name");
        cJSON *j_prof = cJSON_GetObjectItem(body, "profile");
        const char *name = cJSON_IsString(j_name) ? j_name->valuestring : NULL;
        earshot_profile_type_t prof = EARSHOT_PROFILE_MELODY;
        if (cJSON_IsString(j_prof)) {
            dsp_profile_from_key(j_prof->valuestring, &prof);
        }
        audio_dsp_start_learn_profile(name, prof);
    }
    cJSON_Delete(body);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_get_custom(httpd_req_t *req)
{
    audio_dsp_state_t st;
    audio_dsp_get_state(&st);
    return send_json(req, build_custom_json(&st.custom, true));
}

static esp_err_t handle_post_custom(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_del = cJSON_GetObjectItem(body, "delete");
    if (cJSON_IsBool(j_del) && cJSON_IsTrue(j_del)) {
        audio_dsp_clear_custom();
        cJSON_Delete(body);
        cJSON *res = cJSON_CreateObject();
        cJSON_AddBoolToObject(res, "ok", true);
        return send_json(req, res);
    }

    cJSON *j_prof  = cJSON_GetObjectItem(body, "profile");
    cJSON *j_notes = cJSON_GetObjectItem(body, "notes");
    cJSON *j_cad   = cJSON_GetObjectItem(body, "cadence");
    cJSON *j_name  = cJSON_GetObjectItem(body, "name");
    cJSON *j_hz    = cJSON_GetObjectItem(body, "target_hz");
    cJSON *j_ms    = cJSON_GetObjectItem(body, "min_pulse_ms");
    cJSON *j_blo   = cJSON_GetObjectItem(body, "band_lo_hz");
    cJSON *j_bhi   = cJSON_GetObjectItem(body, "band_hi_hz");
    cJSON *j_act   = cJSON_GetObjectItem(body, "activate");

    if (cJSON_IsString(j_prof) || cJSON_IsArray(j_notes) || cJSON_IsObject(j_cad)) {
        earshot_melody_t plug = {0};
        plug.configured = true;
        snprintf(plug.name, EARSHOT_PATTERN_NAME_LEN, "%s",
                 (cJSON_IsString(j_name) && j_name->valuestring[0]) ? j_name->valuestring : "Custom");
        earshot_profile_type_t prof = EARSHOT_PROFILE_MELODY;
        if (cJSON_IsString(j_prof)) {
            dsp_profile_from_key(j_prof->valuestring, &prof);
        } else if (cJSON_IsObject(j_cad)) {
            prof = EARSHOT_PROFILE_CADENCE;
        }
        plug.profile = (uint8_t)prof;
        if (cJSON_IsNumber(j_hz) && j_hz->valueint >= 300 && j_hz->valueint <= 7500) {
            plug.target_hz = (uint16_t)j_hz->valueint;
        }
        plug.min_pulse_ms = (cJSON_IsNumber(j_ms) && j_ms->valueint >= 40) ? (uint16_t)j_ms->valueint : 80;
        if (cJSON_IsNumber(j_blo) && cJSON_IsNumber(j_bhi) &&
            j_blo->valueint >= 300 && j_bhi->valueint > j_blo->valueint && j_bhi->valueint <= 7500) {
            plug.band_lo_hz = (uint16_t)j_blo->valueint;
            plug.band_hi_hz = (uint16_t)j_bhi->valueint;
        }
        if (cJSON_IsArray(j_notes)) {
            int cnt = cJSON_GetArraySize(j_notes);
            if (cnt > EARSHOT_MAX_NOTES) cnt = EARSHOT_MAX_NOTES;
            for (int i = 0; i < cnt; i++) {
                cJSON *item = cJSON_GetArrayItem(j_notes, i);
                if (!cJSON_IsObject(item)) continue;
                cJSON *nh = cJSON_GetObjectItem(item, "hz");
                cJSON *nd = cJSON_GetObjectItem(item, "dur_ms");
                cJSON *ng = cJSON_GetObjectItem(item, "gap_ms");
                if (!cJSON_IsNumber(nh) || nh->valueint < 300 || nh->valueint > 7500) continue;
                plug.note_hz[plug.note_count] = (uint16_t)nh->valueint;
                plug.note_dur_ms[plug.note_count] = (cJSON_IsNumber(nd) && nd->valueint > 0) ? (uint16_t)nd->valueint : 150;
                plug.note_gap_ms[plug.note_count] = (cJSON_IsNumber(ng) && ng->valueint >= 0) ? (uint16_t)ng->valueint : 0;
                plug.note_count++;
            }
            if (plug.target_hz == 0 && plug.note_count > 0) {
                plug.target_hz = plug.note_hz[0];
            }
        }
        if (plug.profile == EARSHOT_PROFILE_CADENCE) {
            uint16_t on_ms = 200, off_ms = 200;
            uint8_t pulses = 3;
            if (cJSON_IsObject(j_cad)) {
                cJSON *jo = cJSON_GetObjectItem(j_cad, "on_ms");
                cJSON *jf = cJSON_GetObjectItem(j_cad, "off_ms");
                cJSON *jp = cJSON_GetObjectItem(j_cad, "pulses");
                if (cJSON_IsNumber(jo) && jo->valueint >= 40 && jo->valueint <= 5000) on_ms = (uint16_t)jo->valueint;
                if (cJSON_IsNumber(jf) && jf->valueint >= 40 && jf->valueint <= 5000) off_ms = (uint16_t)jf->valueint;
                if (cJSON_IsNumber(jp) && jp->valueint >= 2 && jp->valueint <= 8) pulses = (uint8_t)jp->valueint;
            }
            if (plug.target_hz == 0) {
                cJSON_Delete(body);
                httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Cadence plugin requires target_hz (300..7500)");
                return ESP_FAIL;
            }
            plug.cadence_on_ms = on_ms;
            plug.cadence_off_ms = off_ms;
            plug.cadence_pulses = pulses;
            if (plug.note_count == 0) {
                uint8_t synth = pulses <= EARSHOT_MAX_NOTES ? pulses : EARSHOT_MAX_NOTES;
                plug.note_count = synth;
                for (uint8_t i = 0; i < synth; i++) {
                    plug.note_hz[i] = plug.target_hz;
                    plug.note_dur_ms[i] = on_ms;
                    plug.note_gap_ms[i] = (i == 0) ? 0 : off_ms;
                }
            }
        } else if (plug.note_count == 0 && plug.target_hz == 0) {
            cJSON_Delete(body);
            httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Melody plugin requires notes[] or target_hz");
            return ESP_FAIL;
        }
        bool activate = cJSON_IsBool(j_act) && cJSON_IsTrue(j_act);
        audio_dsp_set_custom_plugin(&plug, activate);
    } else {
        audio_dsp_configure_custom(
            cJSON_IsString(j_name) ? j_name->valuestring : NULL,
            cJSON_IsNumber(j_hz) ? (uint16_t)j_hz->valueint : 0,
            cJSON_IsNumber(j_ms) ? (uint16_t)j_ms->valueint : 0);
    }
    cJSON_Delete(body);
    audio_dsp_state_t st;
    audio_dsp_get_state(&st);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    cJSON_AddItemToObject(res, "custom", build_custom_json(&st.custom, true));
    return send_json(req, res);
}

static esp_err_t handle_post_clear_alert(httpd_req_t *req)
{
    audio_dsp_clear_alert();
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_config(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_sens = cJSON_GetObjectItem(body, "sensitivity");
    if (cJSON_IsNumber(j_sens)) {
        audio_dsp_set_sensitivity((uint8_t)j_sens->valueint);
    }
    cJSON *j_pat = cJSON_GetObjectItem(body, "pattern");
    earshot_pattern_t pat = EARSHOT_PAT_SMOKE;
    if (parse_pattern_json(j_pat, &pat)) {
        audio_dsp_set_pattern(pat);
    }
    cJSON_Delete(body);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_simulate(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_pat = cJSON_GetObjectItem(body, "pattern");
    earshot_pattern_t pat = EARSHOT_PAT_COUNT; /* Sentinel: use active pattern */
    parse_pattern_json(j_pat, &pat);
    cJSON_Delete(body);

    audio_dsp_simulate_trigger(pat);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_wifi(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;

    cJSON *ssid = cJSON_GetObjectItem(body, "ssid");
    cJSON *pass = cJSON_GetObjectItem(body, "password");
    if (!cJSON_IsString(ssid) || ssid->valuestring[0] == '\0') {
        cJSON_Delete(body);
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Missing ssid");
        return ESP_FAIL;
    }

    esp_err_t err = wifi_node_save_credentials(
        ssid->valuestring, cJSON_IsString(pass) ? pass->valuestring : "");
    cJSON_Delete(body);

    if (err != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Failed to save Wi-Fi");
        return ESP_FAIL;
    }

    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    cJSON_AddStringToObject(res, "message", "Credentials saved, rebooting...");
    send_json(req, res);
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
    return ESP_OK;
}

static esp_err_t handle_post_mode(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;

    cJSON *m = cJSON_GetObjectItem(body, "radio_mode");
    if (!m) m = cJSON_GetObjectItem(body, "mode");
    radio_mode_t target = RADIO_MODE_WIFI;
    if (cJSON_IsString(m)) {
        if (strcmp(m->valuestring, "zigbee") == 0) {
            target = RADIO_MODE_ZIGBEE;
        } else if (strcmp(m->valuestring, "wifi") == 0) {
            target = RADIO_MODE_WIFI;
        } else {
            cJSON_Delete(body);
            httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "radio_mode must be 'zigbee' or 'wifi'");
            return ESP_FAIL;
        }
    } else if (cJSON_IsNumber(m) && (m->valueint == 0 || m->valueint == 1)) {
        target = (radio_mode_t)m->valueint;
    } else {
        cJSON_Delete(body);
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Missing radio_mode");
        return ESP_FAIL;
    }
    cJSON_Delete(body);

    radio_mode_set(target);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    cJSON_AddStringToObject(res, "radio_mode", radio_mode_to_str(target));
    cJSON_AddBoolToObject(res, "rebooting", true);
    esp_err_t err = send_json(req, res);
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
    return err;
}

static esp_err_t handle_post_recovery(httpd_req_t *req)
{
    const esp_partition_t *factory = esp_partition_find_first(
        ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_FACTORY, NULL);
    if (!factory) {
        httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "Factory partition not found");
        return ESP_FAIL;
    }
    esp_err_t err = esp_ota_set_boot_partition(factory);
    if (err != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Failed to set boot partition");
        return ESP_FAIL;
    }
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    cJSON_AddStringToObject(res, "message", "Rebooting into factory recovery loader...");
    send_json(req, res);
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
    return ESP_OK;
}

esp_err_t http_api_init(void)
{
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.stack_size = 6144;
    cfg.max_uri_handlers = 14;
    httpd_handle_t srv = NULL;
    ESP_ERROR_CHECK(httpd_start(&srv, &cfg));

    const httpd_uri_t uris[] = {
        { .uri = "/api/status",       .method = HTTP_GET,  .handler = handle_get_status },
        { .uri = "/api/pattern",      .method = HTTP_POST, .handler = handle_post_pattern },
        { .uri = "/api/learn",        .method = HTTP_POST, .handler = handle_post_learn },
        { .uri = "/api/custom",       .method = HTTP_GET,  .handler = handle_get_custom },
        { .uri = "/api/custom",       .method = HTTP_POST, .handler = handle_post_custom },
        { .uri = "/api/clear_alert",  .method = HTTP_POST, .handler = handle_post_clear_alert },
        { .uri = "/api/clear_alarms", .method = HTTP_POST, .handler = handle_post_clear_alert },
        { .uri = "/api/config",       .method = HTTP_POST, .handler = handle_post_config },
        { .uri = "/api/simulate",     .method = HTTP_POST, .handler = handle_post_simulate },
        { .uri = "/api/wifi",         .method = HTTP_POST, .handler = handle_post_wifi },
        { .uri = "/api/mode",         .method = HTTP_POST, .handler = handle_post_mode },
        { .uri = "/api/radio",        .method = HTTP_POST, .handler = handle_post_mode },
        { .uri = "/api/recovery",     .method = HTTP_POST, .handler = handle_post_recovery },
    };
    for (size_t i = 0; i < sizeof(uris) / sizeof(uris[0]); i++) {
        httpd_register_uri_handler(srv, &uris[i]);
    }
    ESP_LOGI(TAG, "HTTP API server started on port %d", cfg.server_port);
    return ESP_OK;
}
