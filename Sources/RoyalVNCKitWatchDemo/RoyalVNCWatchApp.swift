#if os(watchOS)
import SwiftUI

@main
struct RoyalVNCWatchApp: App {
    var body: some Scene {
        WindowGroup {
#if DEBUG && targetEnvironment(simulator)
            if CommandLine.arguments.contains("-practice") {
                NavigationStack { SessionView(hostname: nil, port: 0) }
            } else {
                ConnectView()
            }
#else
            ConnectView()
#endif
        }
    }
}
#else
@main
struct RoyalVNCWatchApp {
    static func main() {}
}
#endif
