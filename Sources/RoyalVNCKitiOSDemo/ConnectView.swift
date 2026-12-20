#if os(iOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct ConnectView: View {
    @StateObject private var browser = BonjourBrowser()
    @ObservedObject private var vpn = VPNDiscovery.shared
    @State private var showVPN = false
    @State private var editing: ServerProfile?
    @State private var savedProfiles = ProfileStore.loadAll()

    private var nearbyServers: [DiscoveredServer] {
        browser.servers.filter { server in
            !savedProfiles.contains {
                $0.port == server.port && $0.hostname.caseInsensitiveCompare(server.host) == .orderedSame
            }
        }
    }

    var body: some View {
        NavigationStack {
            List {
                // Nearby Servers (Bonjour)
                if !nearbyServers.isEmpty {
                    Section("Nearby Servers · Unencrypted VNC") {
                        ForEach(nearbyServers) { server in
                            NavigationLink {
                                SessionView(hostname: server.host, port: server.port)
                            } label: {
                                HStack {
                                    Image(systemName: "display")
                                        .font(.title3)
                                        .foregroundStyle(.blue)
                                    VStack(alignment: .leading) {
                                        Text(server.name)
                                            .font(.body)
                                        Text(verbatim: "\(server.host):\(server.port)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                    }
                } else if browser.servers.isEmpty && browser.isSearching {
                    Section("Nearby Servers · Unencrypted VNC") {
                        HStack {
                            ProgressView()
                            Text("Searching...")
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                profileSection("Favorites", profiles: savedProfiles.filter { $0.isFavorite })
                profileSection("Saved", profiles: savedProfiles.filter { !$0.isFavorite })

                VPNNearbySection(row: vpnRow)
                Button { showVPN = true } label: {
                    Label("VPN Devices", systemImage: "network")
                }
                // Create New Connection
                Section {
                    NavigationLink {
                        CreateConnectionView(onSaved: reloadProfiles)
                    } label: {
                        Label("Create VNC Connection", systemImage: "plus.circle")
                    }
                }
            }
            .refreshVPNDevices()
            .navigationDestination(isPresented: $showVPN) {
                VPNHostsView(profiles: savedProfiles, destination: vpnRow)
            }
            .onChange(of: vpn.requestedSearch?.id) { request in
                if request != nil { showVPN = true }
            }
            .navigationTitle("DesktopOnDemand")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    NavigationLink {
                        SettingsView()
                    } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
            .sheet(item: $editing) { profile in
                NavigationStack {
                    CreateConnectionView(profile: profile, onSaved: reloadProfiles)
                        .toolbar {
                            ToolbarItem(placement: .cancellationAction) {
                                Button("Cancel") { editing = nil }
                            }
                        }
                }
            }
            .onAppear {
                browser.startBrowsing()
                reloadProfiles()
                if vpn.requestedSearch != nil { showVPN = true }
            }
            .onDisappear {
                browser.stopBrowsing()
            }
        }
    }

    private func reloadProfiles() {
        savedProfiles = ProfileStore.loadAll()
    }

    @ViewBuilder
    private func profileSection(_ title: String, profiles: [ServerProfile]) -> some View {
        if !profiles.isEmpty {
            Section(title) {
                ForEach(profiles) { profile in
                    NavigationLink {
                        SessionView(hostname: profile.hostname, port: profile.port, options: profile.options)
                    } label: {
                        HStack {
                            Image(systemName: profile.isFavorite ? "star.fill" : "bookmark.fill")
                                .foregroundStyle(profile.isFavorite ? Color.orange : Color.blue)
                            VStack(alignment: .leading) {
                                Text(profile.name)
                                Text(profile.options.transportLabel + (profile.options.viewOnly ? " · View Only" : ""))
                                    .font(.caption).foregroundStyle(.secondary)
                                Text(verbatim: "\(profile.hostname):\(profile.port)")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .swipeActions(edge: .leading) {
                        Button {
                            var changed = profile
                            changed.isFavorite.toggle()
                            ProfileStore.update(changed)
                            reloadProfiles()
                        } label: {
                            Label(profile.isFavorite ? "Unfavorite" : "Favorite",
                                  systemImage: profile.isFavorite ? "star.slash" : "star")
                        }.tint(.orange)
                    }
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        Button(role: .destructive) {
                            ProfileStore.delete(profile)
                            reloadProfiles()
                        } label: { Label("Delete", systemImage: "trash") }
                        Button { editing = profile } label: {
                            Label("Edit", systemImage: "pencil")
                        }.tint(.blue)
                    }
                    .contextMenu {
                        Button("Edit Profile") { editing = profile }
                    }
                }
            }
        }
    }

    private func vpnRow(_ host: VPNHost, _ label: VPNHostLabel) -> some View {
        NavigationLink {
            CreateConnectionView(profile: host.savedProfile(in: savedProfiles),
                                 seed: host.draft, onSaved: reloadProfiles)
        } label: { label }
    }
}

// MARK: - Create Connection

struct CreateConnectionView: View {
    let profile: ServerProfile?
    let canConnect: Bool
    let onSaved: () -> Void
    @State private var isFavorite = false
    @ObservedObject private var settings = ConnectionSettings.shared
    @State private var options: SessionOptions
    @State private var forgotPassword = false
    @State private var deletionFailed = false
    @State private var conflict = false

    init(profile: ServerProfile? = nil, seed: ServerProfile? = nil, onSaved: @escaping () -> Void) {
        self.profile = profile
        canConnect = profile == nil || seed != nil
        let profile = profile ?? seed
        _options = State(initialValue: profile?.options ?? SessionOptions())
        self.onSaved = onSaved
        _name = State(initialValue: profile?.name ?? "")
        _hostname = State(initialValue: profile?.hostname ?? "")
        _port = State(initialValue: String(profile?.port ?? 5900))
        _isFavorite = State(initialValue: profile?.isFavorite ?? false)
    }

    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var hostname = ""
    @State private var port = "5900"
    @State private var username = ""
    @State private var password = ""
    @State private var navigateToSession = false

    private var host: String { hostname.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var portNumber: UInt16? { RemoteInput.port(port) }

    var body: some View {
        Form {
            Section("Server") {
                TextField("Display Name", text: $name)
                TextField("Hostname or IP", text: $hostname)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                TextField("Port", text: $port)
                    .keyboardType(.numberPad)
            }

            Toggle("Favorite", isOn: $isFavorite)

            Section {
                Picker("Transport", selection: $options.transport) {
                    ForEach([VNCTransport.plain, .directTLS, .veNCrypt], id: \.self) { mode in
                        Text(mode.label).tag(mode)
                    }
                }
            } footer: {
                switch options.transport {
                case .plain:
                    Text("VNC traffic is unencrypted. Use a trusted network or VPN.")
                case .directTLS:
                    Text("Requires TLS before VNC and a trusted certificate for this host. No fallback to plain VNC.")
                case .veNCrypt:
                    Text("Requires RFB 3.8, VeNCrypt 0.2 with X509Vnc, a trusted certificate for this host and a VNC password. No fallback to plain VNC.")
                }
            }

            Section {
                Toggle("View Only", isOn: $options.viewOnly)
                if !options.viewOnly && settings.isClipboardRedirectionEnabled {
                    Toggle("Sync Text Clipboard", isOn: $options.clipboard)
                }
            } footer: {
                if options.viewOnly {
                    Text("Keyboard, pointer and clipboard sharing are disabled. You can still zoom and pan.")
                } else if !settings.isClipboardRedirectionEnabled {
                    Text("To share text with this server, allow clipboard sync in Settings first.")
                } else {
                    Text("Sync shares clipboard text in both directions, including text already copied when you connect.")
                }
            }

            if let profile {
                Button(forgotPassword ? "Password Forgotten" : "Forget Saved Password", role: .destructive) {
                    forgotPassword = CredentialStore.delete(host: profile.hostname, port: profile.port, transport: profile.options.transport)
                    deletionFailed = !forgotPassword
                }
                .disabled(forgotPassword)
                if deletionFailed {
                    Text("Couldn’t remove the saved password. Try again.").foregroundStyle(.red)
                }
            }

            if profile == nil {
                Section("Authentication") {
                    if options.transport != .veNCrypt {
                        TextField("Username", text: $username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                    SecureField("Password", text: $password)
                }
            }

            if let portValue = portNumber {
                Section {
                    Button(profile == nil ? "Save Profile" : "Save Changes") {
                        saveProfile(portValue)
                    }
                    .disabled(host.isEmpty)

                    if canConnect {
                        Button("Connect") {
                            if !username.isEmpty || !password.isEmpty {
                                CredentialStore.stage(host: host, port: portValue, username: username, password: password, transport: options.transport)
                            }
                            navigateToSession = true
                        }
                        .disabled(host.isEmpty)
                    }
                }
            } else {
                Text("Enter a port from 1 to 65535.").foregroundStyle(.red)
            }
        }
        .onChange(of: options.transport) { _ in
            username = ""
            password = ""
        }
        .navigationTitle(profile == nil ? "New Connection" : "Edit Profile")
        .alert("Server already saved", isPresented: $conflict) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Edit the existing profile for this host and port.")
        }
        .navigationDestination(isPresented: $navigateToSession) {
            if let portNumber {
                SessionView(hostname: host, port: portNumber, options: options)
            }
        }
    }

    private func saveProfile(_ portValue: UInt16) {
        var updated = ServerProfile(name: name.isEmpty ? host : name, hostname: host, port: portValue)
        updated.isFavorite = isFavorite
        updated.options = options
        guard let profiles = ProfileStore.replacing(profile, with: updated, in: ProfileStore.loadAll()) else {
            conflict = true
            return
        }
        ProfileStore.saveAll(profiles)
        if let profile, profile.hostname != host || profile.port != portValue || profile.options.transport != options.transport {
            CredentialStore.delete(host: profile.hostname, port: profile.port, transport: profile.options.transport)
        }
        if !username.isEmpty || !password.isEmpty {
            CredentialStore.stage(host: host, port: portValue, username: username, password: password, transport: options.transport)
        }
        onSaved()
        dismiss()
    }
}
#endif
