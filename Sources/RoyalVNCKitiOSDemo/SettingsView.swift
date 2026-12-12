#if os(iOS)
import SwiftUI
import RoyalVNCKit

struct SettingsView: View {
    @ObservedObject var settings = ConnectionSettings.shared

    var body: some View {
        Form {
            Section("Appearance") {
                Picker("Theme", selection: $settings.appearance) {
                    ForEach(AppAppearance.allCases, id: \.self) { mode in
                        Text(mode.label).tag(mode)
                    }
                }
                .pickerStyle(.segmented)
            }

            Section("Color Depth") {
                Picker("Color Depth", selection: $settings.colorDepth) {
                    Text("8-bit (256 Colors)").tag(VNCConnection.Settings.ColorDepth.depth8Bit)
                    Text("16-bit").tag(VNCConnection.Settings.ColorDepth.depth16Bit)
                    Text("24-bit (Full Color)").tag(VNCConnection.Settings.ColorDepth.depth24Bit)
                }
            }

            Section("Encodings") {
                ForEach(allEncodings, id: \.self) { encoding in
                    Toggle(encoding.description, isOn: encodingBinding(for: encoding))
                }
            }

            Section("Connection") {
                Toggle("Reconnect Automatically", isOn: $settings.automaticallyReconnect)
                Toggle("Shared Session", isOn: $settings.isShared)
                Toggle("Allow Clipboard Sync for Selected Profiles", isOn: $settings.isClipboardRedirectionEnabled)
            }

            Section {
                Button("Reset to Defaults") {
                    settings.colorDepth = .depth24Bit
                    settings.automaticallyReconnect = true
                    settings.isShared = true
                    settings.isScalingEnabled = true
                    settings.isClipboardRedirectionEnabled = false
                    settings.frameEncodings = .default
                    settings.appearance = .system
                }
            }
        }
        .navigationTitle("Settings")
    }

    private var allEncodings: [VNCFrameEncodingType] {
        [.tight, .zlib, .zrle, .hextile, .coRRE, .rre]
    }

    private func encodingBinding(for encoding: VNCFrameEncodingType) -> Binding<Bool> {
        Binding(
            get: { settings.frameEncodings.contains(encoding) },
            set: { enabled in
                if enabled {
                    if !settings.frameEncodings.contains(encoding) {
                        settings.frameEncodings.append(encoding)
                    }
                } else {
                    if settings.frameEncodings.count > 1 {
                        settings.frameEncodings.removeAll { $0 == encoding }
                    }
                }
            }
        )
    }
}
#endif
