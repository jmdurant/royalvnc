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
}
