#if os(iOS)
import SwiftUI
import UIKit

// Use one coordinate space covering the entire viewport, including letterboxing.
struct DesktopGestures: UIViewRepresentable {
    let tap: (CGPoint, Int) -> Void
    let move: (CGPoint) -> Void
    let pinch: (CGFloat, CGPoint) -> Void
    let scroll: (Int) -> Void
    let hold: (UIGestureRecognizer.State, CGPoint) -> Void

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        let handler = context.coordinator
        let single = UITapGestureRecognizer(target: handler, action: #selector(Coordinator.tap))
        let double = UITapGestureRecognizer(target: handler, action: #selector(Coordinator.tap))
        double.numberOfTapsRequired = 2
        let triple = UITapGestureRecognizer(target: handler, action: #selector(Coordinator.tap))
        triple.numberOfTapsRequired = 3
        single.require(toFail: double)
        double.require(toFail: triple)
        let press = UILongPressGestureRecognizer(target: handler, action: #selector(Coordinator.press))
        let pan = UIPanGestureRecognizer(target: handler, action: #selector(Coordinator.pan))
        pan.maximumNumberOfTouches = 1
        let wheel = UIPanGestureRecognizer(target: handler, action: #selector(Coordinator.wheel))
        wheel.minimumNumberOfTouches = 2
        wheel.maximumNumberOfTouches = 2
        let zoom = UIPinchGestureRecognizer(target: handler, action: #selector(Coordinator.zoom))
        for gesture in [single, double, triple, press, pan, zoom, wheel] {
            view.addGestureRecognizer(gesture)
        }
        return view
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func updateUIView(_ view: UIView, context: Context) { context.coordinator.input = self }

    @MainActor final class Coordinator: NSObject {
        var input: DesktopGestures
        init(_ input: DesktopGestures) { self.input = input }

        @objc func tap(_ gesture: UITapGestureRecognizer) {
            input.tap(gesture.location(in: gesture.view), gesture.numberOfTapsRequired)
        }

        @objc func press(_ gesture: UILongPressGestureRecognizer) {
            input.hold(gesture.state, gesture.location(in: gesture.view))
        }

        @objc func pan(_ gesture: UIPanGestureRecognizer) {
            input.move(gesture.translation(in: gesture.view))
            gesture.setTranslation(.zero, in: gesture.view)
        }

        @objc func zoom(_ gesture: UIPinchGestureRecognizer) {
            guard gesture.numberOfTouches == 2 else { return }
            input.pinch(gesture.scale, gesture.location(in: gesture.view))
            gesture.scale = 1
        }

        @objc func wheel(_ gesture: UIPanGestureRecognizer) {
            let y = gesture.translation(in: gesture.view).y
            let steps = Int(y / 28)
            guard steps != 0 else { return }
            input.scroll(steps)
            gesture.setTranslation(CGPoint(x: 0, y: y.truncatingRemainder(dividingBy: 28)), in: gesture.view)
        }
    }
}
#endif
