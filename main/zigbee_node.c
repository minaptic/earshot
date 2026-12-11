#include "zigbee_node.h"
#include "audio_dsp.h"
#include "status_led.h"
#include "esp_zigbee_core.h"
#include "esp_zigbee_secur.h"
#include "ha/esp_zigbee_ha_standard.h"
#include "driver/gpio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include <string.h>

static const char *TAG = "ZIGBEE_NODE";

#if CONFIG_EARSHOT_XIAO_RF_SWITCH
/* Seeed Studio XIAO ESP32-C6 RF Switch & Antenna Select (not present on Rev 1 bare ESP32-C6-MINI-1) */
#define XIAO_RF_SW_EN_GPIO   GPIO_NUM_3
#define XIAO_ANT_SEL_GPIO    GPIO_NUM_14
#endif

static volatile bool s_zb_ready = false;
static volatile bool s_zb_connected = false;

static uint8_t  s_sensitivity = 6;
static uint16_t s_last_freq_hz = 0;
static uint8_t  s_smoke_alarm = 0;
static uint8_t  s_co_alarm = 0;
static uint8_t  s_glass_break = 0;
static uint8_t  s_doorbell = 0;
static uint8_t  s_water_running = 0;
static uint8_t  s_bark_alert = 0;

static void xiao_c6_antenna_init(void)
{
#if CONFIG_EARSHOT_XIAO_RF_SWITCH
    gpio_config_t cfg = {
        .pin_bit_mask = (1ULL << XIAO_RF_SW_EN_GPIO) | (1ULL << XIAO_ANT_SEL_GPIO),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&cfg);
    gpio_set_level(XIAO_RF_SW_EN_GPIO, 0); /* Active LOW: enable RF switch */
    gpio_set_level(XIAO_ANT_SEL_GPIO, 0);  /* LOW: onboard ceramic antenna */
#endif
}

static void bdb_start_top_level_commissioning_cb(uint8_t mode_mask)
{
    ESP_ERROR_CHECK(esp_zb_bdb_start_top_level_commissioning(mode_mask));
}

void esp_zb_app_signal_handler(esp_zb_app_signal_t *signal_struct)
{
    uint32_t *p_sg_p = signal_struct->p_app_signal;
    esp_err_t err_status = signal_struct->esp_err_status;
    esp_zb_app_signal_type_t sig_type = *p_sg_p;

    switch (sig_type) {
    case ESP_ZB_ZDO_SIGNAL_SKIP_STARTUP:
        ESP_LOGI(TAG, "Initialize Zigbee stack");
        esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_INITIALIZATION);
        break;
    case ESP_ZB_BDB_SIGNAL_DEVICE_FIRST_START:
    case ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT:
        if (err_status == ESP_OK) {
            s_zb_ready = true;
            if (esp_zb_bdb_is_factory_new()) {
                ESP_LOGI(TAG, "Start network steering (pairing)");
                status_led_set_state(LED_STATE_PAIRING);
                esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_NETWORK_STEERING);
            } else {
                s_zb_connected = true;
                status_led_set_state(LED_STATE_IDLE);
                ESP_LOGI(TAG, "Zigbee rejoined existing network");
            }
        } else {
            esp_zb_scheduler_alarm((esp_zb_callback_t)bdb_start_top_level_commissioning_cb,
                                   ESP_ZB_BDB_MODE_INITIALIZATION, 1000);
        }
        break;
    case ESP_ZB_BDB_SIGNAL_STEERING:
        if (err_status == ESP_OK) {
            s_zb_connected = true;
            status_led_set_state(LED_STATE_IDLE);
            ESP_LOGI(TAG, "Joined Zigbee network! (PAN: 0x%04hx, Ch: %d, Short: 0x%04hx)",
                     esp_zb_get_pan_id(), esp_zb_get_current_channel(), esp_zb_get_short_address());
        } else {
            s_zb_connected = false;
            ESP_LOGI(TAG, "Network steering failed (%s) — retrying in 2s...", esp_err_to_name(err_status));
            esp_zb_scheduler_alarm((esp_zb_callback_t)bdb_start_top_level_commissioning_cb,
                                   ESP_ZB_BDB_MODE_NETWORK_STEERING, 2000);
        }
        break;
    case ESP_ZB_ZDO_SIGNAL_LEAVE:
        ESP_LOGW(TAG, "ZDO Leave! status=%s", esp_err_to_name(err_status));
        break;
    default:
        ESP_LOGI(TAG, "ZDO signal: %s (0x%x), status: %s",
                 esp_zb_zdo_signal_to_string(sig_type), sig_type, esp_err_to_name(err_status));
        break;
    }
}

