#include "driver/gpio.h"
#include "minaptic_recovery.h"

void app_main(void)
{
    const minaptic_recovery_cfg_t cfg = {
        .product_name = "EarShot",
        .wifi_nvs_ns = "earshot_wifi",
        .led_gpio = -1,
        .button_gpio = GPIO_NUM_19,
        .idle_timeout_sec = 300,
        .xiao_rf_switch = true,
    };
    minaptic_recovery_run(&cfg);
}
