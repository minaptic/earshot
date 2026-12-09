package com.pilotlight.app

import com.pilotlight.app.data.ColorPreset
import com.pilotlight.app.data.PilotLightApiClient
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

class PilotLightApiInstrumentedTest {

    @Test
    fun fullApiClientRoundTripAgainstEmbeddedServer() {
        val server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        val baseUrl = "http://127.0.0.1:${server.localPort}"
        val running = AtomicBoolean(true)
        val lastMode = AtomicInteger(0)
        val lastHoldSec = AtomicInteger(30)

        val t = thread(isDaemon = true) {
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

                    val respJson = when {
                        path == "/api/status" -> """{"radio_mode":"wifi","mains_online":true,"lux":42.5,"motion":false,"light_mode":${lastMode.get()},"torch_on":false,"torch_level":100,"rgb_on":true,"rgb_level":80,"rgb_r":80,"rgb_g":32,"rgb_b":4,"torch_ctrl_mode":0,"rgb_ctrl_mode":0,"wifi_connected":true,"ap_active":false,"ssid":"Lab","ap_ssid":"","ip":"127.0.0.1","mdns":"pilotlight-7d34","version":"0.1.0"}"""
                        path == "/api/config" && reqLine.startsWith("POST") -> {
                            if (reqBody.contains("\"motion_hold_sec\":45")) lastHoldSec.set(45)
                            """{"auto_mode":3,"override_timeout_sec":300,"motion_action":2,"motion_x":${ColorPreset.WARM_WHITE.x},"motion_y":${ColorPreset.WARM_WHITE.y},"motion_level":200,"motion_torch_level":254,"motion_hold_sec":${lastHoldSec.get()},"outage_enabled":true,"outage_action":2,"outage_x":${ColorPreset.SOFT_RED.x},"outage_y":${ColorPreset.SOFT_RED.y},"outage_level":150,"outage_torch_level":254,"nl_enabled":true,"nl_lux_on":12,"nl_lux_off":25,"nl_x":${ColorPreset.WARM_WHITE.x},"nl_y":${ColorPreset.WARM_WHITE.y},"nl_level":35}"""
                        }
                        path == "/api/config" -> """{"auto_mode":1,"override_timeout_sec":300,"motion_action":2,"motion_x":${ColorPreset.WARM_WHITE.x},"motion_y":${ColorPreset.WARM_WHITE.y},"motion_level":200,"motion_torch_level":254,"motion_hold_sec":${lastHoldSec.get()},"outage_enabled":true,"outage_action":2,"outage_x":${ColorPreset.SOFT_RED.x},"outage_y":${ColorPreset.SOFT_RED.y},"outage_level":150,"outage_torch_level":254,"nl_enabled":false,"nl_lux_on":10,"nl_lux_off":25,"nl_x":${ColorPreset.WARM_WHITE.x},"nl_y":${ColorPreset.WARM_WHITE.y},"nl_level":35}"""
                        path == "/api/control" -> {
                            if (reqBody.contains("\"light_mode\":2")) lastMode.set(2)
                            """{"ok":true}"""
                        }
                        else -> """{"ok":true}"""
                    }

                    val httpResp = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${respJson.toByteArray().size}\r\nConnection: close\r\n\r\n$respJson"
                    s.getOutputStream().write(httpResp.toByteArray())
                    s.getOutputStream().flush()
                }
            }
        }

        try {
            val api = PilotLightApiClient()
            runBlocking {
                val status = api.getStatus(baseUrl).getOrThrow()
                assertEquals("wifi", status.radioMode)
                assertTrue(status.mainsOnline)
                assertEquals(42.5f, status.lux, 0.01f)
                assertEquals(80, status.glowLevel)

                val cfg = api.getConfig(baseUrl).getOrThrow()
                assertEquals(30, cfg.motionHoldSec)

                val updated = api.updateConfig(baseUrl, cfg.copy(motionHoldSec = 45, nlLuxOn = 12)).getOrThrow()
                assertEquals(45, updated.motionHoldSec)
                assertEquals(12, updated.nlLuxOn)

                api.setLightMode(baseUrl, 2).getOrThrow()
                assertEquals(2, api.getStatus(baseUrl).getOrThrow().lightMode)

                api.setFlashlight(baseUrl, on = true, level = 80).getOrThrow()
                api.setGlow(baseUrl, on = true, level = 50, r = 80, g = 32, b = 4).getOrThrow()
                api.saveWifi(baseUrl, "TestSSID", "secret").getOrThrow()
                api.switchRadioMode(baseUrl, "zigbee").getOrThrow()
                api.rebootToRecovery(baseUrl).getOrThrow()
            }
        } finally {
            running.set(false)
            runCatching { server.close() }
            t.join(1000)
        }
    }
}
