#if canImport(Network)
import Foundation
import Network

public enum VPNSource: String, Codable, CaseIterable, Sendable {
    case tailscale = "Tailscale"
    case wireGuard = "WireGuard"
}

public struct VPNHost: Hashable, Identifiable, Codable, Sendable {
    public let source: VPNSource
    public let name: String
    public let address: String
    public var id: String { source.rawValue + ":" + address }

    public func savedProfile(in profiles: [ServerProfile]) -> ServerProfile? {
        let matches = profiles.filter {
            $0.hostname.caseInsensitiveCompare(address) == .orderedSame ||
            (source == .tailscale && name.hasSuffix(".ts.net") &&
             $0.hostname.caseInsensitiveCompare(name) == .orderedSame)
        }
        return matches.first(where: { $0.port == 5900 }) ?? (matches.count == 1 ? matches[0] : nil)
    }

    public var draft: ServerProfile { ServerProfile(name: name, hostname: address, port: 5900) }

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

    static func devices(_ data: Data) throws -> [VPNHost] {
        struct Reply: Decodable { let devices: [Device] }
        struct Device: Decodable {
            let authorized: Bool
            let name: String?
            let addresses: [String]?
        }
        let response = try JSONDecoder().decode(Reply.self, from: data)
        var seen = Set<String>()
        return response.devices.compactMap { device -> VPNHost? in
            guard device.authorized, let addresses = device.addresses else { return nil }
            let v4 = addresses.first { address in
                guard let ip = IPv4Address(address), !address.contains("%") else { return false }
                return ip.rawValue[0] == 100 && (64...127).contains(ip.rawValue[1])
            }
            let v6 = addresses.first { address in
                guard let ip = IPv6Address(address), !address.contains("%") else { return false }
                return ip.rawValue.starts(with: [0xfd, 0x7a, 0x11, 0x5c, 0xa1, 0xe0])
            }
            guard let ip = v4 ?? v6, seen.insert(ip).inserted else { return nil }
            let dns = (device.name ?? "").lowercased()
            return VPNHost(source: .tailscale, name: validName(dns) ? dns : ip, address: ip)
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

    static func fetch(_ login: TailscaleLogin, request: Request = send) async throws -> [VPNHost] {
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
        return try VPNHost.devices(await request(devices))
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
