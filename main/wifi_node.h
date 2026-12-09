#pragma once

#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"

typedef struct {
    bool sta_connected;
    bool ap_active;
    char ssid[33];
    char ap_ssid[33];
    char ip[16];
    char mdns_host[32];
} wifi_node_status_t;

esp_err_t wifi_node_init(void);
void wifi_node_get_status(wifi_node_status_t *out);
esp_err_t wifi_node_save_credentials(const char *ssid, const char *password);
esp_err_t wifi_node_connect_new(const char *ssid, const char *password, int timeout_ms);
int wifi_node_scan_aps(char *json_buf, size_t buf_len);
esp_err_t wifi_node_clear_credentials(void);
