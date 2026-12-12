import Foundation
import RoyalVNCKit

public enum RemoteInput {
    public static let mode: VNCConnection.Settings.InputMode = .forwardKeyboardShortcutsIfNotInUseLocally

    public static func port(_ text: String) -> UInt16? {
        guard text.allSatisfy({ $0.isASCII && $0.isNumber }),
              let value = UInt16(text), value > 0 else { return nil }
        return value
    }

    public static func pixel(_ fraction: CGFloat, extent: CGFloat) -> UInt16 {
        guard fraction.isFinite, extent.isFinite, extent >= 1 else { return 0 }
        return UInt16(min(65535, extent - 1, max(0, fraction * extent)))
    }

    // Keep the remote caret at the end of this typing buffer between edits.
    public static func edit(from old: String, to new: String) -> [VNCKeyCode] {
        guard old != new else { return [] }
        let prefix = zip(old, new).prefix(while: { $0 == $1 }).count
        let before = old.dropFirst(prefix)
        let after = new.dropFirst(prefix)
        let suffix = zip(before.reversed(), after.reversed()).prefix(while: { $0 == $1 }).count
        var keys = Array(repeating: VNCKeyCode.leftArrow, count: suffix)
        keys += Array(repeating: .delete, count: before.count - suffix)
        for character in after.dropLast(suffix) {
            if character.isNewline { keys.append(.return) }
            else if character == "\t" { keys.append(.tab) }
            else { keys += VNCKeyCode.withCharacter(character) }
        }
        keys += Array(repeating: .rightArrow, count: suffix)
        return keys
    }
}
