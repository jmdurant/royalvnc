#if os(iOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct ConnectView: View {
    @StateObject private var browser = BonjourBrowser()
    @State private var editing: ServerProfile?
    @State private var savedProfiles: [ServerProfile] = []

    var body: some View {
        NavigationStack {
            List {
                // Nearby Servers (Bonjour)
                if !browser.servers.isEmpty {
                    Section("Nearby Servers") {
                        ForEach(browser.servers) { server in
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
                } else if browser.isSearching {
                    Section("Nearby Servers") {
                        HStack {
                            ProgressView()
                            Text("Searching...")
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                profileSection("Favorites", profiles: savedProfiles.filter { $0.isFavorite })
                profileSection("Saved", profiles: savedProfiles.filter { !$0.isFavorite })

                // Create New Connection
                Section {
                    NavigationLink {
                        CreateConnectionView(onSaved: reloadProfiles)
                    } label: {
                        Label("Create VNC Connection", systemImage: "plus.circle")
                    }
                }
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
                        SessionView(hostname: profile.hostname, port: profile.port)
                    } label: {
                        HStack {
                            Image(systemName: profile.isFavorite ? "star.fill" : "bookmark.fill")
                                .foregroundStyle(profile.isFavorite ? Color.orange : Color.blue)
                            VStack(alignment: .leading) {
                                Text(profile.name)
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
}

// MARK: - Create Connection

struct CreateConnectionView: View {
    let profile: ServerProfile?
    let onSaved: () -> Void
    @State private var isFavorite = false
    @State private var conflict = false

    init(profile: ServerProfile? = nil, onSaved: @escaping () -> Void) {
        self.profile = profile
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

            if profile == nil {
                Section("Authentication") {
                    TextField("Username", text: $username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Password", text: $password)
                }
            }

            if let portValue = portNumber {
                Section {
                    Button(profile == nil ? "Save Profile" : "Save Changes") {
                        saveProfile(portValue)
                    }
                    .disabled(host.isEmpty)

                    if profile == nil {
                        Button("Connect") {
                            if !username.isEmpty || !password.isEmpty {
                                CredentialStore.stage(host: host, port: portValue, username: username, password: password)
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
        .navigationTitle(profile == nil ? "New Connection" : "Edit Profile")
        .alert("Server already saved", isPresented: $conflict) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Edit the existing profile for this host and port.")
        }
        .navigationDestination(isPresented: $navigateToSession) {
            if let portNumber {
                SessionView(hostname: host, port: portNumber)
            }
        }
    }

    private func saveProfile(_ portValue: UInt16) {
        var updated = ServerProfile(name: name.isEmpty ? host : name, hostname: host, port: portValue)
        updated.isFavorite = isFavorite
        guard let profiles = ProfileStore.replacing(profile, with: updated, in: ProfileStore.loadAll()) else {
            conflict = true
            return
        }
        ProfileStore.saveAll(profiles)
        if let profile, profile.hostname != host || profile.port != portValue {
            CredentialStore.delete(host: profile.hostname, port: profile.port)
        }
        if !username.isEmpty || !password.isEmpty {
            CredentialStore.stage(host: host, port: portValue, username: username, password: password)
        }
        onSaved()
        dismiss()
    }
}
#endif
