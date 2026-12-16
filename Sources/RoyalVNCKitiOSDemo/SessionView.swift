#if os(iOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

enum InputMode: String {
    case direct   // Tap where you want to click
    case trackpad // Drag moves cursor relatively (like a laptop trackpad)
}

struct SessionView: View {
    let hostname: String
    let port: UInt16

    let options: SessionOptions
    @StateObject private var session: VNCSession
    @Environment(\.scenePhase) private var scenePhase

    init(hostname: String, port: UInt16, options: SessionOptions = SessionOptions()) {
        self.hostname = hostname
        self.port = port
        self.options = options
        _session = StateObject(wrappedValue: VNCSession(options: options))
    }

    @Environment(\.dismiss) private var dismiss

    // Viewport state
    @State private var viewport = DesktopViewport()
    private var zoomScale: CGFloat { viewport.zoom }
    @State private var dragging = false
    @State private var holdStart: CGPoint = .zero
    @State private var validHold = false
    @State private var mouseDown: VNCMouseButton?
    private var panOffset: CGSize { viewport.offset }

    // Cursor position (normalized 0-1)
    @State private var cursorX: CGFloat = 0.5
    @State private var cursorY: CGFloat = 0.5
    private func cursorPoint(_ size: CGSize) -> (x: UInt16, y: UInt16) {
        (RemoteInput.pixel(cursorX, extent: size.width), RemoteInput.pixel(cursorY, extent: size.height))
    }

    // Input mode
    @State private var inputMode: InputMode = .direct

    // UI state
    @State private var showingToolbar = true
    @State private var showingActions = false
    @State private var showingKeyboard = false
    @State private var toolbarAutoHideTask: Task<Void, Never>?

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color.black.ignoresSafeArea()

                if session.status == .connected, let cgImage = session.currentFrame {
                    let frameSize = CGSize(width: cgImage.width, height: cgImage.height)

                    Image(cgImage, scale: 1.0, label: Text("VNC"))
                        .resizable()
                        .interpolation(.high)
                        .aspectRatio(contentMode: .fit)
                        .scaleEffect(zoomScale)
                        .offset(panOffset)
                    gestures(view: geometry.size, frame: frameSize)
                    if !options.viewOnly {
                        cursorOverlay(viewSize: geometry.size, frameSize: frameSize)
                    }
                }

                if session.status != .connected && session.errorMessage == nil {
                    VStack(spacing: 16) {
                        if session.status == .disconnected && session.connection == nil && session.retryDelay == nil {
                            Text("Disconnected")
                            Button("Reconnect") { session.connect(hostname: hostname, port: port) }
                            Button("Back") { dismiss() }
                        } else {
                            if let delay = session.retryDelay {
                                ProgressView("Connection lost. Retrying in \(delay) seconds…")
                            } else {
                                ProgressView("Connecting…")
                            }
                            Button("Cancel") {
                                session.disconnect()
                                dismiss()
                            }
                        }
                    }
                    .foregroundStyle(.white)
                    .buttonStyle(.bordered)
                }

