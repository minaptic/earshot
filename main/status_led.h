#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"

typedef enum {
    LED_STATE_IDLE = 0,
    LED_STATE_PAIRING,
    LED_STATE_SLOT_SELECT,
    LED_STATE_LEARNING,
    LED_STATE_LEARN_OK,
    LED_STATE_APPLIANCE_HIT,
    LED_STATE_ALARM,
} earshot_led_state_t;

typedef void (*button_short_cb_t)(void);
typedef void (*button_med_cb_t)(void);
typedef void (*button_long_cb_t)(void);

esp_err_t status_led_init(int rgb_gpio, int btn_gpio, int buzzer_gpio,
                          button_short_cb_t short_cb,
                          button_med_cb_t med_cb,
                          button_long_cb_t long_cb);
void status_led_set_rgb(uint8_t r, uint8_t g, uint8_t b);
void status_led_set_state(earshot_led_state_t state);
void status_led_blink_count(earshot_led_state_t state, uint8_t count);
void status_led_chime(uint32_t freq_hz, uint32_t duration_ms);
void status_led_play_notes(const uint16_t *hz, const uint16_t *dur_ms,
                           const uint16_t *gap_ms, uint8_t count);

/* Non-tonal previews: the piezo fakes noise by hopping random frequencies every ~1 ms */
typedef enum {
    BUZZER_FX_BARK,   /* 3 rough bursts, falling 400-1500 Hz band */
    BUZZER_FX_GLASS,  /* high click, fading 2.5-6 kHz shatter, then tinkles */
} buzzer_fx_t;
void status_led_play_fx(buzzer_fx_t fx);
