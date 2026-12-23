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
    @Environment(\.scenePhase) private var phase
    // Keep previously entered addresses available until their owner removes them.
    @AppStorage("vpn.hosts.v1") private var stored = Data()
    @State private var devices: [VPNHost] = []
    @State private var configured = false
    @State private var setup = false
    @State private var clientID = ""
    @State private var secret = ""
    @State private var directoryError: String?
    @State private var pendingLogin: TailscaleLogin?

    private enum Activity: Equatable { case load, idle, search(UUID) }
    @State private var activity: Activity
    @StateObject private var nearby = BonjourBrowser()
    @State private var matches: [VPNServerCheck] = []
    @State private var checked = 0
    @State private var total: Int?

    public init(profiles: [ServerProfile] = [], searchOnOpen: Bool = false,
                @ViewBuilder destination: @escaping (VPNHost, VPNHostLabel) -> Destination) {
        _activity = State(initialValue: searchOnOpen ? .search(UUID()) : .load)
        self.profiles = profiles
        self.destination = destination
    }

    private var manual: [VPNHost] {
        (try? JSONDecoder().decode([VPNHost].self, from: stored)) ?? []
    }

    private var loading: Bool { activity == .load }
    private var searching: Bool {
        if case .search = activity { return true }
        return false
    }

    public var body: some View {
        List {
            if searching {
                searchResults
            } else {
                directory
                if configured || !manual.isEmpty {
                    Button("Find VNC Servers") { activity = .search(UUID()) }
                        .accessibilityIdentifier("vpn.find")
                        .disabled(loading)
                }
                if !devices.isEmpty {
                    Section {
                        ForEach(devices) { host in row(host) }
                    } header: {
                        Text("Devices · \(devices.count)")
                    } footer: {
                        Text("Online status comes from Tailscale. Use Find VNC Servers to check for a VNC response.")
                    }
                }
                if !manual.isEmpty {
                    Section("Previously Added") {
                        ForEach(manual) { host in
                            row(host)
                            #if !os(watchOS)
                                .contextMenu {
                                    Button("Remove Address", role: .destructive) { remove([host]) }
                                }
                            #endif
                        }
                        .onDelete { offsets in remove(offsets.map { manual[$0] }) }
                    }
                }
            }
        }
        .navigationTitle(searching ? "VNC Servers" : "Tailscale Directory")
        .task(id: activity) {
            switch activity {
            case .idle: break
            case .load:
                await refresh()
                if !Task.isCancelled { activity = .idle }
            case .search(let id):
                await search(id)
            }
        }
        .task(id: phase) {
            if phase == .background {
                stopSearch()
                devices = []
                secret = ""
                pendingLogin = nil
            } else if phase == .active && activity == .idle && !setup {
                activity = .load
            }
        }
        .onDisappear { if searching { stopSearch() } }
    }

    @MainActor private func search(_ id: UUID) async {
        guard activity == .search(id), !Task.isCancelled else { return }
        nearby.startBrowsing()
        // Start the local browse and the directory refresh together. Check each
        // endpoint once, even when Tailscale takes longer than Bonjour.
        async let browse: Void = Task.sleep(nanoseconds: 3_000_000_000)
        await refresh()
        do { try await browse } catch { return }
        guard activity == .search(id), !Task.isCancelled else { return }
        nearby.stopBrowsing()
        let targets = VPNServerCheck.targets(devices + manual, profiles: profiles,
                                             local: LocalAddresses.current(), nearby: nearby.servers)
        total = targets.count
        await VPNServerCheck.run(targets) { target, valid in
            guard activity == .search(id) else { return }
            if valid { matches.append(target) }
            checked += 1
        }
    }

    private func stopSearch() {
        nearby.stopBrowsing()
        activity = .idle
        matches = []
        checked = 0
        total = nil
    }

    @ViewBuilder private var searchResults: some View {
        Section {
            if let total {
                if checked < total {
                    ProgressView(value: Double(checked), total: Double(total))
                    Text("Checked \(checked) of \(total)")
                } else if total == 0 {
                    Text("No computers available to check.")
                } else if matches.isEmpty {
                    Text("Checked \(total). No VNC servers responded.")
                } else {
                    Text("Checked \(checked) · Found \(matches.count)")
                }
                if let directoryError {
                    Text(directoryError).foregroundStyle(.red)
                } else if configured {
                    Text("Online in Tailscale · \(devices.filter { $0.directoryOnline == true }.count)")
                } else {
                    Text("Tailscale Directory hasn’t been set up.")
                }
            } else {
                ProgressView("Finding VNC servers…")
            }
            if let total, checked == total {
                Button("Tailscale Directory") { stopSearch() }
                    .accessibilityIdentifier("vpn.directory")
                Button("Search Again") {
                    stopSearch()
                    activity = .search(UUID())
                }
            } else {
                Button("Cancel Search") { stopSearch() }
            }
        }
        ForEach(matches) { match in
            destination(match.host, VPNHostLabel(host: match.host, port: match.port))
        }
    }

    private func row(_ host: VPNHost) -> some View {
        destination(host, VPNHostLabel(host: host))
    }

    @ViewBuilder private var directory: some View {
        Section {
            if loading {
                ProgressView("Loading devices…")
            } else if configured {
                if devices.isEmpty && directoryError == nil { Text("No authorized devices found.") }
                Button("Refresh Devices") { activity = .load }
                Button("Forget Directory", role: .destructive) {
                    do {
                        try TailnetKeychain.remove()
                        configured = false
                        devices = []
                        directoryError = nil
                    } catch { directoryError = DirectoryError.storage.message }
                }
            } else if setup {
                Text("In Tailscale’s admin console, create an OAuth client under Trust credentials. Grant only devices:core:read. This device stores the credentials in Keychain.")
                    .font(.footnote)
                TextField("Client ID", text: $clientID)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                SecureField("Client Secret", text: $secret)
                Button("Load Devices") {
                    pendingLogin = TailscaleLogin(clientID: clientID.trimmingCharacters(in: .whitespacesAndNewlines),
                                                  secret: secret.trimmingCharacters(in: .whitespacesAndNewlines))
                    secret = ""
                    activity = .load
                }.disabled(clientID.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                           secret.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                Button("Cancel") {
                    secret = ""
                    clientID = ""
                    setup = false
                    directoryError = nil
                }
            } else {
                Text("Tailscale’s cloud API supplies this device list. It requires a read-only OAuth client ID and secret. Keep your VPN connected to reach desktops.")
                Button("Set Up Directory") { setup = true }
                    .accessibilityIdentifier("vpn.setup")
            }
            if let directoryError { Text(directoryError).foregroundStyle(.red) }
        }
    }

    @MainActor private func refresh() async {
        let input = pendingLogin
        pendingLogin = nil
        directoryError = nil
        devices = []
        do {
            guard let login = try input ?? TailnetKeychain.read() else {
                configured = false
                return
            }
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

    private func remove(_ hosts: [VPNHost]) {
        let remaining = manual.filter { !hosts.contains($0) }
        if let data = try? JSONEncoder().encode(remaining) { stored = data }
    }
}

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
            } else if let online = host.directoryOnline {
                Text(online ? "Online" : "Offline").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

@available(iOS 16, tvOS 16, watchOS 10, *)
public struct VPNNearbySection<Row: View>: View {
    @Environment(\.scenePhase) private var phase
    @State private var devices: [VPNHost] = []
    private let row: (VPNHost, VPNHostLabel) -> Row

    public init(@ViewBuilder row: @escaping (VPNHost, VPNHostLabel) -> Row) {
        self.row = row
    }

    public var body: some View {
        Section {
            ForEach(devices) { host in row(host, VPNHostLabel(host: host)) }
        } header: {
            if !devices.isEmpty { Text("Online in Tailscale") }
        } footer: {
            if !devices.isEmpty { Text("VNC availability hasn’t been checked.") }
        }
        .task(id: phase) {
            devices = []
            guard phase == .active, let login = try? TailnetKeychain.read() else { return }
            let result = try? await TailscaleDirectory.fetch(login, onlineOnly: true)
            guard !Task.isCancelled else { return }
            devices = result ?? []
        }
    }
}
#endif