                if let error = session.errorMessage {
                    VStack(spacing: 16) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .font(.largeTitle)
                        Text(verbatim: "\(hostname):\(port) · \(options.transportLabel)")
                            .font(.caption).foregroundStyle(.white)
                        Text(error)
                            .font(.headline)
                            .multilineTextAlignment(.center)
                        Button("Retry") { session.connect(hostname: hostname, port: port) }
                            .buttonStyle(.borderedProminent)
                        Button("Dismiss") { dismiss() }
                            .buttonStyle(.bordered)
                    }
                    .padding(.horizontal, 20)
                    .foregroundStyle(.red)
                }

                // Floating toolbar (top)
                if showingToolbar && session.status == .connected {
                    VStack {
                        floatingToolbar
                        Spacer()
                        modeIndicator
                    }
                }

                // Toolbar handle (bottom center)
                if session.status == .connected && !showingToolbar {
                    VStack {
                        Spacer()
                        Button {
                            showingToolbar = true
                            scheduleToolbarHide()
                        } label: {
                            Capsule().fill(.white.opacity(0.75))
                                .frame(width: 48, height: 5)
                                .frame(width: 100, height: 44)
                                .contentShape(Rectangle())
                        }
                        .accessibilityLabel("Show toolbar")
                        .padding(.bottom, 18)
                    }
                }
            }
        }
        .ignoresSafeArea()
        .overlay {
            if scenePhase != .active { Color.black.ignoresSafeArea() }
        }
        .navigationBarHidden(true)
        .statusBarHidden(true)
        .sheet(isPresented: $session.showingCredentialPrompt, onDismiss: {
            if session.hasPendingCredentialRequest {
                session.cancelAuthentication()
                dismiss()
            }
        }) {
            CredentialPromptView(session: session)
        }
        .sheet(isPresented: $showingKeyboard) {
            KeyboardInputView(session: session)
        }
        .sheet(isPresented: $showingActions) {
            ActionsSheet(session: session)
                .presentationDetents([.medium])
        }
        .onAppear {
            session.connect(hostname: hostname, port: port)
        }
        .onChange(of: session.status) { state in
            if state == .connected {
                showingToolbar = true
                scheduleToolbarHide()
            } else {
                dragging = false
                mouseDown = nil
                showingActions = false
                showingKeyboard = false
            }
        }
        .onDisappear {
            toolbarAutoHideTask?.cancel()
            session.disconnect()
        }
    }

    // MARK: - Floating Toolbar

    private var floatingToolbar: some View {
        HStack(spacing: 12) {
            Button { dismiss() } label: {
                Image(systemName: "xmark.circle.fill")
                    .font(.title2)
            }.accessibilityLabel("Disconnect")

            Spacer()

            Text(options.transportLabel).font(.caption)
            if !options.viewOnly {
                // Input mode toggle
                Button {
                    inputMode = inputMode == .direct ? .trackpad : .direct
                } label: {
                    Image(systemName: inputMode == .direct ? "hand.tap" : "cursorarrow")
                        .font(.title3)
                }
                .accessibilityLabel(inputMode == .direct ? "Switch to trackpad" : "Switch to direct touch")

                Button { showingKeyboard = true } label: {
                    Image(systemName: "keyboard")
                        .font(.title3)
                }
                .accessibilityLabel("Keyboard")

                // More actions
                Button { showingActions = true } label: {
                    Image(systemName: "ellipsis.circle")
                        .font(.title3)
                }.accessibilityLabel("More actions")
            }
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 20)
        .padding(.vertical, 12)
        .background(.ultraThinMaterial)
        .clipShape(Capsule())
        .padding(.horizontal, 16)
        .padding(.top, 60)
        .transition(.move(edge: .top).combined(with: .opacity))
    }

    private var modeIndicator: some View {
        Text(options.viewOnly ? "View Only" : (inputMode == .direct ? "Direct Touch" : "Trackpad"))
            .font(.caption)
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(.ultraThinMaterial)
            .clipShape(Capsule())
            .foregroundStyle(.white)
            .padding(.bottom, 40)
            .transition(.opacity)
    }

    private func scheduleToolbarHide() {
        toolbarAutoHideTask?.cancel()
        toolbarAutoHideTask = Task {
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            if !Task.isCancelled {
                withAnimation { showingToolbar = false }
            }
        }
    }

    // MARK: - Cursor Overlay

    private func cursorOverlay(viewSize: CGSize, frameSize: CGSize) -> some View {
        let bounds = viewport.rect(view: viewSize, frame: frameSize)
        let screenX = bounds.minX + cursorX * bounds.width
        let screenY = bounds.minY + cursorY * bounds.height

        return Circle()
            .fill(.white)
            .frame(width: 10, height: 10)
            .shadow(color: .black, radius: 2)
            .position(x: screenX, y: screenY)
            .opacity(inputMode == .trackpad ? 1.0 : 0.5)
            .allowsHitTesting(false)
    }

    // MARK: - Gestures

    private func gestures(view: CGSize, frame: CGSize) -> some View {
        DesktopGestures { location, count in
            if count == 3 {
                showingToolbar.toggle()
                scheduleToolbarHide()
            } else if count == 2 && inputMode == .direct {
                withAnimation { zoom(to: zoomScale > 1 ? 1 : 2.5, at: location, view: view, frame: frame) }
            } else if !options.viewOnly {
                if inputMode == .direct {
                    guard viewport.location(location, view: view, frame: frame) != nil else { return }
                    position(location, view: view, frame: frame)
                }
                let p = cursorPoint(frame)
                for _ in 0..<count {
                    session.connection?.mouseButtonDown(.left, x: p.x, y: p.y)
                    session.connection?.mouseButtonUp(.left, x: p.x, y: p.y)
                }
            }
        } move: { delta in
            if zoomScale > 1 && inputMode == .direct {
                viewport.pan(to: CGSize(width: panOffset.width + delta.x, height: panOffset.height + delta.y),
                                    view: view, frame: frame)
            } else if !options.viewOnly {
                moveCursor(delta, view: view, frame: frame)
                let p = cursorPoint(frame)
                session.connection?.mouseMove(x: p.x, y: p.y)
            }
        } pinch: { factor, center in
            zoom(to: zoomScale * factor, at: center, view: view, frame: frame)
        } scroll: { steps in
            guard !options.viewOnly else { return }
            let p = cursorPoint(frame)
            session.connection?.mouseWheel(steps > 0 ? .up : .down, x: p.x, y: p.y, steps: UInt32(abs(steps)))
        } hold: { state, location in
            guard !options.viewOnly else { return }
            switch state {
            case .began:
                validHold = inputMode == .trackpad || viewport.location(location, view: view, frame: frame) != nil
                guard validHold else { return }
                holdStart = location
                if inputMode == .direct { position(location, view: view, frame: frame) }
            case .changed:
                guard validHold else { return }
                let delta = CGPoint(x: location.x - holdStart.x, y: location.y - holdStart.y)
                if !dragging {
                    guard hypot(delta.x, delta.y) >= 5 else { return }
                    let p = cursorPoint(frame)
                    session.connection?.mouseButtonDown(.left, x: p.x, y: p.y)
                    dragging = true
                }
                holdStart = location
                if inputMode == .direct { position(location, view: view, frame: frame) }
                else { moveCursor(delta, view: view, frame: frame) }
                let p = cursorPoint(frame)
                session.connection?.mouseMove(x: p.x, y: p.y)
            case .ended, .cancelled, .failed:
                guard validHold else { return }
                validHold = false
                let p = cursorPoint(frame)
                if dragging {
                    session.connection?.mouseButtonUp(.left, x: p.x, y: p.y)
                    dragging = false
                } else if state == .ended {
                    session.connection?.mouseButtonDown(.right, x: p.x, y: p.y)
                    session.connection?.mouseButtonUp(.right, x: p.x, y: p.y)
                }
            default: break
            }
        } pointer: { location, button, down in
            guard !options.viewOnly else { return }
            let inside = viewport.location(location, view: view, frame: frame) != nil
            guard inside || mouseDown != nil else { return }
            position(location, view: view, frame: frame)
            let p = cursorPoint(frame)
            if let button {
                if down {
                    mouseDown = button
                    session.connection?.mouseButtonDown(button, x: p.x, y: p.y)
                } else if let pressed = mouseDown {
                    session.connection?.mouseButtonUp(pressed, x: p.x, y: p.y)
                    mouseDown = nil
                }
            } else {
                session.connection?.mouseMove(x: p.x, y: p.y)
            }
        }
        .onChange(of: view) { size in viewport.pan(to: panOffset, view: size, frame: frame) }
        .onChange(of: frame) { size in viewport.pan(to: panOffset, view: view, frame: size) }
        .onChange(of: inputMode) { mode in
            guard mode == .trackpad else { return }
            let rect = viewport.rect(view: view, frame: frame)
            let screen = CGPoint(x: rect.minX + cursorX * rect.width, y: rect.minY + cursorY * rect.height)
            if !CGRect(origin: .zero, size: view).contains(screen),
               let center = viewport.location(CGPoint(x: view.width / 2, y: view.height / 2), view: view, frame: frame) {
                cursorX = center.x
                cursorY = center.y
                let p = cursorPoint(frame)
                session.connection?.mouseMove(x: p.x, y: p.y)
            }
        }
    }

    private func scale(_ view: CGSize, _ frame: CGSize) -> CGFloat {
        min(view.width / frame.width, view.height / frame.height) * zoomScale
    }

    private func zoom(to target: CGFloat, at point: CGPoint, view: CGSize, frame: CGSize) {
        viewport.resize(to: target, around: point, view: view, frame: frame)
    }

    private func moveCursor(_ delta: CGPoint, view: CGSize, frame: CGSize) {
        let factor = scale(view, frame)
        guard factor > 0 else { return }
        cursorX = min(1, max(0, cursorX + delta.x / (frame.width * factor)))
        cursorY = min(1, max(0, cursorY + delta.y / (frame.height * factor)))
        viewport.follow(cursor: CGPoint(x: cursorX, y: cursorY), view: view, frame: frame)
    }

    private func position(_ point: CGPoint, view: CGSize, frame: CGSize) {
        let factor = scale(view, frame)
        guard factor > 0 else { return }
        cursorX = min(1, max(0, 0.5 + (point.x - view.width / 2 - panOffset.width) / (frame.width * factor)))
        cursorY = min(1, max(0, 0.5 + (point.y - view.height / 2 - panOffset.height) / (frame.height * factor)))
    }

}

