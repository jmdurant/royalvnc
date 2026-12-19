#if os(iOS) || os(tvOS) || os(watchOS)
import Foundation
import Security
import SwiftUI

enum TailnetKeychain {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.doctordurant.desktopondemand.tailscale",
        kSecAttrAccount as String: "directory"
    ]

    static func read() throws -> TailscaleLogin? {
        var request = query
        request[kSecReturnData as String] = true
        var result: AnyObject?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data,
              let login = try? JSONDecoder().decode(TailscaleLogin.self, from: data) else {
            throw DirectoryError.storage
        }
        return login
    }

    static func save(_ login: TailscaleLogin) throws {
        var values: [String: Any] = [kSecValueData as String: try JSONEncoder().encode(login),
                                     kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
        var status = SecItemUpdate(query as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            values.merge(query) { _, new in new }
            status = SecItemAdd(values as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw DirectoryError.storage }
    }

    static func remove() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw DirectoryError.storage }
    }
}

@available(iOS 16, tvOS 16, watchOS 10, *)
public struct VPNHostsView<Destination: View>: View {
    private let destination: (VPNHost, VPNHostLabel) -> Destination
    @ObservedObject private var discovery = VPNDiscovery.shared
    @Environment(\.scenePhase) private var phase
    @AppStorage("vpn.hosts.v1") private var stored = Data()
    @State private var devices: [VPNHost] = []
    @State private var configured = false
    @State private var setup = false
    @State private var clientID = ""
    @State private var secret = ""
    @State private var source = VPNSource.wireGuard
    @State private var addresses = ""
    @State private var inputError: String?
    @State private var directoryError: String?
    @State private var loading = false
    @State private var reload = 0
    @State private var pendingLogin: TailscaleLogin?
    #if os(iOS)
    @State private var shortcutsHelp = false
    #endif

    public init(@ViewBuilder destination: @escaping (VPNHost, VPNHostLabel) -> Destination) {
        self.destination = destination
    }

    private var manual: [VPNHost] {
        (try? JSONDecoder().decode([VPNHost].self, from: stored)) ?? []
    }

