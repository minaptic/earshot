package com.pilotlight.app.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

class PilotLightApiClient {

    suspend fun getStatus(baseUrl: String): Result<PilotLightStatus> = withContext(Dispatchers.IO) {
        runCatching {
            val json = JSONObject(request(baseUrl, "/api/status", "GET", null))
            PilotLightStatus(
                radioMode = json.optString("radio_mode", "wifi"),
                mainsOnline = json.optBoolean("mains_online", true),
                batteryMv = if (json.has("battery_mv")) json.optInt("battery_mv") else null,
                batteryPct = if (json.has("battery_pct")) json.optInt("battery_pct") else null,
                lux = json.optDouble("lux", 0.0).toFloat(),
                motion = json.optBoolean("motion", false),
                lightMode = json.optInt("light_mode", 0),
                torchOn = json.optBoolean("torch_on", false),
                torchLevel = json.optInt("torch_level", 100),
                glowOn = json.optBoolean("rgb_on", false),
                glowLevel = json.optInt("rgb_level", 80),
                glowR = json.optInt("rgb_r", 80),
                glowG = json.optInt("rgb_g", 32),
                glowB = json.optInt("rgb_b", 4),
                torchCtrlMode = json.optInt("torch_ctrl_mode", 0),
                glowCtrlMode = json.optInt("rgb_ctrl_mode", 0),
                wifiConnected = json.optBoolean("wifi_connected", false),
                apActive = json.optBoolean("ap_active", false),
                ssid = json.optString("ssid", ""),
                apSsid = json.optString("ap_ssid", ""),
                ip = json.optString("ip", ""),
                mdns = json.optString("mdns", ""),
                version = json.optString("version", "")
            )
        }
    }

    suspend fun getConfig(baseUrl: String): Result<PilotLightConfig> = withContext(Dispatchers.IO) {
        runCatching {
            val json = JSONObject(request(baseUrl, "/api/config", "GET", null))
            parseConfig(json)
        }
    }

