#pragma once

#include "esp_err.h"

esp_err_t ble_prov_init(void);
void ble_prov_start_window(int duration_sec);
void ble_prov_notify_status(void);
