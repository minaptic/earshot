import SwiftUI

struct ContentView: View {
    @StateObject private var earVm = EarShotViewModel()
    @State private var selectedTab = 0
    @State private var applianceName = ""
    @State private var selectedSlot = 0

    var body: some View {
        TabView(selection: $selectedTab) {
            NavigationView {
                List {
                    Section("EarShot Node") {
                        Text(earVm.connected ? "Connected (\(earVm.status.radioMode.uppercased()))" : "Disconnected")
                        Text("Mic: \(earVm.status.micReady ? "Ready" : "Simulated")")
                        Text("Peak: \(earVm.status.lastFreqHz) Hz • SNR: \(String(format: "%.1f", earVm.status.lastSnrDb)) dB")
                        Text("Doorbell: \(earVm.status.doorbell ? "RINGING" : "\(earVm.status.doorbellCount)") • Water: \(earVm.status.waterRunning ? "RUNNING" : "Quiet") • Bark: \(earVm.status.barkAlert ? "ACTIVE" : "\(earVm.status.barkCount)")")
                        if earVm.status.smokeAlarm || earVm.status.coAlarm || earVm.status.glassBreak || earVm.status.waterRunning {
                            Button("Clear Active Alert", role: .destructive) {
                                Task { await earVm.clearAlarms() }
                            }
                        }
                    }

                    Section("Learn Appliance Beep") {
                        TextField("Appliance Name (e.g., Dryer)", text: $applianceName)
                        if earVm.status.learning {
                            Button("Cancel Learning") { Task { await earVm.cancelLearn() } }
                        } else {
                            Button("Listen & Learn (Slot \(selectedSlot + 1))") {
                                Task { await earVm.startLearn(slot: selectedSlot, name: applianceName) }
                            }
                        }
                    }

                    Section("Learned Slots") {
                        ForEach(earVm.status.slots) { s in
                            HStack {
                                VStack(alignment: .leading) {
                                    Text("\(s.name)\(s.active ? " • RINGING" : "")").bold()
                                    Text(s.enabled ? "\(s.targetHz) Hz • \(max(1, s.noteCount ?? 1)) note(s) • \(s.triggerCount) hits" : "Empty Slot")
                                        .font(.caption)
                                        .foregroundColor(.secondary)
                                }
                                Spacer()
                                if s.enabled {
                                    Button("Clear") { Task { await earVm.deleteSlot(s.slot) } }
                                }
                            }
                            .contentShape(Rectangle())
                            .onTapGesture { selectedSlot = s.slot }
                        }
                    }
                }
                .navigationTitle("EarShot")
                .task { await earVm.refresh() }
            }
            .tabItem { Label("EarShot", systemImage: "waveform") }
            .tag(0)

            NavigationView {
                VStack(spacing: 12) {
                    Text("PilotLight Companion")
                        .font(.headline)
                    Text("Switch to PilotLightViewModel controls when paired to _pilotlight._tcp.")
                        .font(.caption)
                        .foregroundColor(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding()
                .navigationTitle("PilotLight")
            }
            .tabItem { Label("PilotLight", systemImage: "lightbulb") }
            .tag(1)
        }
    }
}
