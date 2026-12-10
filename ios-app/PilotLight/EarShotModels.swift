import Foundation

struct EarShotNote: Codable, Equatable {
    let hz: Int
    let durMs: Int
    let gapMs: Int

    enum CodingKeys: String, CodingKey {
        case hz
        case durMs = "dur_ms"
        case gapMs = "gap_ms"
    }
}

struct EarShotSlot: Codable, Identifiable, Equatable {
    let slot: Int
    var enabled: Bool
    var name: String
    var targetHz: Int
    var minPulseMs: Int
    var noteCount: Int?
    var notes: [EarShotNote]?
    var triggerCount: Int
    var active: Bool

    var id: Int { slot }

    enum CodingKeys: String, CodingKey {
        case slot, enabled, name, active, notes
        case targetHz = "target_hz"
        case minPulseMs = "min_pulse_ms"
        case noteCount = "note_count"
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
    var glassBreak: Bool = false
    var doorbell: Bool = false
    var waterRunning: Bool = false
    var barkAlert: Bool = false
    var doorbellCount: Int = 0
    var barkCount: Int = 0
    var learning: Bool = false
    var learningSlot: Int = -1
    var lastFreqHz: Int = 0
    var lastSnrDb: Double = 0.0
    var noiseFloorDbfs: Double = -48.0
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
        case glassBreak = "glass_break"
        case doorbell = "doorbell"
        case waterRunning = "water_running"
        case barkAlert = "bark_alert"
        case doorbellCount = "doorbell_count"
        case barkCount = "bark_count"
        case learningSlot = "learning_slot"
        case lastFreqHz = "last_freq_hz"
        case lastSnrDb = "last_snr_db"
        case noiseFloorDbfs = "noise_floor_dbfs"
    }
}
