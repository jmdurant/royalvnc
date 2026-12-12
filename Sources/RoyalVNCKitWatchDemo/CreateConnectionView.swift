#if os(watchOS)
import RoyalVNCClientCore
import SwiftUI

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

                TextField("Hostname", text: $hostname)
                    .textInputAutocapitalization(.never)
                    .disableAutocorrection(true)

                TextField("Port", text: $port)
            }

            Section("Authentication") {
                TextField("Username", text: $username)
                    .textInputAutocapitalization(.never)
                    .disableAutocorrection(true)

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
        .onChange(of: hostname) { newValue in
            if name.isEmpty || name == previousHostname(newValue) {
                name = newValue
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

        // Keep credentials in memory until authentication succeeds
        if !username.isEmpty || !password.isEmpty {
            CredentialStore.stage(
                host: hostname,
                port: portValue,
                username: username,
                password: password
            )
        }

        onSaved()
        dismiss()
    }

    private func previousHostname(_ current: String) -> String {
        // When hostname changes character by character, the name tracks it
        // unless the user has manually edited the name
        String(current.dropLast())
    }
}
#endif