// MARK: - Actions Sheet

struct ActionsSheet: View {
    @ObservedObject var session: VNCSession
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section("Connection") {
                    LabeledContent("Server", value: session.connectHostname)
                    LabeledContent("Port", value: String(session.connectPort))
                    LabeledContent("Transport", value: session.transport.label)
                    if let frame = session.currentFrame {
                        LabeledContent("Desktop", value: "\(frame.width) × \(frame.height)")
                    }
                }
                Section("Special Keys") {
                    actionRow(icon: "escape", title: "Escape") {
                        sendKey(.escape)
                        dismiss()
                    }
                    actionRow(icon: "return.left", title: "Return") {
                        sendKey(.return)
                        dismiss()
                    }
                    actionRow(icon: "delete.backward", title: "Delete") {
                        sendKey(.delete)
                        dismiss()
                    }
                    actionRow(icon: "tab", title: "Tab") {
                        sendKey(.tab)
                        dismiss()
                    }
                    actionRow(icon: "space", title: "Space") {
                        sendKey(.space)
                        dismiss()
                    }
                }

                Section("Gestures") {
                    Text("Swipe with two fingers to scroll. Pinch to zoom. Hold to right-click, or hold and move to drag. Triple-tap for the toolbar.")
                }

                Section("Combinations") {
                    actionRow(icon: "rectangle.on.rectangle", title: "Alt + Tab") {
                        session.connection?.keyDown(.option)
                        sendKey(.tab)
                        session.connection?.keyUp(.option)
                        dismiss()
                    }
                    actionRow(icon: "command", title: "Command + Tab") {
                        session.connection?.keyDown(.command)
                        sendKey(.tab)
                        session.connection?.keyUp(.command)
                        dismiss()
                    }
                    actionRow(icon: "power", title: "Ctrl + Alt + Del") {
                        sendCtrlAltDel()
                        dismiss()
                    }
                }

