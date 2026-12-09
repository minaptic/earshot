import XCTest
@testable import PilotLight

final class PilotLightTests: XCTestCase {
    func testDecodeStatusAndConfig() throws {
        let statusJson = """
        {
          "radio_mode": "wifi",
          "mains_online": false,
          "battery_mv": 3840,
          "battery_pct": 60,
          "lux": 18.75,
          "motion": true,
          "light_mode": 0,
          "torch_on": true,
          "torch_level": 65,
          "rgb_on": true,
          "rgb_level": 45,
          "rgb_r": 255,
          "rgb_g": 110,
          "rgb_b": 0,
          "torch_ctrl_mode": 1,
          "rgb_ctrl_mode": 0,
          "wifi_connected": true,
          "ap_active": false,
          "ssid": "TestNet",
          "ap_ssid": "",
          "ip": "192.168.1.55",
          "mdns": "pilotlight-7d34",
          "version": "0.1.0"
        }
        """.data(using: .utf8)!

        let st = try JSONDecoder().decode(PilotLightStatus.self, from: statusJson)
        XCTAssertEqual(st.radioMode, "wifi")
        XCTAssertFalse(st.mainsOnline)
        XCTAssertEqual(st.batteryMv, 3840)
        XCTAssertEqual(st.batteryPct, 60)
        XCTAssertTrue(st.motion)
        XCTAssertEqual(st.lux, 18.75, accuracy: 0.01)
        XCTAssertEqual(st.torchLevel, 65)
        XCTAssertEqual(st.glowLevel, 45)
        XCTAssertEqual(st.glowR, 255)
        XCTAssertEqual(st.glowG, 110)
        XCTAssertEqual(st.glowB, 0)
        XCTAssertEqual(st.torchCtrlMode, 1)
        XCTAssertEqual(st.glowCtrlMode, 0)
        XCTAssertEqual(st.mdns, "pilotlight-7d34")

        let cfgJson = """
        {
          "outage_action": 3, "outage_x": 32768, "outage_y": 32768, "outage_level": 254, "outage_torch_level": 200,
          "motion_action": 2, "motion_x": 32768, "motion_y": 24000, "motion_level": 200, "motion_torch_level": 180, "motion_hold_sec": 45,
          "nl_enabled": true, "nl_lux_on": 10, "nl_lux_off": 25, "nl_x": 36000, "nl_y": 24000, "nl_level": 35,
          "nl_motion_action": 2, "nl_motion_x": 32768, "nl_motion_y": 24000, "nl_motion_level": 180,
          "auto_mode": 3, "outage_enabled": true, "override_timeout_sec": 600
        }
        """.data(using: .utf8)!

        let cfg = try JSONDecoder().decode(PilotLightConfig.self, from: cfgJson)
        XCTAssertEqual(cfg.motionHoldSec, 45)
        XCTAssertTrue(cfg.nlEnabled)
        XCTAssertEqual(cfg.nlLevel, 35)
        XCTAssertEqual(cfg.autoMode, 3)
        XCTAssertEqual(cfg.overrideTimeoutSec, 600)
        XCTAssertEqual(cfg.motionTorchLevel, 180)
        XCTAssertEqual(cfg.outageTorchLevel, 200)
    }

    func testColorPresetsRoundTripExact() {
        for preset in ColorPreset.allCases {
            XCTAssertEqual(preset, ColorPreset.closest(x: preset.x, y: preset.y))
        }
    }

    func testEnumFallbackBehavior() {
        XCTAssertEqual(LightModeOption.fromCode(99), .auto)
        XCTAssertEqual(LightModeOption.fromCode(3), .both)
        XCTAssertEqual(AutoActionOption.fromCode(-1), .none)
        XCTAssertEqual(AutoActionOption.fromCode(2), .rgb)
    }

    func testBlePayloadsDecode() throws {
        let bleJson = """
        {"radio":"zigbee","wifi":false,"ssid":"HomeNet","ip":"","mdns":"pilotlight-7d34","err":"","rebooting":true}
        """.data(using: .utf8)!
        let st = try JSONDecoder().decode(BleDeviceStatus.self, from: bleJson)
        XCTAssertEqual(st.radio, "zigbee")
        XCTAssertFalse(st.wifiConnected)
        XCTAssertEqual(st.ssid, "HomeNet")
        XCTAssertTrue(st.rebooting)

        let apsJson = """
        [{"s":"HomeNet","r":-48},{"s":"Guest","r":-72}]
        """.data(using: .utf8)!
        let aps = try JSONDecoder().decode([WifiApItem].self, from: apsJson)
        XCTAssertEqual(aps.count, 2)
        XCTAssertEqual(aps[0].ssid, "HomeNet")
        XCTAssertEqual(aps[0].rssi, -48)
    }
}
