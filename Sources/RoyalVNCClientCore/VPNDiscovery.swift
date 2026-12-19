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
    private(set) var localTunnel = Set<String>()

    mutating func observe(local address: String, interface: String, flags: Int32, destination: String?) {
        // Every local address is ineligible as a remote destination, including Wi-Fi and cellular.
        local.insert(address)
        guard interface.hasPrefix("utun"), flags & IFF_UP != 0,
              flags & IFF_POINTOPOINT != 0, flags & IFF_LOOPBACK == 0 else { return }
        // A tunnel can report its own address at both ends or omit the destination.
        if Self.isPrivateTunnelIP(address) { localTunnel.insert(address) }
        if let destination { destinations.insert(destination) }
    }

    private static func isPrivateTunnelIP(_ value: String) -> Bool {
        guard !value.contains("%") else { return false }
        if let ip = IPv4Address(value)?.rawValue {
            return ip[0] == 10 || ip.starts(with: [192, 168]) ||
                (ip[0] == 172 && (16...31).contains(ip[1])) ||
                (ip[0] == 100 && (64...127).contains(ip[1]) && value != "100.100.100.100")
        }
        guard let ip = IPv6Address(value) else { return false }
        return ip.rawValue[0] & 0xfe == 0xfc && ip.debugDescription != "fd7a:115c:a1e0::53"
    }

    static func isRemoteIP(_ raw: String) -> Bool {
        if let ip = IPv4Address(raw) {
            return !ip.isLoopback && !ip.isLinkLocal && !ip.isMulticast &&
                ip.rawValue[0] != 0 && ip.rawValue[0] < 224 && raw != "100.100.100.100"
        }
        guard let ip = IPv6Address(raw) else { return false }
        return !ip.isLoopback && !ip.isLinkLocal && !ip.isMulticast && !ip.isIPv4Mapped &&
            ip.rawValue.contains { $0 != 0 } && ip.debugDescription != "fd7a:115c:a1e0::53"
    }

    var candidates: [VPNHost] {
        destinations.subtracting(local).sorted().filter(Self.isRemoteIP).compactMap {
            try? VPNHost.parse($0, source: .tunnel).first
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
            let flags = Int32(bitPattern: item.ifa_flags)
            result.observe(local: local, interface: String(cString: item.ifa_name), flags: flags,
                           destination: flags & IFF_POINTOPOINT != 0 ? numeric(item.ifa_dstaddr) : nil)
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
    @Published private(set) var localTunnelAddresses: [String] = []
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
        let addresses = TunnelAddresses.current()
        localTunnelAddresses = addresses.localTunnel.sorted()
        tunnel = addresses.candidates
    }

    #if os(iOS) || os(tvOS) || os(watchOS)
    func refreshDirectory() async {
        directory = []
        guard let login = try? TailnetKeychain.read() else { return }
        let result = try? await TailscaleDirectory.fetch(login, onlineOnly: true)
        guard !Task.isCancelled else { return }
        directory = result ?? []
    }

    func clearDirectory() { directory = [] }
    #endif
}
#endif
