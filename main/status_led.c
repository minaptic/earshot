#include "status_led.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/rmt_tx.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_random.h"
#include "rom/ets_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

static const char *TAG = "STATUS_LED";

#define BUZZER_LEDC_MODE    LEDC_LOW_SPEED_MODE
#define BUZZER_LEDC_TIMER   LEDC_TIMER_0
#define BUZZER_LEDC_CHAN    LEDC_CHANNEL_0

static int s_btn_gpio = -1;
static int s_buzzer_gpio = -1;
static button_short_cb_t s_short_cb = NULL;
static button_med_cb_t   s_med_cb = NULL;
static button_long_cb_t  s_long_cb = NULL;
static QueueHandle_t s_btn_q = NULL;
static QueueHandle_t s_melody_q = NULL;

typedef struct {
    int8_t   fx;      /* -1: play notes; otherwise a buzzer_fx_t */
    uint8_t  count;
    uint16_t hz[12];
    uint16_t dur_ms[12];
    uint16_t gap_ms[12];
} melody_req_t;

static rmt_channel_handle_t s_rmt_chan = NULL;
static rmt_encoder_handle_t s_bytes_enc = NULL;
static volatile earshot_led_state_t s_state = LED_STATE_IDLE;
static volatile uint8_t s_blink_remaining = 0;

static esp_err_t ws2812_init(int gpio_num)
{
    rmt_tx_channel_config_t tx_cfg = {
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .gpio_num = gpio_num,
        .mem_block_symbols = 64,
        .resolution_hz = 10000000, /* 10 MHz -> 100 ns per tick */
        .trans_queue_depth = 4,
    };
    esp_err_t err = rmt_new_tx_channel(&tx_cfg, &s_rmt_chan);
    if (err != ESP_OK) return err;

    rmt_bytes_encoder_config_t enc_cfg = {
        .bit0 = { .level0 = 1, .duration0 = 3, .level1 = 0, .duration1 = 9 },
        .bit1 = { .level0 = 1, .duration0 = 9, .level1 = 0, .duration1 = 3 },
        .flags.msb_first = 1,
    };
    err = rmt_new_bytes_encoder(&enc_cfg, &s_bytes_enc);
    if (err != ESP_OK) return err;

    return rmt_enable(s_rmt_chan);
}

void status_led_set_rgb(uint8_t r, uint8_t g, uint8_t b)
{
    if (!s_rmt_chan || !s_bytes_enc) return;
    /* SK6812 RGBW expects 4-byte GRBW order */
    uint8_t grbw[4] = { g, r, b, 0 };
    rmt_transmit_config_t tx_cfg = { .loop_count = 0 };
    if (rmt_transmit(s_rmt_chan, s_bytes_enc, grbw, sizeof(grbw), &tx_cfg) == ESP_OK) {
        rmt_tx_wait_all_done(s_rmt_chan, 50);
    }
}

void status_led_chime(uint32_t freq_hz, uint32_t duration_ms)
{
    if (s_buzzer_gpio < 0 || freq_hz == 0) return;
    if (freq_hz < 200) freq_hz = 200;
    if (freq_hz > 6000) freq_hz = 6000;
    ledc_set_freq(BUZZER_LEDC_MODE, BUZZER_LEDC_TIMER, freq_hz);
    ledc_set_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN, 256);
    ledc_update_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN);
    vTaskDelay(pdMS_TO_TICKS(duration_ms));
    ledc_set_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN, 0);
    ledc_update_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN);
}

void status_led_play_notes(const uint16_t *hz, const uint16_t *dur_ms,
                           const uint16_t *gap_ms, uint8_t count)
{
    if (!s_melody_q || count == 0) return;
    melody_req_t req = {0};
    req.fx = -1;
    req.count = (count > 12) ? 12 : count;
    for (uint8_t i = 0; i < req.count; i++) {
        req.hz[i] = hz[i];
        req.dur_ms[i] = (dur_ms[i] < 60) ? 60 : (dur_ms[i] > 1500 ? 1500 : dur_ms[i]);
        req.gap_ms[i] = (gap_ms[i] > 1500) ? 1500 : gap_ms[i];
    }
    xQueueOverwrite(s_melody_q, &req);
}

void status_led_play_fx(buzzer_fx_t fx)
{
    if (!s_melody_q) return;
    melody_req_t req = {0};
    req.fx = (int8_t)fx;
    xQueueOverwrite(s_melody_q, &req);
}

