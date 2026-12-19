import Network
import XCTest

final class VPNDiscoveryUITests: XCTestCase {
    @MainActor func testVNCResultOpensReviewWithSavedPort() throws {
        continueAfterFailure = false
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener = try NWListener(using: parameters)
        defer { listener.cancel() }
        let ready = expectation(description: "Test desktop ready")
        listener.stateUpdateHandler = { state in
            if case .ready = state { ready.fulfill() }
        }
        listener.newConnectionHandler = { peer in
            peer.start(queue: .main)
            peer.send(content: Data("RFB 003.889\n".utf8), completion: .contentProcessed { _ in peer.cancel() })
        }
        listener.start(queue: .main)
        wait(for: [ready], timeout: 5)
        let port = try XCTUnwrap(listener.port).rawValue
        let app = XCUIApplication()
        let json = #"[{"name":"Test desktop","hostname":"127.0.0.1","port":\#(port)}]"#
        let value = json.utf8.map { String(format: "%02x", $0) }.joined()
        app.launchArguments = ["-saved_profiles_ios", "<\(value)>"]
        app.launchEnvironment["VPN_TEST_LOOPBACK_PORT"] = String(port)
        app.launch()
        let vpn = app.buttons["VPN Devices"]
        XCTAssertTrue(vpn.waitForExistence(timeout: 12))
        vpn.tap()
        let find = app.buttons["vpn.find"]
        XCTAssertTrue(find.waitForExistence(timeout: 5))
        find.tap()
        let result = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", "Test desktop")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 7))
        result.tap()
        XCTAssertTrue(app.navigationBars["Edit Profile"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.textFields["Port"].value as? String, String(port))
    }

    @MainActor func testFindServersWithNoRemoteDevices() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchEnvironment["VPN_TEST_LOOPBACK_PORT"] = "none"
        app.launch()
        let vpn = app.buttons["VPN Devices"]
        XCTAssertTrue(vpn.waitForExistence(timeout: 12))
        vpn.tap()
        let find = app.buttons["vpn.find"]
        XCTAssertTrue(find.waitForExistence(timeout: 5))
        find.tap()
        let all = app.buttons["vpn.showAll"]
        XCTAssertTrue(all.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "No devices to check")).firstMatch.exists)
        all.tap()
        XCTAssertTrue(app.buttons["vpn.automation"].waitForExistence(timeout: 5))
    }

    @MainActor func testTailscaleSetupStaysInDesktopOnDemand() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let vpn = app.buttons["VPN Devices"]
        XCTAssertTrue(vpn.waitForExistence(timeout: 12))
        vpn.tap()
        let guide = app.buttons["vpn.automation"]
        XCTAssertTrue(guide.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Open Tailscale to Sign In"].exists)
        guide.tap()
        XCTAssertTrue(app.navigationBars["Tailscale Discovery"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.state, .runningForeground)
        XCTAssertTrue(app.buttons["vpn.openShortcuts"].exists)
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(app.textFields["vpn.addresses"].waitForExistence(timeout: 5))
    }
}
