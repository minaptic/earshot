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

static esp_err_t handle_get_status(httpd_req_t *req)
{
    audio_dsp_state_t st = {0};
    audio_dsp_get_state(&st);
    wifi_node_status_t ws = {0};
    wifi_node_get_status(&ws);
    const esp_app_desc_t *app = esp_app_get_description();

    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "device_type", "earshot");
    cJSON_AddStringToObject(root, "fw_version", app ? app->version : "0.1.0");
    cJSON_AddStringToObject(root, "radio_mode", radio_mode_to_str(radio_mode_get()));
    cJSON_AddBoolToObject(root, "wifi_connected", ws.sta_connected);
    cJSON_AddBoolToObject(root, "ap_active", ws.ap_active);
    cJSON_AddStringToObject(root, "ssid", ws.ssid);
    cJSON_AddStringToObject(root, "ap_ssid", ws.ap_ssid);
    cJSON_AddStringToObject(root, "ip", ws.ip);
    cJSON_AddStringToObject(root, "mdns", ws.mdns_host);

    cJSON_AddBoolToObject(root, "mic_ready", st.mic_ready);
    cJSON_AddBoolToObject(root, "smoke_alarm", st.smoke_alarm);
    cJSON_AddBoolToObject(root, "co_alarm", st.co_alarm);
    cJSON_AddBoolToObject(root, "glass_break", st.glass_break);
    cJSON_AddBoolToObject(root, "doorbell", st.doorbell);
    cJSON_AddBoolToObject(root, "water_running", st.water_running);
    cJSON_AddBoolToObject(root, "bark_alert", st.bark_alert);
    cJSON_AddNumberToObject(root, "doorbell_count", st.doorbell_count);
    cJSON_AddNumberToObject(root, "bark_count", st.bark_count);
    cJSON_AddBoolToObject(root, "learning", st.learning);
    cJSON_AddNumberToObject(root, "learning_slot", st.learning_slot);
    cJSON_AddNumberToObject(root, "last_freq_hz", st.last_freq_hz);
    cJSON_AddNumberToObject(root, "last_snr_db", st.last_snr_db);
    cJSON_AddNumberToObject(root, "noise_floor_dbfs", st.noise_floor_dbfs);
    cJSON_AddNumberToObject(root, "sensitivity", st.sensitivity);

    cJSON *slots = cJSON_CreateArray();
    for (int i = 0; i < EARSHOT_MAX_SLOTS; i++) {
        cJSON *s = cJSON_CreateObject();
        cJSON_AddNumberToObject(s, "slot", i);
        cJSON_AddBoolToObject(s, "enabled", st.slots[i].enabled);
        cJSON_AddStringToObject(s, "name", st.slots[i].name);
        cJSON_AddNumberToObject(s, "target_hz", st.slots[i].target_hz);
        cJSON_AddNumberToObject(s, "min_pulse_ms", st.slots[i].min_pulse_ms);
        cJSON_AddNumberToObject(s, "note_count", st.slots[i].note_count);
        cJSON *notes = cJSON_CreateArray();
        uint8_t nc = st.slots[i].note_count <= EARSHOT_MAX_NOTES ? st.slots[i].note_count : EARSHOT_MAX_NOTES;
        for (uint8_t n = 0; n < nc; n++) {
            cJSON *no = cJSON_CreateObject();
            cJSON_AddNumberToObject(no, "hz", st.slots[i].note_hz[n]);
            cJSON_AddNumberToObject(no, "dur_ms", st.slots[i].note_dur_ms[n]);
            cJSON_AddNumberToObject(no, "gap_ms", st.slots[i].note_gap_ms[n]);
            cJSON_AddItemToArray(notes, no);
        }
        cJSON_AddItemToObject(s, "notes", notes);
        cJSON_AddNumberToObject(s, "trigger_count", st.slots[i].trigger_count);
        cJSON_AddBoolToObject(s, "active", st.slots[i].active);
        cJSON_AddItemToArray(slots, s);
    }
    cJSON_AddItemToObject(root, "slots", slots);
    return send_json(req, root);
}

static esp_err_t handle_post_learn(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_cancel = cJSON_GetObjectItem(body, "cancel");
    if (cJSON_IsBool(j_cancel) && cJSON_IsTrue(j_cancel)) {
        audio_dsp_cancel_learn();
    } else {
        cJSON *j_slot = cJSON_GetObjectItem(body, "slot");
        cJSON *j_name = cJSON_GetObjectItem(body, "name");
        int slot = cJSON_IsNumber(j_slot) ? j_slot->valueint : 0;
        const char *name = cJSON_IsString(j_name) ? j_name->valuestring : NULL;
        audio_dsp_start_learn(slot, name);
    }
    cJSON_Delete(body);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_slots(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    int slot = cJSON_IsNumber(cJSON_GetObjectItem(body, "slot")) ? cJSON_GetObjectItem(body, "slot")->valueint : 0;
    cJSON *j_del = cJSON_GetObjectItem(body, "delete");
    if (cJSON_IsBool(j_del) && cJSON_IsTrue(j_del)) {
        audio_dsp_delete_slot(slot);
    } else {
        cJSON *j_en = cJSON_GetObjectItem(body, "enabled");
        cJSON *j_name = cJSON_GetObjectItem(body, "name");
        cJSON *j_hz = cJSON_GetObjectItem(body, "target_hz");
        cJSON *j_ms = cJSON_GetObjectItem(body, "min_pulse_ms");
        audio_dsp_configure_slot(
            slot,
            cJSON_IsBool(j_en) ? cJSON_IsTrue(j_en) : true,
            cJSON_IsString(j_name) ? j_name->valuestring : NULL,
            cJSON_IsNumber(j_hz) ? (uint16_t)j_hz->valueint : 0,
            cJSON_IsNumber(j_ms) ? (uint16_t)j_ms->valueint : 0);
    }
    cJSON_Delete(body);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_clear_alarms(httpd_req_t *req)
{
    audio_dsp_clear_alarms();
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
    cJSON_Delete(body);
    cJSON *res = cJSON_CreateObject();
    cJSON_AddBoolToObject(res, "ok", true);
    return send_json(req, res);
}

static esp_err_t handle_post_simulate(httpd_req_t *req)
{
    cJSON *body = read_json_body(req);
    if (!body) return ESP_FAIL;
    cJSON *j_kind = cJSON_GetObjectItem(body, "kind");
    cJSON *j_slot = cJSON_GetObjectItem(body, "slot");
    audio_dsp_simulate_event(
        cJSON_IsString(j_kind) ? j_kind->valuestring : "slot",
        cJSON_IsNumber(j_slot) ? j_slot->valueint : 0);
    cJSON_Delete(body);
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
    cfg.max_uri_handlers = 12;
    httpd_handle_t srv = NULL;
    ESP_ERROR_CHECK(httpd_start(&srv, &cfg));

    const httpd_uri_t uris[] = {
        { .uri = "/api/status",       .method = HTTP_GET,  .handler = handle_get_status },
        { .uri = "/api/learn",        .method = HTTP_POST, .handler = handle_post_learn },
        { .uri = "/api/slots",        .method = HTTP_POST, .handler = handle_post_slots },
        { .uri = "/api/clear_alarms", .method = HTTP_POST, .handler = handle_post_clear_alarms },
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
