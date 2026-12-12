#if targetEnvironment(simulator)
import XCTest
import Network

// A loopback-only RFB peer. Exercise the production connection and input paths
// without relying on a user desktop, stored password or external network.
private final class DesktopPeer {
    let listener: NWListener
    let ready = XCTestExpectation(description: "Listening on loopback")
    let clicked = XCTestExpectation(description: "Received a left click and release")
    let rightClicked = XCTestExpectation(description: "Received a right click and release")
    let scrolled = XCTestExpectation(description: "Received a wheel event and release")
    let escaped = XCTestExpectation(description: "Received Escape down and up")
    let disconnected = XCTestExpectation(description: "Client closed the session")
    private let queue = DispatchQueue(label: "WatchSessionTests.peer")
    private var connection: NWConnection?
    private var pressed: UInt8 = 0
    private var receivedWheel = false
    private var escapeDown = false
    private var sentFrame = false
    private var pixelBytes = 4

    init() throws {
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        listener = try NWListener(using: parameters)
        listener.stateUpdateHandler = { [weak self] state in
            if case .ready = state { self?.ready.fulfill() }
            if case .failed(let error) = state { XCTFail("Listener failed: \(error)") }
        }
        listener.newConnectionHandler = { [weak self] client in
            guard let self, self.connection == nil else { client.cancel(); return }
            self.connection = client
            client.start(queue: self.queue)
            self.handshake()
        }
        listener.start(queue: queue)
    }

    func dropSession() {
        queue.sync {
            connection?.cancel()
            connection = nil
            sentFrame = false
            pixelBytes = 4
            pressed = 0
            receivedWheel = false
            escapeDown = false
        }
    }

    func stop() {
        queue.sync {
            listener.cancel()
            connection?.cancel()
            connection = nil
        }
    }

    private func send(_ bytes: [UInt8]) {
        connection?.send(content: Data(bytes), completion: .contentProcessed { error in
            if let error { XCTFail("Server send failed: \(error)") }
        })
    }

    private func read(_ count: Int, then: @escaping ([UInt8]) -> Void) {
        guard let current = connection else { return }
        current.receive(minimumIncompleteLength: count, maximumLength: count) { data, _, _, _ in
            guard self.connection === current else { return }
            guard let data, data.count == count else {
                self.disconnected.fulfill()
                return
            }
            then(Array(data))
        }
    }

    private func handshake() {
        let banner = Array("RFB 003.008\n".utf8)
        send(banner)
        read(12) { [self] reply in
            XCTAssertEqual(reply, banner)
            send([1, 1])
            read(1) { [self] selection in
                XCTAssertEqual(selection, [1])
                send([0, 0, 0, 0])
                read(1) { [self] _ in
                    // ServerInit, 160 x 100, true color and four-byte desktop name.
                    send([0,160,0,100, 32,24,0,1, 0,255,0,255,0,255, 16,8,0,0,0,0,
                          0,0,0,4] + Array("Test".utf8))
                    nextMessage()
                }
            }
        }
    }

    private func nextMessage() {
        read(1) { [self] type in
            switch type[0] {
            case 0:
                read(19) { [self] format in
                    pixelBytes = Int(format[3]) / 8
                    nextMessage()
                }
            case 2:
                read(3) { [self] header in
                    let count = Int(header[1]) * 256 + Int(header[2])
                    read(count * 4) { [self] _ in nextMessage() }
                }
            case 3:
                read(9) { [self] _ in
                    if !sentFrame {
                        sentFrame = true
                        send([0,0,0,1, 0,0,0,0, 0,160,0,100, 0,0,0,0] +
                             Array(repeating: 255, count: 160 * 100 * pixelBytes))
                    }
                    nextMessage()
                }
            case 4:
                read(7) { [self] event in
                    XCTAssertEqual(Array(event.suffix(4)), [0, 0, 0xff, 0x1b])
                    if event[0] == 1 {
                        escapeDown = true
                    } else if escapeDown {
                        escaped.fulfill()
                        escapeDown = false
                    }
                    nextMessage()
                }
            case 5:
                read(5) { [self] event in
                    let x = Int(event[1]) * 256 + Int(event[2])
                    let y = Int(event[3]) * 256 + Int(event[4])
                    if event[0] != 0 {
                        XCTAssertTrue((75...85).contains(x) && (45...55).contains(y), "Unexpected click at \(x), \(y)")
                        pressed = event[0]
                    } else {
                        switch pressed {
                        case 1: clicked.fulfill()
                        case 4: rightClicked.fulfill()
                        case 8, 16:
                            if !receivedWheel { scrolled.fulfill() }
                            receivedWheel = true
                        case 0: break
                        default: XCTFail("Unexpected button mask \(pressed)")
                        }
                        pressed = 0
                    }
                    nextMessage()
                }
            default: XCTFail("Unexpected RFB message \(type)")
            }
        }
    }
}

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
