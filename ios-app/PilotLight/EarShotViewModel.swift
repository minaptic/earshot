import SwiftUI

@MainActor
final class EarShotViewModel: ObservableObject {
    @Published var status = EarShotStatus()
    @Published var baseUrl = "http://192.168.4.1"
    @Published var connected = false
    @Published var errorMsg: String?

    private let api = EarShotApiClient()

    func refresh() async {
        do {
            status = try await api.getStatus(baseUrl: baseUrl)
            connected = true
            errorMsg = nil
        } catch {
            connected = false
            errorMsg = error.localizedDescription
        }
    }

    func startLearn(slot: Int, name: String) async {
        try? await api.startLearn(baseUrl: baseUrl, slot: slot, name: name)
        await refresh()
    }

    func cancelLearn() async {
        try? await api.cancelLearn(baseUrl: baseUrl)
        await refresh()
    }

    func deleteSlot(_ slot: Int) async {
        try? await api.deleteSlot(baseUrl: baseUrl, slot: slot)
        await refresh()
    }

    func clearAlarms() async {
        try? await api.clearAlarms(baseUrl: baseUrl)
        await refresh()
    }

    func setSensitivity(_ val: Int) async {
        try? await api.setSensitivity(baseUrl: baseUrl, sensitivity: val)
        await refresh()
    }
}
