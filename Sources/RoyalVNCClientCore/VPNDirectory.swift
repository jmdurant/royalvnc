#if canImport(Network)
import Foundation
import Network

public enum VPNSource: String, Codable, CaseIterable, Sendable {
    case tailscale = "Tailscale"
    case wireGuard = "WireGuard"
    case tunnel = "Tunnel Addresses"
    case saved = "Saved"
    case nearby = "Nearby"
}

public struct VPNHost: Hashable, Identifiable, Codable, Sendable {
    public let source: VPNSource
    public let name: String
    public let address: String
    var directoryOnline: Bool?
    // Search results retain the exact endpoint, including multiple displays on a single host.
    var resultPort: UInt16?
    public var id: String { source.rawValue + ":" + address }

    public func savedProfile(in profiles: [ServerProfile]) -> ServerProfile? {
        if let resultPort {
            return profiles.first {
                $0.port == resultPort && $0.hostname.caseInsensitiveCompare(address) == .orderedSame
            }
        }
        let matches = profiles.filter {
            $0.hostname.caseInsensitiveCompare(address) == .orderedSame ||
            (source == .tailscale && name.hasSuffix(".ts.net") &&
             $0.hostname.caseInsensitiveCompare(name) == .orderedSame)
        }
        return matches.first(where: { $0.port == 5900 }) ?? (matches.count == 1 ? matches[0] : nil)
    }

    public var draft: ServerProfile { ServerProfile(name: name, hostname: address, port: resultPort ?? 5900) }

    // Accept host routes only. An AllowedIPs subnet is a route, not a list of servers.
    static func parse(_ text: String, source: VPNSource) throws -> [VPNHost] {
        let parts = text.split(whereSeparator: { $0 == "," || $0.isNewline })
        guard !parts.isEmpty, parts.count <= 100, text.utf8.count <= 8192 else { throw DirectoryError.host }
        var seen = Set<String>()
        return try parts.compactMap { part in
            let raw = part.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let address: String
            if let ip = ipv4(raw, suffix: "/32") {
                address = ip
            } else if let ip = ipv6(raw, suffix: "/128") {
                address = ip
            } else {
                guard validName(raw), !raw.hasPrefix("tskey-") else { throw DirectoryError.host }
                address = raw
            }
            guard seen.insert(address).inserted else { return nil }
            return VPNHost(source: source, name: address, address: address)
        }
    }

    private static func validName(_ value: String) -> Bool {
        let labels = value.split(separator: ".", omittingEmptySubsequences: false)
        return !value.isEmpty && value.utf8.count <= 253 &&
            labels.last?.contains(where: { $0.isLetter }) == true &&
            labels.allSatisfy { label in
                (1...63).contains(label.utf8.count) && label.first != "-" && label.last != "-" &&
                label.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
            }
    }

    private static func ipv4(_ raw: String, suffix: String) -> String? {
        let value = raw.hasSuffix(suffix) ? String(raw.dropLast(suffix.count)) : raw
        guard !value.contains("%"), let ip = IPv4Address(value), ip.debugDescription == value,
              !ip.isMulticast, ip.rawValue.first != 0, value != "255.255.255.255" else { return nil }
        return value
    }

    private static func ipv6(_ raw: String, suffix: String) -> String? {
        let value = raw.hasSuffix(suffix) ? String(raw.dropLast(suffix.count)) : raw
        guard !value.contains("%"), let ip = IPv6Address(value),
              !ip.isMulticast, ip.rawValue.contains(where: { $0 != 0 }) else { return nil }
        return ip.debugDescription
    }

    private static func tailscaleIP(_ value: String) -> String? {
        guard !value.contains("%") else { return nil }
        if let ip = IPv4Address(value), ip.debugDescription == value,
           ip.rawValue[0] == 100, (64...127).contains(ip.rawValue[1]),
           !value.hasPrefix("100.100.100."), !value.hasPrefix("100.100.0."),
           !value.hasPrefix("100.115.92."), !value.hasPrefix("100.115.93.") {
            return value
        }
        if let ip = IPv6Address(value), ip.rawValue.starts(with: [0xfd, 0x7a, 0x11, 0x5c, 0xa1, 0xe0]),
           ip.debugDescription != "fd7a:115c:a1e0::53" { return ip.debugDescription }
        return nil
    }

