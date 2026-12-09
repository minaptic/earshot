import SwiftUI

@main
struct PilotLightApp: App {
    @StateObject private var vm = PilotLightViewModel()

    var body: some Scene {
        WindowGroup {
            ContentView(vm: vm)
                .preferredColorScheme(.dark)
        }
    }
}
