#pragma once

#include "esp_err.h"

typedef enum {
    RADIO_MODE_ZIGBEE = 0,
    RADIO_MODE_WIFI   = 1,
} radio_mode_t;

radio_mode_t radio_mode_get(void);
esp_err_t radio_mode_set(radio_mode_t mode);
const char *radio_mode_to_str(radio_mode_t mode);
