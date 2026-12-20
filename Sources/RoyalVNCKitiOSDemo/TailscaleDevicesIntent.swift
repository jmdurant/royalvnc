#if os(iOS)
import AppIntents
import RoyalVNCClientCore

@available(iOS 16, *)
struct ShowTailscaleDevicesIntent: AppIntent {
    static var title: LocalizedStringResource = "Show Online Tailscale Devices"
    static var description = IntentDescription(
        "Pass the IPv4 Address or MagicDNS Address from Tailscale’s Find Devices action filtered to Is Online. Leave empty to clear the list."
    )
    static var authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @Parameter(title: "Tailscale Addresses")
    var addresses: [String]?

    @MainActor
    func perform() async throws -> some IntentResult {
        do {
            try VPNDiscovery.shared.replaceOnlineDevices(addresses ?? [])
        } catch {
            throw $addresses.needsValueError("Choose IPv4 Address, IPv6 Address or MagicDNS Address from Find Devices.")
        }
        return .result()
    }
}

/// Explicit shortcut action. Keep the existing app-open automation passive to avoid launch loops.
@available(iOS 16, *)
struct FindTailscaleServersIntent: AppIntent {
    static var title: LocalizedStringResource = "Find VNC Servers in Tailscale"
    static var description = IntentDescription(
        "Use IPv4 Address from Tailscale’s Find Devices to open DesktopOnDemand and check for VNC servers."
    )
    static var authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication
    static var openAppWhenRun: Bool { true }
    @available(iOS 26, *)
    static var supportedModes: IntentModes { .foreground(.immediate) }

    @Parameter(title: "Tailscale Addresses")
    var addresses: [String]?

    @MainActor
    func perform() async throws -> some IntentResult {
        do {
            try VPNDiscovery.shared.requestTailscaleSearch(addresses ?? [])
        } catch {
            throw $addresses.needsValueError("Choose the IPv4 Address property from Tailscale’s Find Devices.")
        }
        return .result()
    }
}
#endif
