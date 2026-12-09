import CoreBluetooth
import Foundation

@MainActor
final class BleProvisioner: NSObject {
    static let uuidSvc = CBUUID(string: "4fafc201-1fb5-459e-8fcc-c5c9c331914b")
    static let uuidChrStatus = CBUUID(string: "beb5483e-36e1-4688-b7f5-ea07361b26a8")
    static let uuidChrScan = CBUUID(string: "beb5483e-36e1-4688-b7f5-ea07361b26a9")
    static let uuidChrWifi = CBUUID(string: "beb5483e-36e1-4688-b7f5-ea07361b26aa")
    static let uuidChrMode = CBUUID(string: "beb5483e-36e1-4688-b7f5-ea07361b26ab")

    private var central: CBCentralManager!
    private var discoveredPeripherals: [UUID: CBPeripheral] = [:]
    private var connectedPeripheral: CBPeripheral?
    private var statusChr: CBCharacteristic?
    private var scanChr: CBCharacteristic?
    private var wifiChr: CBCharacteristic?
    private var modeChr: CBCharacteristic?

    private var onFoundCallback: ((BleDeviceItem) -> Void)?
    private var onStatusNotifyCallback: ((BleDeviceStatus) -> Void)?
    private var onDisconnectedCallback: (() -> Void)?

    private var pendingScanAfterPowerOn = false
    private var connectContinuation: CheckedContinuation<Bool, Never>?
    private var readContinuations: [CBUUID: CheckedContinuation<Data?, Never>] = [:]
    private var writeContinuations: [CBUUID: CheckedContinuation<Bool, Never>] = [:]

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
    }

    var isBluetoothReady: Bool {
        central.state == .poweredOn
    }

    func startScan(onFound: @escaping (BleDeviceItem) -> Void) {
        stopScan()
        discoveredPeripherals.removeAll()
        onFoundCallback = onFound
        if central.state == .poweredOn {
            central.scanForPeripherals(withServices: [Self.uuidSvc], options: [
                CBCentralManagerScanOptionAllowDuplicatesKey: false
            ])
        } else {
            pendingScanAfterPowerOn = true
        }
    }

    func stopScan() {
        pendingScanAfterPowerOn = false
        if central.state == .poweredOn {
            central.stopScan()
        }
    }

    func connect(
        deviceId: UUID,
        onNotify: @escaping (BleDeviceStatus) -> Void,
        onDisconnected: @escaping () -> Void
    ) async -> BleDeviceStatus? {
        disconnect()
        guard let peripheral = discoveredPeripherals[deviceId] else {
            return nil
        }
        onStatusNotifyCallback = onNotify
        onDisconnectedCallback = onDisconnected
        connectedPeripheral = peripheral
        peripheral.delegate = self

        let ok = await withTimeout(seconds: 10) { [weak self] in
            await withCheckedContinuation { cont in
                self?.connectContinuation = cont
                self?.central.connect(peripheral, options: nil)
            }
        }

        guard ok == true else {
            disconnect()
            return nil
        }
        return await readStatus()
    }

    func readStatus() async -> BleDeviceStatus? {
        guard let chr = statusChr else { return nil }
        guard let data = await readCharacteristic(chr, timeoutSeconds: 5) else { return nil }
        return parseStatus(data)
    }

    func scanWifi() async -> [WifiApItem] {
        guard let chr = scanChr else { return [] }
        guard let data = await readCharacteristic(chr, timeoutSeconds: 12) else { return [] }
        guard let items = try? JSONDecoder().decode([WifiApItem].self, from: data) else {
            return []
        }
        return items.filter { !$0.ssid.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    func provisionWifi(ssid: String, pass: String) async -> Bool {
        guard let chr = wifiChr else { return false }
        let payload: [String: String] = ["ssid": ssid, "pass": pass]
        guard let data = try? JSONSerialization.data(withJSONObject: payload) else { return false }
        return await writeCharacteristic(chr, data: data)
    }

    func switchRadioMode(_ mode: String) async -> Bool {
        guard let chr = modeChr else { return false }
        return await writeCharacteristic(chr, data: Data(mode.utf8))
    }

    func disconnect() {
        if let p = connectedPeripheral {
            central.cancelPeripheralConnection(p)
        }
        connectedPeripheral = nil
        statusChr = nil
        scanChr = nil
        wifiChr = nil
        modeChr = nil
        if let cont = connectContinuation {
            connectContinuation = nil
            cont.resume(returning: false)
        }
        for (_, cont) in readContinuations {
            cont.resume(returning: nil)
        }
        readContinuations.removeAll()
        for (_, cont) in writeContinuations {
            cont.resume(returning: false)
        }
        writeContinuations.removeAll()
    }

    private func readCharacteristic(_ chr: CBCharacteristic, timeoutSeconds: Double) async -> Data? {
        guard let p = connectedPeripheral else { return nil }
        return await withTimeout(seconds: timeoutSeconds) { [weak self] in
            await withCheckedContinuation { cont in
                self?.readContinuations[chr.uuid] = cont
                p.readValue(for: chr)
            }
        } ?? nil
    }

    private func writeCharacteristic(_ chr: CBCharacteristic, data: Data) async -> Bool {
        guard let p = connectedPeripheral else { return false }
        let result = await withTimeout(seconds: 5) { [weak self] in
            await withCheckedContinuation { cont in
                self?.writeContinuations[chr.uuid] = cont
                p.writeValue(data, for: chr, type: .withResponse)
            }
        }
        return result == true
    }

    private func parseStatus(_ data: Data) -> BleDeviceStatus? {
        try? JSONDecoder().decode(BleDeviceStatus.self, from: data)
    }

    private func withTimeout<T>(seconds: Double, operation: @escaping () async -> T) async -> T? {
        await withTaskGroup(of: T?.self) { group in
            group.addTask {
                await operation()
            }
            group.addTask {
                try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
                return nil
            }
            let first = await group.next() ?? nil
            group.cancelAll()
            return first
        }
    }
}

extension BleProvisioner: CBCentralManagerDelegate {
    nonisolated func centralManagerDidUpdateState(_ central: CBCentralManager) {
        Task { @MainActor in
            if central.state == .poweredOn && pendingScanAfterPowerOn {
                pendingScanAfterPowerOn = false
                central.scanForPeripherals(withServices: [Self.uuidSvc], options: [
                    CBCentralManagerScanOptionAllowDuplicatesKey: false
                ])
            }
        }
    }

    nonisolated func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        let advName = advertisementData[CBAdvertisementDataLocalNameKey] as? String
        let name = advName ?? peripheral.name ?? ""
        guard name.hasPrefix("EarShot-") || name.hasPrefix("PilotLight-") else { return }
        let item = BleDeviceItem(id: peripheral.identifier, name: name, rssi: RSSI.intValue)
        Task { @MainActor in
            discoveredPeripherals[peripheral.identifier] = peripheral
            onFoundCallback?(item)
        }
    }

    nonisolated func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        Task { @MainActor in
            peripheral.discoverServices([Self.uuidSvc])
        }
    }

    nonisolated func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        Task { @MainActor in
            if let cont = connectContinuation {
                connectContinuation = nil
                cont.resume(returning: false)
            }
        }
    }

    nonisolated func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        Task { @MainActor in
            if let cont = connectContinuation {
                connectContinuation = nil
                cont.resume(returning: false)
            }
            connectedPeripheral = nil
            statusChr = nil
            scanChr = nil
            wifiChr = nil
            modeChr = nil
            onDisconnectedCallback?()
        }
    }
}

