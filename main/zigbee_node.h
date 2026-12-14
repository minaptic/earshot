#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "dsp_engine.h"

#define ZB_EP_SENSOR            1

#define ZB_CLUSTER_EARSHOT_CFG  0xFC01
#define ZB_ATTR_SENSITIVITY     0x0000  /* U8  (R/W): 1..10 */
#define ZB_ATTR_LAST_FREQ_HZ    0x0001  /* U16 (R/Rep): peak frequency in Hz */
#define ZB_ATTR_ACTIVE_PATTERN  0x0002  /* U8  (R/W/Rep): earshot_pattern_t (0..7) */
#define ZB_ATTR_TRIGGERED       0x0003  /* U8  (R/Rep): 0=clear, 1=detected */

esp_err_t zigbee_node_init(void);
void zigbee_node_report_detection(earshot_pattern_t pattern, bool active, uint16_t freq_hz);
void zigbee_node_report_pattern(earshot_pattern_t pattern);
void zigbee_node_factory_reset(void);
bool zigbee_node_is_connected(void);
