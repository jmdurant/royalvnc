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
    private let profiles: [ServerProfile]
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

    @State private var searchID: UUID?
    @State private var matches: [VPNServerCheck] = []
    @State private var checked = 0
    @State private var total = 0

    public init(profiles: [ServerProfile] = [], @ViewBuilder destination: @escaping (VPNHost, VPNHostLabel) -> Destination) {
        self.profiles = profiles
        self.destination = destination
    }

    private var manual: [VPNHost] {
        (try? JSONDecoder().decode([VPNHost].self, from: stored)) ?? []
    }

    private var knownHosts: [VPNHost] {
        devices + discovery.online + manual + discovery.tunnel
    }

    public var body: some View {
        List {
            if searchID != nil {
                searchResults
            } else {
                Section {
                    Button { searchID = UUID() } label: {
                        Label("Find VNC Servers", systemImage: "magnifyingglass")
                    }
                    .accessibilityIdentifier("vpn.find")
                    .disabled(loading)
                } footer: {
                    Text("Check online Tailscale devices and listed VPN addresses for a VNC greeting. No sign-in required.")
                }
                allDevices
                manualEntry
                directory
            }
        }
        .navigationTitle(searchID == nil ? "VPN Devices" : "VNC Servers")
        .task(id: reload) { await refresh() }
        .task(id: searchID) { if let searchID { await findServers(searchID) } }
        #if os(watchOS)
        .onChange(of: knownHosts) { clearSearch() }
        .onChange(of: profiles) { clearSearch() }
        #else
        .onChange(of: knownHosts) { _ in clearSearch() }
        .onChange(of: profiles) { _ in clearSearch() }
        #endif
        .onDisappear { clearSearch() }
        .task(id: phase) {
            if phase == .active { discovery.refreshTunnel() }
            if phase == .background {
                clearSearch()
                discovery.clearOnlineDevices()
            }
        }
    }

    @MainActor private func findServers(_ id: UUID) async {
        let targets: [VPNServerCheck]
        #if DEBUG && targetEnvironment(simulator)
        if let test = ProcessInfo.processInfo.environment["VPN_TEST_LOOPBACK_PORT"] {
            let host = VPNHost(source: .wireGuard, name: "Test desktop", address: "127.0.0.1")
            targets = UInt16(test).map { [VPNServerCheck(host: host, hostname: host.address, port: $0, directTLS: false)] } ?? []
        } else {
            targets = VPNServerCheck.targets(knownHosts, profiles: profiles, local: TunnelAddresses.current().local)
        }
        #else
        targets = VPNServerCheck.targets(knownHosts, profiles: profiles, local: TunnelAddresses.current().local)
        #endif
        total = targets.count
        await VPNServerCheck.run(targets) { target, valid in
            guard id == searchID else { return }
            if valid { matches.append(target) }
            checked += 1
        }
    }

    private func clearSearch() {
        searchID = nil
        matches = []
        checked = 0
        total = 0
    }

    @ViewBuilder private var searchResults: some View {
        Section {
            if checked < total {
                ProgressView(value: Double(checked), total: Double(total))
                Text("Checked \(checked) of \(total)")
                Button("Cancel Search") { clearSearch() }
            } else {
                if total == 0 {
                    Text("No devices to check. Add a remote VPN address or share online devices from Tailscale.")
                } else if matches.isEmpty {
                    Text("No VNC greeting from \(total) devices. Check the VPN, server settings and saved ports.")
                } else {
                    Text("Found \(matches.count) of \(total). Select a server to review its settings.")
                }
                Button("Show All Devices") { clearSearch() }
                    .accessibilityIdentifier("vpn.showAll")
            }
        }
        ForEach(matches) { match in
            destination(match.host, VPNHostLabel(host: match.host, port: match.port))
        }
    }

    @ViewBuilder private var allDevices: some View {
        Group {
            #if os(iOS)
            shortcutSetup
            if !discovery.localTunnelAddresses.isEmpty {
                Section {
                    ForEach(discovery.localTunnelAddresses, id: \.self) { address in
                        Text(verbatim: address).font(.body.monospaced())
                    }
                } header: {
                    Text("Tunnel Addresses on This Device")
                } footer: {
                    Text("To connect, use the remote computer’s address. A tunnel alone doesn’t share its device list.")
                }
            }
            #else
            Section {
                Text("Connect your VPN first. A device can be online without running VNC. Select it to review your connection.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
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
        }
    }

    private func row(_ host: VPNHost) -> some View {
        destination(host, VPNHostLabel(host: host))
    }

    #if os(iOS)
    private var shortcutSetup: some View {
        Section {
            if !discovery.online.isEmpty {
                ForEach(discovery.online) { host in row(host) }
                Button("Clear Shortcut Results") { discovery.clearOnlineDevices() }
            }
            NavigationLink {
                TailscaleAutomationGuide()
            } label: {
                Label("Show Online Devices Automatically", systemImage: "desktopcomputer")
            }
            .accessibilityIdentifier("vpn.automation")
        } header: {
            Text("Tailscale")
        } footer: {
            if !discovery.online.isEmpty {
                Text("Shortcut results expire after five minutes. Select a device to review its VNC settings.")
            } else if !configured {
                Text("Already connected to Tailscale? Use Shortcuts to share your device list, or add a Tailscale IP or MagicDNS name below.")
            }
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

#if os(iOS)
@available(iOS 16, *)
private struct TailscaleAutomationGuide: View {
    @Environment(\.openURL) private var openURL
    @State private var shortcutsUnavailable = false

    var body: some View {
        List {
            Section {
                Text("Use your existing Tailscale connection. A one-time automation in Shortcuts can share online devices with DesktopOnDemand each time you open it.")
                Text("If you’re disconnected, open Tailscale from your Home Screen and connect first.")
                    .foregroundStyle(.secondary)
            }
            Section("In Shortcuts") {
                Text("1. In Automation, create an App automation for DesktopOnDemand. Choose Is Opened and Run Immediately.")
                Text("2. Add Tailscale’s Find Devices action. Filter by Is Online.")
                Text("3. Add Show Online Tailscale Devices. For Tailscale Addresses, select IPv4 Address from the devices in step 2 to filter out this device. Choose MagicDNS Address for readable names.")
                Text("4. Save the automation and reopen DesktopOnDemand. Look for Online in Tailscale on the connection screen.")
            }
            Section {
                Button("Open Shortcuts") {
                    openURL(URL(string: "shortcuts://")!) { opened in
                        shortcutsUnavailable = !opened
                    }
                }
                .accessibilityIdentifier("vpn.openShortcuts")
                if shortcutsUnavailable {
                    Text("Shortcuts couldn’t open. Check that Apple’s Shortcuts app is installed, or add a device manually in VPN Devices.")
                }
            } footer: {
                Text("This automation needs no API key. The list stays in memory for up to five minutes. Online devices may not run VNC.")
            }
        }
        .navigationTitle("Tailscale Discovery")
        .navigationBarTitleDisplayMode(.inline)
    }
}
#endif

@available(iOS 16, tvOS 16, watchOS 10, *)
public struct VPNHostLabel: View {
    let host: VPNHost
    var port: UInt16?

    public var body: some View {
        VStack(alignment: .leading) {
            Text(verbatim: host.name).lineLimit(2)
            if host.name != host.address {
                Text(verbatim: host.address).font(.caption).foregroundStyle(.secondary)
            }
            if let port {
                Text(verbatim: "VNC · \(port)").font(.caption).foregroundStyle(.secondary)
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
