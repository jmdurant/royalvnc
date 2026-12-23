#if canImport(Network)
import XCTest
@testable import RoyalVNCClientCore
import RoyalVNCKit

@available(macOS 12, *)
final class VPNDirectoryTests: XCTestCase {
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

    func testPreviouslyAddedAddressesStillDecode() throws {
        let data = Data(#"""
        [{"source":"WireGuard","name":"10.44.0.8","address":"10.44.0.8"},
         {"source":"Tailscale","name":"office.home.ts.net","address":"office.home.ts.net"}]
        """#.utf8)
        let hosts = try JSONDecoder().decode([VPNHost].self, from: data)
        XCTAssertEqual(hosts.map(\.address), ["10.44.0.8", "office.home.ts.net"])
        XCTAssertEqual(hosts.first?.draft.port, 5900)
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

    func testDirectorySkipsTailscaleServices() throws {
        let data = Data(#"""
        {"devices":[
          {"authorized":true,"addresses":["100.100.100.100","fd7a:115c:a1e0::53"]},
          {"authorized":true,"addresses":["100.100.0.8","100.115.92.2","100.115.93.2"]},
          {"authorized":true,"addresses":["100.101.102.103"]}]}
        """#.utf8)
        XCTAssertTrue(try VPNHost.devices(data).isEmpty)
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
