#if targetEnvironment(simulator)
import XCTest
import Network

final class WatchSessionTests: XCTestCase {
    @MainActor private func tapRow(_ title: String, in app: XCUIApplication) {
        let row = app.buttons[title]
        for _ in 0..<12 {
            if row.exists && row.isHittable { break }
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.78))
            let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.35))
            start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.2)
        }
        row.tap()
    }

    @MainActor func testSavedServerReconnectsAfterDrop() throws {
        let peer = try DesktopPeer()
        defer { peer.stop() }
        wait(for: [peer.ready], timeout: 5)
        let port = try XCTUnwrap(peer.listener.port).rawValue
        let app = XCUIApplication()
        app.launchEnvironment["WATCH_TEST_LOOPBACK_PORT"] = String(port)
        app.launch()
        let newServer = app.buttons["New Server"]
        XCTAssertTrue(newServer.waitForExistence(timeout: 10))
        newServer.tap()
        tapRow("Save Profile", in: app)
        let saved = app.buttons["watch.saved.127.0.0.1.\(port)"]
        XCTAssertTrue(saved.waitForExistence(timeout: 5))
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "WATCH_TEST_LOOPBACK_PORT")
        app.launch()
        XCTAssertTrue(saved.waitForExistence(timeout: 10))
        saved.tap()
        let frame = app.descendants(matching: .any)["watch.remote.frame"]
        XCTAssertTrue(frame.waitForExistence(timeout: 8))
        peer.dropSession()
        XCTAssertTrue(frame.waitForNonExistence(timeout: 5))
        XCTAssertTrue(frame.waitForExistence(timeout: 10))
        app.buttons["Pan, open controls"].tap()
        tapRow("Disconnect", in: app)
        wait(for: [peer.disconnected], timeout: 5)
        XCTAssertTrue(saved.waitForExistence(timeout: 5))
        saved.swipeLeft()
        app.buttons["trash"].tap()
        XCTAssertTrue(saved.waitForNonExistence(timeout: 5))
    }

    @MainActor func testLivePointer() throws {
        let peer = try DesktopPeer()
        defer { peer.stop() }
        wait(for: [peer.ready], timeout: 5)
        let port = try XCTUnwrap(peer.listener.port)
        let app = XCUIApplication()
        app.launchEnvironment["WATCH_TEST_LOOPBACK_PORT"] = String(port.rawValue)
        app.launch()
        let newServer = app.buttons["New Server"]
        XCTAssertTrue(newServer.waitForExistence(timeout: 10))
        newServer.tap()
        tapRow("Connect", in: app)
        let frame = app.descendants(matching: .any)["watch.remote.frame"]
        XCTAssertTrue(frame.waitForExistence(timeout: 8))
        app.buttons["Pan, open controls"].tap()
        app.buttons["Pointer"].tap()
        XCTAssertTrue(app.buttons["Pointer, open controls"].waitForExistence(timeout: 5))
        let center = frame.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        center.tap()
        wait(for: [peer.clicked], timeout: 5)
        center.press(forDuration: 0.8)
        wait(for: [peer.rightClicked], timeout: 5)
        XCUIDevice.shared.rotateDigitalCrown(delta: 0.5)
        wait(for: [peer.scrolled], timeout: 5)
        let menu = app.buttons["Pointer, open controls"]
        menu.tap()
        tapRow("Esc", in: app)
        wait(for: [peer.escaped], timeout: 5)
        menu.tap()
        tapRow("Disconnect", in: app)
        wait(for: [peer.disconnected], timeout: 5)
        XCTAssertTrue(app.buttons["Connect"].waitForExistence(timeout: 5))
    }
}
#endif
