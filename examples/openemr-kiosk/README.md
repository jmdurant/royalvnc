# OpenEMR as a single remote app

One Debian VM runs the **provider Flutter Web app** in full-screen Chromium. Start with one VM per tester and use test data only.

Use the [retained pilot](pilot/README.md) for the existing desk. The [employee bookmark now runs on one Mac](TESTING.md#december-22-employee-workspace-on-one-mac). Keep the [dedicated controller](pilot/CONTROLLER-MOVE.md#operating-a-transferred-site) and manager disks. The [commissioning runbook](pilot/SETUP.md) covers new installations and recovery. The [pilot plan and saved test kit](PILOT-PLAN.md) track acceptance checks and the December 21 baseline.
Choose [direct HTTPS or an existing platform Caddy](pilot/CADDY.md) for the employee bookmark. Use the [one-Mac lab](pilot/LOCAL-CONTROLLER.md) to repeat controller, proxy and two-desktop checks without moving the employee deployment.
See the [test record and retest guide](TESTING.md) for the source revisions, measured results, known limitations and employee pilot checklist.
See [workspace maintenance](MAINTENANCE.md) for the proposed image update schedule, CVE checks, replacement procedure and rollback criteria.
The [optional fleet controller](maintenance/README.md) checks deployed Debian packages, watches upstream advisories and schedules one desktop replacement at a time.

Use the **local OpenEMR demo** for a [two-person encrypted visit](tests/media/README.md#two-person-visit-on-the-local-demo). No staging account or cloud deployment is required. The standalone login benchmark and media probe also work without the demo.

For a single bookmark that opens each tester's assigned desktop, [prepare a Proxmox clone](proxmox/README.md) and [connect it to NetBird sign-in](proxmox/workspace.md). The browser can wake a stopped VM and resume a running session. We tested this on Arm64 guests on an Apple M4 with nested KVM.

| Guest setting | How the tester connects |
| --- | --- |
| `DOD_MEDIA=0` (default) | VNC for screen and input. The installer starts with loopback addresses only. |
| `DOD_MEDIA=1` | VNC plus a browser tab for camera and audio. |
| `DOD_MEDIA=browser` | [Open the assigned desktop after NetBird sign-in](launcher/README.md) or [grant access manually](browser.md). Selkies carries screen, input and media in one browser tab. No VNC listener. |

The [optional Google Workspace checks](access/README.md) can withdraw access from a running desktop. The [mobile pilot](access/README.md#mobile-connectivity) uses NetBird as the sole VPN on iOS, Android and the workspace servers. Choose the `google` policy for protected desktops. [Check the NetBird policies and sign-in routes locally](netbird/README.md) before enrolling phones.

## Desktop providers

For the [assigned desktop SSO experiment](sso/README.md), complete OpenEMR authorization in the employee's browser and deliver an access token once to the assigned provider guest. Use the [staff SSO module](sso/oe-module-workspace-sso/README.md) on stock OpenEMR 8.6 and the matching Flutter build. The earlier server patch remains a separate fallback. It stays off for the ordinary login and media labs. [Live Flutter test and limits](TESTING.md#live-google-sign-in-to-flutter-over-netbird).

The [shared broker](ec2/README.md) can wake preassigned Proxmox and AWS Graviton desktops from the same sign-in page. Existing Proxmox commands still work. You can run the broker tests without AWS credentials. An administrator provisions and assigns each VM ahead of time. VMs stay on by default. For dedicated guests with working wake-up, administrators can [enable idle shutdown](launcher/README.md#optional-idle-shutdown).

The [local WebRTC media test](tests/media/README.md) sends synthetic video and audio through Selkies and Jitsi's browser transforms. See the [two- and four-VM measurements](tests/media/README.md#concurrent-sessions-on-arm64) for CPU, memory, traffic and session isolation. The viewer microphone stayed active for about ten seconds after the guest stopped requesting it. Choose **End session** to stop the whole desktop and verify device indicators.

## VNC connections

```text
User's device                      VPN                   Dedicated Linux VM
VNC viewer        <-------- VeNCrypt, TCP 5900 -------> TigerVNC → Chromium → OpenEMR
Browser (optional) <------- HTTPS/WSS, TCP 8443 ------> Selkies ↔ camera and audio ↔ Chromium
                                                                                     ↕
                                                                             Jitsi during a visit
```

**Where calls run matters.** Chromium in the VM joins Jitsi. In the VNC setup, the device supplies camera and microphone through a separate browser connection. VNC carries the display and input. There is no general USB forwarding or native media button in DesktopOnDemand here. Even with Jitsi E2EE enabled, the VM is a trusted participant with access to clear media and the chart. Disconnecting the viewer does not end a visit or sign the user out.

## What worked in the lab

[The OpenEMR login screen through VNC](openemr-vnc.png) shows text entered remotely. [The separate media check through VNC](media-vnc.png) shows the virtual devices opened in Chromium. The black preview is expected in this test with no physical camera.

| Check | Observed |
| --- | --- |
| Debian 13 arm64, 2 vCPUs, 3 GiB RAM | Flutter Web release built with Flutter 3.50.3. Chromium 156 rendered the provider login at 1280×720. No login submitted. |
| Kernel WireGuard | Two peers in separate network namespaces in the same VM. TigerVNC Viewer 1.15 negotiated RFB 3.8, VeNCrypt and X509Vnc. Clicks and typing worked with the media connection active. |
| Selkies 2.3.1 | HTTPS returned 401 before authentication and 200 after. A second Chromium instance connected across WireGuard with screen streaming initially off. |
| [Media check](media-check.html) | Chromium opened the virtual microphone and camera. Selkies requested both from its client, encoded a test tone and released both inputs after the check. No physical audio or video verified. |
| Isolation checks | The launcher rejected Ethernet and off-machine HTTP. Stopping the service removed its runtime profile. The default configuration listened only on 127.0.0.1 with no media listener. |

The [two-party Jitsi test through Selkies and Tailscale](TESTING.md#vpn-workspace-calls-on-2026-12-20) delivered synthetic video and audio both ways through the Flutter visit screen. Physical camera frames, speech, speaker playback, mobile app switching and a native DesktopOnDemand connection remain unverified. The same-VM VNC tunnel provides no useful estimate of real network latency.

## Reopen the saved Lima lab

If `limactl list` already shows `dod-kiosk-check`, the build is installed. Skip ahead to the VPN or media instructions for a physical client. To repeat the local check, start the guest and service, then forward only the VNC port to this Mac.

```sh
limactl start --tty=false dod-kiosk-check
limactl shell --workdir=/tmp dod-kiosk-check -- sudo systemctl start dod-kiosk
ssh -F "$HOME/.lima/dod-kiosk-check/ssh.config" lima-dod-kiosk-check \
  'sudo cat /etc/dod-kiosk/server.crt' > kiosk-lab.crt
ssh -F "$HOME/.lima/dod-kiosk-check/ssh.config" -N \
  -L 127.0.0.1:15900:127.0.0.1:5900 lima-dod-kiosk-check
```

Use the TigerVNC Viewer command below in a second terminal. The lab certificate expires after seven days. To renew **only the localhost lab pair**, run the following in the guest and copy out the new public certificate again.

```sh
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \
  -keyout /etc/dod-kiosk/server.key -out /etc/dod-kiosk/server.crt
sudo systemctl restart dod-kiosk
```

When finished, close the SSH tunnel and run `limactl stop dod-kiosk-check` on the Mac.

## Build the lab app

Use Flutter 3.50.3 and a copy of [app-flutter-openemr](https://github.com/jmdurant/app-flutter-openemr) containing commit `99f55616` on `codex/kiosk-wasm`. Check with `git -C /path/to/app-flutter-openemr show -s 99f55616`. If missing, the build machine's ignored `.build/openemr-kiosk/openemr-kiosk-wasm.bundle` contains that benchmark commit only. On a checkout with parent `a1817618`, import it with `git -C /path/to/app-flutter-openemr fetch /path/to/openemr-kiosk-wasm.bundle codex/kiosk-wasm:refs/heads/lab-login-99f55616`. See the [separate demo revisions](TESTING.md#source-revisions) before building a visit.

Run from this directory and give the script a new output path. It builds both Wasm/skwasm and JavaScript/CanvasKit. Flutter chooses a supported combination at startup. Append `--js-only` to build just the fallback. See the [startup measurements](proxmox/startup.md) for the actual renderer used in each lab.

```sh
./build-lab-web /path/to/app-flutter-openemr /tmp/dod-web
```

The script exports that commit, sets the backend to `https://clinic.invalid`, disables Firebase, removes the six blocking Firebase SDK scripts from the exported page and builds `lib/main_web.dart`. It checks the compiler dependencies for the browser versions of the PDF opener, CAPTCHA, AR and ML Kit services. AR and ML Kit report unavailable on the web. The original checkout stays unchanged.

Do not enter credentials. The Flutter renderer assets are local, but the Google Sign-In plugin still requests `accounts.google.com/gsi/client` even with the button disabled. Copy the output and this example into a fresh Debian 13 VM. Keep the VM free of shared host folders and automatic port forwards.

## Stage a provider build from Build Customizer

For the [assigned desktop handoff](sso/README.md#broker-and-guest), use the saved Build Customizer profile `ci/profiles/desktop_on_demand_provider_web.json`, the desk's public client ID and `stage-provider-web --handoff`. Keep the private client secret on the broker. Leave **Launch Admin Tools** off for both patient search and [read-only Credentialing](pilot/EMPLOYEES.md#assign-a-read-only-credentialing-desktop). That setting selects the full administrator dashboard at startup. The desktop client permissions determine which restricted workflow runs.

For an ordinary interactive provider release, follow `docs/oauth-web-pkce.md` in the [Flutter revision used for the guest test](TESTING.md#provider-web-path-check-on-2026-12-20). Select the web provider profile `ci/profiles/provider-workspace-web.json`. Confirm that the selected project's local deployment settings supply the intended package, artwork, OpenEMR URL and provider web path. Check the public web client independently.

Pass the exact release directory to `stage-provider-web`. A single build uses `<project>/build/web` until the next web build overwrites it. For a batch, check the run's `results.json` and select the successful `<project>/build-batches/run-…/<provider-entry-id>/` directory. Never package the parent batch or choose the newest folder automatically.

This example uses the isolated test values. Run it on the build machine with a fresh output directory.

```sh
./stage-provider-web "$project/build/web" /tmp/dod-web \
  --package com.developmentalondemand.openemr.provider \
  --server https://clinic.invalid/openemr --client demo-provider
```

The script checks the release metadata, both renderers and callback file. It compares `WEB_BASE_PATH` with Flutter's HTML base and copies the contents under the matching directory. For example, `/staff/` puts the entry page in `/tmp/dod-web/staff/index.html` and prints `DOD_URL=http://127.0.0.1:8765/staff/`. Copy the **whole** output into a fresh guest as below. Set the printed value in `/etc/dod-kiosk/config` after installation and before service startup. A root build still uses `/`. The OpenEMR installation prefix is independent. The script checks a trusted build for mix-ups and does not authenticate the server or register clients.

## Start in the guest

Run these commands in the copied example directory. Assume the lab output is in `/tmp/dod-web` in the guest. For the hosted demo, skip both `/srv/dod-web` commands. After `sudo ./install` and before starting the service, set `DOD_URL` in `/etc/dod-kiosk/config` to the HTTPS **provider Flutter front end** configured for the demo backend. Do not put a visit link, token or patient identifier in this setting.

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends chromium chromium-sandbox xvfb xauth \
  x11-utils x11-xserver-utils x11-xkb-utils fonts-liberation fonts-dejavu-core \
  dbus-daemon tigervnc-scraping-server tigervnc-tools util-linux iproute2 \
  python3 openssl curl ca-certificates
sudo install -d -m 755 /srv/dod-web
sudo cp -R /tmp/dod-web/. /srv/dod-web/
sudo ./install
sudo systemctl start dod-kiosk
sudo systemctl status dod-kiosk --no-pager
sudo ss -lntp | grep -E ':(5900|8443|8765)\b'
```

The installer creates the `dod-kiosk` user, installs the unit and scripts, and generates local credentials in `/etc/dod-kiosk`. It leaves startup at boot disabled. With the defaults, the app files are served by a lab-only HTTP server on `127.0.0.1:8765`. [TigerVNC](https://tigervnc.org/doc/x0vncserver.html) listens on `127.0.0.1:5900`. The seven-day self-signed certificate covers localhost only. Trust it only for a local lab viewer. With an HTTPS front end, Chromium loads the hosted app directly.

To inspect the login screen from a workstation with TigerVNC Viewer and SSH access, copy **only** the public certificate over SSH. Leave the forwarding command running, then start the viewer in another terminal. Enter the VNC password from `sudo cat /etc/dod-kiosk/vnc.password` in a private guest terminal.

```sh
ssh user@vm 'sudo cat /etc/dod-kiosk/server.crt' > kiosk-lab.crt
ssh -N -L 127.0.0.1:15900:127.0.0.1:5900 user@vm
# Second terminal
vncviewer -SecurityTypes=X509Vnc -X509CA=kiosk-lab.crt localhost::15900
```

## Connect over an existing VPN

1. Join **the guest** to the test VPN. Restrict inbound TCP 5900 and, if needed, 8443 to the assigned tester on the VPN interface using guest firewall rules and VPN access controls. Deny these ports on other interfaces. Binding an address alone does not enforce incoming interface or identity. Leave 8765 on loopback. Never publish these ports on a router.
2. Give the VPN address a DNS name. Install a certificate chain for that name in `/etc/dod-kiosk/server.crt` and its matching unencrypted PEM key in `server.key` beside it, both root-owned with mode 0600. Use a chain already trusted by the client devices. Renew it and restart the service before it expires.
3. Use `sudoedit /etc/dod-kiosk/config`. Keep the lab URL for the first test. Replace `wg0` with the name of the active kernel WireGuard interface or `tailscale0` for Linux Tailscale in TUN mode. The script requires a single IPv4 address on the chosen interface. Bring the VPN up before starting the service. Restart after an address change.

```ini
DOD_URL=http://127.0.0.1:8765/
DOD_INTERFACE=wg0
DOD_HOST=kiosk.example.invalid
DOD_MEDIA=0
```

4. Replace the example hostname, then run `sudo systemctl restart dod-kiosk`. Check the listeners again. In DesktopOnDemand choose that DNS name, port **5900** and **VeNCrypt**. The VNC password is eight random characters because of the protocol's limit. Use a separate VPN identity for each tester. For troubleshooting, check `sudo journalctl -u dod-kiosk -n 50` privately. Never disable certificate verification.

## Optional camera and audio

The browser session has **full desktop control**, even with video initially off. Keep both credentials with the same tester. Selkies creates a [shared virtual camera](https://github.com/selkies-project/selkies/blob/2.3.1/docs/components/v4l2-interposer.md) and a [PulseAudio microphone](https://github.com/selkies-project/selkies/blob/2.3.1/docs/usage.md). Its camera library is loaded into the kiosk browser without a kernel camera module.

Install the pinned [Selkies release](https://github.com/selkies-project/selkies/releases/tag/2.3.1) in the guest. Only arm64 was exercised here.

```sh
(
  set -eu
  arch=$(dpkg --print-architecture)
  case "$arch" in
    arm64) sha=ae1b9d97a7d858c6f09eeb0c680ef1ee5b183a564a3e6b47f542304409028fec ;;
    amd64) sha=65573350b25c88141990a675d4208a0eabf11582328346b351929600388cca0d ;;
    *) exit 1 ;;
  esac
  cd "$(mktemp -d)"
  curl -fL "https://github.com/selkies-project/selkies/releases/download/2.3.1/selkies-2.3.1-$arch.deb" -o selkies.deb
  printf '%s  selkies.deb\n' "$sha" | sha256sum -c -
  sudo apt-get install --no-install-recommends ./selkies.deb pulseaudio pulseaudio-utils
)
```

1. With the lab files installed, set `DOD_MEDIA=1` and `DOD_URL=http://127.0.0.1:8765/media-check.html`. Restart the service. Reconnect the viewer.
2. On the physical client, open `https://<VPN-DNS-name>:8443/` in a browser. Use `kiosk` and the separate password in `/etc/dod-kiosk/media.password`. Leave this tab active. Start with a laptop and headphones. Phones may suspend background capture.
3. In the VM viewer, choose **Check inputs**. Allow the prompts in both browsers. Confirm a moving picture, a meter responding to your voice, and an audible **Play short tone**. Click **Stop** and check both capture indicators go out. Repeat after disconnecting and reconnecting. A device name alone is insufficient.
4. Restore the previous URL and restart. With media disabled, port 8443 should disappear. To finish the lab, run `sudo systemctl stop dod-kiosk`. This clears the disposable Chromium profile. Destroy the guest when finished.

## Before testing a visit

Use the OpenEMR **Build Customizer** for provider and patient releases. The benchmark above stays pinned to a login-only fixture. Its dummy backend and the older visit screen cannot exercise the demo call.

1. Use the Flutter source containing the browser visit frame. In the Customizer, choose the **web** target, the correct app variant, video conferencing and the demo deployment. The generated release uses `lib/main_web.dart`, `--wasm`, the variant's web OAuth client and the browser meeting path. Check the generated backend URL before signing in.
2. Set `openemr_settings.telehealth_media_origins` to the exact HTTPS origins for the visit and meeting sites. The Customizer passes these as `TELEHEALTH_MEDIA_ORIGINS`. For an isolated demo on the same host these might be `https://vc.localhost,https://meet.localhost`. Confirm both names work from the browser. When using `Dockerfile.web` separately, supply that comma-separated build argument explicitly. A missing list blocks the browser visit.
3. Verify the actual demo serves the protected Telesalud visit page and its camera and microphone Permissions Policy. The visit page delegates to the configured Jitsi origin. Check the outer Flutter site permits the visit and that the meeting frame can request capture. Then run the [two-person demo procedure](tests/media/README.md#two-person-visit-on-the-local-demo).

Kiosk mode launches one app. It does not restrict every navigation, shortcut or file dialog. Before any clinical rollout, address user isolation, session expiry on disconnect, browser policy, credential rotation, logs and review of the VM as a media endpoint. Do not reuse this lab as a shared clinical desktop.
