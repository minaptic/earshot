local capabilities = require "st.capabilities"
local ZigbeeDriver = require "st.zigbee"
local defaults = require "st.zigbee.defaults"
local clusters = require "st.zigbee.zcl.clusters"
local cluster_base = require "st.zigbee.cluster_base"
local data_types = require "st.zigbee.data_types"
local device_management = require "st.zigbee.device_management"

local OccupancySensing = clusters.OccupancySensing

local CLUSTER_EARSHOT_CFG = 0xFC01
local ATTR_SMOKE_ALARM    = 0x0002
local ATTR_CO_ALARM       = 0x0003

local EP_MAP = {
  [2] = "slot1",
  [3] = "slot2",
  [4] = "slot3",
  [5] = "slot4",
  [6] = "doorbell",
  [7] = "water",
  [8] = "bark",
}

local COMP_MAP = {
  slot1    = 2,
  slot2    = 3,
  slot3    = 4,
  slot4    = 5,
  doorbell = 6,
  water    = 7,
  bark     = 8,
}

local function component_to_endpoint(device, component_id)
  return COMP_MAP[component_id] or 1
end

local function endpoint_to_component(device, ep)
  return EP_MAP[ep] or "main"
end

local function bind_and_configure_eps(driver, device)
  local hub_eui = driver.environment_info.hub_zigbee_eui

  -- EP 1: Custom 0xFC01 cluster for Smoke & CO alarm status
  device:send(device_management.build_bind_request(device, CLUSTER_EARSHOT_CFG, hub_eui, 1))
  for _, attr_id in ipairs({ ATTR_SMOKE_ALARM, ATTR_CO_ALARM }) do
    device:send(cluster_base.configure_reporting(
      device,
      data_types.ClusterId(CLUSTER_EARSHOT_CFG),
      data_types.AttributeId(attr_id),
      data_types.Uint8.ID,
      0, 300, 1
    ):to_endpoint(1))
    device:send(cluster_base.read_attribute(
      device,
      data_types.ClusterId(CLUSTER_EARSHOT_CFG),
      data_types.AttributeId(attr_id)
    ):to_endpoint(1))
  end

  -- EP 2..8: Learned appliance slots + doorbell/water/bark
  for ep = 2, 8 do
    device:send(device_management.build_bind_request(device, OccupancySensing.ID, hub_eui, ep))
    device:send(OccupancySensing.attributes.Occupancy:configure_reporting(device, 0, 300, 1):to_endpoint(ep))
    device:send(OccupancySensing.attributes.Occupancy:read(device):to_endpoint(ep))
  end
end

local function smoke_attr_handler(driver, device, value, zb_rx)
  local detected = (value.value or 0) ~= 0
  device:emit_event(detected and capabilities.smokeDetector.smoke.detected()
                              or capabilities.smokeDetector.smoke.clear())
end

local function co_attr_handler(driver, device, value, zb_rx)
  local detected = (value.value or 0) ~= 0
  device:emit_event(detected and capabilities.carbonMonoxideDetector.carbonMonoxide.detected()
                              or capabilities.carbonMonoxideDetector.carbonMonoxide.clear())
end

local function occupancy_attr_handler(driver, device, value, zb_rx)
  local ep = zb_rx.address_header.src_endpoint.value
  local comp_id = EP_MAP[ep]
  if not comp_id then return end
  local occ = ((value.value or 0) & 0x01) ~= 0
  local event = occ and capabilities.occupancySensor.occupancy.occupied()
                    or  capabilities.occupancySensor.occupancy.unoccupied()
  device:emit_component_event(device.profile.components[comp_id], event)
end

local function device_init(driver, device)
  device:set_component_to_endpoint_fn(component_to_endpoint)
  device:set_endpoint_to_component_fn(endpoint_to_component)
  bind_and_configure_eps(driver, device)
end

local function do_configure(driver, device)
  device:configure()
  bind_and_configure_eps(driver, device)
end

local driver_template = {
  supported_capabilities = {
    capabilities.smokeDetector,
    capabilities.carbonMonoxideDetector,
    capabilities.occupancySensor,
  },
  zigbee_handlers = {
    attr = {
      [CLUSTER_EARSHOT_CFG] = {
        [ATTR_SMOKE_ALARM] = smoke_attr_handler,
        [ATTR_CO_ALARM]    = co_attr_handler,
      },
      [OccupancySensing.ID] = {
        [OccupancySensing.attributes.Occupancy.ID] = occupancy_attr_handler,
      },
    },
  },
  lifecycle_handlers = {
    init = device_init,
    doConfigure = do_configure,
  },
}

local driver = ZigbeeDriver("earshot-c6", driver_template)
driver:run()
