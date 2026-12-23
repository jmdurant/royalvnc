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
        let search = app.buttons["vpn.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 12))
        search.tap()
        let result = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", "Test desktop")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 18))
        result.tap()
        XCTAssertTrue(app.navigationBars["Edit Profile"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.textFields["Port"].value as? String, String(port))
    }

    @MainActor func testSearchCanOpenDirectory() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let search = app.buttons["vpn.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 12))
        search.tap()
        XCTAssertTrue(app.navigationBars["VNC Servers"].waitForExistence(timeout: 5))
        let directory = app.buttons["vpn.directory"]
        XCTAssertTrue(directory.waitForExistence(timeout: 20))
        directory.tap()
        XCTAssertTrue(app.navigationBars["Tailscale Directory"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.state, .runningForeground)
    }
}
