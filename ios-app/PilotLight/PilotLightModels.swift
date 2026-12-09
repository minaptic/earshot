import Foundation
import SwiftUI

enum PilotLightTheme {
    static let bg = Color(red: 0x0F / 255.0, green: 0x14 / 255.0, blue: 0x19 / 255.0)
    static let surface = Color(red: 0x18 / 255.0, green: 0x20 / 255.0, blue: 0x28 / 255.0)
    static let surfaceVariant = Color(red: 0x22 / 255.0, green: 0x2D / 255.0, blue: 0x38 / 255.0)
    static let amber = Color(red: 0xF5 / 255.0, green: 0x9E / 255.0, blue: 0x0B / 255.0)
    static let cyan = Color(red: 0x2D / 255.0, green: 0xD4 / 255.0, blue: 0xBF / 255.0)
    static let green = Color(red: 0x22 / 255.0, green: 0xC5 / 255.0, blue: 0x5E / 255.0)
    static let red = Color(red: 0xEF / 255.0, green: 0x44 / 255.0, blue: 0x44 / 255.0)
    static let textPrimary = Color(red: 0xF1 / 255.0, green: 0xF5 / 255.0, blue: 0xF9 / 255.0)
    static let textSecondary = Color(red: 0x94 / 255.0, green: 0xA3 / 255.0, blue: 0xB8 / 255.0)
}

struct DiscoveredDevice: Identifiable, Equatable {
    var id: String { "\(host):\(port)" }
    let name: String
    let host: String
    let port: Int

    var baseUrl: String { "http://\(host):\(port)" }
}

struct PilotLightStatus: Codable, Equatable {
    let radioMode: String
    let mainsOnline: Bool
    let batteryMv: Int?
    let batteryPct: Int?
    let lux: Double
    let motion: Bool
    let lightMode: Int
    let torchOn: Bool
    let torchLevel: Int?
    let glowOn: Bool
    let glowLevel: Int?
    let glowR: Int?
    let glowG: Int?
    let glowB: Int?
    let torchCtrlMode: Int?
    let glowCtrlMode: Int?
    let wifiConnected: Bool
    let apActive: Bool
    let ssid: String
    let apSsid: String
    let ip: String
    let mdns: String
    let version: String

    enum CodingKeys: String, CodingKey {
        case radioMode = "radio_mode"
        case mainsOnline = "mains_online"
        case batteryMv = "battery_mv"
        case batteryPct = "battery_pct"
        case lux
        case motion
        case lightMode = "light_mode"
        case torchOn = "torch_on"
        case torchLevel = "torch_level"
        case glowOn = "rgb_on"
        case glowLevel = "rgb_level"
        case glowR = "rgb_r"
        case glowG = "rgb_g"
        case glowB = "rgb_b"
        case torchCtrlMode = "torch_ctrl_mode"
        case glowCtrlMode = "rgb_ctrl_mode"
        case wifiConnected = "wifi_connected"
        case apActive = "ap_active"
        case ssid
        case apSsid = "ap_ssid"
        case ip
        case mdns
        case version
    }
}