                Section {
                    Button(role: .destructive) {
                        session.disconnect()
                        dismiss()
                    } label: {
                        Label("Disconnect", systemImage: "xmark.circle")
                    }
                }
            }
            .navigationTitle("Actions")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }

    private func actionRow(icon: String, title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: icon)
        }
    }

    private func sendKey(_ key: VNCKeyCode) {
        session.connection?.keyDown(key)
        session.connection?.keyUp(key)
    }

    private func sendCtrlAltDel() {
        session.connection?.keyDown(.control)
        session.connection?.keyDown(.option)
        session.connection?.keyDown(.forwardDelete)
        session.connection?.keyUp(.forwardDelete)
        session.connection?.keyUp(.option)
        session.connection?.keyUp(.control)
    }
}

// MARK: - Keyboard Input

struct KeyboardInputView: View {
    @ObservedObject var session: VNCSession
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var previousText = ""
    @FocusState private var isFocused: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 12) {
                    Text("Type text to send to the remote computer")
                        .font(.headline)
                        .multilineTextAlignment(.center)

                    TextField("Type here...", text: $text)
                        .focused($isFocused)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .onChange(of: text) { newValue in
                            handleTextChange(from: previousText, to: newValue)
                            previousText = newValue
                        }
                        .onSubmit {
                            sendSpecialKey(.return)
                        }

                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack {
                            Button("Esc") { sendSpecialKey(.escape) }
                            Button("Tab") { sendSpecialKey(.tab) }
                            Button("⌫") { sendSpecialKey(.delete) }.accessibilityLabel("Backspace")
                            Button("Del") { sendSpecialKey(.forwardDelete) }
                            Button("↵") { sendSpecialKey(.return) }.accessibilityLabel("Return")
                        }
                    }
                    HStack {
                        Button("←") { sendSpecialKey(.leftArrow) }.accessibilityLabel("Left arrow")
                        Button("↑") { sendSpecialKey(.upArrow) }.accessibilityLabel("Up arrow")
                        Button("↓") { sendSpecialKey(.downArrow) }.accessibilityLabel("Down arrow")
                        Button("→") { sendSpecialKey(.rightArrow) }.accessibilityLabel("Right arrow")
                    }
                }
                .buttonStyle(.bordered)
                .padding()
            }
            .navigationBarTitleDisplayMode(.inline)
            .navigationTitle("Keyboard")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
            .onAppear { isFocused = true }
        }
    }

    private func handleTextChange(from old: String, to new: String) {
        RemoteInput.edit(from: old, to: new).forEach(sendKey)
    }

    private func sendSpecialKey(_ key: VNCKeyCode) {
        // Do not diff across a change of field or remote line.
        previousText = ""
        text = ""
        sendKey(key)
        isFocused = true
    }

    private func sendKey(_ key: VNCKeyCode) {
        session.connection?.keyDown(key)
        session.connection?.keyUp(key)
    }
}

// MARK: - Credential Prompt

struct CredentialPromptView: View {
    @ObservedObject var session: VNCSession
    @State private var username = ""
    @State private var password = ""

    var body: some View {
        NavigationStack {
            Form {
                Text(session.transport.label)
                if session.needsUsername {
                    Section("Username") {
                        TextField("Username", text: $username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                }

                Section("Password") {
                    SecureField("Password", text: $password)
                }

                Section {
                    Button("Sign In") {
                        session.submitCredentials(username: username, password: password)
                    }
                    .disabled(password.isEmpty || (session.needsUsername && username.isEmpty))
                }
            }
            .navigationTitle("Sign In")
            .onAppear {
                if let saved = CredentialStore.load(host: session.connectHostname, port: session.connectPort, transport: session.transport) {
                    username = saved.username
                }
            }
        }
    }
}
#endif
