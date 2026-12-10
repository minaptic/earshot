package com.pilotlight.app.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class EarShotApiClient {

    suspend fun getStatus(baseUrl: String): Result<EarShotStatus> = withContext(Dispatchers.IO) {
        runCatching {
            val json = JSONObject(request("GET", "$baseUrl/api/status", null))
            val slotsArr = json.optJSONArray("slots")
            val slots = buildList {
                if (slotsArr != null) {
                    for (i in 0 until slotsArr.length()) {
                        val o = slotsArr.getJSONObject(i)
                        val notesArr = o.optJSONArray("notes")
                        val notes = buildList {
                            if (notesArr != null) {
                                for (n in 0 until notesArr.length()) {
                                    val no = notesArr.getJSONObject(n)
                                    add(
                                        EarShotNote(
                                            hz = no.optInt("hz", 0),
                                            durMs = no.optInt("dur_ms", 120),
                                            gapMs = no.optInt("gap_ms", 0)
                                        )
                                    )
                                }
                            }
                        }
                        add(
                            EarShotSlot(
                                slot = o.optInt("slot", i),
                                enabled = o.optBoolean("enabled", false),
                                name = o.optString("name", "Appliance ${i + 1}"),
                                targetHz = o.optInt("target_hz", 0),
                                minPulseMs = o.optInt("min_pulse_ms", 80),
                                noteCount = o.optInt("note_count", notes.size),
                                notes = notes,
                                triggerCount = o.optInt("trigger_count", 0),
                                active = o.optBoolean("active", false)
                            )
                        )
                    }
                }
            }
            EarShotStatus(
                deviceType = json.optString("device_type", "earshot"),
                fwVersion = json.optString("fw_version", "0.1.0"),
                radioMode = json.optString("radio_mode", "wifi"),
                wifiConnected = json.optBoolean("wifi_connected", false),
                ssid = json.optString("ssid", ""),
                ip = json.optString("ip", ""),
                mdns = json.optString("mdns", ""),
                micReady = json.optBoolean("mic_ready", false),
                smokeAlarm = json.optBoolean("smoke_alarm", false),
                coAlarm = json.optBoolean("co_alarm", false),
                glassBreak = json.optBoolean("glass_break", false),
                doorbell = json.optBoolean("doorbell", false),
                waterRunning = json.optBoolean("water_running", false),
                barkAlert = json.optBoolean("bark_alert", false),
                doorbellCount = json.optInt("doorbell_count", 0),
                barkCount = json.optInt("bark_count", 0),
                learning = json.optBoolean("learning", false),
                learningSlot = json.optInt("learning_slot", -1),
                lastFreqHz = json.optInt("last_freq_hz", 0),
                lastSnrDb = json.optDouble("last_snr_db", 0.0).toFloat(),
                noiseFloorDbfs = json.optDouble("noise_floor_dbfs", -48.0).toFloat(),
                sensitivity = json.optInt("sensitivity", 6),
                slots = slots
            )
        }
    }

    suspend fun startLearn(baseUrl: String, slot: Int, name: String?): Result<Unit> =
        postJson("$baseUrl/api/learn", JSONObject().apply {
            put("slot", slot)
            if (!name.isNullOrBlank()) put("name", name)
        })

    suspend fun cancelLearn(baseUrl: String): Result<Unit> =
        postJson("$baseUrl/api/learn", JSONObject().put("cancel", true))

    suspend fun deleteSlot(baseUrl: String, slot: Int): Result<Unit> =
        postJson("$baseUrl/api/slots", JSONObject().put("slot", slot).put("delete", true))

    suspend fun clearAlarms(baseUrl: String): Result<Unit> =
        postJson("$baseUrl/api/clear_alarms", JSONObject())

    suspend fun setSensitivity(baseUrl: String, sensitivity: Int): Result<Unit> =
        postJson("$baseUrl/api/config", JSONObject().put("sensitivity", sensitivity))

    suspend fun simulateEvent(baseUrl: String, kind: String, slot: Int = 0): Result<Unit> =
        postJson("$baseUrl/api/simulate", JSONObject().put("kind", kind).put("slot", slot))

    private suspend fun postJson(url: String, body: JSONObject): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            request("POST", url, body.toString())
            Unit
        }
    }

    private fun request(method: String, urlStr: String, body: String?): String {
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 4000
            readTimeout = 4000
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
        }
        try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw IllegalStateException("HTTP $code: $text")
            return text
        } finally {
            conn.disconnect()
        }
    }
}
