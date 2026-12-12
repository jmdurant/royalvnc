#if os(tvOS)
import GameController
import RoyalVNCKit
import SwiftUI

// A single focus target owns Siri Remote events. SwiftUI removes it whenever
// local controls are visible so navigating a menu cannot click the desktop.
struct DesktopInput: UIViewRepresentable {
    enum Event {
        case move(CGFloat, CGFloat), scroll(CGFloat, CGFloat)
        case select(Bool), button(VNCMouseButton, Bool), key(VNCKeyCode, Bool)
        case controls, exit, cancel
    }
    let send: (Event) -> Void

    func makeUIView(context: Context) -> Surface { Surface() }
    func updateUIView(_ view: Surface, context: Context) { view.send = send }
    static func dismantleUIView(_ view: Surface, coordinator: ()) { view.stop() }

    final class Surface: UIView {
        var send: ((Event) -> Void)?
        private var observers = [NSObjectProtocol]()
        private var cleanup = [() -> Void]()
        private var stick = CGPoint.zero
        private var timer: Timer?
        private var keys = [UIKeyboardHIDUsage: [VNCKeyCode]]()
        override var canBecomeFocused: Bool { true }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            guard window != nil else { stop(); return }
            if gestureRecognizers == nil {
                let swipe = UIPanGestureRecognizer(target: self, action: #selector(pan))
                swipe.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.indirect.rawValue)]
                swipe.cancelsTouchesInView = false
                addGestureRecognizer(swipe)
            }
            guard observers.isEmpty else { return }
            for name in [Notification.Name.GCControllerDidConnect, .GCControllerDidDisconnect,
                         .GCMouseDidConnect, .GCMouseDidDisconnect] {
                observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) {
                    [weak self] _ in MainActor.assumeIsolated { self?.bindDevices() }
                })
            }
            bindDevices()
        }

        func stop() {
            observers.forEach { NotificationCenter.default.removeObserver($0) }
            observers.removeAll()
            unbind()
            send = nil
        }

        private func unbind() {
            send?(.cancel)
            cleanup.forEach { $0() }
            cleanup.removeAll()
            timer?.invalidate()
            timer = nil
            stick = .zero
            keys.removeAll()
        }

        private func bindDevices() {
            unbind()
            for mouse in GCMouse.mice() {
                guard let input = mouse.mouseInput else { continue }
                input.mouseMovedHandler = { [weak self] _, x, y in self?.send?(.move(CGFloat(x), -CGFloat(y))) }
                input.scroll.valueChangedHandler = { [weak self] _, x, y in self?.send?(.scroll(CGFloat(x), -CGFloat(y))) }
                input.leftButton.pressedChangedHandler = { [weak self] _, _, down in self?.send?(.button(.left, down)) }
                input.rightButton?.pressedChangedHandler = { [weak self] _, _, down in self?.send?(.button(.right, down)) }
                cleanup.append {
                    input.mouseMovedHandler = nil
                    input.scroll.valueChangedHandler = nil
                    input.leftButton.pressedChangedHandler = nil
                    input.rightButton?.pressedChangedHandler = nil
                }
            }
            // UIKit handles Select and the directional pad. Bind only additional
            // extended controls here to avoid dispatching the same press twice.
            for controller in GCController.controllers() {
                guard let pad = controller.extendedGamepad else { continue }
                pad.leftThumbstick.valueChangedHandler = { [weak self] _, x, y in
                    self?.stick = CGPoint(x: abs(x) > 0.15 ? CGFloat(x) : 0, y: abs(y) > 0.15 ? -CGFloat(y) : 0)
                }
                pad.buttonX.pressedChangedHandler = { [weak self] _, _, down in self?.send?(.button(.right, down)) }
                pad.buttonY.pressedChangedHandler = { [weak self] _, _, down in if down { self?.send?(.controls) } }
                pad.rightShoulder.pressedChangedHandler = { [weak self] _, _, down in self?.send?(.button(.left, down)) }
                cleanup.append {
                    pad.leftThumbstick.valueChangedHandler = nil
                    pad.buttonX.pressedChangedHandler = nil
                    pad.buttonY.pressedChangedHandler = nil
                    pad.rightShoulder.pressedChangedHandler = nil
                }
            }
            if !cleanup.isEmpty {
                timer = Timer.scheduledTimer(withTimeInterval: 1/60, repeats: true) { [weak self] _ in
                    MainActor.assumeIsolated {
                        guard let self, self.stick != .zero else { return }
                        self.send?(.move(self.stick.x * 12, self.stick.y * 12))
                    }
                }
            }
        }

        @objc private func pan(_ gesture: UIPanGestureRecognizer) {
            let delta = gesture.translation(in: self)
            gesture.setTranslation(.zero, in: self)
            send?(.move(delta.x, delta.y))
        }

        private func handle(_ press: UIPress, down: Bool) -> Bool {
            if let key = press.key {
                let special: [UIKeyboardHIDUsage: VNCKeyCode] = [
                    .keyboardUpArrow: .upArrow, .keyboardDownArrow: .downArrow,
                    .keyboardLeftArrow: .leftArrow, .keyboardRightArrow: .rightArrow,
                    .keyboardReturnOrEnter: .return, .keyboardEscape: .escape,
                    .keyboardDeleteOrBackspace: .delete, .keyboardDeleteForward: .forwardDelete,
                    .keyboardTab: .tab, .keyboardLeftControl: .control, .keyboardRightControl: .control,
                    .keyboardLeftAlt: .option, .keyboardRightAlt: .option,
                    .keyboardLeftGUI: .command, .keyboardRightGUI: .command,
                    .keyboardLeftShift: .shift, .keyboardRightShift: .shift
                ]
                if down {
                    keys[key.keyCode] = special[key.keyCode].map { [$0] } ??
                        key.charactersIgnoringModifiers.flatMap { VNCKeyCode.withCharacter($0) }
                }
                for code in keys[key.keyCode] ?? [] { send?(.key(code, down)) }
                if !down { keys[key.keyCode] = nil }
                return true
            }
            switch press.type {
            case .select: send?(.select(down))
            case .playPause: if down { send?(.controls) }
            case .menu: if down { send?(.exit) }
            case .upArrow: if down { send?(.move(0, -32)) }
            case .downArrow: if down { send?(.move(0, 32)) }
            case .leftArrow: if down { send?(.move(-32, 0)) }
            case .rightArrow: if down { send?(.move(32, 0)) }
            default: return false
            }
            return true
        }

        override func pressesBegan(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
            let rest = presses.filter { !handle($0, down: true) }
            if !rest.isEmpty { super.pressesBegan(rest, with: event) }
        }
        override func pressesEnded(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
            let rest = presses.filter { !handle($0, down: false) }
            if !rest.isEmpty { super.pressesEnded(rest, with: event) }
        }
        override func pressesCancelled(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
            send?(.cancel)
            keys.removeAll()
        }
    }
}
#endif
