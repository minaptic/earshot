import Foundation

struct EarShotSlot: Codable, Identifiable, Equatable {
    let slot: Int
    var enabled: Bool
    var name: String
    var targetHz: Int
    var minPulseMs: Int
    var triggerCount: Int
    var active: Bool

    var id: Int { slot }

    enum CodingKeys: String, CodingKey {
        case slot, enabled, name, active
        case targetHz = "target_hz"
        case minPulseMs = "min_pulse_ms"
        case triggerCount = "trigger_count"
    }
}

struct EarShotStatus: Codable, Equatable {
    var deviceType: String = "earshot"
    var fwVersion: String = "0.1.0"
    var radioMode: String = "wifi"
    var wifiConnected: Bool = false
    var ssid: String = ""
    var ip: String = ""
    var mdns: String = ""
    var micReady: Bool = false
    var smokeAlarm: Bool = false
    var coAlarm: Bool = false
    var learning: Bool = false
    var learningSlot: Int = -1
    var lastFreqHz: Int = 0
    var lastSnrDb: Double = 0.0
    var sensitivity: Int = 6
    var slots: [EarShotSlot] = []

    enum CodingKeys: String, CodingKey {
        case ssid, ip, mdns, learning, sensitivity, slots
        case deviceType = "device_type"
        case fwVersion = "fw_version"
        case radioMode = "radio_mode"
        case wifiConnected = "wifi_connected"
        case micReady = "mic_ready"
        case smokeAlarm = "smoke_alarm"
        case coAlarm = "co_alarm"
        case learningSlot = "learning_slot"
        case lastFreqHz = "last_freq_hz"
        case lastSnrDb = "last_snr_db"
    }
}
