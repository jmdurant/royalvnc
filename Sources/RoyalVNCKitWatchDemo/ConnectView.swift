#if os(watchOS)
import RoyalVNCClientCore
import SwiftUI

struct ConnectView: View {
    @StateObject private var browser = BonjourBrowser()
    @State private var savedProfiles: [ServerProfile] = []

    var body: some View {
        NavigationStack {
            List {
                NavigationLink {
                    CreateConnectionView(onSaved: reloadProfiles)
                } label: {
                    Label("New Server", systemImage: "plus.circle")
                }
                NavigationLink {
                    VPNHostsView(profiles: savedProfiles, searchOnOpen: true, destination: vpnRow)
                } label: {
                    Label("Find VNC Servers", systemImage: "magnifyingglass")
                }
                .accessibilityIdentifier("vpn.search")
                NavigationLink {
                    VPNHostsView(profiles: savedProfiles, destination: vpnRow)
                } label: {
                    Label("Tailscale Directory", systemImage: "network")
                }
                if !savedProfiles.isEmpty {
                    Section("Saved") {
                        ForEach(savedProfiles) { profile in
                            serverLink(profile.name, host: profile.hostname, port: profile.port, options: profile.options)
                                .accessibilityIdentifier("watch.saved.\(profile.hostname).\(profile.port)")
                        }
                        .onDelete { indices in
                            for index in indices { ProfileStore.delete(savedProfiles[index]) }
                            reloadProfiles()
                        }
                    }
                }
                VPNNearbySection(row: vpnRow)
                if !browser.servers.isEmpty {
                    Section("Nearby · Plain VNC") {
                        ForEach(browser.servers) { server in
                            serverLink(server.name, host: server.host, port: server.port, options: SessionOptions())
                        }
                    }
                }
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
                NavigationLink {
                    SettingsView()
                } label: {
                    Label("Settings", systemImage: "gearshape")
                }
            }
            .navigationTitle("Desktop")
            .onAppear {
                browser.startBrowsing()
                reloadProfiles()
            }
            .onDisappear { browser.stopBrowsing() }
        }
    }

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

    private func vpnRow(_ host: VPNHost, _ label: VPNHostLabel) -> some View {
        NavigationLink {
            CreateConnectionView(seed: host.savedProfile(in: savedProfiles) ?? host.draft,
                                 onSaved: reloadProfiles)
        } label: { label }
    }
}
#endif