    public var body: some View {
        List {
            Section {
                Text("Connect your VPN first. A device can be online without running VNC. Select it to review your connection.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            #if os(iOS)
            shortcutSetup
            #endif
            if !discovery.tunnel.isEmpty {
                Section("Tunnel Addresses") {
                    ForEach(discovery.tunnel) { host in row(host) }
                }
            }
            ForEach([VPNSource.tailscale, .wireGuard], id: \.self) { network in
                let saved = manual.filter { $0.source == network }
                let remote = network == .tailscale ? devices.filter { device in
                    !saved.contains(where: { $0.id == device.id }) &&
                    !discovery.online.contains(where: { $0.address == device.address || $0.address == device.name })
                } : []
                if !saved.isEmpty || !remote.isEmpty {
                    Section(network.rawValue) {
                        ForEach(saved) { host in
                            row(host)
                            #if !os(watchOS)
                                .contextMenu {
                                    Button("Remove Address", role: .destructive) { remove(host) }
                                }
                            #endif
                        }
                        .onDelete { indices in
                            let removed = indices.map { saved[$0] }
                            store(manual.filter { !removed.contains($0) })
                        }
                        ForEach(remote) { host in row(host) }
                    }
                }
            }
            manualEntry
            directory
        }
        .navigationTitle("VPN Devices")
        .task(id: reload) { await refresh() }
        .task(id: phase) {
            if phase == .active { discovery.refreshTunnel() }
            if phase == .background { discovery.clearOnlineDevices() }
        }
    }

    private func row(_ host: VPNHost) -> some View {
        destination(host, VPNHostLabel(host: host))
    }

    #if os(iOS)
    @Environment(\.openURL) private var openURL

    private var shortcutSetup: some View {
        Section {
            Button {
                // No token, identity or callback is passed to the VPN app.
                openURL(URL(string: "tailscale://")!) { opened in
                    if !opened { openURL(URL(string: "https://apps.apple.com/app/id1470499037")!) }
                }
            } label: {
                Label("Open Tailscale to Sign In", systemImage: "arrow.up.forward.app")
            }
            DisclosureGroup("Show Online Devices Automatically", isExpanded: $shortcutsHelp) {
                Text("Already connected? Set up one personal automation in Shortcuts. No API key is needed.")
                Text("1. Under Automation, choose App, then DesktopOnDemand. Select Is Opened and Run Immediately.")
                Text("2. Add Tailscale’s Find Devices action and filter by Is Online.")
                Text("3. Add Show Online Tailscale Devices. Set Tailscale Addresses to the IPv4 Address or MagicDNS Address property from Find Devices.")
                Link("Open Shortcuts", destination: URL(string: "shortcuts://")!)
            }
            if !discovery.online.isEmpty {
                ForEach(discovery.online) { host in row(host) }
                Button("Clear Shortcut Results") { discovery.clearOnlineDevices() }
            }
        } header: {
            Text("Tailscale")
        } footer: {
            Text("Sign in inside Tailscale. Sharing online devices requires a separate Shortcuts automation or the advanced directory. Shortcut results expire after five minutes.")
        }
    }
    #endif

    private var manualEntry: some View {
        Section {
            Picker("Network", selection: $source) {
                ForEach([VPNSource.tailscale, .wireGuard], id: \.self) { Text($0.rawValue).tag($0) }
            }
            TextField("Hostname or IP", text: $addresses)
                .accessibilityIdentifier("vpn.addresses")
                .textInputAutocapitalization(.never).autocorrectionDisabled()
            Button("Add Addresses") {
                do {
                    let hosts = try VPNHost.parse(addresses, source: source)
                    let prior = manual
                    store(prior + hosts.filter { !prior.contains($0) })
                    addresses = ""
                    inputError = nil
                } catch { inputError = DirectoryError.host.message }
            }.disabled(addresses.isEmpty)
            if let inputError { Text(inputError).foregroundStyle(.red) }
        } header: {
            Text("Add VPN Devices")
        } footer: {
            Text("Separate hosts with commas. Use tunnel addresses, including /32 or /128, or DNS names. Never enter a VPN configuration or private key.")
        }
    }

    @ViewBuilder private var directory: some View {
        Section("Tailscale Directory") {
            if loading {
                ProgressView("Loading devices…")
            } else if configured {
                if devices.isEmpty && directoryError == nil { Text("No authorized devices found.") }
                Button("Refresh Devices") { reload += 1 }
                Button("Forget Directory", role: .destructive) {
                    do {
                        try TailnetKeychain.remove()
                        discovery.clearDirectory()
                        configured = false
                        devices = []
                        directoryError = nil
                    } catch { directoryError = DirectoryError.storage.message }
                }
            } else if setup {
                Text("Use a dedicated Tailscale OAuth client with only devices:core:read. It’s saved in this device’s Keychain. The home screen refreshes online devices when opened.")
                    .font(.footnote)
                TextField("Client ID", text: $clientID)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                SecureField("Client Secret", text: $secret)
                Button("Load Devices") {
                    pendingLogin = TailscaleLogin(clientID: clientID.trimmingCharacters(in: .whitespacesAndNewlines),
                                                  secret: secret.trimmingCharacters(in: .whitespacesAndNewlines))
                    secret = ""
                    reload += 1
                }.disabled(clientID.isEmpty || secret.isEmpty)
                Button("Cancel") {
                    secret = ""
                    clientID = ""
                    setup = false
                    directoryError = nil
                }
            } else {
                Button("Advanced · OAuth Client") { setup = true }
            }
            if let directoryError { Text(directoryError).foregroundStyle(.red) }
        }
    }

    @MainActor private func refresh() async {
        let input = pendingLogin
        pendingLogin = nil
        loading = true
        defer { loading = false }
        directoryError = nil
        devices = []
        do {
            guard let login = try input ?? TailnetKeychain.read() else { return }
            configured = input == nil
            let result = try await TailscaleDirectory.fetch(login)
            try Task.checkCancellation()
            if input != nil { try TailnetKeychain.save(login) }
            clientID = ""
            setup = false
            configured = true
            devices = result
        } catch {
            guard !Task.isCancelled else { return }
            directoryError = ((error as? DirectoryError) ?? .unavailable).message
        }
    }

    private func store(_ hosts: [VPNHost]) {
        if let data = try? JSONEncoder().encode(hosts) { stored = data }
    }

    private func remove(_ host: VPNHost) {
        store(manual.filter { $0.id != host.id })
    }
}

@available(iOS 16, tvOS 16, watchOS 10, *)
public struct VPNHostLabel: View {
    let host: VPNHost

    public var body: some View {
        VStack(alignment: .leading) {
            Text(verbatim: host.name).lineLimit(2)
            if host.name != host.address {
                Text(verbatim: host.address).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

/// Keep the same selection behavior as VPN Devices, including profile review.
@available(iOS 16, tvOS 16, watchOS 10, *)
public struct VPNNearbySection<Row: View>: View {
    @ObservedObject private var discovery = VPNDiscovery.shared
    private let row: (VPNHost, VPNHostLabel) -> Row

    public init(@ViewBuilder row: @escaping (VPNHost, VPNHostLabel) -> Row) {
        self.row = row
    }

    public var body: some View {
        let devices = discovery.suggestions
        Group {
            if !devices.isEmpty {
                Section {
                    ForEach(devices) { host in row(host, VPNHostLabel(host: host)) }
                } header: {
                    Text("Online in Tailscale")
                } footer: {
                    Text("Reported by Tailscale. VNC availability hasn’t been checked.")
                }
            }
            let tunnel = discovery.tunnel.filter { host in
                !devices.contains(where: { $0.address == host.address })
            }
            if !tunnel.isEmpty {
                Section("Tunnel Addresses") {
                    ForEach(tunnel) { host in row(host, VPNHostLabel(host: host)) }
                }
            }
        }
    }
}

@available(iOS 16, tvOS 16, watchOS 10, *)
private struct VPNRefresh: ViewModifier {
    @Environment(\.scenePhase) private var phase

    func body(content: Content) -> some View {
        content.task(id: phase) {
            guard phase == .active else {
                if phase == .background {
                    VPNDiscovery.shared.clearOnlineDevices()
                    VPNDiscovery.shared.clearDirectory()
                }
                return
            }
            VPNDiscovery.shared.refreshTunnel()
            await VPNDiscovery.shared.refreshDirectory()
        }
    }
}

@available(iOS 16, tvOS 16, watchOS 10, *)
public extension View {
    func refreshVPNDevices() -> some View { modifier(VPNRefresh()) }
}
#endif
