import XCTest

final class VPNDiscoveryUITests: XCTestCase {
    @MainActor func testVNCResultOpensReviewWithSavedPort() throws {
        continueAfterFailure = false
        // Opt in with a real, reachable desktop. Exercise the normal saved-profile path.
        let environment = ProcessInfo.processInfo.environment
        guard let hostname = environment["DOD_TEST_VNC_HOST"], !hostname.isEmpty,
              let port = environment["DOD_TEST_VNC_PORT"].flatMap(UInt16.init), port != 0 else {
            throw XCTSkip("Provide DOD_TEST_VNC_HOST and DOD_TEST_VNC_PORT for a real desktop.")
        }
        let app = XCUIApplication()
        let data = try JSONSerialization.data(withJSONObject: [
            ["name": "Test desktop", "hostname": hostname, "port": Int(port)]
        ])
        let value = data.map { String(format: "%02x", $0) }.joined()
        app.launchArguments = ["-saved_profiles_ios", "<\(value)>"]
        app.launch()
        let vpn = app.buttons["VPN Devices"]
        XCTAssertTrue(vpn.waitForExistence(timeout: 12))
        vpn.tap()
        let find = app.buttons["vpn.find"]
        XCTAssertTrue(find.waitForExistence(timeout: 5))
        find.tap()
        let result = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", "Test desktop")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 18))
        result.tap()
        XCTAssertTrue(app.navigationBars["Edit Profile"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.textFields["Port"].value as? String, String(port))
    }

    @MainActor func testSearchCanReturnToAllDevices() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let vpn = app.buttons["VPN Devices"]
        XCTAssertTrue(vpn.waitForExistence(timeout: 12))
        vpn.tap()
        let find = app.buttons["vpn.find"]
        XCTAssertTrue(find.waitForExistence(timeout: 5))
        find.tap()
        let all = app.buttons["vpn.showAll"]
        XCTAssertTrue(all.waitForExistence(timeout: 20))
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
        app.buttons["Done"].tap()
        XCTAssertTrue(app.textFields["vpn.addresses"].waitForExistence(timeout: 5))
    }
}
