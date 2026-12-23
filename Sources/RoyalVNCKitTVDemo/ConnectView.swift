#if os(tvOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct ConnectView: View {
    @State private var saved = ProfileStore.loadAll()
    @StateObject private var browser = BonjourBrowser()
    @State private var active: ServerProfile?
    @State private var editor: ServerProfile?
    @State private var pending: ServerProfile?

    var body: some View {
        NavigationStack {
            List {
                Button {
                    editor = ServerProfile(name: "", hostname: "", port: 5900)
                } label: {
                    Label("New Server", systemImage: "plus.circle")
                }
                NavigationLink {
                    VPNHostsView(profiles: saved, searchOnOpen: true, destination: vpnRow)
                } label: {
                    Label("Find VNC Servers", systemImage: "magnifyingglass")
                }
                .accessibilityIdentifier("vpn.search")
                NavigationLink {
                    VPNHostsView(profiles: saved, destination: vpnRow)
                } label: {
                    Label("Tailscale Directory", systemImage: "network")
                }
                if !saved.isEmpty {
                    Section("Saved") {
                        ForEach(saved) { profile in
                            Button { active = profile } label: {
                                VStack(alignment: .leading) {
                                    Text(profile.name)
                                    Text(verbatim: "\(profile.hostname):\(profile.port) · \(profile.options.transportLabel)" +
                                         (profile.options.viewOnly ? " · View Only" : ""))
                                        .font(.caption)
                                }
                            }
                            .contextMenu {
                                Button("Edit") { editor = profile }
                                Button("Delete", role: .destructive) {
                                    ProfileStore.delete(profile)
                                    saved = ProfileStore.loadAll()
                                }
                            }
                        }
                    }
                }
                VPNNearbySection(row: vpnRow)
                Section("Nearby") {
                    ForEach(browser.servers) { server in
                        Button {
                            editor = saved.first {
                                $0.hostname.caseInsensitiveCompare(server.host) == .orderedSame && $0.port == server.port
                            } ?? ServerProfile(name: server.name, hostname: server.host, port: server.port)
                        } label: {
                            Label(server.name, systemImage: "display")
                        }
                    }
                    if browser.servers.isEmpty && browser.isSearching {
                        Text("Searching for servers…").foregroundStyle(.secondary)
                    }
                }
                NavigationLink("Settings") { SettingsView() }
                Text("Swipe to move · Select to click · Play/Pause for controls · Hold a saved server to edit")
                    .foregroundStyle(.secondary).font(.caption)
            }
            .navigationTitle("DesktopOnDemand")
            .onAppear { browser.startBrowsing() }
            .onDisappear { browser.stopBrowsing() }
        }
        .fullScreenCover(item: $active) { SessionView(profile: $0) }
        .sheet(item: $editor, onDismiss: {
            saved = ProfileStore.loadAll()
            if let pending {
                active = pending
                self.pending = nil
            }
        }) { profile in
            CreateConnectionView(profile: profile, original: saved.first { $0.id == profile.id }) {
                pending = $0
            }
        }
    }

    private func vpnRow(_ host: VPNHost, _ label: VPNHostLabel) -> some View {
        Button {
            editor = host.savedProfile(in: saved) ?? host.draft
        } label: { label }
    }
}

struct CreateConnectionView: View {
    @Environment(\.dismiss) private var dismiss
    @State var profile: ServerProfile
    let original: ServerProfile?
    let connect: (ServerProfile) -> Void
    @State private var port: String
    @State private var username = ""
    @State private var password = ""
    @State private var duplicate = false

    init(profile: ServerProfile, original: ServerProfile?, connect: @escaping (ServerProfile) -> Void) {
        var value = profile
#if DEBUG && targetEnvironment(simulator)
        if let test = ProcessInfo.processInfo.environment["TV_TEST_PORT"], let number = RemoteInput.port(test) {
            value.hostname = "127.0.0.1"
            value.port = number
            value.options.viewOnly = CommandLine.arguments.contains("-viewOnly")
        }
#endif
        _profile = State(initialValue: value)
        _port = State(initialValue: String(value.port))
        self.original = original
        self.connect = connect
    }

    private var host: String { profile.hostname.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Form {
                Section("Server") {
                    TextField("Display Name", text: $profile.name)
                    TextField("Hostname or IP", text: $profile.hostname).autocorrectionDisabled()
                    TextField("Port", text: $port)
                }
                Section("Connection") {
                    Picker("Transport", selection: $profile.options.transport) {
                        ForEach([VNCTransport.plain, .directTLS, .veNCrypt], id: \.self) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                    Toggle("View Only", isOn: $profile.options.viewOnly)
                    if profile.options.transport == .plain {
                        Text("Unencrypted. Use only on a trusted network or VPN.").font(.caption)
                    }
                }
                Section("Authentication") {
                    if profile.options.transport != .veNCrypt {
                        TextField("Username", text: $username).autocorrectionDisabled()
                    }
                    SecureField("Password", text: $password)
                }
                if let number = RemoteInput.port(port) {
                    Button("Connect") { finish(number, save: false) }.disabled(host.isEmpty)
                    Button("Save Profile") { finish(number, save: true) }.disabled(host.isEmpty)
                } else {
                    Text("Enter a port from 1 to 65535.")
                }
            }
            .navigationTitle(original == nil ? "New Server" : "Edit Server")
            .onChange(of: profile.options.transport) { _ in
                username = ""
                password = ""
            }
            .alert("This server and port are already saved.", isPresented: $duplicate) {
                Button("OK") {}
            }
        }
    }

    private func finish(_ number: UInt16, save: Bool) {
        var result = profile
        result.hostname = host
        result.port = number
        if result.name.isEmpty { result.name = host }
        if save {
            guard let updated = ProfileStore.replacing(original, with: result, in: ProfileStore.loadAll()) else {
                duplicate = true
                return
            }
            ProfileStore.saveAll(updated)
            if let old = original, old.hostname != host || old.port != number || old.options.transport != result.options.transport {
                CredentialStore.delete(host: old.hostname, port: old.port, transport: old.options.transport)
            }
        }
        if !password.isEmpty {
            CredentialStore.stage(host: host, port: number, username: username, password: password,
                                  transport: result.options.transport)
        }
        if !save { connect(result) }
        dismiss()
    }
}
#endif