    static func shortcutDevices(_ input: [String]) throws -> [VPNHost] {
        guard input.count <= 1000, input.reduce(0, { $0 + $1.utf8.count }) <= 65536 else {
            throw DirectoryError.host
        }
        var seen = Set<String>()
        let fields = input.flatMap { $0.split(whereSeparator: { $0 == "," || $0.isNewline }) }
        guard fields.count <= 1000 else { throw DirectoryError.host }
        return try fields.compactMap { field in
            var value = field.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if value.hasSuffix(".ts.net.") { value.removeLast() }
            let host: String
            if let address = tailscaleIP(value) {
                host = address
            } else if value.hasSuffix(".ts.net"), validName(value), !value.hasPrefix("tskey-") {
                host = value
            } else { throw DirectoryError.host }
            guard seen.insert(host).inserted else { return nil }
            return VPNHost(source: .tailscale, name: host, address: host)
        }
    }

    static func devices(_ data: Data, onlineOnly: Bool = false, excluding local: Set<String> = []) throws -> [VPNHost] {
        struct Reply: Decodable { let devices: [Device] }
        struct Device: Decodable {
            let authorized: Bool
            let connectedToControl: Bool?
            let name: String?
            let addresses: [String]?
        }
        let response = try JSONDecoder().decode(Reply.self, from: data)
        var seen = Set<String>()
        return response.devices.compactMap { device -> VPNHost? in
            guard device.authorized, !onlineOnly || device.connectedToControl == true,
                  let addresses = device.addresses else { return nil }
            let ips = addresses.compactMap(tailscaleIP)
            // Check both families before choosing the preferred address for this device.
            guard local.isDisjoint(with: ips),
                  let ip = ips.first(where: { !$0.contains(":") }) ?? ips.first,
                  seen.insert(ip).inserted else { return nil }
            let dns = (device.name ?? "").lowercased()
            return VPNHost(source: .tailscale, name: validName(dns) ? dns : ip, address: ip,
                           directoryOnline: device.connectedToControl == true)
        }.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }
}

enum DirectoryError: Error {
    case host, authentication, unavailable, storage
    var message: String {
        switch self {
        case .host: return "Enter individual hostnames or IPs, up to 100 at a time. Omit ports, subnets and VPN keys."
        case .authentication: return "Check the Tailscale client ID, secret and devices:core:read permission."
        case .unavailable: return "Couldn’t load Tailscale devices. Check your connection and refresh."
        case .storage: return "Couldn’t access this device’s secure storage."
        }
    }
}

struct TailscaleLogin: Codable, Sendable {
    let clientID: String
    let secret: String
}

@available(macOS 12, iOS 15, tvOS 15, watchOS 8, *)
enum TailscaleDirectory {
    typealias Request = (URLRequest) async throws -> Data

    static func fetch(_ login: TailscaleLogin, onlineOnly: Bool = false, request: Request = send) async throws -> [VPNHost] {
        struct Token: Decodable { let access_token: String }
        var grant = URLRequest(url: URL(string: "https://api.tailscale.com/api/v2/oauth/token")!)
        grant.httpMethod = "POST"
        grant.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        let fields = [("grant_type", "client_credentials"), ("scope", "devices:core:read"),
                      ("client_id", login.clientID), ("client_secret", login.secret)]
        grant.httpBody = Data(fields.map { key, value in
            key + "=" + (value.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "")
        }.joined(separator: "&").utf8)
        let response = try await request(grant)
        let token = try JSONDecoder().decode(Token.self, from: response).access_token
        guard !token.isEmpty, token.utf8.allSatisfy({ (33...126).contains($0) }) else {
            throw DirectoryError.authentication
        }
        try Task.checkCancellation()
        var devices = URLRequest(url: URL(string: "https://api.tailscale.com/api/v2/tailnet/-/devices")!)
        devices.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        let data = try await request(devices)
        return try VPNHost.devices(data, onlineOnly: onlineOnly, excluding: TunnelAddresses.current().local)
    }

    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    private static func send(_ request: URLRequest) async throws -> Data {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForResource = 20
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        let session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (data, response) = try await session.data(for: request)
        let code = (response as? HTTPURLResponse)?.statusCode
        if code == 400 || code == 401 || code == 403 { throw DirectoryError.authentication }
        guard code == 200 else { throw DirectoryError.unavailable }
        return data
    }
}
#endif
