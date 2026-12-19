#if canImport(Network) && canImport(Combine)
import Combine
import Darwin
import Foundation
import Network

// The system may report the destination of a point-to-point interface. This
// does not identify its provider, and a subnet mask says nothing about peers.
struct TunnelAddresses {
    var local = Set<String>()
    var destinations = Set<String>()

    var candidates: [VPNHost] {
        destinations.subtracting(local).sorted().compactMap { raw in
            guard let host = try? VPNHost.parse(raw, source: .tunnel).first,
                  let ip = IPv4Address(raw)?.rawValue ?? IPv6Address(raw)?.rawValue,
                  !(ip.count == 4 && (ip[0] == 127 || ip.starts(with: [169, 254]))),
                  !(ip.count == 16 && (ip[0] == 0xfe && ip[1] & 0xc0 == 0x80)),
                  raw != "::1", raw != "100.100.100.100", raw != "fd7a:115c:a1e0::53" else { return nil }
            return host
        }
    }

    static func current() -> Self {
        var result = Self()
        var interfaces: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&interfaces) == 0, let first = interfaces else { return result }
        defer { freeifaddrs(first) }
        func numeric(_ address: UnsafeMutablePointer<sockaddr>?) -> String? {
            guard let address, [AF_INET, AF_INET6].contains(Int32(address.pointee.sa_family)) else { return nil }
            var text = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            guard getnameinfo(address, socklen_t(address.pointee.sa_len), &text, socklen_t(text.count),
                              nil, 0, NI_NUMERICHOST) == 0 else { return nil }
            return String(cString: text)
        }
        var cursor: UnsafeMutablePointer<ifaddrs>? = first
        while let item = cursor?.pointee {
            cursor = item.ifa_next
            guard let local = numeric(item.ifa_addr) else { continue }
            result.local.insert(local)
            let flags = Int32(bitPattern: item.ifa_flags)
            guard flags & IFF_UP != 0, flags & IFF_POINTOPOINT != 0,
                  String(cString: item.ifa_name).hasPrefix("utun"),
                  let remote = numeric(item.ifa_dstaddr) else { continue }
            result.destinations.insert(remote)
        }
        return result
    }
}

@available(iOS 16, tvOS 16, watchOS 10, macOS 12, *)
@MainActor
public final class VPNDiscovery: ObservableObject {
    public static let shared = VPNDiscovery()
    @Published public private(set) var online: [VPNHost] = []
    @Published public private(set) var tunnel: [VPNHost] = []
    @Published private(set) var directory: [VPNHost] = []
    private var expiration: Task<Void, Never>?

    public init() {}

    var suggestions: [VPNHost] {
        let known = Set(directory.flatMap { [$0.address, $0.name] })
        return directory + online.filter { !known.contains($0.address) }
    }

    // Shortcuts runs in the app process. Never save or merge this temporary
    // list into the user's address book or the Keychain-backed directory.
    public func replaceOnlineDevices(_ addresses: [String]) throws {
        clearOnlineDevices()
        guard !addresses.isEmpty else { return }
        let hosts = try VPNHost.shortcutDevices(addresses)
        let local = TunnelAddresses.current().local
        online = hosts.filter { !local.contains($0.address) }
        expiration = Task { [weak self] in
            do { try await Task.sleep(nanoseconds: 300_000_000_000) } catch { return }
            self?.clearOnlineDevices()
        }
    }

    public func clearOnlineDevices() {
        expiration?.cancel()
        expiration = nil
        online = []
    }

    public func refreshTunnel() {
        tunnel = TunnelAddresses.current().candidates
    }

    #if os(iOS) || os(tvOS) || os(watchOS)
    func refreshDirectory() async {
        directory = []
        guard let login = try? TailnetKeychain.read() else { return }
        let local = TunnelAddresses.current().local
        let result = try? await TailscaleDirectory.fetch(login, onlineOnly: true)
        guard !Task.isCancelled else { return }
        directory = (result ?? []).filter { !local.contains($0.address) }
    }

    func clearDirectory() { directory = [] }
    #endif
}
#endif
