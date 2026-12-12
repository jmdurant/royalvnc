import XCTest
import RoyalVNCKit
import RoyalVNCClientCore

final class RemoteInputTests: XCTestCase {
    func testPortRange() {
        for value in ["", "0", "-1", "65536", "5,900", "+80", "5900x"] {
            XCTAssertNil(RemoteInput.port(value))
        }
        XCTAssertEqual(RemoteInput.port("1"), 1)
        XCTAssertEqual(RemoteInput.port("65535"), 65535)
    }

    func testCenteredCursorAndFrameEdges() {
        XCTAssertEqual(RemoteInput.pixel(0.5, extent: 1920), 960)
        XCTAssertEqual(RemoteInput.pixel(1, extent: 1920), 1919)
        XCTAssertEqual(RemoteInput.pixel(-0.1, extent: 400), 0)
        XCTAssertEqual(RemoteInput.pixel(1, extent: 1), 0)
    }

    func testReplacingMiddleCharacterAndRestoringCaret() {
        XCTAssertEqual(RemoteInput.edit(from: "cat", to: "cot"),
                       [.leftArrow, .delete] + VNCKeyCode.withCharacter("o") + [.rightArrow])
        XCTAssertEqual(RemoteInput.edit(from: "aab", to: "ab"), [.leftArrow, .delete, .rightArrow])
    }

    func testPasteAndDelete() {
        XCTAssertEqual(RemoteInput.edit(from: "a", to: "a\tb\r\n"),
                       [.tab] + VNCKeyCode.withCharacter("b") + [.return])
        XCTAssertEqual(RemoteInput.edit(from: "abc", to: ""), [.delete, .delete, .delete])
    }
}
