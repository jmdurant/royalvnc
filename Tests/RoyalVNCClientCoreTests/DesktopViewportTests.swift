import XCTest
import RoyalVNCClientCore

final class DesktopViewportTests: XCTestCase {
    private let frame = CGSize(width: 1600, height: 900)

    func testLetterboxingAndPointerAcrossWatchSizes() throws {
        for view in [CGSize(width: 142, height: 96), CGSize(width: 178, height: 125)] {
            let viewport = DesktopViewport()
            let middle = CGPoint(x: view.width / 2, y: view.height / 2)
            XCTAssertNil(viewport.location(CGPoint(x: middle.x, y: 0), view: view, frame: frame))
            let point = try XCTUnwrap(viewport.location(middle, view: view, frame: frame))
            XCTAssertEqual(point.x, 0.5, accuracy: 0.001)
            XCTAssertEqual(point.y, 0.5, accuracy: 0.001)
        }
    }

    func testZoomAnchorAndPanLimits() throws {
        let view = CGSize(width: 160, height: 90)
        let anchor = CGPoint(x: 40, y: 20)
        var viewport = DesktopViewport()
        let before = viewport.location(anchor, view: view, frame: frame)
        viewport.resize(to: 2, around: anchor, view: view, frame: frame)
        XCTAssertEqual(viewport.location(anchor, view: view, frame: frame), before)
        viewport.pan(to: CGSize(width: 800, height: -800), view: view, frame: frame)
        XCTAssertEqual(viewport.offset, CGSize(width: 80, height: -45))
        viewport.resize(to: 0, around: anchor, view: view, frame: frame)
        XCTAssertEqual(viewport.offset, .zero)
        XCTAssertEqual(viewport.zoom, 1)
        viewport.resize(to: 99, around: anchor, view: view, frame: frame)
        XCTAssertEqual(viewport.zoom, 5)
    }

    func testFollowCursorCenterLockDeadzoneAndEdges() {
        let view = CGSize(width: 200, height: 100)
        var viewport = DesktopViewport()

        // At 1x zoom, following cursor does not pan
        viewport.follow(cursor: CGPoint(x: 0.8, y: 0.2), deadzone: 0, view: view, frame: frame)
        XCTAssertEqual(viewport.offset, .zero)

        // Zoom to 3x at center
        viewport.resize(to: 3, around: CGPoint(x: 100, y: 50), view: view, frame: frame)

        // Pure center-lock (deadzone = 0) keeps interior cursor centered
        let interior = CGPoint(x: 0.6, y: 0.45)
        viewport.follow(cursor: interior, deadzone: 0, view: view, frame: frame)
        var rect = viewport.rect(view: view, frame: frame)
        XCTAssertEqual(rect.minX + interior.x * rect.width, view.width / 2, accuracy: 0.01)
        XCTAssertEqual(rect.minY + interior.y * rect.height, view.height / 2, accuracy: 0.01)

        // Small micro-movement inside deadzone leaves viewport steady for fine detail
        let savedOffset = viewport.offset
        let nearby = CGPoint(x: interior.x + 0.02, y: interior.y - 0.02)
        viewport.follow(cursor: nearby, deadzone: 0.12, view: view, frame: frame)
        XCTAssertEqual(viewport.offset, savedOffset)

        // Moving to the far corner clamps viewport at desktop edge so cursor detaches to corner
        let corner = CGPoint(x: 1, y: 1)
        viewport.follow(cursor: corner, deadzone: 0.12, view: view, frame: frame)
        rect = viewport.rect(view: view, frame: frame)
        XCTAssertEqual(rect.maxX, view.width, accuracy: 0.01)
        XCTAssertEqual(rect.maxY, view.height, accuracy: 0.01)
    }
}