static esp_err_t zb_action_handler(esp_zb_core_action_callback_id_t callback_id, const void *message)
{
    if (callback_id == ESP_ZB_CORE_SET_ATTR_VALUE_CB_ID) {
        const esp_zb_zcl_set_attr_value_message_t *m = (const esp_zb_zcl_set_attr_value_message_t *)message;
        if (m && m->info.cluster == ZB_CLUSTER_EARSHOT_CFG && m->attribute.id == ZB_ATTR_SENSITIVITY) {
            uint8_t sens = *(const uint8_t *)m->attribute.data.value;
            audio_dsp_set_sensitivity(sens);
            s_sensitivity = sens;
        }
    }
    return ESP_OK;
}

static void zigbee_task(void *pvParameters)
{
    esp_zb_cfg_t zb_nwk_cfg = {
        .esp_zb_role = ESP_ZB_DEVICE_TYPE_ROUTER,
        .install_code_policy = false,
        .nwk_cfg.zczr_cfg = { .max_children = 16 },
    };
    esp_zb_init(&zb_nwk_cfg);
    esp_zb_secur_link_key_exchange_required_set(false);

    esp_zb_ep_list_t *ep_list = esp_zb_ep_list_create();

    /* EP 1: Basic + Identify + IAS Zone (Smoke/CO) + Custom Config 0xFC01 */
    esp_zb_cluster_list_t *ep1_clusters = esp_zb_zcl_cluster_list_create();
    esp_zb_basic_cluster_cfg_t basic_cfg = { .zcl_version = 8, .power_source = 0x04 }; /* DC source */
    esp_zb_attribute_list_t *basic_cluster = esp_zb_basic_cluster_create(&basic_cfg);
    static char manuf_name[] = "\x03" "DIY";
    static char model_id[]   = "\x0a" "EarShot-C6";
    esp_zb_basic_cluster_add_attr(basic_cluster, ESP_ZB_ZCL_ATTR_BASIC_MANUFACTURER_NAME_ID, manuf_name);
    esp_zb_basic_cluster_add_attr(basic_cluster, ESP_ZB_ZCL_ATTR_BASIC_MODEL_IDENTIFIER_ID, model_id);
    esp_zb_cluster_list_add_basic_cluster(ep1_clusters, basic_cluster, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    esp_zb_identify_cluster_cfg_t id_cfg = { .identify_time = 0 };
    esp_zb_cluster_list_add_identify_cluster(ep1_clusters, esp_zb_identify_cluster_create(&id_cfg), ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    esp_zb_ias_zone_cluster_cfg_t ias_cfg = {
        .zone_state = 0,
        .zone_type  = ESP_ZB_ZCL_IAS_ZONE_ZONETYPE_FIRE_SENSOR,
        .zone_status = 0,
    };
    esp_zb_cluster_list_add_ias_zone_cluster(ep1_clusters, esp_zb_ias_zone_cluster_create(&ias_cfg), ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    esp_zb_attribute_list_t *cfg_cluster = esp_zb_zcl_attr_list_create(ZB_CLUSTER_EARSHOT_CFG);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_SENSITIVITY,  ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_WRITE, &s_sensitivity);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_LAST_FREQ_HZ, ESP_ZB_ZCL_ATTR_TYPE_U16, ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_last_freq_hz);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_SMOKE_ALARM,  ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_smoke_alarm);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_CO_ALARM,     ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_co_alarm);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_GLASS_BREAK,  ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_glass_break);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_DOORBELL,     ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_doorbell);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_WATER_RUNNING,ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_water_running);
    esp_zb_custom_cluster_add_custom_attr(cfg_cluster, ZB_ATTR_BARK_ALERT,   ESP_ZB_ZCL_ATTR_TYPE_U8,  ESP_ZB_ZCL_ATTR_ACCESS_READ_ONLY | ESP_ZB_ZCL_ATTR_ACCESS_REPORTING, &s_bark_alert);
    esp_zb_cluster_list_add_custom_cluster(ep1_clusters, cfg_cluster, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    esp_zb_endpoint_config_t ep1_info = {
        .endpoint = ZB_EP_ALARM,
        .app_profile_id = ESP_ZB_AF_HA_PROFILE_ID,
        .app_device_id = ESP_ZB_HA_IAS_ZONE_ID,
        .app_device_version = 0,
    };
    esp_zb_ep_list_add_ep(ep_list, ep1_clusters, ep1_info);

    /* EP 2..5: Virtual Occupancy Sensors for Learned Appliance Slots 0..3
     * EP 6: Doorbell Chime, EP 7: Running Water, EP 8: Dog Bark */
    for (int i = 0; i < EARSHOT_MAX_SLOTS + 3; i++) {
        esp_zb_cluster_list_t *slot_clusters = esp_zb_zcl_cluster_list_create();
        esp_zb_occupancy_sensing_cluster_cfg_t occ_cfg = {
            .occupancy = 0,
            .sensor_type = ESP_ZB_ZCL_OCCUPANCY_SENSING_OCCUPANCY_SENSOR_TYPE_PIR,
            .sensor_type_bitmap = 1 << ESP_ZB_ZCL_OCCUPANCY_SENSING_OCCUPANCY_SENSOR_TYPE_PIR,
        };
        esp_zb_cluster_list_add_occupancy_sensing_cluster(
            slot_clusters, esp_zb_occupancy_sensing_cluster_create(&occ_cfg), ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);
        esp_zb_endpoint_config_t slot_info = {
            .endpoint = (uint8_t)(ZB_EP_SLOT_BASE + i),
            .app_profile_id = ESP_ZB_AF_HA_PROFILE_ID,
            .app_device_id = ESP_ZB_HA_SIMPLE_SENSOR_DEVICE_ID,
            .app_device_version = 0,
        };
        esp_zb_ep_list_add_ep(ep_list, slot_clusters, slot_info);
    }

    esp_zb_device_register(ep_list);
    esp_zb_core_action_handler_register(zb_action_handler);
    esp_zb_set_primary_network_channel_set(ESP_ZB_TRANSCEIVER_ALL_CHANNELS_MASK);

    ESP_ERROR_CHECK(esp_zb_start(false));
    esp_zb_stack_main_loop();
}

