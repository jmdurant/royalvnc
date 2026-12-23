# Open an assigned desktop from a browser

Visit `https://desk.nb.example.invalid/open` using your lab hostname, sign in to NetBird and choose **Open desktop**. The assigned VM starts a disposable Chromium profile. The tester sees the OpenEMR login and a countdown. **End session** stops the kiosk and clears that profile. NetBird stays signed in. Use a disposable, unsynced browser profile on the tester's device too.

[See the running lab with its countdown and End session control](workspace.png)

This is a single-user lab for test data. One hostname maps to one existing VM and one assigned NetBird email. It does not allocate VMs from a pool, log the user into OpenEMR or sign them out of an identity provider. The default 30-minute limit can interrupt a visit. **Do not use for clinical care.**

For one shared bookmark and automatic wake-up of stopped VMs, use the [Proxmox workspace setup](../proxmox/workspace.md) or the [EC2 and mixed-provider guide](../ec2/README.md). The standalone setup below expects a running guest. Keep all hypervisor credentials off the desktop.

## Configure the guest and proxy

1. Follow the [Debian guest setup](../README.md#start-in-the-guest) and [Selkies installation](../README.md#optional-camera-and-audio). Stop `dod-kiosk` and use the [browser configuration](../browser.md#repeat-in-an-isolated-lab) through step 4. Skip the manual grant procedure. Keep the example VM isolated.
2. Configure **one** NetBird HTTPS hostname with SSO on both targets below. Restrict SSO to the assigned tester group. Preserve the host header, strip the matched path prefix, verify both upstream certificates and allow WebSocket upgrades. Never mix bypass, password or header authentication into this service. Use the same NetBird peer for both targets.

| Incoming path prefix | Target | Purpose |
| --- | --- | --- |
| `/open` | HTTPS 8444 | Launcher, including `/open/begin`, `/open/status` and `/open/end` |
| `/` | HTTPS 8443 | Selkies client and stream, available while the desktop runs |

3. Restrict 8443 and 8444 to the proxy's WireGuard peer on the tunnel interface using the guest firewall and NetBird policy. Identify the proxy's actual tunnel source IPv4 address for this service. The [NetBird 0.85.2 proxy](https://github.com/netbirdio/netbird/blob/v0.85.2/proxy/internal/proxy/reverseproxy.go#L975-L1005) strips client identity headers and [uses the SSO session email](https://github.com/netbirdio/netbird/blob/v0.85.2/proxy/internal/auth/middleware.go#L510-L541). The launcher requires the exact proxy address, host and email. A shared, untrusted proxy or another operator-controlled route from the same peer invalidates that trust. Recheck the address after recreating the proxy. This example accepts one proxy IPv4 address in 100.64.0.0/10.
4. In the guest, install the optional dependencies and create `/etc/dod-kiosk/launcher` as root with mode 0600. Replace these three example values. Use the external service hostname without a path or port.

```ini
DOD_LAUNCH_HOST=desk.nb.example.invalid
DOD_ASSIGNEE=pilot@example.invalid
DOD_PROXY_IP=100.95.63.247
```

From the copied `openemr-kiosk` directory run the following on the disposable guest.

```sh
sudo apt-get install --no-install-recommends python3-gunicorn polkitd
sudo ./launcher/install
sudo systemctl status dod-launch --no-pager
sudo systemctl show dod-kiosk -p Restart -p RuntimeMaxUSec
```

The installer stops the old kiosk, installs an unprivileged launcher, grants its service account permission to start and stop only `dod-kiosk.service` through polkit, and installs a systemd override for that unit. It starts the launcher without enabling it at boot. After a reboot, bring up NetBird first and start `dod-launch`. Use `sudo systemctl stop dod-launch` to shut down the lab. Rebuild the disposable guest to switch back to the standalone VNC recipe.

## Session behavior

The normal viewer check runs every four seconds. During a call the guest reports an active input through the existing authenticated status response. The media-enabled viewer then tries once a second, allowing up to four seconds for a delayed stream response. Each successful check still requires the normal authorization and lease checks. The faster cadence costs up to four times as many requests while capturing. The screen-only viewer and older guests use the ordinary cadence. The capture signal grants no permissions.

A page visit alone starts no desktop. A same-origin POST from **Open desktop** starts the fixed systemd unit. A root hook creates one [Selkies controller credential](https://github.com/selkies-project/selkies/blob/2.3.1/docs/secure-mode.md) in a read-only table for the service users. The launcher returns it over HTTPS with caching disabled. Only the same-origin viewer frame receives it in its URL fragment. Treat that credential as sensitive and reusable until shutdown. Do not log response bodies or WebSocket subprotocols.

**Hang up and keep charting.** The guest samples the Selkies virtual mic and camera every 750 ms. After capture has been observed and both inputs have stayed idle for 1.5 seconds, the next successful check reloads just the viewer with both devices blocked. The remote Chromium session stays open. Expect a brief screen interruption. A call that releases both inputs while muted can trigger this too. Choose **Allow camera & mic** to re-enable on-demand capture. A missing device reading cannot establish hang-up. Check actual device indicators and use **Stop camera & mic** to block both immediately. Use **End session** to close the desktop and discard its profile.

**Disconnect and resume.** After a matching Selkies stream response the browser checks the broker assignment on `/workspace` and the guest session on `/open/status`. A failed access check removes the frame. If the guest receives no valid renewal for 30 seconds, an independent monitor checks every two seconds and stops the kiosk. Closing the tab, suspending a browser or losing the network can therefore discard unsaved work. Another connected tab can keep the desktop alive. Browser messages indicate connectivity only.

Without clinical handoff, choose **Open desktop** within that grace period to resume in screen-only mode. With handoff enabled, an active clinical desktop stays locked to the original session. Wait for the old lease to expire and reopen through the approved sign-in flow. The original [systemd runtime limit](https://manpages.debian.org/trixie/systemd/systemd.service.5.en.html) still applies. To test expiry quickly, set `RuntimeMaxSec=60s` in a temporary `[Service]` override before starting the desktop. Systemd reports `Result=timeout` on expiry. A fresh launch starts a new session.

The [session-ending messages](../PILOT-PLAN.md#check-what-the-employee-sees) distinguish a confirmed close, a denied access check, a time limit and interrupted connectivity. The browser only reports a confirmed close after the guest returns 204 to **End session**. A subsequent launch requires an explicit click. Sign out of Google and NetBird separately on a shared device.

For a clinical handoff, the time limit screen recommends a fresh private window. The employee can retry in the same window if they have already renewed their Google sign-in. The OpenEMR module decides whether the verification is recent enough. The launcher never extends it. After a gateway retry the connection step updates automatically. On the same page load, measure from `workspace-open` to `workspace-vm-ready` for broker readiness and then to `workspace-launcher-ready` for the first successful response from the guest. These browser performance marks are local to the document. A redirect to the clinic starts a new document, so keep the pre- and post-consent observations separate.

**Revoke a desktop.** Run `sudo touch /etc/dod-revoked` on the assigned guest. The launcher refuses new requests except **End session**, the monitor stops the current kiosk and systemd blocks a restart. Verify `systemctl is-active dod-kiosk` returns inactive, `/run/dod-kiosk` is gone and the controller table contains only `{}`. Check the stream and old grant no longer work. Disable proxy access and remove the assignment as described in [offboarding](../proxmox/workspace.md#test-and-operate). Leave the marker in place until authorized to restore the same tester. Rebuild before reassignment. Never bake the marker into a clean template.

In the default lab, removing an assignment blocks broker requests while the direct guest launcher remains independent. With [directory checks](../access/README.md) installed at both ends, the launcher also requires the manager's approval for that assignment and stops an active desktop on denial. Google sign-out does not create the marker. Test revocation through the real proxy before a pilot. Deploy the broker and launcher from the same revision during a drained maintenance window.

## Optional idle shutdown

The installer leaves the timer disabled on a fresh VM. Enable it only inside a dedicated, assigned lab VM with a tested wake path and a provider configured to stop the VM on guest shutdown. Check for `/etc/dod-kiosk-ready` and an enabled, running `dod-launch.service` first. Keep this off templates, shared machines and management hosts.

```sh
sudo systemctl enable --now dod-idle.timer
sudo systemctl list-timers dod-idle.timer
sudo journalctl -u dod-idle.service
```

The first check runs about a minute after boot, then roughly every 30 seconds. The default is 15 minutes of observed idle time. To override it, set `DOD_IDLE_SECONDS=900` to the desired integer from 60 through 86400 in a root-owned `/etc/dod-kiosk/idle` file. Even a VM that was woken and never used can power down.

An active kiosk keeps the VM awake during the reconnect grace period. After **End session**, disconnect expiry or the session time limit, the kiosk must have no job, process group, profile or controller grant. Interactive guest logins block shutdown. A new session resets the countdown, including a session between checks. The launcher and the final shutdown check share a lock. Once shutdown is queued, the launcher refuses new sessions. Wait for the VM to stop, then reopen the workspace bookmark.

For maintenance, run `sudo touch /etc/dod-kiosk/keep-running` before the countdown expires. Remove that file when finished. To turn the feature off, run `sudo systemctl disable --now dod-idle.timer` and clear any previous countdown with `sudo rm -f /run/dod-idle/since`. These commands cannot cancel an already queued shutdown.

The guest requests a local power-off. The broker needs no new permissions. The VM disk and assignment survive a normal stop. Rebuild before assigning the VM to someone else.

We tested this in disposable Debian 13 Arm64 VMs with a 60-second idle interval. An administrator login prevented the countdown. An 85-second kiosk stayed up after the administrator logged out. The countdown started after the kiosk timed out and cleanup completed, then the VM powered off. With the shutdown marker present, both readiness and launch requests returned 503. After removing the test marker, readiness returned 204 and the desktop opened normally. Provider stop and wake behavior still needs validation in the target environment.

## Live checks

We exercised NetBird 0.85.2 with local SSO, Selkies 2.3.1 and two Chromium 156 instances in an isolated Debian 13 arm64 lab. The receiving browser had no VPN client. We repeated these checks with the launcher installed.

| Action | Observed |
| --- | --- |
| Assign a different email, send a conflicting identity header, or connect directly with a forwarded IP | Access denied with HTTP 403. The kiosk stayed stopped. |
| Launch, type in OpenEMR, reload and launch again | 1280×720 video, remote typing, unchanged systemd start time. No manual token or second Selkies password. |
| Send an end request from a stale session | HTTP 410. The current session remained active. |
| End session, let a shortened limit expire, or stop the launcher | No remaining kiosk profile, an empty token table and no active desktop. The next launch showed blank login fields. |
| Run the [media check](../media-check.html) inside the frame | The guest requested its virtual camera and mic. A 440 Hz tone reached the receiving browser's audio sink. |

The lab used local authentication and no patient data. A separate [synthetic Jitsi test](../TESTING.md#managed-session-checks-on-2026-12-20) exercised guest revocation during an encrypted call. Google Workspace MFA, account-driven revocation, physical media and off-site network quality still need testing. See [network and media trust considerations](../browser.md#before-a-user-pilot).