    suspend fun updateConfig(baseUrl: String, cfg: PilotLightConfig): Result<PilotLightConfig> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().apply {
                put("outage_action", cfg.outageAction)
                put("outage_x", cfg.outageX)
                put("outage_y", cfg.outageY)
                put("outage_level", cfg.outageLevel)
                put("motion_action", cfg.motionAction)
                put("motion_x", cfg.motionX)
                put("motion_y", cfg.motionY)
                put("motion_level", cfg.motionLevel)
                put("motion_hold_sec", cfg.motionHoldSec)
                put("nl_enabled", cfg.nlEnabled)
                put("nl_lux_on", cfg.nlLuxOn)
                put("nl_lux_off", cfg.nlLuxOff)
                put("nl_x", cfg.nlX)
                put("nl_y", cfg.nlY)
                put("nl_level", cfg.nlLevel)
                put("nl_motion_action", cfg.nlMotionAction)
                put("nl_motion_x", cfg.nlMotionX)
                put("nl_motion_y", cfg.nlMotionY)
                put("nl_motion_level", cfg.nlMotionLevel)
                put("auto_mode", cfg.autoMode)
                put("outage_enabled", cfg.outageEnabled)
                put("override_timeout_sec", cfg.overrideTimeoutSec)
                put("nl_motion_torch_level", cfg.nlMotionTorchLevel)
                put("outage_torch_level", cfg.outageTorchLevel)
                put("motion_torch_level", cfg.motionTorchLevel)
            }
            val resp = JSONObject(request(baseUrl, "/api/config", "POST", body.toString()))
            parseConfig(resp)
        }
    }

    suspend fun setLightMode(baseUrl: String, mode: Int): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("light_mode", mode)
            request(baseUrl, "/api/control", "POST", body.toString())
            Unit
        }
    }

    suspend fun setFlashlight(baseUrl: String, on: Boolean? = null, level: Int? = null): Result<Unit> =
        withContext(Dispatchers.IO) {
            runCatching {
                val body = JSONObject().apply {
                    if (on != null) put("torch_on", on)
                    if (level != null) put("torch_level", level)
                }
                request(baseUrl, "/api/control", "POST", body.toString())
                Unit
            }
        }

    suspend fun setManualRgb(baseUrl: String, r: Int, g: Int, b: Int, torchOn: Boolean? = null): Result<Unit> =
        withContext(Dispatchers.IO) {
            runCatching {
                val body = JSONObject().apply {
                    put("r", r)
                    put("g", g)
                    put("b", b)
                    if (torchOn != null) put("torch_on", torchOn)
                }
                request(baseUrl, "/api/control", "POST", body.toString())
                Unit
            }
        }

    suspend fun setGlow(
        baseUrl: String,
        on: Boolean? = null,
        level: Int? = null,
        r: Int? = null,
        g: Int? = null,
        b: Int? = null
    ): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().apply {
                if (on != null) put("rgb_on", on)
                if (level != null) put("rgb_level", level)
                if (r != null && g != null && b != null) {
                    put("r", r)
                    put("g", g)
                    put("b", b)
                }
            }
            request(baseUrl, "/api/control", "POST", body.toString())
            Unit
        }
    }

    suspend fun saveWifi(baseUrl: String, ssid: String, password: String): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("ssid", ssid).put("password", password)
            request(baseUrl, "/api/wifi", "POST", body.toString())
            Unit
        }
    }

    suspend fun switchRadioMode(baseUrl: String, mode: String): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("radio_mode", mode)
            request(baseUrl, "/api/mode", "POST", body.toString())
            Unit
        }
    }

    suspend fun rebootToRecovery(baseUrl: String): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            request(baseUrl, "/api/recovery", "POST", "{}")
            Unit
        }
    }

    private fun parseConfig(json: JSONObject): PilotLightConfig = PilotLightConfig(
        outageAction = json.optInt("outage_action", 3),
        outageX = json.optInt("outage_x", 32768),
        outageY = json.optInt("outage_y", 32768),
        outageLevel = json.optInt("outage_level", 254),
        motionAction = json.optInt("motion_action", 2),
        motionX = json.optInt("motion_x", 32768),
        motionY = json.optInt("motion_y", 24000),
        motionLevel = json.optInt("motion_level", 200),
        motionHoldSec = json.optInt("motion_hold_sec", 30),
        nlEnabled = json.optBoolean("nl_enabled", true),
        nlLuxOn = json.optInt("nl_lux_on", 10),
        nlLuxOff = json.optInt("nl_lux_off", 25),
        nlX = json.optInt("nl_x", 36000),
        nlY = json.optInt("nl_y", 24000),
        nlLevel = json.optInt("nl_level", 35),
        nlMotionAction = json.optInt("nl_motion_action", 2),
        nlMotionX = json.optInt("nl_motion_x", 32768),
        nlMotionY = json.optInt("nl_motion_y", 24000),
        nlMotionLevel = json.optInt("nl_motion_level", 180),
        autoMode = json.optInt("auto_mode", 1),
        outageEnabled = json.optBoolean("outage_enabled", true),
        overrideTimeoutSec = json.optInt("override_timeout_sec", 300),
        nlMotionTorchLevel = json.optInt("nl_motion_torch_level", 254),
        outageTorchLevel = json.optInt("outage_torch_level", 254),
        motionTorchLevel = json.optInt("motion_torch_level", 254)
    )

    private fun request(baseUrl: String, path: String, method: String, body: String?): String {
        val url = URL("${baseUrl.trimEnd('/')}$path")
        val conn = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 4000
            readTimeout = 4000
            setRequestProperty("Accept", "application/json")
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
            }
        }
        try {
            if (body != null) {
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(body) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.let {
                BufferedReader(InputStreamReader(it, Charsets.UTF_8)).use { br -> br.readText() }
            } ?: ""
            if (code !in 200..299) {
                error("HTTP $code: $text")
            }
            return text
        } finally {
            conn.disconnect()
        }
    }
}
