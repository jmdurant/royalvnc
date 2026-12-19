#if targetEnvironment(simulator)
import XCTest
import Network

final class TVSessionTests: XCTestCase {
    @MainActor func testVPNDevicesWithRemote() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchEnvironment["VPN_TEST_LOOPBACK_PORT"] = "none"
        app.launch()
        XCTAssertTrue(app.buttons["New Server"].waitForExistence(timeout: 8))
        let remote = XCUIRemote.shared
        remote.press(.down)
        remote.press(.select)
        XCTAssertTrue(app.buttons["vpn.find"].waitForExistence(timeout: 5))
        remote.press(.select)
        XCTAssertTrue(app.buttons["vpn.showAll"].waitForExistence(timeout: 5))
        remote.press(.select)
        XCTAssertTrue(app.buttons["vpn.find"].waitForExistence(timeout: 5))
        remote.press(.down)
        remote.press(.down)
        XCTAssertTrue(app.descendants(matching: .any)["vpn.addresses"].waitForExistence(timeout: 5))
    }

    @MainActor private func launch(_ peer: DesktopPeer, viewOnly: Bool = false) throws -> XCUIApplication {
        wait(for: [peer.ready], timeout: 5)
        let app = XCUIApplication()
        app.launchEnvironment["TV_TEST_PORT"] = String(try XCTUnwrap(peer.listener.port).rawValue)
        if viewOnly { app.launchArguments = ["-viewOnly"] }
        app.launch()
        let remote = XCUIRemote.shared
        XCTAssertTrue(app.buttons["New Server"].waitForExistence(timeout: 8))
        remote.press(.select)
        let connect = app.buttons["Connect"]
        XCTAssertTrue(app.textFields["Display Name"].waitForExistence(timeout: 5))
        // The last two rows are Connect and Save Profile. Start at the end
        // because tvOS gives focus to the list cell around the button.
        for _ in 0..<11 { remote.press(.down) }
        XCTAssertTrue(connect.exists)
        remote.press(.up)
        remote.press(.select)
        XCTAssertTrue(app.descendants(matching: .any)["tv.frame"].waitForExistence(timeout: 8))
        return app
    }

    @MainActor func testRemote() throws {
        continueAfterFailure = false
        let peer = try DesktopPeer()
        defer { peer.stop() }
        let app = try launch(peer)
        let remote = XCUIRemote.shared
        remote.press(.select)
        wait(for: [peer.clicked], timeout: 4)
        remote.press(.select, forDuration: 0.85)
        wait(for: [peer.rightClicked], timeout: 4)
        remote.press(.playPause)
        XCTAssertTrue(app.buttons["Pointer"].waitForExistence(timeout: 5))
        remote.press(.right)
        XCTAssertTrue(app.buttons["Scroll"].hasFocus)
        remote.press(.select)
        remote.press(.down)
        wait(for: [peer.scrolled], timeout: 4)
        peer.dropSession()
        let desktop = app.descendants(matching: .any)["tv.frame"]
        XCTAssertTrue(desktop.waitForNonExistence(timeout: 5))
        XCTAssertTrue(desktop.waitForExistence(timeout: 10))
        remote.press(.menu)
        wait(for: [peer.disconnected], timeout: 4)
        XCTAssertTrue(app.buttons["New Server"].waitForExistence(timeout: 5))
    }

    @MainActor func testToolbar() throws {
        continueAfterFailure = false
        let peer = try DesktopPeer()
        defer { peer.stop() }
        let app = try launch(peer)
        let remote = XCUIRemote.shared
        remote.press(.playPause)
        XCTAssertTrue(app.buttons["Pointer"].waitForExistence(timeout: 5))
        remote.press(.down)
        if app.buttons["Right Click"].hasFocus { remote.press(.right) }
        XCTAssertTrue(app.buttons["Esc"].hasFocus)
        remote.press(.select)
        wait(for: [peer.escaped], timeout: 4)
        remote.press(.playPause)
        XCTAssertTrue(app.buttons["Pointer"].waitForExistence(timeout: 5))
        remote.press(.down)
        for _ in 0..<3 {
            if app.buttons["Return"].hasFocus { break }
            remote.press(.right)
        }
        remote.press(.down)
        if app.buttons["Resume"].hasFocus { remote.press(.right) }
        XCTAssertTrue(app.buttons["Disconnect"].hasFocus)
        remote.press(.select)
        wait(for: [peer.disconnected], timeout: 5)
        XCTAssertTrue(app.buttons["New Server"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.descendants(matching: .any)["tv.frame"].exists)
    }

    @MainActor func testViewOnly() throws {
        continueAfterFailure = false
        let peer = try DesktopPeer()
        defer { peer.stop() }
        let app = try launch(peer, viewOnly: true)
        let remote = XCUIRemote.shared
        remote.press(.select)
        XCTAssertTrue(app.buttons["Zoom In"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Pointer"].exists)
        XCTAssertFalse(app.buttons["Keyboard"].exists)
        remote.press(.menu)
        remote.press(.menu)
        wait(for: [peer.disconnected], timeout: 5)
    }
}
#endif