/* Random frequency hops in a band that slides from [lo0,hi0] to [lo1,hi1] while the PWM duty
 * (loudness) slides from duty0 to duty1. Busy-waits: the 10 ms RTOS tick is too coarse. */
static void buzz_hop(uint32_t lo0, uint32_t hi0, uint32_t lo1, uint32_t hi1,
                     uint32_t ms, uint32_t hop_us, uint32_t duty0, uint32_t duty1)
{
    if (s_buzzer_gpio < 0) return;
    uint32_t steps = ms * 1000 / hop_us;
    for (uint32_t i = 0; i < steps; i++) {
        uint32_t lo = lo0 + (int32_t)(lo1 - lo0) * (int32_t)i / (int32_t)steps;
        uint32_t hi = hi0 + (int32_t)(hi1 - hi0) * (int32_t)i / (int32_t)steps;
        uint32_t duty = duty0 + (int32_t)(duty1 - duty0) * (int32_t)i / (int32_t)steps;
        ledc_set_freq(BUZZER_LEDC_MODE, BUZZER_LEDC_TIMER, lo + esp_random() % (hi - lo + 1));
        ledc_set_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN, duty);
        ledc_update_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN);
        esp_rom_delay_us(hop_us);
    }
    ledc_set_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN, 0);
    ledc_update_duty(BUZZER_LEDC_MODE, BUZZER_LEDC_CHAN);
}

static void play_fx(buzzer_fx_t fx)
{
    if (fx == BUZZER_FX_BARK) {
        for (int b = 0; b < 3; b++) {
            buzz_hop(700, 1500, 400, 800, 160, 1500, 320, 140);
            vTaskDelay(pdMS_TO_TICKS(300));
        }
    } else if (fx == BUZZER_FX_GLASS) {
        buzz_hop(4500, 4500, 4500, 4500, 15, 1000, 512, 512);    /* impact click */
        buzz_hop(2500, 6000, 2500, 6000, 300, 700, 320, 20);     /* shatter, fading */
        for (int t = 0; t < 4; t++) {                            /* falling shards */
            vTaskDelay(pdMS_TO_TICKS(50));
            uint32_t f = 3000 + esp_random() % 2000;
            buzz_hop(f, f, f, f, 40, 1000, 140, 60);
        }
    }
}

static void melody_task(void *arg)
{
    melody_req_t req;
    while (1) {
        if (xQueueReceive(s_melody_q, &req, portMAX_DELAY)) {
            vTaskDelay(pdMS_TO_TICKS(150));
            if (req.fx >= 0) {
                play_fx((buzzer_fx_t)req.fx);
                continue;
            }
            for (uint8_t i = 0; i < req.count; i++) {
                if (i > 0 && req.gap_ms[i] > 0) {
                    vTaskDelay(pdMS_TO_TICKS(req.gap_ms[i]));
                }
                status_led_chime(req.hz[i], req.dur_ms[i]);
            }
        }
    }
}

void status_led_set_state(earshot_led_state_t state)
{
    s_blink_remaining = (state == LED_STATE_SLOT_SELECT ||
                         state == LED_STATE_LEARN_OK ||
                         state == LED_STATE_APPLIANCE_HIT) ? 1 : 0;
    s_state = state;
}

void status_led_blink_count(earshot_led_state_t state, uint8_t count)
{
    s_blink_remaining = (count > 0) ? count : 1;
    s_state = state;
}

static void led_anim_task(void *arg)
{
    uint32_t step = 0;
    while (1) {
        earshot_led_state_t st = s_state;

        switch (st) {
        case LED_STATE_IDLE:
            status_led_set_rgb(0, 0, 0); /* OFF when idle/connected */
            vTaskDelay(pdMS_TO_TICKS(250));
            break;
        case LED_STATE_PAIRING:
            status_led_set_rgb(0, 0, (step % 2) ? 60 : 0); /* Slow BLUE blink */
            vTaskDelay(pdMS_TO_TICKS(500));
            break;
        case LED_STATE_LEARNING:
            status_led_set_rgb(90, 45, 0); /* Solid AMBER */
            vTaskDelay(pdMS_TO_TICKS(150));
            break;
        case LED_STATE_SLOT_SELECT:
        case LED_STATE_LEARN_OK:
        case LED_STATE_APPLIANCE_HIT: {
            uint8_t n = s_blink_remaining;
            s_blink_remaining = 0;
            for (uint8_t i = 0; i < n; i++) {
                if (st == LED_STATE_SLOT_SELECT)   status_led_set_rgb(0, 90, 110);  /* CYAN */
                else if (st == LED_STATE_LEARN_OK) status_led_set_rgb(0, 100, 0);   /* GREEN */
                else                               status_led_set_rgb(80, 80, 80);  /* WHITE */
                vTaskDelay(pdMS_TO_TICKS(220));
                status_led_set_rgb(0, 0, 0);
                vTaskDelay(pdMS_TO_TICKS(180));
            }
            if (s_state == st && s_blink_remaining == 0) {
                s_state = LED_STATE_IDLE;
            }
            break;
        }
        case LED_STATE_ALARM:
            status_led_set_rgb((step % 2) ? 140 : 0, 0, 0); /* Fast RED blink */
            vTaskDelay(pdMS_TO_TICKS(150));
            break;
        }
        step++;
    }
}

