#if os(watchOS)
import RoyalVNCClientCore
import SwiftUI

struct ConnectView: View {
#if targetEnvironment(simulator)
    @StateObject private var browser = BonjourBrowser()
    @State private var savedProfiles: [ServerProfile] = []
#endif

    var body: some View {
        NavigationStack {
            List {
                NavigationLink {
                    SessionView(hostname: nil, port: 0)
                } label: {
                    Label("Practice", systemImage: "hand.tap.fill").foregroundStyle(.cyan)
                }
                NavigationLink {
                    ControlsInfoView()
                } label: {
                    Label("Controls", systemImage: "digitalcrown.arrow.clockwise")
                }
#if targetEnvironment(simulator)
                NavigationLink {
                    CreateConnectionView(onSaved: reloadProfiles)
                } label: {
                    Label("New Server", systemImage: "plus.circle")
                }
                if !savedProfiles.isEmpty {
                    Section("Saved") {
                        ForEach(savedProfiles) { profile in
                            serverLink(profile.name, host: profile.hostname, port: profile.port, options: profile.options)
                        }
                        .onDelete { indices in
                            for index in indices { ProfileStore.delete(savedProfiles[index]) }
                            reloadProfiles()
                        }
                    }
                }
                if !browser.servers.isEmpty {
                    Section("Nearby · Plain VNC") {
                        ForEach(browser.servers) { server in
                            serverLink(server.name, host: server.host, port: server.port, options: SessionOptions())
                        }
                    }
                }
                NavigationLink {
                    SettingsView()
                } label: {
                    Label("Settings", systemImage: "gearshape")
                }
#else
                Section("Offline practice") {
                    Text("Try the controls here. For live VNC sessions, use DesktopOnDemand on iPhone or iPad.")
                        .font(.caption)
                }
#endif
            }
            .navigationTitle("Desktop")
#if targetEnvironment(simulator)
            .onAppear {
                browser.startBrowsing()
                reloadProfiles()
            }
            .onDisappear { browser.stopBrowsing() }
#endif
        }
    }

#if targetEnvironment(simulator)
    private func serverLink(_ name: String, host: String, port: UInt16, options: SessionOptions) -> some View {
        NavigationLink {
            SessionView(hostname: host, port: port, options: options)
        } label: {
            VStack(alignment: .leading) {
                Text(name).lineLimit(2)
                Text(verbatim: "\(host):\(port)").lineLimit(1).truncationMode(.middle)
                    .font(.caption2).foregroundStyle(.secondary)
                Text(options.transportLabel).font(.caption2).foregroundStyle(.cyan)
            }
        }
    }

    private func reloadProfiles() {
        savedProfiles = ProfileStore.loadAll()
    }
#endif
}
#endif
