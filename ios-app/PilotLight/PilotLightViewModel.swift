import Foundation

@MainActor
final class PilotLightViewModel: ObservableObject {
    @Published var baseUrl: String
    @Published var discoveredDevices: [DiscoveredDevice] = []
    @Published var status: PilotLightStatus?
    @Published var config = PilotLightConfig()
    @Published var connected = false
    @Published var busy = false
    @Published var message: String?

    @Published var bleDevices: [BleDeviceItem] = []
    @Published var bleWifiList: [WifiApItem] = []
    @Published var bleScanning = false
    @Published var bleConnectedDevice: BleDeviceItem?
    @Published var bleStatus: BleDeviceStatus?
    @Published var bleBusy = false

    private let api = PilotLightApiClient()
    private let mdns = MdnsDiscovery()
    private let ble = BleProvisioner()
    private var pollTask: Task<Void, Never>?

    init() {
        self.baseUrl = UserDefaults.standard.string(forKey: "pilotlight_base_url") ?? "http://192.168.4.1"
        startDiscovery()
        startPolling()
    }

    deinit {
        pollTask?.cancel()
        mdns.stop()
        Task { @MainActor [ble] in
            ble.stopScan()
            ble.disconnect()
        }
    }

    func startDiscovery() {
        mdns.start { [weak self] dev in
            guard let self else { return }
            if !self.discoveredDevices.contains(where: { $0.host == dev.host && $0.port == dev.port }) {
                self.discoveredDevices.append(dev)
            }
        }
    }