static void IRAM_ATTR btn_isr(void *arg)
{
    uint32_t ev = 1;
    xQueueSendFromISR(s_btn_q, &ev, NULL);
}

static void button_task(void *arg)
{
    uint32_t ev;
    while (1) {
        if (xQueueReceive(s_btn_q, &ev, portMAX_DELAY)) {
            vTaskDelay(pdMS_TO_TICKS(35)); /* Debounce */
            if (gpio_get_level(s_btn_gpio) != 0) continue;

            uint32_t held_ms = 0;
            bool med_fired = false;
            bool long_fired = false;
            while (gpio_get_level(s_btn_gpio) == 0) {
                vTaskDelay(pdMS_TO_TICKS(50));
                held_ms += 50;
                if (held_ms >= 1500 && !med_fired) {
                    med_fired = true;
                    ESP_LOGI(TAG, "1.5s button hold -> learn mode");
                    if (s_med_cb) s_med_cb();
                }
                if (held_ms >= 6000 && !long_fired) {
                    long_fired = true;
                    ESP_LOGW(TAG, "6s button hold -> factory reset");
                    if (s_long_cb) s_long_cb();
                }
            }
            if (!med_fired && !long_fired && s_short_cb) {
                ESP_LOGI(TAG, "Button short press (GPIO%d)", s_btn_gpio);
                s_short_cb();
            }
        }
    }
}

esp_err_t status_led_init(int rgb_gpio, int btn_gpio, int buzzer_gpio,
                          button_short_cb_t short_cb,
                          button_med_cb_t med_cb,
                          button_long_cb_t long_cb)
{
    s_btn_gpio = btn_gpio;
    s_buzzer_gpio = buzzer_gpio;
    s_short_cb = short_cb;
    s_med_cb = med_cb;
    s_long_cb = long_cb;

    ESP_ERROR_CHECK(ws2812_init(rgb_gpio));
    status_led_set_rgb(0, 0, 0);

    if (buzzer_gpio >= 0) {
        ledc_timer_config_t tcfg = {
            .speed_mode = BUZZER_LEDC_MODE,
            .duty_resolution = LEDC_TIMER_10_BIT,
            .timer_num = BUZZER_LEDC_TIMER,
            .freq_hz = 2400,
            .clk_cfg = LEDC_AUTO_CLK,
        };
        ledc_timer_config(&tcfg);
        ledc_channel_config_t ccfg = {
            .gpio_num = buzzer_gpio,
            .speed_mode = BUZZER_LEDC_MODE,
            .channel = BUZZER_LEDC_CHAN,
            .timer_sel = BUZZER_LEDC_TIMER,
            .duty = 0,
            .hpoint = 0,
        };
        ledc_channel_config(&ccfg);
    }

    s_btn_q = xQueueCreate(4, sizeof(uint32_t));
    gpio_config_t bcfg = {
        .pin_bit_mask = (1ULL << btn_gpio),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_NEGEDGE,
    };
    gpio_config(&bcfg);
    gpio_isr_handler_add(btn_gpio, btn_isr, NULL);

    s_melody_q = xQueueCreate(1, sizeof(melody_req_t));
    xTaskCreate(led_anim_task, "led_anim", 2048, NULL, 3, NULL);
    xTaskCreate(melody_task, "melody_task", 2048, NULL, 3, NULL);
    xTaskCreate(button_task, "btn_task", 3072, NULL, 5, NULL);
    ESP_LOGI(TAG, "Status LED (GPIO%d), Button (GPIO%d), Buzzer (GPIO%d) ready",
             rgb_gpio, btn_gpio, buzzer_gpio);
    return ESP_OK;
}
