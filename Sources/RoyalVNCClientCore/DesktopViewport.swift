import Foundation

/// Gestures use viewport coordinates, independent of the scaled image bounds.
public struct DesktopViewport {
    public private(set) var zoom: CGFloat = 1
    public private(set) var offset = CGSize.zero
    public init() {}

    public func rect(view: CGSize, frame: CGSize) -> CGRect {
        guard frame.width > 0, frame.height > 0, view.width > 0, view.height > 0 else { return .zero }
        let factor = min(view.width / frame.width, view.height / frame.height) * zoom
        let w = frame.width * factor, h = frame.height * factor
        return CGRect(x: (view.width - w) / 2 + offset.width,
                      y: (view.height - h) / 2 + offset.height, width: w, height: h)
    }

    public mutating func pan(to target: CGSize, view: CGSize, frame: CGSize) {
        let image = rect(view: view, frame: frame)
        let x = max(0, (image.width - view.width) / 2)
        let y = max(0, (image.height - view.height) / 2)
        offset = CGSize(width: min(x, max(-x, target.width)), height: min(y, max(-y, target.height)))
    }

    public mutating func resize(to value: CGFloat, around point: CGPoint, view: CGSize, frame: CGSize) {
        let next = min(5, max(1, value))
        let ratio = next / zoom
        zoom = next
        pan(to: CGSize(width: offset.width * ratio + (point.x - view.width / 2) * (1 - ratio),
                       height: offset.height * ratio + (point.y - view.height / 2) * (1 - ratio)),
            view: view, frame: frame)
    }

    public func location(_ point: CGPoint, view: CGSize, frame: CGSize) -> CGPoint? {
        let image = rect(view: view, frame: frame)
        guard !image.isEmpty, image.contains(point) else { return nil }
        return CGPoint(x: (point.x - image.minX) / image.width, y: (point.y - image.minY) / image.height)
    }

    /// Pans the viewport to keep a normalized cursor inside a central deadzone
    /// (fraction of viewport extent on each side of center; 0 locks to center),
    /// releasing smoothly at the desktop edges where pan clamps.
    public mutating func follow(cursor: CGPoint, deadzone: CGFloat = 0.12, view: CGSize, frame: CGSize) {
        let image = rect(view: view, frame: frame)
        guard !image.isEmpty else { return }
        let dx = image.minX + cursor.x * image.width - view.width / 2
        let dy = image.minY + cursor.y * image.height - view.height / 2
        let limitX = view.width * max(0, min(0.5, deadzone))
        let limitY = view.height * max(0, min(0.5, deadzone))
        let excessX = dx - min(limitX, max(-limitX, dx))
        let excessY = dy - min(limitY, max(-limitY, dy))
        guard excessX != 0 || excessY != 0 else { return }
        pan(to: CGSize(width: offset.width - excessX, height: offset.height - excessY),
            view: view, frame: frame)
    }
}
