package com.pilotlight.app.data

import android.annotation.SuppressLint
import android.bluetooth.*
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

data class BleDeviceItem(
    val name: String,
    val address: String,
    val rssi: Int,
    val device: BluetoothDevice
)

data class BleDeviceStatus(
    val radio: String = "wifi",
    val wifiConnected: Boolean = false,
    val ssid: String = "",
    val ip: String = "",
    val mdns: String = "",
    val err: String = "",
    val rebooting: Boolean = false
)

data class WifiApItem(
    val ssid: String,
    val rssi: Int
)

@SuppressLint("MissingPermission")
class BleProvisioner(private val context: Context) {

    companion object {
        val UUID_SVC: UUID = UUID.fromString("4fafc201-1fb5-459e-8fcc-c5c9c331914b")
        val UUID_CHR_STATUS: UUID = UUID.fromString("beb5483e-36e1-4688-b7f5-ea07361b26a8")
        val UUID_CHR_SCAN: UUID = UUID.fromString("beb5483e-36e1-4688-b7f5-ea07361b26a9")
        val UUID_CHR_WIFI: UUID = UUID.fromString("beb5483e-36e1-4688-b7f5-ea07361b26aa")
        val UUID_CHR_MODE: UUID = UUID.fromString("beb5483e-36e1-4688-b7f5-ea07361b26ab")
        val UUID_CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }

    private val btManager = context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
    private val adapter: BluetoothAdapter? get() = btManager.adapter

    private var scanCallback: ScanCallback? = null
    private var gatt: BluetoothGatt? = null
    private var statusChr: BluetoothGattCharacteristic? = null
    private var scanChr: BluetoothGattCharacteristic? = null
    private var wifiChr: BluetoothGattCharacteristic? = null
    private var modeChr: BluetoothGattCharacteristic? = null

    private var connectDeferred: CompletableDeferred<Boolean>? = null
    private var readDeferred: CompletableDeferred<ByteArray?>? = null
    private var writeDeferred: CompletableDeferred<Boolean>? = null
    private var onStatusNotify: ((BleDeviceStatus) -> Unit)? = null

    fun isBluetoothReady(): Boolean = adapter?.isEnabled == true

