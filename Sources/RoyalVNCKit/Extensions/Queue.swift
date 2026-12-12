#if canImport(Darwin)
import Foundation
#endif

// UI input and the network send loop run on different executors.
final class Queue<T> {
#if canImport(Darwin)
    private let lock = NSLock()
#else
    private let lock = Spinlock()
#endif
    private var list = ArraySlice<T>()

    func enqueue(_ element: T) {
        lock.lock()
        defer { lock.unlock() }
        list.append(element)
    }

    func dequeue() -> T? {
        lock.lock()
        defer { lock.unlock() }
        let element = list.popFirst()
        if list.isEmpty { list = [] }
        else if list.startIndex >= 256 && list.startIndex >= list.count {
            list = ArraySlice(Array(list))
        }
        return element
    }

    func clear() {
        lock.lock()
        defer { lock.unlock() }
        list = []
    }
}
