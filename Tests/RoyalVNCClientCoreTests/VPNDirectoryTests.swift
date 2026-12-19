#if canImport(Network)
import Darwin
import XCTest
@testable import RoyalVNCClientCore
import RoyalVNCKit

@available(macOS 12, *)
final class VPNDirectoryTests: XCTestCase {
    func testShortcutInputsUseTailscaleAddressesOnly() throws {
        let hosts = try VPNHost.shortcutDevices(["100.64.1.5\n100.64.1.5", "MAC.Home.ts.net.",
                                                 "fd7a:115c:a1e0::a"])
        XCTAssertEqual(hosts.map(\.address), ["100.64.1.5", "mac.home.ts.net", "fd7a:115c:a1e0::a"])
        for invalid in ["100.100.100.100", "100.100.0.3", "100.115.92.5", "100.115.93.9",
                        "fd7a:115c:a1e0::53", "10.2.0.5", "host", "127.0.0.1", "100.64.0.0/10",
                        "host.example.test", "tskey-client-test", "https://host.ts.net"] {
            XCTAssertThrowsError(try VPNHost.shortcutDevices(["100.64.1.5", invalid]))
        }
        XCTAssertThrowsError(try VPNHost.shortcutDevices(Array(repeating: "100.64.0.1", count: 1001)))
    }

    @MainActor func testShortcutReplacementAndClearing() throws {
        let discovery = VPNDiscovery()
        try discovery.replaceOnlineDevices(["mac.test.ts.net"])
        XCTAssertEqual(discovery.suggestions.map(\.address), ["mac.test.ts.net"])
        try discovery.replaceOnlineDevices(["tv.test.ts.net"])
        XCTAssertEqual(discovery.suggestions.map(\.address), ["tv.test.ts.net"])
        XCTAssertThrowsError(try discovery.replaceOnlineDevices(["bad input"]))
        XCTAssertTrue(discovery.online.isEmpty)
        try discovery.replaceOnlineDevices(["mac.test.ts.net"])
        try discovery.replaceOnlineDevices([])
        XCTAssertTrue(discovery.suggestions.isEmpty)
    }

    func testLocalTunnelAddressWithoutRemoteEndpoint() {
        var tunnel = TunnelAddresses()
        let up = IFF_UP | IFF_POINTOPOINT
        tunnel.observe(local: "100.64.1.2", interface: "utun2", flags: up, destination: "100.64.1.2")
        tunnel.observe(local: "fd7a:115c:a1e0::2", interface: "utun2", flags: up, destination: nil)
        XCTAssertEqual(tunnel.localTunnel, ["100.64.1.2", "fd7a:115c:a1e0::2"])
        XCTAssertTrue(tunnel.candidates.isEmpty)

        tunnel.observe(local: "10.44.0.2", interface: "utun3", flags: up, destination: "10.44.0.8")
        XCTAssertEqual(tunnel.localTunnel, ["100.64.1.2", "fd7a:115c:a1e0::2", "10.44.0.2"])
        XCTAssertEqual(tunnel.candidates.map(\.address), ["10.44.0.8"])
    }

    func testLocalTunnelIgnoresCellularInactiveAndLinkLocalAddresses() {
        var tunnel = TunnelAddresses()
        let up = IFF_UP | IFF_POINTOPOINT
        tunnel.observe(local: "100.64.1.3", interface: "pdp_ip0", flags: up, destination: "100.64.1.4")
        tunnel.observe(local: "192.168.1.2", interface: "en0", flags: IFF_UP, destination: nil)
        tunnel.observe(local: "10.44.0.2", interface: "utun2", flags: IFF_POINTOPOINT, destination: "10.44.0.3")
        for ip in ["fe80::3%utun1", "fe80::8", "169.254.1.5", "100.100.100.100", "fd7a:115c:a1e0::53"] {
            tunnel.observe(local: ip, interface: "utun1", flags: up, destination: nil)
        }
        XCTAssertTrue(tunnel.localTunnel.isEmpty)
        XCTAssertTrue(tunnel.candidates.isEmpty)
        XCTAssertTrue(tunnel.local.contains("100.64.1.3"))
    }

