import XCTest

final class WatchControlsTests: XCTestCase {
    @MainActor func testVPNDevicesFromStandaloneLaunch() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let search = app.buttons["vpn.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        search.tap()
        let directory = app.buttons["vpn.directory"]
        XCTAssertTrue(directory.waitForExistence(timeout: 20))
        directory.tap()
        XCTAssertTrue(app.buttons["vpn.setup"].waitForExistence(timeout: 5) || app.buttons["Refresh Devices"].exists)
    }

    @MainActor func testNewServerFromNormalLaunch() {
        let app = XCUIApplication()
        app.launch()
        let newServer = app.buttons["New Server"]
        XCTAssertTrue(newServer.waitForExistence(timeout: 10))
        newServer.tap()
        XCTAssertTrue(app.descendants(matching: .any)["watch.server.hostname"].waitForExistence(timeout: 5))
    }

    @MainActor func testPointerAndPan() {
        let app = XCUIApplication()
        app.launchArguments = ["-practice"]
        app.launch()
        let pan = app.buttons["Pan, open controls"]
        XCTAssertTrue(pan.waitForExistence(timeout: 10))
        pan.tap()
        let pointer = app.buttons["Pointer"]
        XCTAssertTrue(pointer.waitForExistence(timeout: 4))
        pointer.tap()
        let menu = app.buttons["Pointer, open controls"]
        XCTAssertTrue(menu.waitForExistence(timeout: 4))
        let center = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.45))
        center.tap()
        XCTAssertTrue(app.staticTexts["Click"].waitForExistence(timeout: 3))
        center.doubleTap()
        XCTAssertTrue(app.staticTexts["Double click"].waitForExistence(timeout: 3))
        center.press(forDuration: 0.8)
        XCTAssertTrue(app.staticTexts["Right click"].waitForExistence(timeout: 3))
        XCUIDevice.shared.rotateDigitalCrown(delta: 0.5)
        let scroll = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Scroll '")).firstMatch
        XCTAssertTrue(scroll.waitForExistence(timeout: 4))
        menu.tap()
        app.buttons["Pan"].tap()
        XCTAssertTrue(pan.waitForExistence(timeout: 4))
        center.doubleTap()
        XCTAssertTrue(app.staticTexts["Zoom 250%"].waitForExistence(timeout: 3))
        pan.tap()
        app.buttons["Fit Screen"].tap()
        XCTAssertTrue(app.staticTexts["Zoom 100%"].waitForExistence(timeout: 3))
    }
}
