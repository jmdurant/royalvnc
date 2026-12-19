[![CI](https://github.com/royalapplications/royalvnc/actions/workflows/ci.yml/badge.svg)](https://github.com/royalapplications/royalvnc/actions/workflows/ci.yml)

![RoyalVNC](Design/Banner_Rendered/Banner.png)

RoyalVNC is a modern, high performance implementation of the [VNC/RFB protocol](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst) written in Swift.
The SDK (RoyalVNCKit) is compatible with Swift, Objective-C, C, C# and Kotlin on macOS, iOS, iPadOS, tvOS, watchOS, Android, Linux and Windows.
It depends on [CryptoSwift](https://github.com/krzyzanowskim/CryptoSwift), [zlib](https://github.com/madler/zlib) and D3DES (see [Credits](#Credits)).

## Supported Features

The client handles RFB 3.3 server-selected security types (None or VNC Password), 3.7 and 3.8. VeNCrypt requires 3.8.

### Security Types (Authentication Methods)
- No Authentication
- VNC Password
- Apple Remote Desktop
- UltraVNC MS-Logon II

### DesktopOnDemand on iOS

- Profiles default to plain VNC, including profiles saved before Build 24. Choose **Transport → Direct TLS** for a server or proxy that accepts TLS before the RFB handshake. Enter the hostname covered by its trusted certificate and the TLS listener port. This mode does not negotiate VeNCrypt. With a proxy, TLS ends at the proxy.
- Choose **Transport → VeNCrypt** for RFB 3.8 servers offering VeNCrypt 0.2 with **X509Vnc**. Use the hostname on the trusted server certificate and the VNC password. The client upgrades to TLS after subtype selection and before authentication. Anonymous TLS, X509None and X509Plain are unsupported. Neither encrypted mode falls back to plain VNC.
- Changing the host, port or transport removes the previous saved password. Use **Edit Profile → Forget Saved Password** to remove it independently.
- To sync text, allow clipboard sync in Settings and enable it for the profile. Existing profiles start with sync off. The current clipboard may be sent on connection.
- **View Only** blocks keyboard, pointer and clipboard sharing while retaining local zoom and pan.

### VPN Devices

Connect your VPN, then open DesktopOnDemand. **Nearby Servers** continues to use local discovery. **Online in Tailscale** shows devices reported online by Tailscale when you share its device list. Neither the presence of a route nor Tailscale’s online status confirms that the device accepts VNC connections.

If you’re already connected in Tailscale, keep that session. Tailscale sign-in alone does not share your device list with DesktopOnDemand. If disconnected, open Tailscale directly to connect. Android also provides **VPN Devices → Open Tailscale to Sign In**.

#### Find VNC servers

Choose **VPN Devices → Find VNC Servers** to check online Tailscale devices shared with the app, manually added VPN addresses and individual tunnel destinations reported by the system. The search runs on demand and uses the normal network routes on your device. It does not infer a subnet from your tunnel address. If the list is empty, share Tailscale devices or enter a remote computer’s address first.

The app checks up to four devices at once. It uses the port from the matching saved profile or defaults to 5900. A Direct TLS profile must pass certificate verification before the app reads the VNC greeting. A VeNCrypt server sends its greeting before encryption negotiation. The check stops before VNC authentication and sends no VNC credentials.

Select a result to review connection settings. A greeting confirms a VNC service responded, but the server may still require different security settings or credentials. **Cancel Search** stops a running check. **Show All Devices** returns to the unfiltered list, including computers that timed out or use other ports.

#### iPhone and iPad with the Tailscale app

Choose **VPN Devices → Show Online Devices Automatically** for the setup guide. To share online devices without API credentials, set up a personal automation once on each device. To connect to just one computer, add its Tailscale IP or MagicDNS name directly in **VPN Devices**.

**Tunnel Addresses on This Device** lists private addresses iOS reports for active tunnels. These belong to your iPhone or iPad. They don’t identify the VPN provider or confirm that a remote desktop is reachable.

1. In Shortcuts, open **Automation**, create an **App** automation for DesktopOnDemand and choose **Is Opened**. Select **Run Immediately** or disable **Ask Before Running** on older systems.
2. Add [Tailscale’s Find Devices action](https://tailscale.com/docs/features/mac-ios-shortcuts) and filter by **Is Online**.
3. Add DesktopOnDemand’s **Show Online Tailscale Devices** action. Tap **Tailscale Addresses**, choose the result from **Find Devices** and select the **IPv4 Address**, **IPv6 Address** or **MagicDNS Address** property. IP addresses let DesktopOnDemand filter out the local device. MagicDNS gives readable names and may include this device.
4. Save the automation and reopen DesktopOnDemand. The list is held in memory for up to five minutes. To stop sharing, disable the automation. **Clear Shortcut Results** clears the current list.

#### VPN addresses and optional directory

Android and Android TV can show **VPN Host Routes** when the active VPN exposes individual host destinations. iOS, tvOS and watchOS can show **Tunnel Addresses** when the system reports a distinct point-to-point destination. These may be gateways. Many tunnels expose only a subnet or a default route. DesktopOnDemand never expands routes into address ranges or reads another app’s VPN configuration.

- **WireGuard or manual Tailscale** — Select the network, enter individual tunnel addresses or DNS names separated by commas and choose **Add Addresses**. For example, enter `10.44.0.8/32, fd12::8/128, office.home.ts.net`. Use an address reachable from this device. WireGuard's [AllowedIPs](https://www.wireguard.com/#cryptokey-routing) can route an entire network through a peer. Only single-host routes are accepted. Leave out the VPN endpoint, port, configuration file and private key. A Tailscale IP or MagicDNS name works without directory credentials.
- **Optional Tailscale directory** — Create a dedicated [Tailscale OAuth client](https://tailscale.com/docs/features/oauth-clients) with only the [`devices:core:read` permission](https://tailscale.com/docs/reference/trust-credentials). Choose **VPN Devices → Advanced · OAuth Client**, enter its client ID and secret, then choose **Load Devices**. The connection screen fetches approved devices marked online each time it opens. The full directory in **VPN Devices** also includes offline devices. Both lists can include devices that VPN access rules prevent you from reaching.

The verified client credentials are stored on this device using Apple Keychain or Android Keystore. **Forget Directory** clears that login and the fetched list. Revoke the OAuth client in Tailscale to disable it at the source. Manually added addresses and saved VNC profiles are separate and remain until you remove them.

Select a device, review the host, port, transport and **View Only** setting, then choose **Connect**. For Direct TLS or VeNCrypt, use the hostname covered by the server certificate. On Watch, the destination must be reachable from the Watch itself.

### Apple Watch controls

Open **Practice**, tap **Pan**, then select **Pointer**. Tap to click, double-tap to double-click, hold to right-click, drag to move and turn the Digital Crown to scroll. Return to Pan for local zoom and navigation. **Fit Screen** resets the viewport. Type or dictate a draft in Keyboard and tap Send to submit the whole draft.

Starting with build 27, the DesktopOnDemand iOS archive includes the independently runnable Watch app. The WatchApp project remains available for Watch-only development and UI tests. Both targets use the same Watch sources. On both device and simulator, choose **New Server**, a saved profile or a nearby server to connect directly. Practice is optional and stays offline. Verify connectivity on a physical Watch because [watchOS restricts low-level networking](https://developer.apple.com/documentation/technotes/tn3135-low-level-networking-on-watchos) and simulator behavior can differ.

On the Watch, **Settings → Connection → Auto Reconnect** is on by default. If an established session drops because of a network error, the app retries after 2, 4 and 8 seconds. Tap **Cancel** during the wait to stop retrying. Disconnecting manually ends the session.

### Apple TV

Open **New Server** or select a nearby desktop. Choose Direct TLS, VeNCrypt, or unencrypted VNC to match your server. For a passive display, enable **View Only** before connecting. Hold Select on a saved profile to edit or delete it.

- Swipe or use the directional buttons to move. Press Select once or twice to click or double-click. Hold Select and release without moving to right-click. Hold and move to drag.
- Press Play/Pause for the toolbar. Choose Scroll for both axes, Pan to navigate a zoomed screen, or Fit to reset. Select in Pan or Scroll reopens the toolbar.
- Choose Keyboard to edit a draft and send it explicitly. A connected hardware keyboard can also send keys directly. The app handles mouse events when tvOS exposes a mouse to Game Controller.
- On an extended gamepad, use the left stick to move, the right shoulder to click or drag, X to right-click and Y for controls.
- Back closes the toolbar or leaves the desktop. Auto Reconnect in Settings controls retries after network interruptions.

For local UI tests, generate the project with `xcodegen generate --spec TVApp/project.yml` and run the RoyalVNCTV scheme’s tests on a tvOS 17 or newer simulator. The tests use an in-process loopback VNC server. The app supports tvOS 16 and later.

### Encodings
- Tight
- Zlib
- ZRLE
- Hextile
- CoRRE
- RRE
- CopyRect

### Pseudo Encodings
- LastRect
- CompressionLevel
- JpegCompressionLevel
- DesktopName
- Cursor
- DesktopSize
- ExtendedDesktopSize
- ContinuousUpdates

### Misc. Features
- Support for 8-bit, 16-bit and 24/32-bit color depths with high-performance framebuffer implementations.
- Clipboard redirection support for text in both ways (remote to local and local to remote).
- Connection state management and rendering is decoupled from each other, so it's possible to build "headless" clients (ie. no rendering of the remote desktop).
- The SDK includes a ready-to-use implementation of a framebuffer view for macOS (subclass of `NSView`), which also handles mouse and keyboard input, local cursor (`NSCursor`), scaling and rendering. The iOS/iPadOS equivalent (`UIView`) is a work-in-progress.
- First-class error handling. The `VNCError` type divides all possible errors into three broad categories: Protocol, Authentication and Connection errors. There are helper functions to retrieve human-readable descriptions for all errors and a convenience functions that allows the SDK consumer to distinguish between errors that should be displayed to the user and ones that shouldn't.
- Headless CLI demos (one using Swift and another one using the C API) are included in the repository.
- The repository also contains C# bindings so the library can be used with .NET.
- Kotlin bindings and Android phone/tablet/TV demo clients are included under `Bindings/kotlin/RoyalVNCAndroidTest`.
- SwiftUI demo clients for iOS/iPadOS, tvOS and watchOS are included in this repository. They share discovery, profiles, authentication and session handling through `RoyalVNCClientCore`.
- [The separate demo repository](https://github.com/royalapplications/royalvnc-demo) also contains macOS Swift and Objective-C clients.

## Platform support and builds

The SDK and demo apps have different deployment targets. These are development/demo clients; store signing, provisioning and distribution are configured separately.

| Platform | SDK minimum | Included client / build |
| --- | --- | --- |
| macOS | 11 | Swift and C command-line demos; AppKit framebuffer view |
| iOS / iPadOS | 15 | SwiftUI app in `iOSApp`, minimum 16 |
| tvOS | 15 | SwiftUI app in `TVApp`, minimum 16 |
| watchOS | 10 | Standalone VNC client with optional offline practice |
| Android / Android TV | API 29 | Compose app and Kotlin bindings; native artifacts currently `arm64-v8a` only |
| Linux / Windows | Swift toolchain supported OS | Native SDK, command-line demos and .NET bindings |
| Mac Catalyst / visionOS | 15 / 1 | Package platform declarations; no dedicated app or CI launch coverage |

### SDK and regression tests

Install Swift 6 or later (the package uses Swift 5 language mode), then run:

```sh
swift build --product RoyalVNCKit
swift test
swift run RoyalVNCKitDemo localhost
```

The tests cover socket cancellation, deadlines, fragmented reads, full writes under backpressure, decoder registration and pixel output for all advertised encodings, and credential serialization/authentication lifecycle. On Apple platforms the socket tests explicitly exercise the fallback transport used on Android/Linux/Windows rather than Network.framework.

### Apple apps

Install Xcode with the relevant platform SDKs/simulator runtimes and [XcodeGen](https://github.com/yonaskolb/XcodeGen). Generate a project and open it:

```sh
xcodegen generate --spec iOSApp/project.yml
open iOSApp/RoyalVNCiOS.xcodeproj
```

Use `TVApp/project.yml` or `WatchApp/project.yml` for the other apps. Select your development team for device builds. The apps depend on the automatic `RoyalVNCClientCore` product, which links the VNC engine into the app; the separate dynamic `RoyalVNCKit` product remains available for SDK consumers and native bindings.

`iOSApp/Info.plist` is the version source for all three Apple apps. Update its `CFBundleShortVersionString` and `CFBundleVersion`, then regenerate the projects. XcodeGen's pre-generation step writes an ignored shared version configuration without overwriting the source plist.

To build, verify package contents/versioning, and launch each app in a simulator:

```sh
python3 scripts/apple-app-smoke.py ios
python3 scripts/apple-app-smoke.py tvos
python3 scripts/apple-app-smoke.py watchos
```

Logs, screenshots and simulator app archives are saved under `.build/apple-smoke`. Use `--skip-launch` for build/package checks when no simulator runtime is installed; this does not validate app launch.

For DesktopOnDemand releases, archive the RoyalVNCiOS scheme and export for App Store Connect with automatic version changes disabled. Check both files before uploading the existing IPA. This catches version changes and unexpected privacy descriptions added by packaging tools.

```sh
python3 scripts/check-ios-release.py path/to/DesktopOnDemand.xcarchive
python3 scripts/check-ios-release.py path/to/RoyalVNC.ipa
```

### Android phone and TV app

DesktopOnDemand uses `com.doctordurant.desktopondemand` on Android phones and TVs. It installs separately from the original `com.example.royalvncandroidtest` demo. Recreate saved servers in the new app. Credentials are stored separately for each transport.

Choose **Direct TLS**, **VeNCrypt** (RFB 3.8, version 0.2, X509Vnc), or **Unencrypted VNC**. The encrypted options use Android's certificate trust store and check the server name. They never downgrade to plain VNC. Use the hostname on the certificate. Nearby servers populate Quick Connect so you can review options. Use the plus button to save a profile. **View Only** disables input and clipboard forwarding. **Auto Reconnect** retries eligible network failures after 2, 4 and 8 seconds following an established session.

On TV, use the D-pad to move and Select to click. Back opens Controls or cancels a pending connection. Choose Scroll for both axes, Drag to hold the left button until Select, or Pan to navigate a zoomed desktop. Select in Scroll or Pan reopens Controls. Choose Fit Screen to reset the viewport. The A, B, X and Y gamepad buttons map to Select, right click, Escape and Controls.


Native builds currently require macOS, Homebrew, a JDK 21 installation, and the Android SDK (set `JAVA_HOME` and `ANDROID_HOME`). Install/build the matching Swift Android toolchain and native runtime before assembling the app:

```sh
./android_dependencies.sh
./android_build.sh
cd Bindings/kotlin/RoyalVNCAndroidTest
./gradlew :app:assembleDebug :app:testDebugUnitTest
./gradlew :app:connectedDebugAndroidTest
```

The connected tests require an ARM64 Android device/emulator, because the packaged native library is ARM64. They exercise real Keystore encryption and migration as well as native-library loading. The app selects the TV controls automatically on Leanback devices.

The default Swift Android version is pinned in `scripts/android-toolchain.sh`. To upgrade, pass the same `SWIFT_ANDROID_VERSION` to both installation and build commands. Runtime artifact versions come from this Android SDK version, not the host Xcode compiler. `SWIFT_ANDROID_ROOT` can override the installed SDK location. Native build output is isolated under `.build/android`.

From the repository root, `python3 scripts/android-package-smoke.py` checks that the APK includes its required ARM64 native libraries. Opening the Gradle project without first building those libraries can produce an APK that compiles but cannot create a VNC session.

### Credentials and CI

Credentials are persisted only after successful authentication. Apple apps use Keychain with versioned JSON records; Android uses AES-GCM with an Android Keystore key. Existing credentials migrate on upgrade, rejected credentials are removed, and users are prompted again on the next connection. Android credentials are excluded from cloud backup and device transfer; a restored app requires re-entry.

Pull requests and pushes to `main` run SDK builds and Swift regressions, Android app/unit/package checks, real Keystore tests on an x86_64 Android emulator, and Apple simulator build/package/launch checks. The native Android smoke test runs locally on ARM64 devices/emulators; hosted macOS ARM runners do not support the nested virtualization required by the Android emulator. Real-server interoperability, device-specific input, and store-signed release validation should also be checked before distributing a release.

## Usage
See [Usage](USAGE.md).

## License
[MIT License](LICENSE)

## Credits
- [CryptoSwift](https://github.com/krzyzanowskim/CryptoSwift) ([The CryptoSwift license](https://github.com/krzyzanowskim/CryptoSwift/blob/main/LICENSE))
- [zlib](https://github.com/madler/zlib) ([zlib license](https://github.com/madler/zlib/blob/develop/LICENSE))
- [stb](https://github.com/troughton/Cstb) ([public domain](https://github.com/troughton/Cstb/blob/main/LICENSE))
- D3DES (Public Domain, Copyright Richard Outerbridge)