struct PilotLightConfig: Codable, Equatable {
    var outageAction: Int = 2
    var outageX: Int = 44564
    var outageY: Int = 19660
    var outageLevel: Int = 152
    var motionAction: Int = 2
    var motionX: Int = 29949
    var motionY: Int = 26870
    var motionLevel: Int = 203
    var motionHoldSec: Int = 15
    var nlEnabled: Bool = false
    var nlLuxOn: Int = 10
    var nlLuxOff: Int = 25
    var nlX: Int = 29949
    var nlY: Int = 26870
    var nlLevel: Int = 38
    var nlMotionAction: Int = 2
    var nlMotionX: Int = 29949
    var nlMotionY: Int = 26870
    var nlMotionLevel: Int = 180
    var autoMode: Int = 1
    var outageEnabled: Bool = true
    var overrideTimeoutSec: Int = 300
    var nlMotionTorchLevel: Int = 254
    var outageTorchLevel: Int = 254
    var motionTorchLevel: Int = 254

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        outageAction = try c.decodeIfPresent(Int.self, forKey: .outageAction) ?? 3
        outageX = try c.decodeIfPresent(Int.self, forKey: .outageX) ?? 32768
        outageY = try c.decodeIfPresent(Int.self, forKey: .outageY) ?? 32768
        outageLevel = try c.decodeIfPresent(Int.self, forKey: .outageLevel) ?? 254
        motionAction = try c.decodeIfPresent(Int.self, forKey: .motionAction) ?? 2
        motionX = try c.decodeIfPresent(Int.self, forKey: .motionX) ?? 32768
        motionY = try c.decodeIfPresent(Int.self, forKey: .motionY) ?? 24000
        motionLevel = try c.decodeIfPresent(Int.self, forKey: .motionLevel) ?? 200
        motionHoldSec = try c.decodeIfPresent(Int.self, forKey: .motionHoldSec) ?? 30
        nlEnabled = try c.decodeIfPresent(Bool.self, forKey: .nlEnabled) ?? true
        nlLuxOn = try c.decodeIfPresent(Int.self, forKey: .nlLuxOn) ?? 10
        nlLuxOff = try c.decodeIfPresent(Int.self, forKey: .nlLuxOff) ?? 25
        nlX = try c.decodeIfPresent(Int.self, forKey: .nlX) ?? 36000
        nlY = try c.decodeIfPresent(Int.self, forKey: .nlY) ?? 24000
        nlLevel = try c.decodeIfPresent(Int.self, forKey: .nlLevel) ?? 35
        nlMotionAction = try c.decodeIfPresent(Int.self, forKey: .nlMotionAction) ?? 2
        nlMotionX = try c.decodeIfPresent(Int.self, forKey: .nlMotionX) ?? 32768
        nlMotionY = try c.decodeIfPresent(Int.self, forKey: .nlMotionY) ?? 24000
        nlMotionLevel = try c.decodeIfPresent(Int.self, forKey: .nlMotionLevel) ?? 180
        autoMode = try c.decodeIfPresent(Int.self, forKey: .autoMode) ?? 1
        outageEnabled = try c.decodeIfPresent(Bool.self, forKey: .outageEnabled) ?? true
        overrideTimeoutSec = try c.decodeIfPresent(Int.self, forKey: .overrideTimeoutSec) ?? 300
        nlMotionTorchLevel = try c.decodeIfPresent(Int.self, forKey: .nlMotionTorchLevel) ?? 254
        outageTorchLevel = try c.decodeIfPresent(Int.self, forKey: .outageTorchLevel) ?? 254
        motionTorchLevel = try c.decodeIfPresent(Int.self, forKey: .motionTorchLevel) ?? 254
    }

    enum CodingKeys: String, CodingKey {
        case outageAction = "outage_action"
        case outageX = "outage_x"
        case outageY = "outage_y"
        case outageLevel = "outage_level"
        case motionAction = "motion_action"
        case motionX = "motion_x"
        case motionY = "motion_y"
        case motionLevel = "motion_level"
        case motionHoldSec = "motion_hold_sec"
        case nlEnabled = "nl_enabled"
        case nlLuxOn = "nl_lux_on"
        case nlLuxOff = "nl_lux_off"
        case nlX = "nl_x"
        case nlY = "nl_y"
        case nlLevel = "nl_level"
        case nlMotionAction = "nl_motion_action"
        case nlMotionX = "nl_motion_x"
        case nlMotionY = "nl_motion_y"
        case nlMotionLevel = "nl_motion_level"
        case autoMode = "auto_mode"
        case outageEnabled = "outage_enabled"
        case overrideTimeoutSec = "override_timeout_sec"
        case nlMotionTorchLevel = "nl_motion_torch_level"
        case outageTorchLevel = "outage_torch_level"
        case motionTorchLevel = "motion_torch_level"
    }
}

enum AutoModeOption: Int, CaseIterable, Identifiable {
    case none = 0
    case nightlight = 2
    case motion = 1
    case nlMotion = 3

    var id: Int { rawValue }
    var label: String {
        switch self {
        case .none: return "Off"
        case .nightlight: return "Nightlight"
        case .motion: return "Motion"
        case .nlMotion: return "Nightlight + Motion"
        }
    }
}

enum LightModeOption: Int, CaseIterable, Identifiable {
    case auto = 0
    case flashlight = 1
    case glow = 2
    case both = 3
    case off = 4

    var id: Int { rawValue }
    var label: String {
        switch self {
        case .auto: return "Auto"
        case .flashlight: return "Torch"
        case .glow: return "RGB"
        case .both: return "Both"
        case .off: return "Off"
        }
    }

    static func fromCode(_ code: Int) -> LightModeOption {
        LightModeOption(rawValue: code) ?? .auto
    }
}

enum AutoActionOption: Int, CaseIterable, Identifiable {
    case none = 0
    case flashlight = 1
    case rgb = 2
    case both = 3

    var id: Int { rawValue }
    var label: String {
        switch self {
        case .none: return "None"
        case .flashlight: return "Torch"
        case .rgb: return "RGB"
        case .both: return "Both"
        }
    }

    static func fromCode(_ code: Int) -> AutoActionOption {
        AutoActionOption(rawValue: code) ?? .none
    }
}

enum ColorPreset: String, CaseIterable, Identifiable {
    case warmWhite
    case coolWhite
    case softRed
    case orange
    case yellow
    case green
    case cyan
    case blue
    case purple
    case pink

    var id: String { rawValue }

