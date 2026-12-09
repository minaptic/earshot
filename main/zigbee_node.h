#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define ZB_EP_ALARM             1
#define ZB_EP_SLOT_BASE         2   /* EP 2..5 for appliance slots 0..3 */
#define ZB_EP_DOORBELL          6
#define ZB_EP_WATER             7
#define ZB_EP_BARK              8

#define ZB_CLUSTER_EARSHOT_CFG  0xFC01
#define ZB_ATTR_SENSITIVITY     0x0000
#define ZB_ATTR_LAST_FREQ_HZ    0x0001
#define ZB_ATTR_SMOKE_ALARM     0x0002
#define ZB_ATTR_CO_ALARM        0x0003
#define ZB_ATTR_GLASS_BREAK     0x0004
#define ZB_ATTR_DOORBELL        0x0005
#define ZB_ATTR_WATER_RUNNING   0x0006
#define ZB_ATTR_BARK_ALERT      0x0007

esp_err_t zigbee_node_init(void);
void zigbee_node_report_alarm(bool smoke, bool co, bool glass_break);
void zigbee_node_report_slot(int slot_idx, bool active, uint16_t freq_hz);
void zigbee_node_report_events(bool doorbell, bool water_running, bool bark_alert);
void zigbee_node_factory_reset(void);
bool zigbee_node_is_connected(void);