    fun startScan(onFound: (BleDeviceItem) -> Unit) {
        stopScan()
        val scanner = adapter?.bluetoothLeScanner ?: return
        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val dev = result.device ?: return
                val name = result.scanRecord?.deviceName ?: dev.name ?: return
                if (!name.startsWith("EarShot-") && !name.startsWith("PilotLight-")) return
                onFound(BleDeviceItem(name = name, address = dev.address, rssi = result.rssi, device = dev))
            }
        }
        scanCallback = cb
        val filter = ScanFilter.Builder().setServiceUuid(ParcelUuid(UUID_SVC)).build()
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        runCatching { scanner.startScan(listOf(filter), settings, cb) }
    }

    fun stopScan() {
        val cb = scanCallback ?: return
        runCatching { adapter?.bluetoothLeScanner?.stopScan(cb) }
        scanCallback = null
    }

    suspend fun connect(
        device: BluetoothDevice,
        onNotify: (BleDeviceStatus) -> Unit,
        onDisconnected: () -> Unit
    ): BleDeviceStatus? = withContext(Dispatchers.Main) {
        disconnect()
        onStatusNotify = onNotify
        val deferred = CompletableDeferred<Boolean>()
        connectDeferred = deferred

        val cb = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    g.requestMtu(256)
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    if (!deferred.isCompleted) deferred.complete(false)
                    onDisconnected()
                }
            }

            override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
                g.discoverServices()
            }

            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
                val svc = g.getService(UUID_SVC)
                if (svc == null) {
                    deferred.complete(false)
                    return
                }
                statusChr = svc.getCharacteristic(UUID_CHR_STATUS)
                scanChr = svc.getCharacteristic(UUID_CHR_SCAN)
                wifiChr = svc.getCharacteristic(UUID_CHR_WIFI)
                modeChr = svc.getCharacteristic(UUID_CHR_MODE)

                var waitingDescriptor = false
                statusChr?.let { chr ->
                    g.setCharacteristicNotification(chr, true)
                    chr.getDescriptor(UUID_CCCD)?.let { desc ->
                        waitingDescriptor = true
                        if (Build.VERSION.SDK_INT >= 33) {
                            g.writeDescriptor(desc, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
                        } else {
                            @Suppress("DEPRECATION")
                            desc.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                            @Suppress("DEPRECATION")
                            g.writeDescriptor(desc)
                        }
                    }
                }
                if (!waitingDescriptor) {
                    deferred.complete(status == BluetoothGatt.GATT_SUCCESS)
                }
            }

            override fun onDescriptorWrite(
                g: BluetoothGatt,
                descriptor: BluetoothGattDescriptor,
                status: Int
            ) {
                if (!deferred.isCompleted) {
                    deferred.complete(true)
                }
            }

            @Suppress("DEPRECATION")
            override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) {
                readDeferred?.complete(if (status == BluetoothGatt.GATT_SUCCESS) c.value else null)
            }

            override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray, status: Int) {
                readDeferred?.complete(if (status == BluetoothGatt.GATT_SUCCESS) value else null)
            }

            override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) {
                writeDeferred?.complete(status == BluetoothGatt.GATT_SUCCESS)
            }

            @Suppress("DEPRECATION")
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
                if (c.uuid == UUID_CHR_STATUS) {
                    parseStatus(c.value)?.let { onStatusNotify?.invoke(it) }
                }
            }

            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray) {
                if (c.uuid == UUID_CHR_STATUS) {
                    parseStatus(value)?.let { onStatusNotify?.invoke(it) }
                }
            }
        }

        gatt = device.connectGatt(context, false, cb, BluetoothDevice.TRANSPORT_LE)
        val ok = withTimeoutOrNull(10000) { deferred.await() } == true
        if (!ok) {
            disconnect()
            return@withContext null
        }
        readStatus()
    }

    suspend fun readStatus(): BleDeviceStatus? {
        val chr = statusChr ?: return null
        val bytes = readChr(chr) ?: return null
        return parseStatus(bytes)
    }

    suspend fun scanWifi(): List<WifiApItem> {
        val chr = scanChr ?: return emptyList()
        val bytes = readChr(chr, timeoutMs = 12000) ?: return emptyList()
        val text = bytes.toString(Charsets.UTF_8)
        return runCatching {
            val arr = JSONArray(text)
            List(arr.length()) { idx ->
                val o = arr.getJSONObject(idx)
                WifiApItem(ssid = o.optString("s"), rssi = o.optInt("r", -99))
            }.filter { it.ssid.isNotBlank() }
        }.getOrDefault(emptyList())
    }

    suspend fun provisionWifi(ssid: String, pass: String): Boolean {
        val chr = wifiChr ?: return false
        val body = JSONObject().put("ssid", ssid).put("pass", pass).toString()
        return writeChr(chr, body.toByteArray(Charsets.UTF_8))
    }

    suspend fun switchRadioMode(mode: String): Boolean {
        val chr = modeChr ?: return false
        return writeChr(chr, mode.toByteArray(Charsets.UTF_8))
    }

    private suspend fun readChr(chr: BluetoothGattCharacteristic, timeoutMs: Long = 5000): ByteArray? {
        val g = gatt ?: return null
        val d = CompletableDeferred<ByteArray?>()
        readDeferred = d
        if (!g.readCharacteristic(chr)) return null
        return withTimeoutOrNull(timeoutMs) { d.await() }
    }

    private suspend fun writeChr(chr: BluetoothGattCharacteristic, data: ByteArray): Boolean {
        val g = gatt ?: return false
        val d = CompletableDeferred<Boolean>()
        writeDeferred = d
        val ok = if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(chr, data, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) == BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            chr.value = data
            @Suppress("DEPRECATION")
            chr.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
            @Suppress("DEPRECATION")
            g.writeCharacteristic(chr)
        }
        if (!ok) return false
        return withTimeoutOrNull(5000) { d.await() } == true
    }

    private fun parseStatus(bytes: ByteArray?): BleDeviceStatus? {
        if (bytes == null) return null
        val text = bytes.toString(Charsets.UTF_8)
        return runCatching {
            val j = JSONObject(text)
            BleDeviceStatus(
                radio = j.optString("radio", "wifi"),
                wifiConnected = j.optBoolean("wifi", false),
                ssid = j.optString("ssid", ""),
                ip = j.optString("ip", ""),
                mdns = j.optString("mdns", ""),
                err = j.optString("err", ""),
                rebooting = j.optBoolean("rebooting", false)
            )
        }.getOrNull()
    }

    fun disconnect() {
        runCatching {
            gatt?.disconnect()
            gatt?.close()
        }
        gatt = null
        statusChr = null
        scanChr = null
        wifiChr = null
        modeChr = null
    }
}
