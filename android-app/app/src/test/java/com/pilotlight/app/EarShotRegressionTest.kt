package com.pilotlight.app

import com.pilotlight.app.data.EarShotApiClient
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

class EarShotRegressionTest {

    private lateinit var server: ServerSocket
    private lateinit var baseUrl: String
    private val running = AtomicBoolean(true)
    private val lastLearnBody = AtomicReference<JSONObject?>(null)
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

                    val respJson = when (path) {
                        "/api/status" -> """
                            {
                              "device_type": "earshot",
                              "fw_version": "0.1.0",
                              "radio_mode": "wifi",
                              "wifi_connected": true,
                              "mic_ready": true,
                              "smoke_alarm": false,
                              "co_alarm": false,
                              "glass_break": true,
                              "doorbell": true,
                              "water_running": false,
                              "bark_alert": false,
                              "doorbell_count": 3,
                              "bark_count": 1,
                              "learning": true,
                              "learning_slot": 0,
                              "last_freq_hz": 3100,
                              "last_snr_db": 18.5,
                              "noise_floor_dbfs": -52.0,
                              "sensitivity": 7,
                              "slots": [
                                {"slot": 0, "enabled": true, "name": "Dryer", "target_hz": 3100, "min_pulse_ms": 80, "note_count": 2, "notes": [{"hz": 3100, "dur_ms": 200, "gap_ms": 0}, {"hz": 3100, "dur_ms": 200, "gap_ms": 150}], "trigger_count": 2, "active": false}
                              ]
                            }
                        """.trimIndent()
                        "/api/learn" -> {
                            lastLearnBody.set(JSONObject(reqBody))
                            """{"ok":true}"""
                        }
                        "/api/config" -> {
                            lastConfigBody.set(JSONObject(reqBody))
                            """{"ok":true}"""
                        }
                        else -> """{"ok":true}"""
                    }
                    val out = s.getOutputStream()
                    out.write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${respJson.length}\r\n\r\n$respJson".toByteArray())
                    out.flush()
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
    fun parsesEarShotStatusAndPostsLearnAndConfig() = runBlocking {
        val client = EarShotApiClient()
        val st = client.getStatus(baseUrl).getOrThrow()
        assertEquals("earshot", st.deviceType)
        assertTrue(st.micReady)
        assertTrue(st.learning)
        assertTrue(st.glassBreak)
        assertTrue(st.doorbell)
        assertEquals(3, st.doorbellCount)
        assertEquals(3100, st.lastFreqHz)
        assertEquals(1, st.slots.size)
        assertEquals("Dryer", st.slots[0].name)
        assertEquals(2, st.slots[0].notes.size)
        assertEquals(3100, st.slots[0].notes[0].hz)
        assertTrue(com.pilotlight.app.data.TonePlayer.buildPcm(st.slots[0].notes).isNotEmpty())

        client.startLearn(baseUrl, 1, "Washer").getOrThrow()
        assertEquals(1, lastLearnBody.get()?.getInt("slot"))
        assertEquals("Washer", lastLearnBody.get()?.getString("name"))

        client.setSensitivity(baseUrl, 8).getOrThrow()
        assertEquals(8, lastConfigBody.get()?.getInt("sensitivity"))

        client.clearAlarms(baseUrl).getOrThrow()
        client.simulateEvent(baseUrl, "smoke", 0).getOrThrow()
        client.deleteSlot(baseUrl, 0).getOrThrow()
    }
}
