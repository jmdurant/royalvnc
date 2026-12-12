#if os(tvOS)
import RoyalVNCClientCore
import SwiftUI
import RoyalVNCKit

struct SessionView: View {
    let profile: ServerProfile
    @StateObject private var session: VNCSession
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @State private var viewport = DesktopViewport()
    @State private var cursor = CGPoint(x: 0.5, y: 0.5)
    @State private var mode = Mode.pointer
    @State private var controls = false
    @State private var keyboard = false
    @State private var start: Date?
    @State private var held = Set<VNCMouseButton>()
    @State private var keys = [VNCKeyCode]()
    @State private var wheel = CGPoint.zero

    enum Mode: String { case pointer = "Pointer", pan = "Pan", scroll = "Scroll" }

    init(profile: ServerProfile) {
        self.profile = profile
        _session = StateObject(wrappedValue: VNCSession(options: profile.options))
        _mode = State(initialValue: profile.options.viewOnly ? .pan : .pointer)
    }

    private var live: Bool { session.status == .connected && session.currentFrame != nil }
    private var writable: Bool { live && !profile.options.viewOnly && phase == .active }

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color.black
                if live, let image = session.currentFrame {
                    let size = CGSize(width: image.width, height: image.height)
                    let rect = viewport.rect(view: geometry.size, frame: size)
                    Image(image, scale: 1, label: Text("Remote desktop")).resizable()
                        .frame(width: rect.width, height: rect.height)
                        .position(x: rect.midX, y: rect.midY)
                        .accessibilityIdentifier("tv.frame")
                    if !profile.options.viewOnly {
                        Image(systemName: "cursorarrow").font(.system(size: 32, weight: .bold))
                            .foregroundStyle(.white).shadow(color: .black, radius: 3)
                            .position(x: rect.minX + cursor.x * rect.width + 9,
                                      y: rect.minY + cursor.y * rect.height + 14)
                    }
                    if controls {
                        toolbar(geometry.size, size)
                    } else if !keyboard && phase == .active {
                        DesktopInput { handle($0, view: geometry.size, frame: size) }
                            .frame(width: geometry.size.width, height: geometry.size.height)
                        if mode != .pointer {
                            Text(profile.options.viewOnly ? "View Only · Pan" : mode.rawValue)
                                .padding().background(.black.opacity(0.8), in: Capsule())
                                .frame(maxHeight: .infinity, alignment: .top).padding(.top, 60)
                        }
                    }
                } else {
                    VStack(spacing: 26) {
                        Text(profile.name).font(.title)
                        Text(profile.options.transportLabel).foregroundStyle(.secondary)
                        if let delay = session.retryDelay {
                            ProgressView("Retrying in \(delay)s…")
                        } else if session.status == .disconnected {
                            Text(session.errorMessage ?? "Disconnected")
                            Button("Retry") { connect() }
                        } else {
                            ProgressView(session.status == .connected ? "Waiting for desktop…" : "Connecting…")
                        }
                        Button("Back to Servers") { close() }
                    }
                }
                if phase != .active { Color.black }
            }.clipped()
        }
        .ignoresSafeArea()
        .onExitCommand { if controls { controls = false } else { close() } }
        .sheet(isPresented: $session.showingCredentialPrompt, onDismiss: {
            session.cancelAuthentication()
        }) { CredentialPromptView(session: session) }
        .sheet(isPresented: $keyboard) { KeyboardInputView(session: session) }
        .onAppear { if session.connection == nil && session.retryDelay == nil { connect() } }
        .onDisappear { releaseAll(); session.disconnect() }
        .onChange(of: phase) { if $0 != .active { releaseAll() } }
        .onChange(of: session.status) {
            if $0 != .connected {
                releaseAll()
                controls = false
                keyboard = false
            }
        }
    }

    private func connect() { session.connect(hostname: profile.hostname, port: profile.port) }
    private func close() {
        releaseAll()
        session.disconnect()
        session.currentFrame = nil
        dismiss()
    }

    private func toolbar(_ view: CGSize, _ frame: CGSize) -> some View {
        VStack(spacing: 36) {
            Text("\(profile.name) · \(profile.options.transportLabel)").font(.headline)
            HStack(spacing: 32) {
                if !profile.options.viewOnly {
                    Button("Pointer") { choose(.pointer, view, frame) }
                    Button("Scroll") { choose(.scroll, view, frame) }
                    Button("Keyboard") { keyboard = true }
                }
                Button("Pan") { choose(.pan, view, frame) }
                Button("Zoom In") { zoom(1.5, view, frame) }
                Button("Zoom Out") { zoom(1/1.5, view, frame) }
                Button("Fit") { viewport = DesktopViewport(); controls = false }
            }
            if !profile.options.viewOnly {
                HStack(spacing: 32) {
                    Button("Right Click") { click(.right); controls = false }
                    Button("Esc") { chord([.escape]) }
                    Button("Return") { chord([.return]) }
                    Button("Delete") { chord([.delete]) }
                    Button("Tab") { chord([.tab]) }
                    Button("Ctrl Alt Del") { chord([.control, .option, .forwardDelete]) }
                }
            }
            HStack {
                Button("Resume") { controls = false }
                Button("Disconnect", role: .destructive) { close() }
            }
        }
        .font(.system(size: 29)).padding(54)
        .background(.ultraThickMaterial, in: RoundedRectangle(cornerRadius: 40))
        .frame(maxHeight: .infinity, alignment: .bottom).padding(.bottom, 74)
        .onPlayPauseCommand { controls = false }
    }

    private func choose(_ next: Mode, _ view: CGSize, _ frame: CGSize) {
        if mode == .pan && next != .pan {
            cursor = viewport.location(CGPoint(x: view.width/2, y: view.height/2), view: view, frame: frame) ?? cursor
        }
        mode = next
        controls = false
    }

    private func zoom(_ factor: CGFloat, _ view: CGSize, _ frame: CGSize) {
        let rect = viewport.rect(view: view, frame: frame)
        let center = mode == .pan ? CGPoint(x: view.width/2, y: view.height/2) :
            CGPoint(x: rect.minX + cursor.x * rect.width, y: rect.minY + cursor.y * rect.height)
        viewport.resize(to: viewport.zoom * factor, around: center, view: view, frame: frame)
        controls = false
    }

    private func chord(_ codes: [VNCKeyCode]) {
        guard writable else { return }
        for key in codes { session.connection?.keyDown(key) }
        for key in codes.reversed() { session.connection?.keyUp(key) }
        controls = false
    }

    private var position: (UInt16, UInt16) {
        let size = session.connection?.framebuffer?.size
        return (RemoteInput.pixel(cursor.x, extent: CGFloat(size?.width ?? 0)),
                RemoteInput.pixel(cursor.y, extent: CGFloat(size?.height ?? 0)))
    }

    private func button(_ value: VNCMouseButton, _ down: Bool) {
        let (x,y) = position
        if down {
            guard writable, held.insert(value).inserted else { return }
            session.connection?.mouseButtonDown(value, x: x, y: y)
        } else if held.remove(value) != nil {
            session.connection?.mouseButtonUp(value, x: x, y: y)
        }
    }

    private func click(_ value: VNCMouseButton) {
        button(value, true)
        button(value, false)
    }

    private func releaseAll() {
        start = nil
        wheel = .zero
        for value in held { button(value, false) }
        for key in keys.reversed() { session.connection?.keyUp(key) }
        keys.removeAll()
    }

    private func scroll(_ dx: CGFloat, _ dy: CGFloat) {
        guard writable else { return }
        let (x,y) = position
        wheel.x += dx
        wheel.y += dy
        for axis in [\CGPoint.x, \CGPoint.y] {
            let distance = wheel[keyPath: axis]
            guard abs(distance) >= 1 else { continue }
            let direction: VNCMouseWheel = axis == \CGPoint.x ?
                (distance > 0 ? .right : .left) : (distance > 0 ? .down : .up)
            session.connection?.mouseWheel(direction, x: x, y: y, steps: UInt32(min(12, abs(distance))))
            wheel[keyPath: axis] = distance.truncatingRemainder(dividingBy: 1)
        }
    }

    private func handle(_ event: DesktopInput.Event, view: CGSize, frame: CGSize) {
        if case .cancel = event { releaseAll(); return }
        guard live, !controls, !keyboard, phase == .active else { return }
        switch event {
        case .cancel: break
        case .controls: releaseAll(); controls = true
        case .exit: close()
        case let .move(x, y):
            if mode == .pan {
                viewport.pan(to: CGSize(width: viewport.offset.width + x, height: viewport.offset.height + y),
                             view: view, frame: frame)
            } else if mode == .scroll {
                scroll(x/32, y/32)
            } else if writable && (x != 0 || y != 0) {
                if start != nil { button(.left, true) }
                let rect = viewport.rect(view: view, frame: frame)
                let speed = CGFloat(ConnectionSettings.shared.cursorSensitivity)
                cursor.x = min(1, max(0, cursor.x + x * speed / rect.width))
                cursor.y = min(1, max(0, cursor.y + y * speed / rect.height))
                let px = rect.minX + cursor.x * rect.width
                let py = rect.minY + cursor.y * rect.height
                viewport.pan(to: CGSize(width: viewport.offset.width + min(view.width-28, max(0, px)) - px,
                                        height: viewport.offset.height + min(view.height-36, max(0, py)) - py),
                             view: view, frame: frame)
                session.connection?.mouseMove(x: position.0, y: position.1)
            }
        case let .select(down):
            if mode != .pointer {
                if !down { controls = true }
            } else if down {
                start = Date()
            } else if let start {
                if held.contains(.left) { button(.left, false) }
                else { click(Date().timeIntervalSince(start) > 0.55 ? .right : .left) }
                self.start = nil
            }
        case let .scroll(x, y): scroll(x, y)
        case let .button(value, down): button(value, down)
        case let .key(key, down):
            guard writable else { return }
            if down {
                if !keys.contains(key) { keys.append(key) }
                session.connection?.keyDown(key)
            } else {
                keys.removeAll { $0 == key }
                session.connection?.keyUp(key)
            }
        }
    }
}

struct KeyboardInputView: View {
    @ObservedObject var session: VNCSession
    @State private var text = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 36) {
            Text("Send to Desktop").font(.title)
            TextField("Type or dictate a draft", text: $text)
            Button("Send") {
                for code in RemoteInput.edit(from: "", to: text) {
                    session.connection?.keyDown(code)
                    session.connection?.keyUp(code)
                }
                dismiss()
            }.disabled(text.isEmpty)
            Button("Cancel") { dismiss() }
        }.padding(90)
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
                if session.needsUsername {
                    Section("Username") {
                        TextField("Username", text: $username)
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
