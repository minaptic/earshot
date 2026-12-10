local capabilities = require "st.capabilities"
local ZigbeeDriver = require "st.zigbee"
local defaults = require "st.zigbee.defaults"
local clusters = require "st.zigbee.zcl.clusters"
local device_management = require "st.zigbee.device_management"

local OccupancySensing = clusters.OccupancySensing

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
  for ep = 2, 8 do
    device:send(device_management.build_bind_request(device, OccupancySensing.ID, hub_eui, ep))
    device:send(OccupancySensing.attributes.Occupancy:configure_reporting(device, 0, 300, 1):to_endpoint(ep))
    device:send(OccupancySensing.attributes.Occupancy:read(device):to_endpoint(ep))
  end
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

defaults.register_for_default_handlers(driver_template, {
  capabilities.smokeDetector,
  capabilities.carbonMonoxideDetector,
})

local driver = ZigbeeDriver("earshot-c6", driver_template)
driver:run()