    private func startPolling() {
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshStatusOnly()
                try? await Task.sleep(nanoseconds: 3_000_000_000)
            }
        }
    }

    func connectTo(_ raw: String) {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalized = (trimmed.hasPrefix("http://") || trimmed.hasPrefix("https://"))
            ? trimmed.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            : "http://\(trimmed.trimmingCharacters(in: CharacterSet(charactersIn: "/")))"
        baseUrl = normalized
        UserDefaults.standard.set(normalized, forKey: "pilotlight_base_url")
        refreshAll()
    }

    func refreshAll() {
        Task {
            busy = true
            do {
                status = try await api.getStatus(baseUrl: baseUrl)
                connected = true
                message = nil
            } catch {
                connected = false
                message = "Unreachable: \(error.localizedDescription)"
            }
            if let cfg = try? await api.getConfig(baseUrl: baseUrl) {
                config = cfg
            }
            busy = false
        }
    }

    private func refreshStatusOnly() async {
        do {
            let st = try await api.getStatus(baseUrl: baseUrl)
            let wasDisconnected = !connected
            status = st
            connected = true
            if wasDisconnected, let cfg = try? await api.getConfig(baseUrl: baseUrl) {
                config = cfg
            }
        } catch {
            connected = false
        }
    }

    func setLightMode(_ mode: Int) {
        Task {
            do {
                try await api.setLightMode(baseUrl: baseUrl, mode: mode)
                await refreshStatusOnly()
            } catch {
                message = "Control failed: \(error.localizedDescription)"
            }
        }
    }

    func setFlashlight(on: Bool? = nil, level: Int? = nil) {
        Task {
            do {
                try await api.setFlashlight(baseUrl: baseUrl, on: on, level: level)
                await refreshStatusOnly()
            } catch {
                message = "Flashlight failed: \(error.localizedDescription)"
            }
        }
    }

    func setManualRgb(r: Int, g: Int, b: Int, torchOn: Bool? = nil) {
        Task {
            do {
                try await api.setManualRgb(baseUrl: baseUrl, r: r, g: g, b: b, torchOn: torchOn)
                await refreshStatusOnly()
            } catch {
                message = "RGB failed: \(error.localizedDescription)"
            }
        }
    }

    func setGlow(
        on: Bool? = nil,
        level: Int? = nil,
        r: Int? = nil,
        g: Int? = nil,
        b: Int? = nil
    ) {
        Task {
            do {
                try await api.setGlow(baseUrl: baseUrl, on: on, level: level, r: r, g: g, b: b)
                await refreshStatusOnly()
            } catch {
                message = "Ambient failed: \(error.localizedDescription)"
            }
        }
    }

    func saveConfig() {
        Task {
            busy = true
            do {
                config = try await api.updateConfig(baseUrl: baseUrl, cfg: config)
                message = "Automation rules saved to NVS"
            } catch {
                message = "Save failed: \(error.localizedDescription)"
            }
            busy = false
        }
    }

    func saveWifi(ssid: String, password: String) {
        Task {
            busy = true
            do {
                try await api.saveWifi(baseUrl: baseUrl, ssid: ssid, password: password)
                message = "Wi-Fi saved; device rebooting..."
            } catch {
                message = "Wi-Fi save failed: \(error.localizedDescription)"
            }
            busy = false
        }
    }

    func switchRadioMode(_ mode: String) {
        Task {
            busy = true
            do {
                try await api.switchRadioMode(baseUrl: baseUrl, mode: mode)
                message = "Switched to \(mode) mode; rebooting..."
            } catch {
                message = "Mode switch failed: \(error.localizedDescription)"
            }
            busy = false
        }
    }

    func rebootToRecovery() {
        Task {
            busy = true
            do {
                try await api.rebootToRecovery(baseUrl: baseUrl)
                message = "Rebooting into factory recovery loader..."
            } catch {
                message = "Recovery failed: \(error.localizedDescription)"
            }
            busy = false
        }
    }

    func startBleScan() {
        if !ble.isBluetoothReady {
            message = "Please enable Bluetooth"
            return
        }
        bleDevices.removeAll()
        bleScanning = true
        ble.startScan { [weak self] item in
            guard let self else { return }
            if !self.bleDevices.contains(where: { $0.id == item.id }) {
                self.bleDevices.append(item)
            }
        }
    }

    func stopBleScan() {
        ble.stopScan()
        bleScanning = false
    }

    func connectBle(_ item: BleDeviceItem) {
        stopBleScan()
        Task {
            bleBusy = true
            let st = await ble.connect(
                deviceId: item.id,
                onNotify: { [weak self] notifySt in
                    guard let self else { return }
                    self.bleStatus = notifySt
                    if !notifySt.err.isEmpty {
                        self.message = notifySt.err
                    } else if notifySt.rebooting {
                        self.message = "Device switching to \(notifySt.radio) mode..."
                        self.disconnectBle()
                    } else if notifySt.wifiConnected && !notifySt.ip.isEmpty {
                        self.message = "Wi-Fi connected (\(notifySt.ip))"
                        self.connectTo("http://\(notifySt.ip)")
                    }
                },
                onDisconnected: { [weak self] in
                    self?.bleConnectedDevice = nil
                    self?.bleStatus = nil
                }
            )
            if let st {
                bleConnectedDevice = item
                bleStatus = st
                if st.radio == "wifi" {
                    await scanWifiOverBleInternal()
                }
            } else {
                message = "BLE connection failed"
            }
            bleBusy = false
        }
    }

    func scanWifiOverBle() {
        Task {
            bleBusy = true
            await scanWifiOverBleInternal()
            bleBusy = false
        }
    }

    private func scanWifiOverBleInternal() async {
        let aps = await ble.scanWifi()
        bleWifiList = aps.sorted { $0.rssi > $1.rssi }
    }

    func provisionWifiOverBle(ssid: String, pass: String) {
        Task {
            bleBusy = true
            let ok = await ble.provisionWifi(ssid: ssid, pass: pass)
            if ok {
                message = "Sending Wi-Fi credentials to \(bleConnectedDevice?.name ?? "device")..."
            } else {
                message = "BLE Wi-Fi write failed"
            }
            bleBusy = false
        }
    }

    func switchRadioModeOverBle(_ mode: String) {
        Task {
            bleBusy = true
            let ok = await ble.switchRadioMode(mode)
            if ok {
                message = "Switching device to \(mode) mode..."
            } else {
                message = "BLE mode switch failed"
            }
            bleBusy = false
        }
    }

    func disconnectBle() {
        ble.disconnect()
        bleConnectedDevice = nil
        bleStatus = nil
        bleWifiList.removeAll()
    }
}
