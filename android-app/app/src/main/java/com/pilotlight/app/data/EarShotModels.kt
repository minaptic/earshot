package com.pilotlight.app.data

data class EarShotNote(
    val hz: Int,
    val durMs: Int,
    val gapMs: Int = 0
)

data class EarShotSlot(
    val slot: Int,
    val enabled: Boolean = false,
    val name: String = "Appliance ${slot + 1}",
    val targetHz: Int = 0,
    val minPulseMs: Int = 80,
    val noteCount: Int = 0,
    val notes: List<EarShotNote> = emptyList(),
    val triggerCount: Int = 0,
    val active: Boolean = false
)

data class EarShotStatus(
    val deviceType: String = "earshot",
    val fwVersion: String = "0.1.0",
    val radioMode: String = "wifi",
    val wifiConnected: Boolean = false,
    val ssid: String = "",
    val ip: String = "",
    val mdns: String = "",
    val micReady: Boolean = false,
    val smokeAlarm: Boolean = false,
    val coAlarm: Boolean = false,
    val glassBreak: Boolean = false,
    val doorbell: Boolean = false,
    val waterRunning: Boolean = false,
    val barkAlert: Boolean = false,
    val doorbellCount: Int = 0,
    val barkCount: Int = 0,
    val learning: Boolean = false,
    val learningSlot: Int = -1,
    val lastFreqHz: Int = 0,
    val lastSnrDb: Float = 0f,
    val noiseFloorDbfs: Float = -48f,
    val sensitivity: Int = 6,
    val slots: List<EarShotSlot> = emptyList()
)
