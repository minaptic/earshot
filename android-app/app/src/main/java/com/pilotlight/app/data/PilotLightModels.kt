package com.pilotlight.app.data

import androidx.compose.ui.graphics.Color
import kotlin.math.abs

data class DiscoveredDevice(
    val name: String,
    val host: String,
    val port: Int = 80,
    val deviceType: String = "pilotlight"
) {
    val baseUrl: String get() = "http://$host:$port"
}

data class PilotLightStatus(
    val radioMode: String = "wifi",
    val mainsOnline: Boolean = true,
    val batteryMv: Int? = null,
    val batteryPct: Int? = null,
    val lux: Float = 0f,
    val motion: Boolean = false,
    val lightMode: Int = 0,
    val torchOn: Boolean = false,
    val torchLevel: Int = 100,
    val glowOn: Boolean = false,
    val glowLevel: Int = 80,
    val glowR: Int = 80,
    val glowG: Int = 32,
    val glowB: Int = 4,
    val torchCtrlMode: Int = 0,
    val glowCtrlMode: Int = 0,
    val wifiConnected: Boolean = false,
    val apActive: Boolean = false,
    val ssid: String = "",
    val apSsid: String = "",
    val ip: String = "",
    val mdns: String = "",
    val version: String = ""
)

data class PilotLightConfig(
    val outageAction: Int = 2,
    val outageX: Int = 44564,
    val outageY: Int = 19660,
    val outageLevel: Int = 152,
    val motionAction: Int = 2,
    val motionX: Int = 29949,
    val motionY: Int = 26870,
    val motionLevel: Int = 203,
    val motionHoldSec: Int = 15,
    val nlEnabled: Boolean = false,
    val nlLuxOn: Int = 10,
    val nlLuxOff: Int = 25,
    val nlX: Int = 29949,
    val nlY: Int = 26870,
    val nlLevel: Int = 38,
    val nlMotionAction: Int = 2,
    val nlMotionX: Int = 29949,
    val nlMotionY: Int = 26870,
    val nlMotionLevel: Int = 180,
    val autoMode: Int = 1,
    val outageEnabled: Boolean = true,
    val overrideTimeoutSec: Int = 300,
    val nlMotionTorchLevel: Int = 254,
    val outageTorchLevel: Int = 254,
    val motionTorchLevel: Int = 254
)

enum class AutoModeOption(val code: Int, val label: String) {
    NONE(0, "Off"),
    NIGHTLIGHT(2, "Nightlight"),
    MOTION(1, "Motion"),
    NL_MOTION(3, "Nightlight + Motion");
}

enum class LightModeOption(val code: Int, val label: String) {
    AUTO(0, "Auto"),
    FLASHLIGHT(1, "Torch"),
    GLOW(2, "RGB"),
    BOTH(3, "Both"),
    OFF(4, "Off");

    companion object {
        fun fromCode(code: Int): LightModeOption =
            entries.firstOrNull { it.code == code } ?: AUTO
    }
}

enum class AutoActionOption(val code: Int, val label: String) {
    NONE(0, "None"),
    FLASHLIGHT(1, "Torch"),
    RGB(2, "RGB"),
    BOTH(3, "Both");

    companion object {
        fun fromCode(code: Int): AutoActionOption =
            entries.firstOrNull { it.code == code } ?: NONE
    }
}

enum class ColorPreset(
    val label: String,
    val x: Int,
    val y: Int,
    val previewColor: Color,
    val rgb: Triple<Int, Int, Int>
) {
    WARM_WHITE("Warm White", 29949, 26870, Color(0xFFFFB74D), Triple(255, 165, 64)),
    COOL_WHITE("Cool White", 20493, 21561, Color(0xFFE3F2FD), Triple(220, 235, 255)),
    SOFT_RED("Soft Red", 44564, 19660, Color(0xFFFF5252), Triple(255, 45, 30)),
    ORANGE("Orange", 39321, 24903, Color(0xFFFF9100), Triple(255, 110, 0)),
    YELLOW("Yellow", 29491, 32768, Color(0xFFFFEA00), Triple(255, 220, 0)),
    GREEN("Green", 11141, 45875, Color(0xFF00E676), Triple(0, 230, 80)),
    CYAN("Cyan", 9830, 21626, Color(0xFF00E5FF), Triple(0, 220, 255)),
    BLUE("Blue", 9830, 3932, Color(0xFF2979FF), Triple(20, 100, 255)),
    PURPLE("Purple", 19660, 7864, Color(0xFFD500F9), Triple(180, 30, 255)),
    PINK("Pink", 32768, 13107, Color(0xFFFF4081), Triple(255, 60, 140));

    companion object {
        fun closest(x: Int, y: Int): ColorPreset =
            entries.minByOrNull { abs(it.x - x) + abs(it.y - y) } ?: WARM_WHITE
    }
}
