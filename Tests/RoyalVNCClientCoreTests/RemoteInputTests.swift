import XCTest
@testable import RoyalVNCKit
import RoyalVNCClientCore

final class RemoteInputTests: XCTestCase {
    func testClientQueuesKeyboardDragAndWheelReleases() throws {
        let connection = VNCConnection(settings: .init(isDebugLoggingEnabled: false, hostname: "localhost", port: 5900,
            isShared: true, isScalingEnabled: false, useDisplayLink: false, inputMode: RemoteInput.mode,
            isClipboardRedirectionEnabled: false, colorDepth: .depth24Bit, frameEncodings: .default))
        let queue = connection.clientToServerMessageQueue
        connection.keyDown(.tab)
        connection.keyUp(.tab)
        connection.mouseButtonDown(.left, x: 0, y: 0)
        connection.mouseMove(x: 0, y: 0)
        connection.mouseButtonUp(.left, x: 0, y: 0)
        connection.mouseWheel(.up, x: 0, y: 0, steps: 2)
        for down in [true, false] {
            let key = try XCTUnwrap(queue.dequeue() as? VNCProtocol.KeyEvent)
            XCTAssertEqual(key.isDown, down)
            XCTAssertEqual(key.key, VNCKeyCode.tab.rawValue)
        }
        for mask: UInt8 in [1, 1, 0, 8, 0, 8, 0] {
            XCTAssertEqual((queue.dequeue() as? VNCProtocol.PointerEvent)?.buttonMask, mask)
        }
        XCTAssertNil(queue.dequeue())
    }

    func testViewOnlyDropsInput() {
        let connection = VNCConnection(settings: .init(isDebugLoggingEnabled: false, hostname: "localhost", port: 5900,
            isShared: true, isScalingEnabled: false, useDisplayLink: false, inputMode: .none,
            isClipboardRedirectionEnabled: false, colorDepth: .depth24Bit, frameEncodings: .default))
        connection.keyDown(.tab)
        connection.mouseButtonDown(.left, x: 0, y: 0)
        connection.mouseMove(x: 0, y: 0)
        connection.mouseWheel(.up, x: 0, y: 0, steps: 2)
        XCTAssertNil(connection.clientToServerMessageQueue.dequeue())
    }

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
