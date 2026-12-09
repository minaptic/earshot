package com.pilotlight.app

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.pilotlight.app.data.BleDeviceItem
import com.pilotlight.app.data.BleDeviceStatus
import com.pilotlight.app.data.BleProvisioner
import com.pilotlight.app.data.DiscoveredDevice
import com.pilotlight.app.data.EarShotApiClient
import com.pilotlight.app.data.EarShotStatus
import com.pilotlight.app.data.MdnsDiscovery
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class EarShotUiState(
    val discoveredDevices: List<DiscoveredDevice> = emptyList(),
    val selectedBaseUrl: String = "http://192.168.4.1",
    val status: EarShotStatus = EarShotStatus(),
    val connected: Boolean = false,
    val busy: Boolean = false,
    val error: String? = null,
    val bleDevices: List<BleDeviceItem> = emptyList(),
    val bleConnectedName: String? = null,
    val bleStatus: BleDeviceStatus? = null
)

class EarShotViewModel(app: Application) : AndroidViewModel(app) {
    private val api = EarShotApiClient()
    private val mdns = MdnsDiscovery(app)
    private val ble = BleProvisioner(app)

    private val _ui = MutableStateFlow(EarShotUiState())
    val ui: StateFlow<EarShotUiState> = _ui.asStateFlow()

    init {
        mdns.start { dev ->
            _ui.update { s ->
                val updated = (s.discoveredDevices.filterNot { it.host == dev.host } + dev)
                val url = if (!s.connected && s.selectedBaseUrl == "http://192.168.4.1") dev.baseUrl else s.selectedBaseUrl
                s.copy(discoveredDevices = updated, selectedBaseUrl = url)
            }
        }
        viewModelScope.launch {
            while (true) {
                refresh()
                delay(2000)
            }
        }
    }

    fun selectUrl(url: String) {
        _ui.update { it.copy(selectedBaseUrl = url) }
        refresh()
    }

    fun refresh() = viewModelScope.launch {
        val url = _ui.value.selectedBaseUrl
        api.getStatus(url).fold(
            onSuccess = { st -> _ui.update { it.copy(status = st, connected = true, error = null) } },
            onFailure = { e -> _ui.update { it.copy(connected = false, error = e.message) } }
        )
    }

    fun startLearn(slot: Int, name: String) = runAction { api.startLearn(it, slot, name) }
    fun cancelLearn() = runAction { api.cancelLearn(it) }
    fun deleteSlot(slot: Int) = runAction { api.deleteSlot(it, slot) }
    fun clearAlarms() = runAction { api.clearAlarms(it) }
    fun setSensitivity(sens: Int) = runAction { api.setSensitivity(it, sens) }
    fun simulate(kind: String, slot: Int = 0) = runAction { api.simulateEvent(it, kind, slot) }

    fun scanBle() {
        ble.startScan { dev ->
            _ui.update { s ->
                val list = s.bleDevices.filterNot { it.address == dev.address } + dev
                s.copy(bleDevices = list)
            }
        }
    }

    private fun runAction(block: suspend (String) -> Result<Unit>) = viewModelScope.launch {
        _ui.update { it.copy(busy = true) }
        val res = block(_ui.value.selectedBaseUrl)
        _ui.update { it.copy(busy = false, error = res.exceptionOrNull()?.message) }
        refresh()
    }

    override fun onCleared() {
        mdns.stop()
        ble.stopScan()
        super.onCleared()
    }
}
