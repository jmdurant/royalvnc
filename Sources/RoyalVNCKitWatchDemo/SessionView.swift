#if os(watchOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct SessionView: View {
    let hostname: String?
    let port: UInt16
    let options: SessionOptions
    @StateObject private var session: VNCSession
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @Environment(\.isLuminanceReduced) private var dimmed
    @State private var pointer = false
    @State private var viewport = DesktopViewport()
    @State private var dragStart: CGSize?
    @State private var lastDrag: CGSize?
    @State private var cursor = CGPoint(x: 0.5, y: 0.5)
    @State private var crown: Double = 0
    @State private var wheelRemainder: Double = 0
    @State private var controls = false
    @GestureState private var touching = false
    @State private var touchStart: Date?
    @State private var feedback = "Double-tap to zoom"
    @State private var scrollPosition = 0
    @FocusState private var crownFocused: Bool

    init(hostname: String?, port: UInt16, options: SessionOptions = SessionOptions()) {
        self.hostname = hostname
        self.port = port
        self.options = options
        _session = StateObject(wrappedValue: VNCSession(options: options))
#if DEBUG && targetEnvironment(simulator)
        _controls = State(initialValue: CommandLine.arguments.contains("-controls"))
        if CommandLine.arguments.contains("-pointer") {
            _pointer = State(initialValue: true)
            _feedback = State(initialValue: "Tap to click")
        }
#endif
    }

    private var practice: Bool { hostname == nil }
    private var mode: String { options.viewOnly ? "View Only" : pointer ? "Pointer" : "Pan" }

    var body: some View {
        Group {
            if practice || session.status == .connected {
                VStack(spacing: 2) {
                    if practice {
                        Text(feedback).font(.caption2).lineLimit(1).minimumScaleFactor(0.75)
                    }
                    if let image = session.currentFrame {
                        desktop(CGSize(width: image.width, height: image.height)) {
                            Image(image, scale: 1, label: Text("Remote desktop")).resizable()
                                .accessibilityIdentifier("watch.remote.frame")
                        }
                    } else if practice {
                        desktop(CGSize(width: 320, height: 200)) { practiceDesktop }
                    } else {
                        Spacer()
                        ProgressView("Waiting for screen").font(.caption2)
                        Spacer()
                    }
                    Button { controls = true } label: {
                        HStack(spacing: 5) {
                            Image(systemName: pointer ? "cursorarrow" : "hand.draw")
                            Text(mode)
                            Image(systemName: "ellipsis.circle")
                        }.font(.caption.bold())
                    }
                    .accessibilityLabel("\(mode), open controls")
                    .controlSize(.small)
                    .padding(.top, 3)
                }
            } else {
                ScrollView {
                    VStack(spacing: 8) {
                        if let delay = session.retryDelay {
                            ProgressView("Retrying in \(delay)s…").font(.caption)
                        } else if session.status == .connecting || session.status == .disconnecting {
                            ProgressView("Connecting…")
                        } else {
                            Text(session.errorMessage ?? "Disconnected").font(.caption)
                            Button("Retry", action: connect)
                        }
                        Text(options.transportLabel).font(.caption2).foregroundStyle(.secondary)
                        Button(session.retryDelay == nil ? "Back" : "Cancel") {
                            session.disconnect()
                            dismiss()
                        }
                    }
                }
            }
        }
        .navigationBarHidden(true)
        .overlay { if dimmed || phase != .active { Color.black.ignoresSafeArea() } }
        .sheet(isPresented: $session.showingCredentialPrompt, onDismiss: {
            session.cancelAuthentication()
        }) { CredentialPromptView(session: session) }
        .sheet(isPresented: $controls, onDismiss: {
            crownFocused = true
        }) { controlList }
        .onAppear { if session.connection == nil && session.retryDelay == nil { connect() } }
        .onDisappear { session.disconnect() }
        .onChange(of: session.status) {
            if session.status == .disconnected { controls = false }
        }
    }

    private func connect() {
        if let hostname { session.connect(hostname: hostname, port: port) }
    }

    private var practiceDesktop: some View {
        ZStack {
            LinearGradient(colors: [.indigo, .teal], startPoint: .topLeading, endPoint: .bottomTrailing)
            VStack(spacing: 4) {
                HStack {
                    Image(systemName: "folder.fill")
                    Spacer()
                    Image(systemName: "doc.fill")
                }
                Text(pointer ? " " : "Practice").font(.caption.bold())
                HStack {
                    Image(systemName: "photo.fill")
                    Spacer()
                    Image(systemName: "trash.fill")
                }
            }.font(.caption).padding(7)
        }
    }

    private func desktop<Content: View>(_ frame: CGSize, @ViewBuilder content: @escaping () -> Content) -> some View {
        GeometryReader { geometry in
            let view = geometry.size
            let image = viewport.rect(view: view, frame: frame)
            ZStack {
                Color.black
                content()
                    .frame(width: image.width / viewport.zoom, height: image.height / viewport.zoom)
                    .scaleEffect(viewport.zoom)
                    .offset(viewport.offset)
                if pointer {
                    Circle().fill(.white).frame(width: 9, height: 9)
                        .overlay(Circle().stroke(.black, lineWidth: 1.5))
                        .position(x: image.minX + cursor.x * image.width, y: image.minY + cursor.y * image.height)
                }
            }
            .frame(width: view.width, height: view.height)
            .clipped()
            .contentShape(Rectangle())
            .gesture(taps(view, frame))
            .simultaneousGesture(drag(view, frame))
            .onChange(of: touching) {
                if !touching { dragStart = nil; lastDrag = nil; touchStart = nil }
            }
            .onChange(of: pointer) {
                guard pointer else { return }
                let rect = viewport.rect(view: view, frame: frame)
                let screen = CGPoint(x: rect.minX + cursor.x * rect.width, y: rect.minY + cursor.y * rect.height)
                if !CGRect(origin: .zero, size: view).contains(screen),
                   let center = viewport.location(CGPoint(x: view.width / 2, y: view.height / 2), view: view, frame: frame) {
                    cursor = center
                    let p = pixel(cursor, frame)
                    session.connection?.mouseMove(x: p.0, y: p.1)
                }
            }
            .focusable()
            .focused($crownFocused)
            .digitalCrownRotation($crown, from: -1000000, through: 1000000, sensitivity: .medium, isContinuous: false, isHapticFeedbackEnabled: false)
            .onAppear { crownFocused = true }
            .onChange(of: crown) { old, new in
                guard !controls, phase == .active else { return }
                let delta = new - old
                if pointer {
                    wheelRemainder += delta
                    let steps = Int(wheelRemainder)
                    guard steps != 0 else { return }
                    wheelRemainder -= Double(steps)
                    let p = pixel(cursor, frame)
                    session.connection?.mouseWheel(steps > 0 ? .down : .up, x: p.0, y: p.1, steps: UInt32(min(20, abs(steps))))
                    scrollPosition += steps
                    feedback = "Scroll \(scrollPosition)"
                } else {
                    viewport.resize(to: viewport.zoom + CGFloat(delta) * 0.12,
                                    around: CGPoint(x: view.width / 2, y: view.height / 2), view: view, frame: frame)
                    feedback = "Zoom \(Int(viewport.zoom * 100))%"
                }
            }
            .onChange(of: frame) { viewport = DesktopViewport() }
            .onChange(of: view) { viewport.pan(to: viewport.offset, view: view, frame: frame) }
        }
    }

    private func pixel(_ point: CGPoint, _ frame: CGSize) -> (UInt16, UInt16) {
        (RemoteInput.pixel(point.x, extent: frame.width), RemoteInput.pixel(point.y, extent: frame.height))
    }

    private func taps(_ view: CGSize, _ frame: CGSize) -> some Gesture {
        SpatialTapGesture(count: 2).exclusively(before: SpatialTapGesture()).onEnded { event in
            let point: CGPoint
            let count: Int
            switch event {
            case .first(let double): point = double.location; count = 2
            case .second(let single): point = single.location; count = 1
            }
            if !pointer {
                guard viewport.location(point, view: view, frame: frame) != nil else { return }
                if count == 2 {
                    viewport.resize(to: viewport.zoom > 1 ? 1 : 2.5, around: point, view: view, frame: frame)
                    feedback = "Zoom \(Int(viewport.zoom * 100))%"
                } else { controls = true }
                return
            }
            click(cursor, frame, right: false, count: count)
        }
    }

    private func click(_ location: CGPoint, _ frame: CGSize, right: Bool, count: Int) {
        let p = pixel(location, frame)
        let button: VNCMouseButton = right ? .right : .left
        for _ in 0..<count {
            session.connection?.mouseButtonDown(button, x: p.0, y: p.1)
            session.connection?.mouseButtonUp(button, x: p.0, y: p.1)
        }
        feedback = right ? "Right click" : count == 2 ? "Double click" : "Click"
    }

    private func drag(_ view: CGSize, _ frame: CGSize) -> some Gesture {
        DragGesture(minimumDistance: 0)
            .updating($touching) { _, active, _ in active = true }
            .onChanged { value in
                if touchStart == nil { touchStart = value.time }
                if pointer {
                    let prev = lastDrag ?? .zero
                    lastDrag = value.translation
                    let dx = value.translation.width - prev.width
                    let dy = value.translation.height - prev.height
                    let image = viewport.rect(view: view, frame: frame)
                    guard (dx != 0 || dy != 0), image.width > 0, image.height > 0 else { return }
                    cursor.x = min(1, max(0, cursor.x + dx / image.width))
                    cursor.y = min(1, max(0, cursor.y + dy / image.height))
                    viewport.follow(cursor: cursor, view: view, frame: frame)
                    let p = pixel(cursor, frame)
                    session.connection?.mouseMove(x: p.0, y: p.1)
                } else {
                    let start = dragStart ?? viewport.offset
                    dragStart = start
                    viewport.pan(to: CGSize(width: start.width + value.translation.width,
                                            height: start.height + value.translation.height), view: view, frame: frame)
                }
            }
            .onEnded { value in
                dragStart = nil
                lastDrag = nil
                defer { touchStart = nil }
                guard pointer, let start = touchStart, value.time.timeIntervalSince(start) >= 0.5 else { return }
                if hypot(value.translation.width, value.translation.height) < 6 {
                    click(cursor, frame, right: true, count: 1)
                }
            }
    }

    private var controlList: some View {
        NavigationStack {
            List {
                if !options.viewOnly {
                    Button {
                        pointer.toggle()
                        wheelRemainder = 0
                        feedback = pointer ? "Tap to click" : "Double-tap to zoom"
                        controls = false
                    } label: {
                        Label(pointer ? "Pan" : "Pointer", systemImage: pointer ? "hand.draw" : "cursorarrow")
                    }
                    NavigationLink {
                        KeyboardInputView { text in
                            RemoteInput.edit(from: "", to: text).forEach(sendKey)
                            feedback = "Sent \(text.count) characters"
                            controls = false
                        }
                    } label: { Label("Keyboard", systemImage: "keyboard") }
                }
                Button {
                    viewport = DesktopViewport()
                    cursor = CGPoint(x: 0.5, y: 0.5)
                    feedback = "Zoom 100%"
                    controls = false
                } label: { Label("Fit Screen", systemImage: "arrow.down.right.and.arrow.up.left") }
                Button(role: .destructive) {
                    session.disconnect()
                    controls = false
                    dismiss()
                } label: { Label(practice ? "End Practice" : "Disconnect", systemImage: "xmark.circle") }
                if !options.viewOnly {
                    Section("Keys") {
                        keyButton("Esc", .escape)
                        keyButton("Return", .return)
                        keyButton("Backspace", .delete)
                        keyButton("Tab", .tab)
                        Button("Ctrl + Alt + Del") {
                            session.connection?.keyDown(.control)
                            session.connection?.keyDown(.option)
                            sendKey(.forwardDelete)
                            session.connection?.keyUp(.option)
                            session.connection?.keyUp(.control)
                            feedback = "Ctrl + Alt + Del"
                            controls = false
                        }
                    }
                }
                Text(practice ? "Offline practice" : options.transportLabel).font(.caption2)
            }
            .navigationTitle("Controls")
        }
    }

    private func keyButton(_ name: String, _ key: VNCKeyCode) -> some View {
        Button(name) {
            sendKey(key)
            feedback = name
            controls = false
        }
    }

    private func sendKey(_ key: VNCKeyCode) {
        session.connection?.keyDown(key)
        session.connection?.keyUp(key)
    }
}

struct KeyboardInputView: View {
    let send: (String) -> Void
    @State private var text = ""

    var body: some View {
        Form {
            TextField("Type or dictate", text: $text)
                .textInputAutocapitalization(.never)
                .disableAutocorrection(true)
            Button("Send") { send(text) }.disabled(text.isEmpty)
        }
        .navigationTitle("Keyboard")
    }
}

// MARK: - Credential Prompt

struct CredentialPromptView: View {
    @ObservedObject var session: VNCSession
    @State private var username = ""
    @State private var password = ""

    var body: some View {
        Form {
            if session.needsUsername {
                Section {
                    TextField("Username", text: $username)
                        .textInputAutocapitalization(.never)
                        .disableAutocorrection(true)
                }
            }

            Section {
                SecureField("Password", text: $password)
            }

            Button("Sign In") {
                session.submitCredentials(username: username, password: password)
            }
            .disabled(password.isEmpty || (session.needsUsername && username.isEmpty))
        }
        .navigationTitle("Sign In")
        .onAppear {
            if let saved = CredentialStore.load(host: session.connectHostname, port: session.connectPort, transport: session.transport) {
                username = saved.username
            }
        }
    }
}
#endif
