#if os(watchOS)
import SwiftUI

struct ControlsInfoView: View {
    var body: some View {
        List {
            Section("Toolbar") {
                controlRow(icon: "ellipsis.circle", title: "Mode button", description: "Tap the bottom button to switch modes, type, fit the screen or exit.")
            }

            Section("Pointer Mode") {
                controlRow(icon: "cursorarrow", title: "Mode", description: "Control the remote desktop")
                controlRow(icon: "hand.tap", title: "Tap", description: "Left click")
                controlRow(icon: "hand.tap", title: "Double Tap", description: "Double click")
                controlRow(icon: "hand.tap.fill", title: "Long Press", description: "Right click")
                controlRow(icon: "hand.draw", title: "Drag", description: "Move cursor and pan zoomed view")
                controlRow(icon: "digitalcrown.arrow.clockwise", title: "Digital Crown", description: "Scroll wheel")
            }

            Section("Pan Mode") {
                controlRow(icon: "hand.draw", title: "Mode", description: "Zoom and pan without sending clicks")
                controlRow(icon: "hand.tap", title: "Tap", description: "Open controls")
                controlRow(icon: "hand.tap", title: "Double Tap", description: "Zoom in / zoom out")
                controlRow(icon: "hand.draw", title: "Drag", description: "Pan the viewport")
                controlRow(icon: "digitalcrown.arrow.clockwise", title: "Digital Crown", description: "Fine zoom control")
            }

            Section("Toolbar Actions") {
                controlRow(icon: "cursorarrow", title: "Pointer / Pan", description: "Toggle input mode")
                controlRow(icon: "keyboard", title: "Keyboard", description: "Type or dictate, then tap Send")
                controlRow(icon: "escape", title: "Esc", description: "Send Escape key")
                controlRow(icon: "return.left", title: "Return", description: "Send Return key")
                controlRow(icon: "delete.backward", title: "Backspace", description: "Delete the previous character")
                controlRow(icon: "tab", title: "Tab", description: "Send Tab key")
                controlRow(icon: "power", title: "Ctrl+Alt+Del", description: "Send Ctrl+Alt+Delete")
                controlRow(icon: "xmark.circle", title: "Disconnect", description: "End VNC session")
            }
        }
        .navigationTitle("Controls")
    }

    private func controlRow(icon: String, title: String, description: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon)
                .font(.body)
                .foregroundStyle(.blue)
                .frame(width: 24)

            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.body)
                Text(description)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }
}
#endif
