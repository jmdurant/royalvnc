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

    @StateObject private var nearby = BonjourBrowser()
    @State private var browsing = false
    @State private var searchID: UUID?
    @State private var matches: [VPNServerCheck] = []
    @State private var checked = 0
    @State private var total = 0
    @State private var sharedTargets: [VPNHost]?
    #if os(iOS)
    @Environment(\.openURL) private var openURL
    @AppStorage("vpn.tailscale.shortcutReady") private var shortcutReady = false
    @State private var shortcutUnavailable = false
    @State private var showGuide = false
    #endif

    public init(profiles: [ServerProfile] = [], @ViewBuilder destination: @escaping (VPNHost, VPNHostLabel) -> Destination) {
        self.profiles = profiles
        self.destination = destination
    }

    private var manual: [VPNHost] {
        (try? JSONDecoder().decode([VPNHost].self, from: stored)) ?? []
    }

    private var onlineDevices: [VPNHost] {
        let online = devices.filter { $0.directoryOnline == true }
        let known = Set(online.flatMap { [$0.name, $0.address] })
        return online + discovery.online.filter { !known.contains($0.address) }
    }

    public var body: some View {
        List {
            if searchID != nil {
                searchResults
            } else {
                Section {
                    Button { beginSearch() } label: {
                        Label("Find VNC Servers", systemImage: "magnifyingglass")
                    }
                    .accessibilityIdentifier("vpn.find")
                } footer: {
                    Text("Looks for nearby VNC servers and checks saved computers, VPN addresses and shared Tailscale devices.")
                }
                allDevices
                manualEntry
                directory
            }
        }
        .navigationTitle(searchID == nil ? "VPN Devices" : "VNC Servers")
        .task(id: reload) { await refresh() }
        .task(id: searchID) {
            guard let id = searchID else { return }
            if let sharedTargets {
                let targets = VPNServerCheck.targets(sharedTargets, profiles: profiles,
                                                     local: TunnelAddresses.current().local, includeSaved: false)
                await check(targets, id: id)
            } else {
                await findServers(id)
            }
        }
        #if os(iOS)
        .onChange(of: discovery.receivedShortcutList) { received in
            if !received { clearSearch() }
        }
        .sheet(isPresented: $showGuide) {
            NavigationStack {
                TailscaleAutomationGuide(shortcutReady: $shortcutReady)
                    .toolbar { Button("Done") { showGuide = false } }
            }
        }
        .task(id: discovery.requestedSearch?.id) {
            guard let request = discovery.requestedSearch else { return }
            showGuide = false
            discovery.consumeSearchRequest(request.id)
            beginSearch(from: request.hosts)
        }
        #endif
        .onDisappear { clearSearch() }
        .task(id: phase) {
            if phase == .background {
                clearSearch()
                discovery.clearOnlineDevices()
            }
        }
    }

    private func beginSearch(from hosts: [VPNHost]? = nil) {
        clearSearch()
        sharedTargets = hosts
        browsing = true
        searchID = UUID()
    }

    @MainActor private func findServers(_ id: UUID) async {
        guard id == searchID, !Task.isCancelled else { return }
        // The home screen stops its own Bonjour browser when we navigate here.
        nearby.startBrowsing()
        do { try await Task.sleep(nanoseconds: 3_000_000_000) } catch { return }
        guard id == searchID, !Task.isCancelled else { return }
        nearby.stopBrowsing()
        let tunnel = TunnelAddresses.current()
        let targets = VPNServerCheck.targets(onlineDevices + manual + tunnel.candidates,
                                             profiles: profiles, local: tunnel.local, nearby: nearby.servers)
        await check(targets, id: id)
    }

    @MainActor private func check(_ targets: [VPNServerCheck], id: UUID) async {
        guard id == searchID, !Task.isCancelled else { return }
        total = targets.count
        browsing = false
        await VPNServerCheck.run(targets) { target, valid in
            guard id == searchID else { return }
            if valid { matches.append(target) }
            checked += 1
        }
    }

    private func clearSearch() {
        nearby.stopBrowsing()
        searchID = nil
        browsing = false
        sharedTargets = nil
        matches = []
        checked = 0
        total = 0
    }

    @ViewBuilder private var tailscaleStatus: some View {
        if let sharedTargets {
            Text("Received from Shortcuts · \(sharedTargets.count)")
        } else if let directoryError {
            Text(directoryError).foregroundStyle(.red)
        } else if loading {
            Text("Loading the Tailscale directory…")
        } else if !onlineDevices.isEmpty {
            Text("Online devices from Tailscale · \(onlineDevices.count)")
        } else if configured || discovery.receivedShortcutList {
            Text("Tailscale reported no other online devices.")
        } else {
            Text("No device list from Tailscale. Connecting the VPN alone doesn’t share the list.")
        }
    }

    @ViewBuilder private var searchResults: some View {
        Section {
            if browsing || checked < total {
                if browsing {
                    ProgressView("Looking for nearby VNC servers…")
                } else {
                    ProgressView(value: Double(checked), total: Double(total))
                    Text("Checked \(checked) of \(total)")
                }
                Button("Cancel Search") { clearSearch() }
            } else {
                if total == 0 {
                    if sharedTargets != nil {
                        Text("No remote addresses received. Choose IPv4 Address from Find Devices in Shortcuts.")
                    } else {
                        Text("No nearby VNC servers advertised and no remote addresses to check.")
                    }
                } else if matches.isEmpty {
                    Text("Checked \(total). No VNC servers responded. Check your VPN and the saved ports.")
                } else {
                    Text("Checked \(checked) · Found \(matches.count)")
                }
                Button("Show All Devices") { clearSearch() }
                    .accessibilityIdentifier("vpn.showAll")
                Button(sharedTargets == nil ? "Search Again" : "Search All Sources") { beginSearch() }
            }
        }
        ForEach(matches) { match in
            destination(match.host, VPNHostLabel(host: match.host, port: match.port))
        }
        if !browsing && checked == total {
            Section("Tailscale") {
                tailscaleStatus
                #if os(iOS)
                shortcutLink
                #endif
            }
            if matches.isEmpty {
                manualEntry
                if !configured || directoryError != nil { directory }
            }
        }
    }

    @ViewBuilder private var allDevices: some View {
        Group {
            #if os(iOS)
            shortcutSetup
            #endif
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
    @ViewBuilder private var shortcutLink: some View {
        if shortcutReady {
            Button("Find Servers in Tailscale") {
                openURL(URL(string: "shortcuts://run-shortcut?name=DesktopOnDemand%20VNC")!) { opened in
                    shortcutUnavailable = !opened
                }
            }
            if shortcutUnavailable { Text("Couldn’t open Shortcuts. Check your shortcut setup.") }
        }
        Button { showGuide = true } label: {
            Label("Set Up Tailscale Devices", systemImage: "desktopcomputer")
        }
        .accessibilityIdentifier("vpn.automation")
    }

    private var shortcutSetup: some View {
        Section {
            tailscaleStatus
            if !discovery.online.isEmpty {
                ForEach(discovery.online) { host in row(host) }
                Button("Clear Shortcut Results") { discovery.clearOnlineDevices() }
            }
            shortcutLink
        } header: {
            Text("Tailscale")
        } footer: {
            if !discovery.online.isEmpty {
                Text("Shortcut results expire after five minutes. Select a device to review its VNC settings.")
            } else if !configured {
                Text("Use Shortcuts to share online devices or add a computer’s IP or MagicDNS name below.")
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
                    if searchID != nil { beginSearch() }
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
            if searchID != nil, sharedTargets == nil, !browsing, result.contains(where: { $0.directoryOnline == true }) {
                beginSearch()
            }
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
    @Binding var shortcutReady: Bool
    @Environment(\.openURL) private var openURL
    @State private var shortcutsUnavailable = false

    var body: some View {
        List {
            Section("One-time setup") {
                Text("1. In Shortcuts, create a shortcut named DesktopOnDemand VNC.")
                Text("2. Add Tailscale’s Find Devices and filter by Is Online.")
                Text("3. Add DesktopOnDemand’s Find VNC Servers in Tailscale. Tap Tailscale Addresses and choose the IPv4 Address property of the devices from step 2.")
                Text("4. Save it and turn on the switch below. Use Find Servers in Tailscale in VPN Devices to run it.")
                Toggle("I created DesktopOnDemand VNC", isOn: $shortcutReady)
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
                Text("Use your existing Tailscale connection. No API key is needed. The list stays in memory for up to five minutes.")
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
                Text(verbatim: "\(host.source.rawValue) · VNC · \(port)").font(.caption).foregroundStyle(.secondary)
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
