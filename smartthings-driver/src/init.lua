local capabilities = require "st.capabilities"
local ZigbeeDriver = require "st.zigbee"
local defaults = require "st.zigbee.defaults"

local function component_to_endpoint(device, component_id)
  if component_id == "slot1" then return 2 end
  if component_id == "slot2" then return 3 end
  if component_id == "slot3" then return 4 end
  if component_id == "slot4" then return 5 end
  if component_id == "doorbell" then return 6 end
  if component_id == "water" then return 7 end
  if component_id == "bark" then return 8 end
  return 1
end

local function endpoint_to_component(device, ep)
  if ep == 2 then return "slot1" end
  if ep == 3 then return "slot2" end
  if ep == 4 then return "slot3" end
  if ep == 5 then return "slot4" end
  if ep == 6 then return "doorbell" end
  if ep == 7 then return "water" end
  if ep == 8 then return "bark" end
  return "main"
end

local driver = ZigbeeDriver("earshot-c6", {
  supported_capabilities = {
    capabilities.smokeDetector,
    capabilities.carbonMonoxideDetector,
    capabilities.occupancySensor,
  },
  lifecycle_handlers = {
    init = function(self, device)
      device:set_component_to_endpoint_fn(component_to_endpoint)
      device:set_endpoint_to_component_fn(endpoint_to_component)
    end
  }
})

defaults.register_for_default_handlers(driver, driver.supported_capabilities)
driver:run()
