#if canImport(Network)
import Foundation
import Network

// RFB 3.8, VeNCrypt 0.2, X509Vnc only. No authentication data crosses
// this framer until the OS has established TLS above it.
struct VeNCryptNegotiation {
    enum Step { case banner, count, types, version, versionAck, subtypeCount, subtypes, tlsAck, upgrade }
    private(set) var step = Step.banner
    private(set) var length = 12
    private let banner = Array("RFB 003.008\n".utf8)
    private let x509Vnc: [UInt8] = [0, 0, 1, 5]

    mutating func consume(_ bytes: [UInt8]) throws -> [UInt8] {
        guard bytes.count == length else { throw NWError.posix(.EPROTO) }
        switch step {
        case .banner where bytes == banner:
            step = .count
            length = 1
            return banner
        case .count where bytes[0] > 0:
            step = .types
            length = Int(bytes[0])
        case .types where bytes.contains(19):
            step = .version
            length = 2
            return [19]
        case .version where bytes == [0, 2]:
            step = .versionAck
            length = 1
            return [0, 2]
        case .versionAck where bytes == [0]:
            step = .subtypeCount
        case .subtypeCount where bytes[0] > 0:
            step = .subtypes
            length = Int(bytes[0]) * 4
        case .subtypes:
            guard stride(from: 0, to: length, by: 4).contains(where: {
                bytes[$0..<($0 + 4)].elementsEqual(x509Vnc)
            }) else { throw NWError.posix(.EPROTONOSUPPORT) }
            step = .tlsAck
            length = 1
            return x509Vnc
        case .tlsAck where bytes == [1]:
            step = .upgrade
            length = 0
        default:
            throw NWError.posix(.EPROTONOSUPPORT)
        }
        return []
    }
}

final class VeNCryptFramer: NWProtocolFramerImplementation {
    static let label = "VeNCrypt X509Vnc"
    static let definition = NWProtocolFramer.Definition(implementation: VeNCryptFramer.self)
    typealias Instance = NWProtocolFramer.Instance
    private var negotiation = VeNCryptNegotiation()

    init(framer: Instance) {}

    func start(framer: Instance) -> NWProtocolFramer.StartResult {
        framer.scheduleWakeup(wakeupTime: .milliseconds(15000))
        return .willMarkReady
    }

    func handleInput(framer: Instance) -> Int {
        while negotiation.step != .upgrade {
            let length = negotiation.length
            var bytes: [UInt8]?
            var eof = false
            _ = framer.parseInput(minimumIncompleteLength: length, maximumLength: length) { buffer, complete in
                eof = complete
                guard let buffer, buffer.count >= length else { return 0 }
                bytes = Array(buffer.prefix(length))
                return length
            }
            guard let bytes else {
                if eof { framer.markFailed(error: .posix(.ECONNRESET)) }
                return length
            }
            do {
                let response = try negotiation.consume(bytes)
                if !response.isEmpty { framer.writeOutput(data: Data(response)) }
                if negotiation.step == .upgrade {
                    try framer.prependApplicationProtocol(options: NWProtocolTLS.Options())
                    framer.scheduleWakeup(wakeupTime: .forever)
                    framer.passThroughInput()
                    framer.passThroughOutput()
                    framer.markReady()
                }
            } catch {
                framer.markFailed(error: error as? NWError ?? .posix(.EPROTO))
                return 0
            }
        }
        return 0
    }

    func handleOutput(framer: Instance, message: NWProtocolFramer.Message, messageLength: Int, isComplete: Bool) {
        // The application must only write after switching to TLS pass-through.
        framer.markFailed(error: .posix(.EPROTO))
    }

    func wakeup(framer: Instance) { framer.markFailed(error: .posix(.ETIMEDOUT)) }
    func stop(framer: Instance) -> Bool { true }
    func cleanup(framer: Instance) {}
}
#endif