extension BleProvisioner: CBPeripheralDelegate {
    nonisolated func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        Task { @MainActor in
            guard error == nil, let svc = peripheral.services?.first(where: { $0.uuid == Self.uuidSvc }) else {
                if let cont = connectContinuation {
                    connectContinuation = nil
                    cont.resume(returning: false)
                }
                return
            }
            peripheral.discoverCharacteristics([
                Self.uuidChrStatus,
                Self.uuidChrScan,
                Self.uuidChrWifi,
                Self.uuidChrMode
            ], for: svc)
        }
    }

    nonisolated func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        Task { @MainActor in
            guard error == nil, let chars = service.characteristics else {
                if let cont = connectContinuation {
                    connectContinuation = nil
                    cont.resume(returning: false)
                }
                return
            }
            for chr in chars {
                switch chr.uuid {
                case Self.uuidChrStatus: statusChr = chr
                case Self.uuidChrScan: scanChr = chr
                case Self.uuidChrWifi: wifiChr = chr
                case Self.uuidChrMode: modeChr = chr
                default: break
                }
            }
            if let statusChr {
                peripheral.setNotifyValue(true, for: statusChr)
            } else if let cont = connectContinuation {
                connectContinuation = nil
                cont.resume(returning: true)
            }
        }
    }

    nonisolated func peripheral(_ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic, error: Error?) {
        Task { @MainActor in
            if characteristic.uuid == Self.uuidChrStatus, let cont = connectContinuation {
                connectContinuation = nil
                cont.resume(returning: error == nil)
            }
        }
    }

    nonisolated func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        let data = error == nil ? characteristic.value : nil
        Task { @MainActor in
            if let cont = readContinuations.removeValue(forKey: characteristic.uuid) {
                cont.resume(returning: data)
            } else if characteristic.uuid == Self.uuidChrStatus, let data, let st = parseStatus(data) {
                onStatusNotifyCallback?(st)
            }
        }
    }

    nonisolated func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        let ok = error == nil
        Task { @MainActor in
            if let cont = writeContinuations.removeValue(forKey: characteristic.uuid) {
                cont.resume(returning: ok)
            }
        }
    }
}
