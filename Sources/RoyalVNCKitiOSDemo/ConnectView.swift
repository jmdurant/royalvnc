#if os(iOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct ConnectView: View {
    @StateObject private var browser = BonjourBrowser()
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

                // Saved Profiles
                if !savedProfiles.isEmpty {
                    Section("Saved") {
                        ForEach(savedProfiles) { profile in
                            NavigationLink {
                                SessionView(hostname: profile.hostname, port: profile.port)
                            } label: {
                                HStack {
                                    Image(systemName: "bookmark.fill")
                                        .font(.title3)
                                        .foregroundStyle(.blue)
                                    VStack(alignment: .leading) {
                                        Text(profile.name)
                                            .font(.body)
                                        Text(verbatim: "\(profile.hostname):\(profile.port)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                        .onDelete(perform: deleteProfiles)
                    }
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

    private func deleteProfiles(at offsets: IndexSet) {
        for index in offsets {
            ProfileStore.delete(savedProfiles[index])
        }
        reloadProfiles()
    }
}

// MARK: - Create Connection

struct CreateConnectionView: View {
    var onSaved: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var hostname = ""
    @State private var port = "5900"
    @State private var username = ""
    @State private var password = ""
    @State private var navigateToSession = false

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

            Section("Authentication") {
                TextField("Username", text: $username)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                SecureField("Password", text: $password)
            }

            if let portValue = portNumber {
                Section {
                    Button("Save Profile") {
                        saveProfile(portValue)
                    }
                    .disabled(hostname.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                    Button("Connect") {
                        if !username.isEmpty || !password.isEmpty {
                            CredentialStore.stage(host: hostname, port: portValue, username: username, password: password)
                        }
                        navigateToSession = true
                    }
                    .disabled(hostname.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            } else {
                Text("Enter a port from 1 to 65535.").foregroundStyle(.red)
            }
        }
        .navigationTitle("New Connection")
        .navigationDestination(isPresented: $navigateToSession) {
            if let portNumber {
                SessionView(hostname: hostname, port: portNumber)
            }
        }
    }

    private func saveProfile(_ portValue: UInt16) {
        let profile = ServerProfile(
            name: name.isEmpty ? hostname : name,
            hostname: hostname,
            port: portValue
        )
        ProfileStore.add(profile)

        if !username.isEmpty || !password.isEmpty {
            CredentialStore.stage(host: hostname, port: portValue, username: username, password: password)
        }

        onSaved()
        dismiss()
    }
}
#endif
