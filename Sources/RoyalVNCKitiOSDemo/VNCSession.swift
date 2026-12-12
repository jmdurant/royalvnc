#if os(iOS)
import RoyalVNCKit
import RoyalVNCClientCore

@MainActor
final class VNCSession: ClientSession {
    init(options: SessionOptions) {
        super.init(frameRate: 30, requiresTLS: options.requiresTLS) { hostname, port in
            let appSettings = ConnectionSettings.shared
            return VNCConnection.Settings(
                isDebugLoggingEnabled: false,
                hostname: hostname,
                port: port,
                isShared: appSettings.isShared,
                isScalingEnabled: appSettings.isScalingEnabled,
                useDisplayLink: false,
                inputMode: options.viewOnly ? .none : RemoteInput.mode,
                isClipboardRedirectionEnabled: options.allowsClipboard && appSettings.isClipboardRedirectionEnabled,
                colorDepth: appSettings.colorDepth,
                frameEncodings: appSettings.frameEncodings
            )

        }
        automaticallyReconnect = ConnectionSettings.shared.automaticallyReconnect
    }
}
#endif
