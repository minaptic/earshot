import SwiftUI

struct ContentView: View {
    @StateObject private var vm = EarShotViewModel()
    @State private var applianceName = ""
    @State private var selectedSlot = 0

    var body: some View {
        NavigationView {
            List {
                Section("EarShot Node") {
                    Text(vm.connected ? "Connected (\(vm.status.radioMode.uppercased()))" : "Disconnected")
                    Text("Mic: \(vm.status.micReady ? "Ready" : "Simulated")")
                    Text("Peak: \(vm.status.lastFreqHz) Hz • SNR: \(String(format: "%.1f", vm.status.lastSnrDb)) dB")
                    Text("Doorbell: \(vm.status.doorbell ? "RINGING" : "\(vm.status.doorbellCount)") • Water: \(vm.status.waterRunning ? "RUNNING" : "Quiet") • Bark: \(vm.status.barkAlert ? "ACTIVE" : "\(vm.status.barkCount)")")
                    if vm.status.smokeAlarm || vm.status.coAlarm || vm.status.glassBreak || vm.status.waterRunning {
                        Button("Clear Active Alert", role: .destructive) {
                            Task { await vm.clearAlarms() }
                        }
                    }
                }

                Section("Learn Appliance Beep") {
                    TextField("Appliance Name (e.g., Dryer)", text: $applianceName)
                    if vm.status.learning {
                        Button("Cancel Learning") { Task { await vm.cancelLearn() } }
                    } else {
                        Button("Listen & Learn (Slot \(selectedSlot + 1))") {
                            Task { await vm.startLearn(slot: selectedSlot, name: applianceName) }
                        }
                    }
                }

                Section("Learned Slots") {
                    ForEach(vm.status.slots) { s in
                        HStack {
                            VStack(alignment: .leading) {
                                Text("\(s.name)\(s.active ? " • RINGING" : "")").bold()
                                Text(s.enabled ? "\(s.targetHz) Hz • \(s.triggerCount) hits" : "Empty Slot")
                                    .font(.caption)
                                    .foregroundColor(.secondary)
                            }
                            Spacer()
                            if s.enabled {
                                Button("Clear") { Task { await vm.deleteSlot(s.slot) } }
                            }
                        }
                        .contentShape(Rectangle())
                        .onTapGesture { selectedSlot = s.slot }
                    }
                }
            }
            .navigationTitle("EarShot")
            .task { await vm.refresh() }
        }
    }
}
