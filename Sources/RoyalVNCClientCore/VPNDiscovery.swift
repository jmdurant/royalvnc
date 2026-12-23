#if canImport(Network)
import Darwin
import Foundation
import Network

// Interface addresses are used only to exclude this device from results.
enum LocalAddresses {
    static func current() -> Set<String> {
        var result = Set<String>()
        var interfaces: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&interfaces) == 0, let first = interfaces else { return [] }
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
            result.insert(local)
        }
        return result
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
}
#endif
