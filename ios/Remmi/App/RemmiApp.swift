import SwiftUI

@main
struct RemmiApp: App {
    @StateObject private var state = AppState()

    init() {
        RemmiFonts.register()
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(state)
                // The design has a single light appearance.
                .preferredColorScheme(.light)
        }
    }
}
