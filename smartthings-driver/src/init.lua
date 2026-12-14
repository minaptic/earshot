local capabilities = require "st.capabilities"
local ZigbeeDriver = require "st.zigbee"
local clusters = require "st.zigbee.zcl.clusters"
local cluster_base = require "st.zigbee.cluster_base"
local data_types = require "st.zigbee.data_types"
local device_management = require "st.zigbee.device_management"

local OccupancySensing = clusters.OccupancySensing

local CLUSTER_EARSHOT_CFG = 0xFC01
local ATTR_SENSITIVITY    = 0x0000
local ATTR_ACTIVE_PATTERN = 0x0002
local ATTR_TRIGGERED      = 0x0003

local PATTERN_IDS = {
  smoke         = 0,
  co            = 1,
  doorbell      = 2,
  lg_chime      = 3,
  samsung_chime = 4,
  glass_break   = 5,
  dog_bark      = 6,
  custom        = 7,
}

local function write_preferences(device)
  local pat_key = (device.preferences and device.preferences.activePattern) or "smoke"
  local pat_id = PATTERN_IDS[pat_key] or 0
  device:send(cluster_base.write_attribute(
    device,
    data_types.ClusterId(CLUSTER_EARSHOT_CFG),
    data_types.AttributeId(ATTR_ACTIVE_PATTERN),
    data_types.Uint8(pat_id)
  ):to_endpoint(1))

  local sens = (device.preferences and device.preferences.sensitivity) or 6
  if sens < 1 then sens = 1 elseif sens > 10 then sens = 10 end
  device:send(cluster_base.write_attribute(
    device,
    data_types.ClusterId(CLUSTER_EARSHOT_CFG),
    data_types.AttributeId(ATTR_SENSITIVITY),
    data_types.Uint8(sens)
  ):to_endpoint(1))
end

local function bind_and_configure(driver, device)
  local hub_eui = driver.environment_info.hub_zigbee_eui

  device:send(device_management.build_bind_request(device, CLUSTER_EARSHOT_CFG, hub_eui, 1))
  device:send(cluster_base.configure_reporting(
    device,
    data_types.ClusterId(CLUSTER_EARSHOT_CFG),
    data_types.AttributeId(ATTR_TRIGGERED),
    data_types.Uint8.ID,
    0, 300, 1
  ):to_endpoint(1))
  device:send(cluster_base.read_attribute(
    device,
    data_types.ClusterId(CLUSTER_EARSHOT_CFG),
    data_types.AttributeId(ATTR_TRIGGERED)
  ):to_endpoint(1))

  device:send(device_management.build_bind_request(device, OccupancySensing.ID, hub_eui, 1))
  device:send(OccupancySensing.attributes.Occupancy:configure_reporting(device, 0, 300, 1):to_endpoint(1))
  device:send(OccupancySensing.attributes.Occupancy:read(device):to_endpoint(1))

  write_preferences(device)
end

local function emit_sound(device, detected)
  device:emit_event(detected and capabilities.soundSensor.sound.detected()
                              or capabilities.soundSensor.sound.not_detected())
end

local function triggered_attr_handler(driver, device, value, zb_rx)
  emit_sound(device, (value.value or 0) ~= 0)
end

local function occupancy_attr_handler(driver, device, value, zb_rx)
  emit_sound(device, ((value.value or 0) & 0x01) ~= 0)
end

local function device_init(driver, device)
  bind_and_configure(driver, device)
end

local function do_configure(driver, device)
  device:configure()
  bind_and_configure(driver, device)
end

local function info_changed(driver, device, event, args)
  if not args.old_st_store or not args.old_st_store.preferences then
    write_preferences(device)
    return
  end
  local old_p = args.old_st_store.preferences
  local new_p = device.preferences or {}
  if old_p.activePattern ~= new_p.activePattern or old_p.sensitivity ~= new_p.sensitivity then
    write_preferences(device)
  end
end

local driver_template = {
  supported_capabilities = {
    capabilities.soundSensor,
  },
  zigbee_handlers = {
    attr = {
      [CLUSTER_EARSHOT_CFG] = {
        [ATTR_TRIGGERED] = triggered_attr_handler,
      },
      [OccupancySensing.ID] = {
        [OccupancySensing.attributes.Occupancy.ID] = occupancy_attr_handler,
      },
    },
  },
  lifecycle_handlers = {
    init = device_init,
    doConfigure = do_configure,
    infoChanged = info_changed,
  },
}

local driver = ZigbeeDriver("earshot-c6", driver_template)
driver:run()
