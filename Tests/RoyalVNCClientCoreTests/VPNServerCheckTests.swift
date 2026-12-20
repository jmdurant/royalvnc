#if canImport(Network)
import Network
import RoyalVNCKit
import XCTest
@testable import RoyalVNCClientCore

final class VPNServerCheckTests: XCTestCase {
    func testSavedComputersAndNearbyServicesWorkWithNoVPNList() {
        let first = ServerProfile(name: "Desk", hostname: "desk.home.ts.net", port: 5900)
        var second = ServerProfile(name: "Other display", hostname: first.hostname, port: 5911)
        second.options.transport = .directTLS
        let saved = [first, second]
        let nearby = [DiscoveredServer(id: "a", name: "Desk", host: first.hostname, port: 5911),
                      DiscoveredServer(id: "b", name: "Other", host: "other.local", port: 5905)]
        let checks = VPNServerCheck.targets([], profiles: saved, local: [], nearby: nearby)
        XCTAssertEqual(checks.map(\.port), [5900, 5911, 5905])
        XCTAssertEqual(checks.map(\.directTLS), [false, true, false])
        XCTAssertEqual(checks[1].host.savedProfile(in: saved), second)
        XCTAssertEqual(checks[2].host.draft.port, 5905)
        XCTAssertEqual(Set(checks.map(\.id)).count, 3)
    }

    func testShortcutChecksOnlySharedDevicesAndKeepsMatchingSettings() throws {
        let office = ServerProfile(name: "Work", hostname: "office.home.ts.net", port: 5910)
        let other = ServerProfile(name: "Home", hostname: "home.local", port: 5901)
        let hosts = try VPNHost.shortcutDevices([office.hostname, "100.64.0.8"])
        let checks = VPNServerCheck.targets(hosts, profiles: [other, office], local: ["100.64.0.8"], includeSaved: false)
        XCTAssertEqual(checks.map(\.hostname), [office.hostname])
        XCTAssertEqual(checks.first?.host.savedProfile(in: [office]), office)
        XCTAssertTrue(VPNServerCheck.targets([], profiles: [office], local: [], includeSaved: false).isEmpty)
    }

    func testTargetsUseOnlineDirectoryEntriesManualAddressesAndMatchingProfiles() throws {
        let data = Data(#"""
        {"devices":[
          {"authorized":true,"connectedToControl":true,"name":"mac.home.ts.net","addresses":["100.64.1.2"]},
          {"authorized":true,"connectedToControl":false,"addresses":["100.64.1.3"]},
          {"authorized":true,"addresses":["100.64.1.4"]}]}
        """#.utf8)
        let directory = try VPNHost.devices(data)
        let shortcut = try VPNHost.shortcutDevices(["mac.home.ts.net", "100.64.1.2"])
        let manual = try VPNHost.parse("10.44.0.2,10.44.0.3,127.0.0.1,::1,localhost", source: .wireGuard)
        let route = try VPNHost.parse("10.44.0.3,10.44.0.4", source: .tunnel)
        var mac = ServerProfile(name: "Work", hostname: "Mac.home.ts.net", port: 5911)
        mac.options.transport = .directTLS
        let checks = VPNServerCheck.targets(directory + shortcut + manual + route,
                                             profiles: [mac], local: ["10.44.0.2"])
        XCTAssertEqual(checks.map(\.hostname), ["Mac.home.ts.net", "10.44.0.3", "10.44.0.4"])
        XCTAssertEqual(checks.map(\.port), [5911, 5900, 5900])
        XCTAssertEqual(checks.map(\.directTLS), [true, false, false])
    }

    func testStrictGreetingIncludesAppleRemoteDesktop() {
        for value in ["RFB 003.003\n", "RFB 003.007\n", "RFB 003.008\n", "RFB 003.889\n"] {
            XCTAssertTrue(VPNServerCheck.isGreeting(Data(value.utf8)))
        }
        for value in ["HTTP/1.1 200", "RFB 003.002\n", "RFB 004.008\n", "RFB 003.00X\n",
                      "RFB 003.008", "RFB 003.008\r", "RFB 003.008\n!"] {
            XCTAssertFalse(VPNServerCheck.isGreeting(Data(value.utf8)))
        }
    }

    @MainActor func testCancellationSuppressesLateResults() async throws {
        let host = try XCTUnwrap(VPNHost.parse("test.example", source: .wireGuard).first)
        let targets = VPNServerCheck.targets([host], profiles: [], local: [])
        let started = expectation(description: "Checking")
        let task = Task {
            await VPNServerCheck.run(targets, check: { _ in
                started.fulfill()
                try? await Task.sleep(nanoseconds: 5_000_000_000)
                return true
            }) { _, _ in XCTFail("Result after cancellation") }
        }
        await fulfillment(of: [started], timeout: 2)
        task.cancel()
        await task.value
    }

    func testFragmentedGreetingReadWithoutSendingCredentialsOrVersion() async throws {
        let result = try await loopback(["RFB 0", "03.008\n"])
        XCTAssertTrue(result)
    }

    func testOtherServiceAndSilentPeerDoNotMatch() async throws {
        let other = try await loopback(["HTTP/1.1 200"])
        XCTAssertFalse(other)
        let silent = try await loopback([], timeout: 500_000_000)
        XCTAssertFalse(silent)
    }

    func testDirectTLSDoesNotFallBackToPlainGreeting() async throws {
        let result = try await loopback(["RFB 003.008\n"], tls: true)
        XCTAssertFalse(result)
    }

    func testCancellationClosesPendingRead() async throws {
        let result = try await loopback([], cancel: true)
        XCTAssertFalse(result)
    }

    private func loopback(_ parts: [String], tls: Bool = false, cancel: Bool = false,
                          timeout: UInt64 = 3_000_000_000) async throws -> Bool {
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener = try NWListener(using: parameters)
        defer { listener.cancel() }
        let ready = expectation(description: "Listening")
        let connected = expectation(description: "Accepted connection")
        let closed = expectation(description: "No application data sent")
        let queue = DispatchQueue(label: "TestVPNServerCheck")
        listener.stateUpdateHandler = { state in
            if case .ready = state { ready.fulfill() }
        }
        listener.newConnectionHandler = { peer in
            peer.start(queue: queue)
            connected.fulfill()
            for fragment in parts {
                peer.send(content: Data(fragment.utf8), completion: .contentProcessed { _ in })
            }
            peer.receive(minimumIncompleteLength: 1, maximumLength: 12) { bytes, _, _, _ in
                if tls { XCTAssertEqual(bytes?.first, 0x16) }
                else { XCTAssertTrue(bytes?.isEmpty ?? true) }
                peer.cancel()
                closed.fulfill()
            }
        }
        listener.start(queue: queue)
        await fulfillment(of: [ready], timeout: 2)
        let host = try XCTUnwrap(VPNHost.parse("127.0.0.1", source: .wireGuard).first)
        let target = VPNServerCheck(host: host, hostname: host.address, port: try XCTUnwrap(listener.port).rawValue,
                                    directTLS: tls)
        let task = Task { await target.responds(timeout: timeout) }
        await fulfillment(of: [connected], timeout: 2)
        if cancel { task.cancel() }
        await fulfillment(of: [closed], timeout: 2)
        return await task.value
    }
}
#endif