    func testDirectorySkipsOwnDeviceWhenOnlyIPv6Matches() throws {
        let data = Data(#"""
        {"devices":[
          {"authorized":true,"connectedToControl":true,"addresses":["100.64.1.2","fd7a:115c:a1e0::2"]},
          {"authorized":true,"connectedToControl":true,"addresses":["100.64.1.3"]}]}
        """#.utf8)
        for onlineOnly in [true, false] {
            let hosts = try VPNHost.devices(data, onlineOnly: onlineOnly, excluding: ["fd7a:115c:a1e0::2"])
            XCTAssertEqual(hosts.map(\.address), ["100.64.1.3"])
        }
    }

    func testTunnelDestinationsExcludeLocalAndSpecialAddresses() {
        let tunnel = TunnelAddresses(local: ["10.50.1.1"], destinations: [
            "10.50.1.1", "10.50.1.2", "fd12::8", "fe80::42", "::1", "127.0.0.1", "100.100.100.100",
            "224.0.0.251", "0.0.0.0", "10.50.1.0/24", "169.254.0.2", "fd7a:115c:a1e0::53"
        ])
        XCTAssertEqual(tunnel.candidates.map(\.address), ["10.50.1.2", "fd12::8"])
    }

    func testHomeScreenRequiresExplicitOnlineStateAndAuthorization() throws {
        let data = Data(#"""
        {"devices":[
          {"authorized":true,"addresses":["100.64.1.1"],"connectedToControl":true},
          {"authorized":false,"addresses":["100.64.1.2"],"connectedToControl":true},
          {"authorized":true,"addresses":["100.64.1.3"],"connectedToControl":false},
          {"authorized":true,"addresses":["100.64.1.4"]}]}
        """#.utf8)
        XCTAssertEqual(try VPNHost.devices(data, onlineOnly: true).map(\.address), ["100.64.1.1"])
        XCTAssertEqual(try VPNHost.devices(data).count, 3)
    }

    func testHostsOnlyNoVPNConfigsOrSubnets() throws {
        let hosts = try VPNHost.parse("10.1.2.3/32, 10.1.2.3\nFd10::5/128, office.lan", source: .wireGuard)
        XCTAssertEqual(hosts.map(\.address), ["10.1.2.3", "fd10::5", "office.lan"])
        XCTAssertEqual(hosts.first?.draft.port, 5900)
        for input in ["10.1.2.3,0.0.0.0/0", "10.0.0.0/24", "fd00::/64", "0.0.0.0", "::",
                      "10.1.2.500", "host:5900", "https://example.com", "user@host", "tskey-client-example",
                      "[Interface]\nPrivateKey = abc=", "AllowedIPs = 10.0.0.4/32", "224.0.0.251"] {
            XCTAssertThrowsError(try VPNHost.parse(input, source: .wireGuard), input)
        }
    }

    func testAuthorizedDevicesAndExistingProfiles() throws {
        let data = Data(#"""
        {"devices":[
          {"authorized":true,"name":"mac.home.ts.net","addresses":["fd7a:115c:a1e0::2","100.64.1.1"]},
          {"authorized":true,"name":"duplicate","addresses":["100.64.1.1"]},
          {"authorized":true,"name":"bad name","addresses":["fd7a:115c:a1e0::3"]},
          {"authorized":false,"name":"pending","addresses":["100.100.2.3"]},
          {"authorized":true,"name":"outside","addresses":["203.0.113.1","100.128.0.1","100.63.255.1"]}]}
        """#.utf8)
        let devices = try VPNHost.devices(data)
        XCTAssertEqual(Set(devices.map(\.address)), ["100.64.1.1", "fd7a:115c:a1e0::3"])
        let mac = try XCTUnwrap(devices.first { $0.address == "100.64.1.1" })
        var saved = ServerProfile(name: "secure", hostname: "Mac.home.ts.net", port: 5999)
        saved.options.transport = .directTLS
        saved.options.viewOnly = true
        XCTAssertEqual(mac.savedProfile(in: [saved]), saved)
        XCTAssertNil(mac.savedProfile(in: []))
    }

    func testScopedRequestUsesOnlyTailscaleAndDropsToken() async throws {
        let login = TailscaleLogin(clientID: "a+b", secret: "s&=t")
        var calls = 0
        let list = try await TailscaleDirectory.fetch(login) { request in
            calls += 1
            XCTAssertEqual(request.url?.host, "api.tailscale.com")
            XCTAssertEqual(request.url?.scheme, "https")
            if calls == 1 {
                XCTAssertEqual(request.httpMethod, "POST")
                XCTAssertEqual(request.url?.path, "/api/v2/oauth/token")
                let body = String(decoding: try XCTUnwrap(request.httpBody), as: UTF8.self)
                XCTAssertTrue(body.contains("client_id=a%2Bb&client_secret=s%26%3Dt"))
                XCTAssertTrue(body.contains("scope=devices%3Acore%3Aread"))
                return Data(#"{"access_token":"test-token"}"#.utf8)
            }
            XCTAssertEqual(request.httpMethod, "GET")
            XCTAssertEqual(request.url?.path, "/api/v2/tailnet/-/devices")
            XCTAssertNil(request.httpBody)
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer test-token")
            return Data(#"{"devices":[]}"#.utf8)
        }
        XCTAssertEqual(calls, 2)
        XCTAssertTrue(list.isEmpty)
    }
}
#endif
