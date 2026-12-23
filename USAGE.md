# Usage

The OpenEMR desktop broker, SSO module and VM guides moved to [OpenEMR Workspace](https://github.com/jmdurant/openemr-workspace) (private, access required). The [original server example](https://github.com/jmdurant/royalvnc/tree/7267339e5dbe5499d1d0a0bc2f3a9fd458afbd2f/examples/openemr-kiosk) remains available for historical reference. You can build and run the VNC clients independently.

## Building a headless client
- Create an instance of `VNCConnection.Settings` by providing the configuration parameters for your target host.
    - If you don't want to customize the order and enabled state of `frameEncodings`, use `[VNCFrameEncodingType].default`.
    - For debugging purposes you may set `isDebugLoggingEnabled` to `true`. Note that this will impact performance noticeably and should only be enabled for debugging purposes.
```swift
let settings = VNCConnection.Settings(
    isDebugLoggingEnabled: true,
    hostname: "targethost",
    port: 5900,
    isShared: true,
    isScalingEnabled: true,
    useDisplayLink: true,
    inputMode: .forwardKeyboardShortcutsEvenIfInUseLocally,
    isClipboardRedirectionEnabled: true,
    colorDepth: .depth24Bit,
    frameEncodings: .default
)
```
- On Apple platforms, set `settings.transport = .directTLS` before constructing the connection if the endpoint expects TLS from the first byte. The client uses Network.framework's default trust evaluation and never retries in plain text. Use `settings.transport = .veNCrypt` for RFB 3.8 with VeNCrypt 0.2 and X509Vnc. The default is `.plain`. When using `ClientSession`, pass the transport to its initializer so credential storage and negotiation use the same mode.
- Create an instance of `VNCConnection` by providing the settings you created in the previous step in the initializer. Make sure to keep a strong reference to the connection!
```swift
let connection = VNCConnection(settings: settings)
self.connection = connection // Keep a strong reference
```
- Assign an implementation of `VNCConnectionDelegate` to `VNCConnection.delegate` to receive notifications for connection state changes, framebuffer updates and other updates.
    - Note that a connection is very likely to fail if you forget to provide a delegate implementation because authentication is also handled via `VNCConnectionDelegate`. So a connection without a delegate will only succeed if the remote host requires no authentication.
    - For a headless client, you should at least implement `connection(_:stateDidChange:)`, `connection(_:credentialFor:completion:)` of the connection delegate.
```swift
connection.delegate = self

extension MyConnectionController: VNCConnectionDelegate {
    func connection(_ connection: VNCConnection,
                    stateDidChange connectionState: VNCConnection.ConnectionState) {
        // TODO: Update/show/hide progress indicator depending on connectionState.status
        // TODO: Destroy framebuffer view and disconnect delegate if the connection was closed
    }

    func connection(_ connection: VNCConnection,
                    credentialFor authenticationType: VNCAuthenticationType,
                    completion: @escaping (VNCCredential?) -> Void) {
        // TODO: Provide credential for authenticationType
        completion(nil)
    }

    func connection(_ connection: VNCConnection,
                    didCreateFramebuffer framebuffer: VNCFramebuffer) {
        // TODO: Create a framebuffer view and add it to the view hierarchy
    }

    func connection(_ connection: VNCConnection,
                    didResizeFramebuffer framebuffer: VNCFramebuffer) {
        // TODO: Resize your previously created framebuffer view
    }

    func connection(_ connection: VNCConnection,
                    didUpdateFramebuffer framebuffer: VNCFramebuffer,
                    x: UInt16, y: UInt16,
                    width: UInt16, height: UInt16) {
        // TODO: Update the image in your framebuffer view
    }

    func connection(_ connection: VNCConnection,
                    didUpdateCursor cursor: VNCCursor) {
        // TODO: Update the local cursor shown in the framebuffer view
    }
}
```
- Call `VNCConnection.connect()` to initiate the connection asynchronously.
- Updates to the connection's state will be delivered to `connection(_:stateDidChange:)` of the connection's delegate. The current status (Connecting, Connected, Disconnecting, Disconnected) of the connection is accessible via the `VNCConnection.ConnectionState`'s `status` property while the optional `error` property allows you to evaluate why a connection failed.
- If `connection(_:credentialFor:completion:)` is called, you're supposed to provide the user's credential for the authentication type specified in the `authenticationType` parameter by calling the completion handler.
    - Because `credential` is an optional parameter, you can pass `nil`, which indicates that the authentication process should be cancelled.
    - Because authentication types can have different input parameters, you will have to check which `VNCAuthenticationType` you should provide credentials for.
    - `VNCAuthenticationType` has convenience extensions (`requiresUsername`, `requiresPassword`) which help determine exactly which data has to be provided.
    - Once you have the user's credential data, either create an instance of `VNCPasswordCredential` or `VNCUsernamePasswordCredential` depending on the requirements of the authentication type and pass it to the completion handler.
```swift
func connection(_ connection: VNCConnection,
                credentialFor authenticationType: VNCAuthenticationType,
                completion: @escaping (VNCCredential?) -> Void) {
    let credential: VNCCredential?

    if authenticationType.requiresUsername {
        // TODO: Ask user to provide credential data
        credential = VNCUsernamePasswordCredential(username: "MyUser",
                                                   password: "MyPass")
    } else if authenticationType.requiresPassword {
        // TODO: Ask user to provide credential data
        credential = VNCPasswordCredential(password: "MyPass")
    } else {
        credential = nil
    }

    completion(credential)
}
```
- For a headless client, this is all that's needed to establish the connection and get notified about updates to it.
- To send input to the remote host, use one of the `VNCConnection`'s input APIs like `keyDown(_:)`, `keyUp(_:)`, `mouseButtonDown(_:x:y:)`, `mouseButtonUp(_:x:y:)`, etc.
```swift
// Convert the string "abc" into VNCKeyCode's
let keyCodes = VNCKeyCode.keyCodesFrom(characters: "abc")

// Press keys required for printing "abc"
for keyCode in keyCodes {
    connection.keyDown(keyCode)
    connection.keyUp(keyCode)
}

// Press return/enter key
connection.keyDown(.return)
connection.keyUp(.return)

// Press Left Mouse Button at x: 10, y: 15
connection.mouseButtonDown(.left, x: 10, y: 15)
connection.mouseButtonUp(.left, x: 10, y: 15)
```
- If you want to close the connection, call `VNCConnection.disconnect()`. Note that this is a non-blocking/asynchronous method and likely will only complete some time after you call it. Don't assume the connection has been fully teared down immediately after the call to `disconnect()`. Instead, wait for `connection(_:stateDidChange:)` to be called with a status of `VNCConnection.Status.disconnected`. Once that has happened, you're not(!) supposed to (re-)use the connection anymore and discard your strong reference to it.
```swift
// Begin disconnection, wait for response in connection(_:stateDidChange:)
self.connection.disconnect()

func connection(_ connection: VNCConnection,
                stateDidChange connectionState: VNCConnection.ConnectionState) {
    if connectionState.status == .disconnected {
        self.connection.delegate = nil

        // TODO: Destroy framebuffer view

        if let error = connectionState.error as? VNCError,
           error.shouldDisplayToUser {
            // TODO: Present error to the user
        }
    }
}
```

## Handling framebuffer updates
- Now that you have a functioning headless VNC connection you will likely also want to allow the user to see and interact with the remote desktop.
- To do so, you will have to implement additional `VNCConnectionDelegate` methods, namely `connection(_:didCreateFramebuffer:)`, `connection(_:didResizeFramebuffer:)`, `connection(_:didUpdateFramebuffer:x:y:width:height:)` and `connection(_:didUpdateCursor:)`.
- `connection(_:didCreateFramebuffer:)` and `connection(_:didResizeFramebuffer:)` are called when a framebuffer has been created or resized respectively. In both cases, you will need to (re-)create a view for the framebuffer and present it.
- `connection(_:didUpdateFramebuffer:x:y:width:height:)` is called whenever a specific region of the framebuffer has been updated. This allows you to optimize updates to your framebuffer view so that you can only render a subset of the full framebuffer's bounds.
- Last but not least, `connection(_:didUpdateCursor:)` is called whenever the remote desktop requests that you show a local mouse cursor. Note that not all VNC servers support local cursors so in some cases this delegate method may never get called.
- To retrieve an image of the remote desktop's framebuffer, you use `VNCFramebuffer.ciImage` or `VNCFramebuffer.cgImage`, depending on the context you'll render the image in.
- Then it's up to you to display that image to the user. You can, for instance directly assign the `CGImage` to the `contents` property of an `CALayer` or use Metal to render the `CIImage`.
```swift
func connection(_ connection: VNCConnection,
                didUpdateFramebuffer framebuffer: VNCFramebuffer,
                x: UInt16, y: UInt16,
                width: UInt16, height: UInt16) {
    // TODO: Only invalidate the part of the image that was updated, indicated by the x, y, width and height parameters
    self.view.layer?.contents = framebuffer.cgImage
}
```
- RoyalVNCKit also provides some ready-to-use views that handle this for you (and more, including input handling). For instance, `VNCCAFramebufferView` is an `NSView` subclass for macOS.
    - Just initialize the view with a frame, framebuffer and connection, add it to your view hierarchy. It will automatically re-assign your connection delegate, consume the methods it needs for updating the view (`connection(_:didUpdateFramebuffer:x:y:width:height:)` and `connection(_:didUpdateCursor:)`) and forwards the rest to your original connection delegate.

## DesktopOnDemand interoperability checks

Build 25 was checked with the iOS simulator client and TigerVNC 1.15.0 on Debian 13. The test used an isolated display and an ephemeral certificate authority trusted only by the disposable simulator. For repeat checks, use a test account and a certificate matching the hostname entered in the profile.

| Client transport | Server setup | Expected result |
| --- | --- | --- |
| VeNCrypt | TigerVNC X509Vnc with a trusted certificate | Server reports subtype 261 and the first desktop frame appears |
| VeNCrypt | TigerVNC VncAuth only | Connection fails before prompting for a password |
| VeNCrypt | Untrusted issuer or mismatched hostname | TLS fails before prompting for a password |
| Direct TLS | Trusted TLS proxy forwarding to TigerVNC VncAuth | The first desktop frame appears |
| Unencrypted VNC | Isolated TigerVNC VncAuth endpoint | The first desktop frame appears |

Run `swift test` on macOS for the negotiation, loopback, migration and credential isolation tests. The live server checks are separate.

## Watch controls regression test

Generate the project with `xcodegen generate --spec WatchApp/project.yml`. In the RoyalVNCWatch scheme, run WatchControlsTests on a 40 mm SE and a 49 mm Ultra simulator. The normal launch test opens New Server and verifies the hostname field. The practice test uses an offline desktop and needs no VNC server. It checks mode switching, single and double click, right click, Crown scrolling, zoom and Fit Screen.

Run the full RoyalVNCWatch test scheme to include `WatchSessionTests.testLivePointer`. This simulator test starts an RFB 3.8 server on a random loopback port. It opens New Server, connects, waits for a remote image, and checks the pointer coordinates, left and right button releases, Crown wheel events, Escape key events and disconnect on the server. Only the debug simulator build accepts the test port. It always uses 127.0.0.1 for the test and does not save a profile.

For manual checks, start Practice from the home screen. Verify that upward pans keep the menu closed and that a tap in the black margin sends no click. Use Keyboard to edit a multiword draft and tap Send once. In practice, the feedback shows the character count. On a device, confirm Crown focus returns after closing the menu, the desktop hides when the wrist lowers and End Practice returns to the home screen.

### Standalone Watch device build

Run these checks from the repository root before distributing the Watch app. The release check inspects each architecture of the unstripped device build for server navigation that simulator tests alone cannot verify.

```sh
xcodegen generate --spec WatchApp/project.yml
xcodebuild -project WatchApp/RoyalVNCWatch.xcodeproj -scheme RoyalVNCWatch -configuration Release -destination 'generic/platform=watchOS' -derivedDataPath .build/watch-device CODE_SIGNING_ALLOWED=NO build
python3 scripts/check-watch-release.py .build/watch-device/Build/Products/Release-watchos/RoyalVNC.app
```

On a physical Watch, verify New Server, saved profiles, discovery and a live desktop session with a test server. Record the watchOS version and network conditions.