    var label: String {
        switch self {
        case .warmWhite: return "Warm White"
        case .coolWhite: return "Cool White"
        case .softRed: return "Soft Red"
        case .orange: return "Orange"
        case .yellow: return "Yellow"
        case .green: return "Green"
        case .cyan: return "Cyan"
        case .blue: return "Blue"
        case .purple: return "Purple"
        case .pink: return "Pink"
        }
    }

    var shortLabel: String {
        label.split(separator: " ").first.map(String.init) ?? label
    }

    var x: Int {
        switch self {
        case .warmWhite: return 29949
        case .coolWhite: return 20493
        case .softRed: return 44564
        case .orange: return 39321
        case .yellow: return 29491
        case .green: return 11141
        case .cyan: return 9830
        case .blue: return 9830
        case .purple: return 19660
        case .pink: return 32768
        }
    }

    var y: Int {
        switch self {
        case .warmWhite: return 26870
        case .coolWhite: return 21561
        case .softRed: return 19660
        case .orange: return 24903
        case .yellow: return 32768
        case .green: return 45875
        case .cyan: return 21626
        case .blue: return 3932
        case .purple: return 7864
        case .pink: return 13107
        }
    }

    var previewColor: Color {
        switch self {
        case .warmWhite: return Color(red: 1.0, green: 0xB7 / 255.0, blue: 0x4D / 255.0)
        case .coolWhite: return Color(red: 0xE3 / 255.0, green: 0xF2 / 255.0, blue: 0xFD / 255.0)
        case .softRed: return Color(red: 1.0, green: 0x52 / 255.0, blue: 0x52 / 255.0)
        case .orange: return Color(red: 1.0, green: 0x91 / 255.0, blue: 0.0)
        case .yellow: return Color(red: 1.0, green: 0xEA / 255.0, blue: 0.0)
        case .green: return Color(red: 0.0, green: 0xE6 / 255.0, blue: 0x76 / 255.0)
        case .cyan: return Color(red: 0.0, green: 0xE5 / 255.0, blue: 1.0)
        case .blue: return Color(red: 0x29 / 255.0, green: 0x79 / 255.0, blue: 1.0)
        case .purple: return Color(red: 0xD5 / 255.0, green: 0.0, blue: 0xF9 / 255.0)
        case .pink: return Color(red: 1.0, green: 0x40 / 255.0, blue: 0x81 / 255.0)
        }
    }

    var rgb: (Int, Int, Int) {
        switch self {
        case .warmWhite: return (255, 165, 64)
        case .coolWhite: return (220, 235, 255)
        case .softRed: return (255, 45, 30)
        case .orange: return (255, 110, 0)
        case .yellow: return (255, 220, 0)
        case .green: return (0, 230, 80)
        case .cyan: return (0, 220, 255)
        case .blue: return (20, 100, 255)
        case .purple: return (180, 30, 255)
        case .pink: return (255, 60, 140)
        }
    }

    static func closest(x: Int, y: Int) -> ColorPreset {
        allCases.min(by: { abs($0.x - x) + abs($0.y - y) < abs($1.x - x) + abs($1.y - y) }) ?? .warmWhite
    }
}

struct BleDeviceItem: Identifiable, Equatable {
    let id: UUID
    let name: String
    let rssi: Int
}

struct BleDeviceStatus: Codable, Equatable {
    var radio: String = "wifi"
    var wifi: Bool = false
    var ssid: String = ""
    var ip: String = ""
    var mdns: String = ""
    var err: String = ""
    var rebooting: Bool = false

    var wifiConnected: Bool { wifi }

    init(
        radio: String = "wifi",
        wifi: Bool = false,
        ssid: String = "",
        ip: String = "",
        mdns: String = "",
        err: String = "",
        rebooting: Bool = false
    ) {
        self.radio = radio
        self.wifi = wifi
        self.ssid = ssid
        self.ip = ip
        self.mdns = mdns
        self.err = err
        self.rebooting = rebooting
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        radio = try c.decodeIfPresent(String.self, forKey: .radio) ?? "wifi"
        wifi = try c.decodeIfPresent(Bool.self, forKey: .wifi) ?? false
        ssid = try c.decodeIfPresent(String.self, forKey: .ssid) ?? ""
        ip = try c.decodeIfPresent(String.self, forKey: .ip) ?? ""
        mdns = try c.decodeIfPresent(String.self, forKey: .mdns) ?? ""
        err = try c.decodeIfPresent(String.self, forKey: .err) ?? ""
        rebooting = try c.decodeIfPresent(Bool.self, forKey: .rebooting) ?? false
    }
}

struct WifiApItem: Identifiable, Equatable, Codable {
    var id: String { ssid }
    let s: String
    let r: Int

    var ssid: String { s }
    var rssi: Int { r }
}