esp_err_t zigbee_node_init(void)
{
    xiao_c6_antenna_init();
    esp_zb_platform_config_t config = {
        .radio_config = { .radio_mode = ZB_RADIO_MODE_NATIVE },
        .host_config  = { .host_connection_mode = ZB_HOST_CONNECTION_MODE_NONE },
    };
    ESP_ERROR_CHECK(esp_zb_platform_config(&config));
    xTaskCreate(zigbee_task, "zigbee_main", 6144, NULL, 5, NULL);
    return ESP_OK;
}

void zigbee_node_report_alarm(bool smoke, bool co, bool glass_break)
{
    if (!s_zb_ready) return;
    s_smoke_alarm = smoke ? 1 : 0;
    s_co_alarm = co ? 1 : 0;
    s_glass_break = glass_break ? 1 : 0;
    uint16_t zone_status = (smoke || co || glass_break) ? 0x0001 : 0x0000;

    esp_zb_lock_acquire(portMAX_DELAY);
    esp_zb_zcl_set_attribute_val(ZB_EP_ALARM, ESP_ZB_ZCL_CLUSTER_ID_IAS_ZONE,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ESP_ZB_ZCL_ATTR_IAS_ZONE_ZONESTATUS_ID, &zone_status, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_ALARM, ZB_CLUSTER_EARSHOT_CFG,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ZB_ATTR_SMOKE_ALARM, &s_smoke_alarm, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_ALARM, ZB_CLUSTER_EARSHOT_CFG,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ZB_ATTR_CO_ALARM, &s_co_alarm, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_ALARM, ZB_CLUSTER_EARSHOT_CFG,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ZB_ATTR_GLASS_BREAK, &s_glass_break, false);
    esp_zb_lock_release();
}

void zigbee_node_report_events(bool doorbell, bool water_running, bool bark_alert)
{
    if (!s_zb_ready) return;
    s_doorbell = doorbell ? 1 : 0;
    s_water_running = water_running ? 1 : 0;
    s_bark_alert = bark_alert ? 1 : 0;

    esp_zb_lock_acquire(portMAX_DELAY);
    esp_zb_zcl_set_attribute_val(ZB_EP_DOORBELL, ESP_ZB_ZCL_CLUSTER_ID_OCCUPANCY_SENSING,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ESP_ZB_ZCL_ATTR_OCCUPANCY_SENSING_OCCUPANCY_ID, &s_doorbell, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_WATER, ESP_ZB_ZCL_CLUSTER_ID_OCCUPANCY_SENSING,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ESP_ZB_ZCL_ATTR_OCCUPANCY_SENSING_OCCUPANCY_ID, &s_water_running, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_BARK, ESP_ZB_ZCL_CLUSTER_ID_OCCUPANCY_SENSING,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ESP_ZB_ZCL_ATTR_OCCUPANCY_SENSING_OCCUPANCY_ID, &s_bark_alert, false);
    esp_zb_lock_release();
}

void zigbee_node_report_slot(int slot_idx, bool active, uint16_t freq_hz)
{
    if (!s_zb_ready || slot_idx < 0 || slot_idx >= EARSHOT_MAX_SLOTS) return;
    uint8_t occ = active ? 1 : 0;
    s_last_freq_hz = freq_hz;

    esp_zb_lock_acquire(portMAX_DELAY);
    esp_zb_zcl_set_attribute_val((uint8_t)(ZB_EP_SLOT_BASE + slot_idx),
        ESP_ZB_ZCL_CLUSTER_ID_OCCUPANCY_SENSING, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE,
        ESP_ZB_ZCL_ATTR_OCCUPANCY_SENSING_OCCUPANCY_ID, &occ, false);
    esp_zb_zcl_set_attribute_val(ZB_EP_ALARM, ZB_CLUSTER_EARSHOT_CFG,
        ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, ZB_ATTR_LAST_FREQ_HZ, &s_last_freq_hz, false);
    esp_zb_lock_release();
}

void zigbee_node_factory_reset(void)
{
    esp_zb_factory_reset();
}

bool zigbee_node_is_connected(void)
{
    return s_zb_connected;
}
