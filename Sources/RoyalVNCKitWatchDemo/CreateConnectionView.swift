#if os(watchOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct CreateConnectionView: View {
    var onSaved: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var options = SessionOptions()
    @State private var name = ""
    @State private var hostname = ""
    @State private var port = "5900"
    @State private var username = ""
    @State private var password = ""
    @State private var navigateToSession = false
    @State private var conflict = false

    init(seed: ServerProfile? = nil, onSaved: @escaping () -> Void) {
        self.onSaved = onSaved
        if let seed {
            _options = State(initialValue: seed.options)
            _name = State(initialValue: seed.name)
            _hostname = State(initialValue: seed.hostname)
            _port = State(initialValue: String(seed.port))
        }
#if DEBUG && targetEnvironment(simulator)
        if let value = ProcessInfo.processInfo.environment["WATCH_TEST_LOOPBACK_PORT"],
           let testPort = RemoteInput.port(value) {
            _hostname = State(initialValue: "127.0.0.1")
            _port = State(initialValue: String(testPort))
        }
#endif
    }

    private var host: String { hostname.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var portNumber: UInt16? { RemoteInput.port(port) }

    var body: some View {
        Form {
            Section("Server") {
                TextField("Display Name", text: $name)

                TextField("Hostname", text: $hostname)
                    .accessibilityIdentifier("watch.server.hostname")
                    .textInputAutocapitalization(.never)
                    .disableAutocorrection(true)

                TextField("Port", text: $port)
            }

            Section {
                Picker("Transport", selection: $options.transport) {
                    ForEach([VNCTransport.plain, .directTLS, .veNCrypt], id: \.self) { mode in
                        Text(mode.label).tag(mode)
                    }
                }.pickerStyle(.navigationLink)
                Toggle("View Only", isOn: $options.viewOnly)
            }
            Section("Authentication") {
                if options.transport != .veNCrypt {
                    TextField("Username", text: $username)
                        .textInputAutocapitalization(.never)
                        .disableAutocorrection(true)
                }

                SecureField("Password", text: $password)
            }

            if let portValue = portNumber {
                Section {
                    Button("Save Profile") {
                        saveProfile(portValue)
                    }
                    .disabled(host.isEmpty)

                    Button("Connect") {
                        if !username.isEmpty || !password.isEmpty {
                            CredentialStore.stage(host: host, port: portValue, username: username, password: password, transport: options.transport)
                        }
                        navigateToSession = true
                    }
                    .disabled(host.isEmpty)
                }
            } else {
                Text("Enter a port from 1 to 65535.").foregroundStyle(.red)
            }
        }
        .navigationTitle("New Connection")
        .alert("Server already saved", isPresented: $conflict) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Connect now or choose a different host or port to save a new profile.")
        }
        .navigationDestination(isPresented: $navigateToSession) {
            if let portNumber {
                SessionView(hostname: host, port: portNumber, options: options)
            }
        }
        .onChange(of: options.transport) {
            username = ""
            password = ""
        }
    }

    private func saveProfile(_ portValue: UInt16) {
        var profile = ServerProfile(
            name: name.isEmpty ? host : name,
            hostname: host,
            port: portValue
        )
        profile.options = options
        guard let updated = ProfileStore.replacing(nil, with: profile, in: ProfileStore.loadAll()) else {
            conflict = true
            return
        }
        ProfileStore.saveAll(updated)

        // Keep credentials in memory until authentication succeeds
        if !username.isEmpty || !password.isEmpty {
            CredentialStore.stage(
                host: host,
                port: portValue,
                username: username,
                password: password, transport: options.transport
            )
        }

        onSaved()
        dismiss()
    }
}
#endif
