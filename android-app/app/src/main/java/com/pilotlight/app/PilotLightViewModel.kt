package com.pilotlight.app

import android.app.Application
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.pilotlight.app.data.BleDeviceItem
import com.pilotlight.app.data.BleDeviceStatus
import com.pilotlight.app.data.BleProvisioner
import com.pilotlight.app.data.DiscoveredDevice
import com.pilotlight.app.data.MdnsDiscovery
import com.pilotlight.app.data.PilotLightApiClient
import com.pilotlight.app.data.PilotLightConfig
import com.pilotlight.app.data.PilotLightStatus
import com.pilotlight.app.data.WifiApItem
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class PilotLightViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("pilotlight_prefs", Context.MODE_PRIVATE)
    private val api = PilotLightApiClient()
    private val mdns = MdnsDiscovery(app)
    private val ble = BleProvisioner(app)

    val bleDevices = mutableStateListOf<BleDeviceItem>()
    val bleWifiList = mutableStateListOf<WifiApItem>()
    var bleScanning by mutableStateOf(false)
        private set
    var bleConnectedDevice by mutableStateOf<BleDeviceItem?>(null)
        private set
    var bleStatus by mutableStateOf<BleDeviceStatus?>(null)
        private set
    var bleBusy by mutableStateOf(false)
        private set

    var baseUrl by mutableStateOf(prefs.getString("base_url", "http://192.168.4.1") ?: "http://192.168.4.1")
        private set

    val discoveredDevices = mutableStateListOf<DiscoveredDevice>()
    var status by mutableStateOf<PilotLightStatus?>(null)
        private set
    var config by mutableStateOf(PilotLightConfig())
        private set
    var connected by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf<String?>(null)
        private set

    init {
        startDiscovery()
        startPolling()
    }

    fun startDiscovery() {
        mdns.start { dev ->
            viewModelScope.launch {
                if (discoveredDevices.none { it.host == dev.host && it.port == dev.port }) {
                    discoveredDevices.add(dev)
                }
            }
        }
    }

    private fun startPolling() {
        viewModelScope.launch {
            while (isActive) {
                refreshStatusOnly()
                delay(3000)
            }
        }
    }

    fun connectTo(url: String) {
        val normalized = if (url.startsWith("http://") || url.startsWith("https://")) {
            url.trimEnd('/')
        } else {
            "http://${url.trim().trimEnd('/')}"
        }
        baseUrl = normalized
        prefs.edit().putString("base_url", normalized).apply()
        refreshAll()
    }

    fun refreshAll() {
        viewModelScope.launch {
            busy = true
            api.getStatus(baseUrl)
                .onSuccess {
                    status = it
                    connected = true
                    message = null
                }
                .onFailure {
                    connected = false
                    message = "Unreachable: ${it.message}"
                }
            api.getConfig(baseUrl)
                .onSuccess { config = it }
            busy = false
        }
    }

    private suspend fun refreshStatusOnly() {
        api.getStatus(baseUrl)
            .onSuccess {
                val wasDisconnected = !connected
                status = it
                connected = true
                if (wasDisconnected) {
                    api.getConfig(baseUrl).onSuccess { cfg -> config = cfg }
                }
            }
            .onFailure {
                connected = false
            }
    }

    fun setLightMode(mode: Int) {
        viewModelScope.launch {
            api.setLightMode(baseUrl, mode)
                .onSuccess { refreshStatusOnly() }
                .onFailure { message = "Control failed: ${it.message}" }
        }
    }

    fun setFlashlight(on: Boolean? = null, level: Int? = null) {
        viewModelScope.launch {
            api.setFlashlight(baseUrl, on, level)
                .onSuccess { refreshStatusOnly() }
                .onFailure { message = "Flashlight failed: ${it.message}" }
        }
    }

    fun setManualRgb(r: Int, g: Int, b: Int, torchOn: Boolean? = null) {
        viewModelScope.launch {
            api.setManualRgb(baseUrl, r, g, b, torchOn)
                .onSuccess { refreshStatusOnly() }
                .onFailure { message = "RGB failed: ${it.message}" }
        }
    }

    fun setGlow(
        on: Boolean? = null,
        level: Int? = null,
        r: Int? = null,
        g: Int? = null,
        b: Int? = null
    ) {
        viewModelScope.launch {
            api.setGlow(baseUrl, on, level, r, g, b)
                .onSuccess { refreshStatusOnly() }
                .onFailure { message = "Ambient failed: ${it.message}" }
        }
    }

    fun updateLocalConfig(newCfg: PilotLightConfig) {
        config = newCfg
    }

    fun saveConfig() {
        viewModelScope.launch {
            busy = true
            api.updateConfig(baseUrl, config)
                .onSuccess {
                    config = it
                    message = "Automation rules saved to NVS"
                }
                .onFailure {
                    message = "Save failed: ${it.message}"
                }
            busy = false
        }
    }

    fun saveWifi(ssid: String, pass: String) {
        viewModelScope.launch {
            busy = true
            api.saveWifi(baseUrl, ssid, pass)
                .onSuccess { message = "Wi-Fi saved; device rebooting..." }
                .onFailure { message = "Wi-Fi save failed: ${it.message}" }
            busy = false
        }
    }

    fun switchRadioMode(mode: String) {
        viewModelScope.launch {
            busy = true
            api.switchRadioMode(baseUrl, mode)
                .onSuccess { message = "Switched to $mode mode; rebooting..." }
                .onFailure { message = "Mode switch failed: ${it.message}" }
            busy = false
        }
    }

    fun rebootToRecovery() {
        viewModelScope.launch {
            busy = true
            api.rebootToRecovery(baseUrl)
                .onSuccess { message = "Rebooting into factory recovery loader..." }
                .onFailure { message = "Recovery failed: ${it.message}" }
            busy = false
        }
    }

    fun clearMessage() {
        message = null
    }

    fun startBleScan() {
        if (!ble.isBluetoothReady()) {
            message = "Please enable Bluetooth"
            return
        }
        bleDevices.clear()
        bleScanning = true
        ble.startScan { item ->
            viewModelScope.launch {
                if (bleDevices.none { it.address == item.address }) {
                    bleDevices.add(item)
                }
            }
        }
    }

    fun stopBleScan() {
        ble.stopScan()
        bleScanning = false
    }

    fun connectBle(item: BleDeviceItem) {
        stopBleScan()
        viewModelScope.launch {
            bleBusy = true
            val st = ble.connect(
                device = item.device,
                onNotify = { notifySt ->
                    viewModelScope.launch {
                        bleStatus = notifySt
                        if (notifySt.err.isNotBlank()) {
                            message = notifySt.err
                        } else if (notifySt.rebooting) {
                            message = "Device switching to ${notifySt.radio} mode..."
                            disconnectBle()
                        } else if (notifySt.wifiConnected && notifySt.ip.isNotBlank()) {
                            message = "Wi-Fi connected (${notifySt.ip})"
                            connectTo("http://${notifySt.ip}")
                        }
                    }
                },
                onDisconnected = {
                    viewModelScope.launch {
                        bleConnectedDevice = null
                        bleStatus = null
                    }
                }
            )
            if (st != null) {
                bleConnectedDevice = item
                bleStatus = st
                if (st.radio == "wifi") {
                    scanWifiOverBle()
                }
            } else {
                message = "BLE connection failed"
            }
            bleBusy = false
        }
    }

    fun scanWifiOverBle() {
        viewModelScope.launch {
            bleBusy = true
            val aps = ble.scanWifi()
            bleWifiList.clear()
            bleWifiList.addAll(aps.sortedByDescending { it.rssi })
            bleBusy = false
        }
    }

    fun provisionWifiOverBle(ssid: String, pass: String) {
        viewModelScope.launch {
            bleBusy = true
            val ok = ble.provisionWifi(ssid, pass)
            if (ok) {
                message = "Sending Wi-Fi credentials to ${bleConnectedDevice?.name ?: "device"}..."
            } else {
                message = "BLE Wi-Fi write failed"
            }
            bleBusy = false
        }
    }

    fun switchRadioModeOverBle(mode: String) {
        viewModelScope.launch {
            bleBusy = true
            val ok = ble.switchRadioMode(mode)
            if (ok) {
                message = "Switching device to $mode mode..."
            } else {
                message = "BLE mode switch failed"
            }
            bleBusy = false
        }
    }

    fun disconnectBle() {
        ble.disconnect()
        bleConnectedDevice = null
        bleStatus = null
        bleWifiList.clear()
    }

    override fun onCleared() {
        mdns.stop()
        ble.stopScan()
        ble.disconnect()
        super.onCleared()
    }
}
