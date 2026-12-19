#if canImport(Network) && canImport(Combine)
import Foundation
import Network
import RoyalVNCKit

/// One endpoint per known device, using the same profile as the connection editor.
struct VPNServerCheck: Equatable, Sendable, Identifiable {
    let host: VPNHost
    let hostname: String
    let port: UInt16
    let directTLS: Bool
    var id: String { host.id }

    static func targets(_ hosts: [VPNHost], profiles: [ServerProfile], local: Set<String>) -> [Self] {
        var seen = local
        var checks = [Self]()
        for host in hosts where host.directoryOnline != false {
            var aliases = [host.address]
            if host.source == .tailscale && host.name.hasSuffix(".ts.net") { aliases.append(host.name) }
            guard seen.isDisjoint(with: aliases) else { continue }
            seen.formUnion(aliases)
            let profile = host.savedProfile(in: profiles)
            let hostname = profile?.hostname ?? host.address
            let port = profile?.port ?? 5900
            guard port > 0, hostname.lowercased() != "localhost" else { continue }
            if IPv4Address(hostname) != nil || IPv6Address(hostname) != nil {
                guard TunnelAddresses.isRemoteIP(hostname), !local.contains(hostname) else { continue }
            }
            checks.append(Self(host: host, hostname: hostname, port: port,
                               directTLS: profile?.options.transport == .directTLS))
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
