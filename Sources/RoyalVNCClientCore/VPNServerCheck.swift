#if canImport(Network) && canImport(Combine)
import Foundation
import Network
import RoyalVNCKit

/// Use the exact endpoint and transport offered in connection review.
struct VPNServerCheck: Equatable, Sendable, Identifiable {
    let host: VPNHost
    let hostname: String
    let port: UInt16
    let directTLS: Bool
    var id: String { "\(hostname.lowercased())|\(port)" }

    static func targets(_ hosts: [VPNHost], profiles: [ServerProfile], local: Set<String>,
                        nearby: [DiscoveredServer] = [], includeSaved: Bool = true) -> [Self] {
        var seen = local
        var endpoints = Set<String>()
        var checks = [Self]()
        func add(_ host: VPNHost, profile: ServerProfile?) {
            let hostname = profile?.hostname ?? host.address
            let port = profile?.port ?? host.resultPort ?? 5900
            guard port > 0, !hostname.isEmpty, hostname.lowercased() != "localhost",
                  !hostname.contains("/"), !local.contains(hostname.lowercased()) else { return }
            if IPv4Address(hostname) != nil || IPv6Address(hostname) != nil {
                guard TunnelAddresses.isRemoteIP(hostname) else { return }
            }
            var result = host
            result.resultPort = port
            let item = Self(host: result, hostname: hostname, port: port,
                            directTLS: profile?.options.transport == .directTLS)
            if endpoints.insert(item.id).inserted { checks.append(item) }
        }
        for host in hosts where host.directoryOnline != false {
            var aliases = [host.address]
            if host.source == .tailscale && host.name.hasSuffix(".ts.net") { aliases.append(host.name) }
            guard seen.isDisjoint(with: aliases) else { continue }
            seen.formUnion(aliases)
            let matching = profiles.filter { aliases.contains($0.hostname.lowercased()) }
            if matching.isEmpty { add(host, profile: nil) }
            for profile in matching {
                let exact = VPNHost(source: host.source, name: host.name, address: profile.hostname)
                add(exact, profile: profile)
            }
        }
        for profile in profiles where includeSaved {
            let host = VPNHost(source: .saved, name: profile.name, address: profile.hostname)
            add(host, profile: profile)
        }
        for server in nearby {
            let host = VPNHost(source: .nearby, name: server.name, address: server.host, resultPort: server.port)
            add(host, profile: host.savedProfile(in: profiles))
        }
        return checks
    }

    // Match the version range accepted by ProtocolVersion.clientVersion(), including ARD 3.889.
    static func isGreeting(_ data: Data) -> Bool {
        let bytes = Array(data)
        guard bytes.count == 12, bytes.starts(with: "RFB 003.".utf8), bytes[11] == 10,
              bytes[8...10].allSatisfy({ (48...57).contains($0) }) else { return false }
        return bytes[8] != 48 || bytes[9] != 48 || bytes[10] >= 51
    }

    // Only read the server's greeting. Plain VNC and VeNCrypt both start with it.
    // Direct TLS must pass the system trust check first, with no plaintext retry.
    func responds(timeout: UInt64 = 4_000_000_000) async -> Bool {
        guard !Task.isCancelled, port != 0, let endpointPort = NWEndpoint.Port(rawValue: port) else { return false }
        let connection = NWConnection(host: .init(hostname), port: endpointPort, using: directTLS ? .tls : .tcp)
        let replies = AsyncStream<Bool> { reply in
            connection.stateUpdateHandler = { [weak connection] state in
                switch state {
                case .ready:
                    connection?.receive(minimumIncompleteLength: 12, maximumLength: 12) { data, _, _, _ in
                        reply.yield(data.map(Self.isGreeting) ?? false)
                        reply.finish()
                    }
                case .failed, .cancelled:
                    reply.finish()
                default: break
                }
            }
            connection.start(queue: .global(qos: .userInitiated))
        }
        let deadline = Task {
            do { try await Task.sleep(nanoseconds: timeout) } catch { return }
            connection.cancel()
        }
        defer {
            deadline.cancel()
            connection.cancel()
        }
        for await valid in replies { return valid && !Task.isCancelled }
        return false
    }

    @MainActor
    static func run(_ targets: [Self],
                    check: @escaping @Sendable (Self) async -> Bool = { await $0.responds() },
                    onResult: (Self, Bool) -> Void) async {
        await withTaskGroup(of: (Self, Bool).self) { group in
            var pending = targets.makeIterator()
            for _ in 0..<4 {
                guard !Task.isCancelled, let next = pending.next() else { break }
                group.addTask { (next, await check(next)) }
            }
            for await (target, valid) in group {
                guard !Task.isCancelled else { return }
                onResult(target, valid)
                if let next = pending.next() {
                    group.addTask { (next, await check(next)) }
                }
            }
        }
    }
}
#endif
