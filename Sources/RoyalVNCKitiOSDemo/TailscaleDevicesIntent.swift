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
#endif
