package com.pilotlight.app

import com.pilotlight.app.data.*
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

class PilotLightRegressionTest {

    private lateinit var server: ServerSocket
    private lateinit var baseUrl: String
    private val running = AtomicBoolean(true)
    private val failNextRequest = AtomicBoolean(false)
    private val lastControlBody = AtomicReference<JSONObject?>(null)
    private val lastConfigBody = AtomicReference<JSONObject?>(null)
    private lateinit var serverThread: Thread

    @Before
    fun setUp() {
        server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        baseUrl = "http://127.0.0.1:${server.localPort}"
        running.set(true)

        serverThread = thread(isDaemon = true) {
            while (running.get()) {
                val sock = runCatching { server.accept() }.getOrNull() ?: break
                sock.use { s ->
                    val reader = BufferedReader(InputStreamReader(s.getInputStream()))
                    val reqLine = reader.readLine() ?: return@use
                    var contentLength = 0
                    while (true) {
                        val line = reader.readLine() ?: break
                        if (line.isEmpty()) break
                        if (line.startsWith("Content-Length:", ignoreCase = true)) {
                            contentLength = line.substringAfter(":").trim().toIntOrNull() ?: 0
                        }
                    }
                    val bodyBuf = CharArray(contentLength)
                    var read = 0
                    while (read < contentLength) {
                        val r = reader.read(bodyBuf, read, contentLength - read)
                        if (r <= 0) break
                        read += r
                    }
                    val reqBody = String(bodyBuf, 0, read)
                    val path = reqLine.split(" ").getOrNull(1) ?: "/"

                    var code = "200 OK"
                    val respJson = when {
                        path == "/api/status" && failNextRequest.getAndSet(false) -> {
                            code = "500 Internal Server Error"
                            "Injected error"
                        }
                        path == "/api/status" -> JSONObject().apply {
                            put("radio_mode", "wifi")
                            put("mains_online", false)
                            put("battery_mv", 3840)
                            put("battery_pct", 60)
                            put("lux", 18.75)
                            put("motion", true)
                            put("light_mode", 0)
                            put("torch_on", true)
                            put("torch_level", 65)
                            put("rgb_on", true)
                            put("rgb_level", 45)
                            put("rgb_r", 255)
                            put("rgb_g", 110)
                            put("rgb_b", 0)
                            put("torch_ctrl_mode", 1)
                            put("rgb_ctrl_mode", 0)
                            put("wifi_connected", true)
                            put("ap_active", false)
                            put("ssid", "TestNet")
                            put("ip", "192.168.1.55")
                            put("mdns", "pilotlight-7d34")
                            put("version", "0.1.0")
                        }.toString()
                        path == "/api/config" -> {
                            if (reqLine.startsWith("POST") && reqBody.isNotBlank()) {
                                lastConfigBody.set(JSONObject(reqBody))
                            }
                            (lastConfigBody.get() ?: JSONObject().apply {
                                put("auto_mode", 3)
                                put("override_timeout_sec", 300)
                                put("motion_action", 3)
                                put("motion_x", ColorPreset.CYAN.x)
                                put("motion_y", ColorPreset.CYAN.y)
                                put("motion_level", 200)
                                put("motion_torch_level", 180)
                                put("motion_hold_sec", 90)
                                put("outage_enabled", true)
                                put("outage_action", 2)
                                put("outage_x", ColorPreset.SOFT_RED.x)
                                put("outage_y", ColorPreset.SOFT_RED.y)
                                put("outage_level", 150)
                                put("outage_torch_level", 254)
                                put("nl_lux_on", 10)
                                put("nl_lux_off", 25)
                                put("nl_x", ColorPreset.WARM_WHITE.x)
                                put("nl_y", ColorPreset.WARM_WHITE.y)
                                put("nl_level", 40)
                            }).toString()
                        }
                        path == "/api/control" -> {
                            lastControlBody.set(JSONObject(reqBody))
                            """{"ok":true}"""
                        }
                        else -> """{"ok":true}"""
                    }

                    val httpResp = "HTTP/1.1 $code\r\nContent-Type: application/json\r\nContent-Length: ${respJson.toByteArray().size}\r\nConnection: close\r\n\r\n$respJson"
                    s.getOutputStream().write(httpResp.toByteArray())
                    s.getOutputStream().flush()
                }
            }
        }
    }

