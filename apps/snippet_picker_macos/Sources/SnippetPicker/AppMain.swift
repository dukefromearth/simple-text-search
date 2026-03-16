import SwiftUI

@main
struct SnippetPickerApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    init() {
        runSmokeTestIfRequested()
    }

    var body: some Scene {
        WindowGroup("Snippet Picker") {
            ContentView()
        }
        .windowResizability(.contentSize)
        .defaultSize(width: 760, height: 78)
    }
}
