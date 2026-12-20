# OpenEMR in one browser tab

For automatic grants, a countdown and an **End session** button, use the [assigned desktop launcher](launcher/README.md). The procedure below is the manual alternative for testing Selkies in isolation. Choose one procedure per VM.

For a visit, the tester needs the remote screen, keyboard, camera and audio in one foreground tab. We used a [NetBird reverse proxy](https://docs.netbird.io/manage/reverse-proxy) to reach the VM and Selkies to carry all four. The tester's browser needed no installed VPN or VNC client. OpenEMR and Jitsi would still run inside Chromium on the VM.

```text
Tester browser → HTTPS / WSS → NetBird proxy with SSO
                                    ↓ HTTPS through WireGuard
                               Selkies on the guest, TCP 8443
                                    ↕ display, input, virtual camera and audio
                               Chromium → Flutter Web provider app
```

[See the actual remote login screen after typing a test username](openemr-netbird.png). No OpenEMR sign-in was submitted. The app's own login remains separate.

## Why we used the proxy

The [NetBird Browser Client](https://docs.netbird.io/manage/peers/browser-client) can open [VNC sessions](https://docs.netbird.io/manage/peers/vnc). The documented dashboard flow requires an administrator. The [dashboard VNC viewer](https://github.com/netbirdio/dashboard/blob/a511ae95e09c5f1dfcde9e875ad98697aef5a606/src/modules/remote-access/vnc/useVNC.ts#L353-L356) uses [noVNC 1.7.0](https://github.com/novnc/noVNC/blob/v1.7.0/core/rfb.js#L1670-L1671), which lacks our VeNCrypt X509Vnc subtype. We ran that library in Chromium through a local WebSocket bridge to the example's TigerVNC. It negotiated RFB 3.8 and VeNCrypt, then reported `Unsupported security types (types: 261)`. This was a viewer compatibility test, separate from the NetBird proxy test. We left the VNC security settings intact.

## What we verified

We ran self-hosted NetBird 0.85.2, Selkies 2.3.1 and Chromium 156 inside one Debian 13 arm64 VM. Separate Linux network namespaces isolated the browser and identity service, the proxy, and the kiosk peer. The proxy used a private lab address, a test CA and one local identity. No public DNS, Google account or patient data was involved.

| Test | Observed result |
| --- | --- |
| Fresh browser | The proxy redirected the request to NetBird sign-in. After SSO, a missing or invalid Selkies token gave no desktop. |
| Valid controller grant after SSO | One tab received 1280×720 H.264 video and sent clicks and typing. No second Selkies password prompt. No TCP 5900 listener. |
| [Media check](media-check.html) through the proxy | The remote browser opened the virtual mic and camera. Selkies requested capture on demand and released the devices. We measured the guest's 440 Hz tone at the receiving browser's audio sink. |
| Revoke the controller grant | The stream closed with code 4002. Reconnecting with the previous token failed. |
| Disable the whole proxy service, then restore it | The connection dropped. Reconnecting recovered previously typed text. This did not test removal of a single user's SSO access. |
| Stop the kiosk | The runtime Chromium profile disappeared. |

We tested the media check with Selkies password authentication and the controller grant separately. The [two-party Jitsi calls](TESTING.md#vpn-workspace-calls-on-2026-12-20) used Tailscale and a temporary grant. A call through this NetBird proxy, physical peripherals, WAN latency and Google MFA remain unverified. See [the remaining visit checks](README.md#before-testing-a-visit).

## Repeat in an isolated lab

1. Follow the [guest installation](README.md#start-in-the-guest) and [Selkies installation](README.md#optional-camera-and-audio). Use a dedicated disposable VM per tester. Leave the service stopped while configuring it.
2. Enroll the guest as a NetBird peer with a kernel WireGuard interface. Install a server certificate valid for the guest DNS name and the endpoint the proxy verifies. Our certificate included the peer IP as an IP SAN, and the proxy trusted its CA. Restrict inbound 8443 to the proxy path. Keep 8765 on loopback and 5900 closed.
3. Configure a NetBird HTTP service on a private lab proxy. Target the guest peer over **HTTPS**, port **8443**, path `/`, preserving the host header. Keep upstream certificate verification enabled. Require SSO for the whole service, including WebSocket upgrades. Do not allow unauthenticated paths. Restrict access to the assigned tester group. An empty SSO group list admits every signed-in user in the organization.
4. Set the following in `/etc/dod-kiosk/config`. Substitute the guest interface and DNS name. The proxy hostname is separate.

```ini
DOD_URL=http://127.0.0.1:8765/
DOD_INTERFACE=wt0
DOD_HOST=kiosk-lab.netbird.selfhosted
DOD_MEDIA=browser
```

In a private guest terminal, initialize an empty [Selkies token table](https://github.com/selkies-project/selkies/blob/2.3.1/docs/secure-mode.md) and start the service. Browser mode refuses to start without the table.

```sh
sudo /usr/local/lib/dod-kiosk/browser-access revoke
sudo systemctl restart dod-kiosk
sudo ss -lnt | grep -E ':(5900|8443|8765)\b'
```

Open the proxy URL and complete SSO first. An invalid-token screen is expected. Run the following command privately in the guest.

```sh
sudo /usr/local/lib/dod-kiosk/browser-access grant
```

The output is a **reusable desktop credential**. In a fresh tab in the same signed-in browser profile, append the printed `#token=…` fragment to the proxy root URL, for example `https://desk.nb.example.invalid/`. Never put the token in a query string, logs or messages. Use a disposable, unsynced browser profile. Each grant replaces the previous one and survives service restarts until replaced, revoked or the guest reboots. There is no automatic expiry. For the media test, change `DOD_URL` to `http://127.0.0.1:8765/media-check.html` and restart.

To end access, revoke the grant, verify the tab loses its stream, stop the kiosk and discard the tester's browser profile.

```sh
sudo /usr/local/lib/dod-kiosk/browser-access revoke
sudo systemctl stop dod-kiosk
```

## Ending capture

In the [local media probe](tests/media/README.md), the viewer camera and microphone remained active for about 2 and 10 seconds after the guest closed the call. Ending the entire desktop released both in under a second in that test. With the manual grant above, close the kiosk and revoke explicitly. The [managed launcher](launcher/README.md#session-behavior) adds a screen-only mode, a **Stop camera & mic** button and a 30-second renewal deadline. Use **End session** when finished and check the browser capture indicators.

## Before a user pilot

For managed desktops, see [Google account checks and the mobile VPN test plan](access/README.md). Use separate test accounts. Manual grants do not check account status.

- **Network exposure.** A standard NetBird reverse proxy can publish an internet-facing address. Our experiment stayed on an isolated network. [NetBird-Only Access](https://docs.netbird.io/manage/reverse-proxy/authentication) requires a connected peer and excludes service SSO on that same endpoint. Keep both the TLS-terminating proxy and VM inside the trusted environment. Jitsi E2EE does not protect media from these systems.
- **Identity.** Configure [Google Workspace SSO](https://docs.netbird.io/selfhosted/identity-providers/managed/google-workspace), enforce MFA in Workspace and test group enforcement with allowed and denied accounts. Standard Google OIDC omits group membership. Configure group sync or use explicit NetBird assignments.
- **Session lifecycle.** The [launcher](launcher/README.md) checks one assigned user, provisions a grant and terminates the kiosk on expiry or explicit shutdown. Test the guest revocation marker during a call and verify how quickly the identity provider and proxy propagate account changes. Closing a tab can stop the managed kiosk after the grace period. Powering down the VM is a separate option.