    @After
    fun tearDown() {
        running.set(false)
        runCatching { server.close() }
        serverThread.join(1000)
    }

    @Test
    fun colorPresetsRoundTripExact() {
        for (preset in ColorPreset.entries) {
            assertEquals(preset, ColorPreset.closest(preset.x, preset.y))
        }
    }

    @Test
    fun enumFallbackBehavior() {
        assertEquals(LightModeOption.AUTO, LightModeOption.fromCode(99))
        assertEquals(LightModeOption.BOTH, LightModeOption.fromCode(3))
        assertEquals(AutoActionOption.NONE, AutoActionOption.fromCode(-1))
        assertEquals(AutoActionOption.RGB, AutoActionOption.fromCode(2))
    }

    @Test
    fun apiStatusAndConfigRoundTrip() = runBlocking {
        val api = PilotLightApiClient()

        val st = api.getStatus(baseUrl).getOrThrow()
        assertEquals("wifi", st.radioMode)
        assertFalse(st.mainsOnline)
        assertEquals(3840, st.batteryMv)
        assertEquals(60, st.batteryPct)
        assertTrue(st.motion)
        assertEquals(18.75f, st.lux, 0.01f)
        assertEquals(65, st.torchLevel)
        assertEquals(45, st.glowLevel)
        assertEquals(255, st.glowR)
        assertEquals(1, st.torchCtrlMode)
        assertEquals(0, st.glowCtrlMode)

        val cfg = api.getConfig(baseUrl).getOrThrow()
        assertEquals(3, cfg.autoMode)
        assertEquals(300, cfg.overrideTimeoutSec)
        assertEquals(90, cfg.motionHoldSec)

        val updated = api.updateConfig(
            baseUrl,
            cfg.copy(
                autoMode = 2,
                overrideTimeoutSec = 600,
                motionHoldSec = 1800,
                nlLuxOn = 5,
                nlLuxOff = 50,
                motionTorchLevel = 128,
                outageTorchLevel = 200
            )
        ).getOrThrow()
        assertEquals(2, updated.autoMode)
        assertEquals(600, updated.overrideTimeoutSec)
        assertEquals(1800, updated.motionHoldSec)
        assertEquals(5, updated.nlLuxOn)
        assertEquals(50, updated.nlLuxOff)
        assertEquals(128, updated.motionTorchLevel)
        assertEquals(200, updated.outageTorchLevel)
    }

    @Test
    fun apiControlAndDeviceEndpoints() = runBlocking {
        val api = PilotLightApiClient()

        api.setFlashlight(baseUrl, on = true, level = 72).getOrThrow()
        assertEquals(true, lastControlBody.get()?.getBoolean("torch_on"))
        assertEquals(72, lastControlBody.get()?.getInt("torch_level"))

        api.setGlow(baseUrl, on = true, level = 55, r = 10, g = 20, b = 30).getOrThrow()
        assertEquals(true, lastControlBody.get()?.getBoolean("rgb_on"))
        assertEquals(55, lastControlBody.get()?.getInt("rgb_level"))
        assertEquals(10, lastControlBody.get()?.getInt("r"))
        assertEquals(20, lastControlBody.get()?.getInt("g"))
        assertEquals(30, lastControlBody.get()?.getInt("b"))

        api.setLightMode(baseUrl, 0).getOrThrow()
        assertEquals(0, lastControlBody.get()?.getInt("light_mode"))

        api.saveWifi(baseUrl, "HomeSSID", "pass123").getOrThrow()
        api.switchRadioMode(baseUrl, "zigbee").getOrThrow()
        api.rebootToRecovery(baseUrl).getOrThrow()
    }

    @Test
    fun apiFailureReturnsFailureResult() = runBlocking {
        val api = PilotLightApiClient()
        failNextRequest.set(true)
        val res = api.getStatus(baseUrl)
        assertTrue(res.isFailure)
    }
}
