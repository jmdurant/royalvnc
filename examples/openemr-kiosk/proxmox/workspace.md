# One sign-in URL for assigned OpenEMR desktops

Give testers one bookmark, such as `https://workspace.nb.example.invalid/`. After NetBird sign-in, the browser goes to the signed-in tester's assigned hostname. **Open desktop** starts that tester's VM if necessary, waits for the guest launcher, then opens or resumes the session. The default guest still asks for OpenEMR sign-in. The [opt-in SSO pilot](../sso/README.md) uses the employee browser and disables resume for authenticated desktops. A browser that can already reach the proxy needs no additional software. For the [private mobile pilot](../access/README.md#mobile-connectivity), connect NetBird first. No VNC viewer or DesktopOnDemand installation is needed.

[See the browser after reconnecting to VM 2101](assigned-workspace.png). The username is test input. No login was submitted.

This is an isolated lab for test accounts and synthetic data. An administrator prepares and assigns each VM in advance. An unknown email receives a denial. There is no public enrollment, allocation on sign-in or fallback desktop.

For [EC2 or mixed deployments](../ec2/README.md), use the same routes and broker. Existing Proxmox assignments remain valid. The original installer and assignment commands below now call the shared broker tools.

## Set up the two NetBird services

Use a dedicated, always-on Linux management peer with access to the Proxmox HTTPS API on 8006. Keep this peer separate from user desktops. Give each [provisioned clone](README.md#provision-a-guest) its own NetBird identity and a unique desktop hostname. Use persistent NetBird enrollment with a kernel WireGuard interface named `wt0` on the management peer and each clone. Enable NetBird at boot and verify DNS survives reboot. In our lab cloud-init rewrote `/etc/hosts` on boot, so a temporary entry for the identity server disappeared.

Configure HTTPS targets as follows. Repeat the last three rows on each desktop hostname.

| External host | Prefix | Target peer | HTTPS port |
| --- | --- | --- | --- |
| `workspace.nb.example.invalid` | `/` | Management | 8445 |
| `desk.nb.example.invalid` | `/workspace` | Management | 8445 |
| `desk.nb.example.invalid` | `/open` | Assigned clone | 8444 |
| `desk.nb.example.invalid` | `/` | Assigned clone | 8443 |

- Require [NetBird SSO](https://docs.netbird.io/manage/reverse-proxy/authentication) for **every path**, including WebSocket upgrades. Allow only the pilot group at the entry and the assigned tester at each desktop. Preserve the original host, strip matched path prefixes and keep upstream TLS verification on. The proxy must trust the issuing CA. Each upstream certificate needs its peer's IP SAN and DNS name.
- Use NetBird policy and local firewalls to allow each listener only from the designated proxy on the tunnel. Remove default peer-to-peer access in the isolated network. Never expose Proxmox or its token through a proxy route. Keep the guest away from the Proxmox API.
- Record the verified NetBird tunnel IPv4 source of the proxy for each service. The entry and desktop proxies can differ. The example supports a single source per service. Verify the source again after proxy updates. The launcher and management service require the actual socket peer, exact host and [proxy-supplied SSO email](../launcher/README.md#configure-the-guest-and-proxy). Anyone who controls that trusted proxy or its routes can affect identity checks.

## Bind a clone

1. Confirm cloud-init finished, `/etc/dod-kiosk-ready` exists and the kiosk is stopped and disabled. Set the [guest's browser configuration and certificate](../browser.md#repeat-in-an-isolated-lab) through step 4, including `DOD_INTERFACE=wt0`. Skip the manual token and startup steps. Keep private keys on the relevant peer.
2. Create a **separate**, expiring, [privilege-separated Proxmox token](https://github.com/proxmox/pve-docs/blob/master/pveum.adoc#api-tokens) for the management service. Grant both user and token only `VM.Audit`, `VM.GuestAgent.Audit` and `VM.PowerMgmt` on `/vms/2101`. Repeat only for assigned clones. The service calls start only. The underlying power permission also allows disruptive operations, so protect the token. Never install the provisioning token in this service.
3. On a trusted administration machine run the following from `examples/openemr-kiosk`. Use the exact email the proxy supplies and the desktop service's proxy IP. The input token file must belong to the caller with mode 0600.

```sh
python3 proxmox/assign.py bind /private/2101.json \
  --host pve.example.invalid --ca /private/pve-ca.pem --token-file /private/wake.token \
  --node pve --vmid 2101 --email pilot@example.invalid \
  --desktop-host desk.nb.example.invalid --proxy 100.95.63.247
```

The command reads the clone's SMBIOS UUID and the guest agent's `wt0` address. Verify the address against the intended NetBird peer. It writes a new private assignment file containing those identifiers, the node, VMID, host, proxy address and email. It refuses to overwrite an existing file. Keep assignments outside Git.

4. Transfer only that clone's assignment and a trusted current copy of this example to the guest. The saved template predates the workspace code. Run the commands below as an administrator from the copy on the guest.

```sh
sudo python3 proxmox/assign.py install-guest /root/2101.json
sudo systemctl status dod-launch --no-pager
```

The installer checks the local hostname, DMI UUID, tunnel address and certificate, refuses a different existing assignment, and enables the launcher at boot. Leave `dod-kiosk` disabled. The launcher starts it when the user opens the desktop.

Rerun `install-guest` on an idle, previously assigned Proxmox clone to pin its NetBird address on subsequent boots. An older launcher file is upgraded only when its hostname, assignee, proxy and asset fingerprint match. Both the broker and launcher wait up to 30 seconds for the interface before systemd retries. A different assigned guest address stops launcher startup. See the [cold boot results](../TESTING.md#assigned-vm-cold-boot-and-bookmark).

## Install the management service

On a Debian 13 management peer, install `python3-gunicorn`, `iproute2` and the current example. As root prepare `/etc/dod-workspace/` with mode 0700. Put the following files there, initially root-owned, mode 0600. Keep trusted copies separate from the installed files.

| File | Contents |
| --- | --- |
| `config` | The three settings below |
| `wake.token` | One line, `USER@REALM!TOKENID=VALUE` |
| `pve-ca.pem` | Trusted CA for the Proxmox node |
| `server.crt` and `server.key` | TLS certificate chain and private key for the management peer |
| `assignments/2101.json` | The same file installed on the guest. Add one JSON file per approved desktop. |

```ini
DOD_PVE_HOST=pve.example.invalid
DOD_ENTRY_HOST=workspace.nb.example.invalid
DOD_ENTRY_PROXY=100.95.63.247
```

From the management peer's copy of `examples/openemr-kiosk` run the following.

```sh
sudo ./proxmox/install-workspace
sudo systemctl status dod-workspace --no-pager
sudo ss -lnt | grep ':8445'
```

The installer sets file ownership, installs code under `/opt/dod-workspace` and enables the systemd service. Keep one Gunicorn worker with four threads so simultaneous requests share the same per-VM lock. The service loads all assignments at startup and refuses an empty directory or duplicate email, hostname, VMID, UUID or peer IP. Rerun the installer after adding assignments. Inspect `journalctl -u dod-workspace` for startup errors. Do not log response bodies, session tokens or WebSocket protocols.

## Optional directory checks

Follow the [Google Workspace guide](../access/README.md) before enabling routes for a directory-protected desktop. Add the guest-to-manager HTTPS rule described there for these guests only. Use the `google` policy for all protected desktops in the NetBird mobile pilot.

## Test and operate

1. Shut down the commissioned clone cleanly. Open the shared URL from an isolated browser and authenticate. Verify that landing on `/workspace` leaves the VM stopped. The redirect contains only the approved hostname and path.
2. Choose **Open desktop**. Only the same-origin wake request can start the VM. The management service checks the VM name and UUID and follows the Proxmox start task. The browser polls for up to three minutes for the expected tunnel IP and the guest's authenticated `/open/ready` response. A timeout can leave the VM running. Check its status before retrying.
3. The browser obtains the [session grant](../launcher/README.md#session-behavior) directly from the guest. Screen and input travel via the proxy to Selkies. Confirm the actual login form renders and accepts test input. A live video stream alone is insufficient.
4. Reopen the shared bookmark within 30 seconds and resume. Check the username, blocked media inputs and original timer. Repeat with all viewers disconnected for more than 32 seconds and confirm the next launch has a fresh profile. Choose **End session** and verify the profile and stream disappear. The VM stays powered on by default. If [idle shutdown](../launcher/README.md#optional-idle-shutdown) is enabled, confirm it powers off after the idle interval and wakes to a blank login on the next launch. The tester remains signed in to NetBird.
5. To revoke, [set the guest revocation marker](../launcher/README.md#session-behavior), disable the desktop proxy service and access policy, verify the kiosk and stream are gone, remove the assignment and restart `dod-workspace`. An open workspace checks `/workspace/access` against the assignment files before renewal. Removing or changing the mapping blocks this check even before restart. With directory checks, the guest also asks the broker directly. Always complete the guest and proxy steps, including for the default independent `/open` route. Remove the VM's power permissions before deleting or reusing its ID. Rebuild before reassignment.

## Observed on Arm64

The isolated Apple M4 lab restored the [saved template](README.md#restore-the-local-lab-artifact), cloned VM 2101 with one vCPU and 2 GiB RAM, and ran Proxmox VE 9.3.1, NetBird 0.85.2 with local SSO, Chromium and Selkies. The management service ran on the disposable Proxmox host with its API on loopback. The proxy and receiving browser ran in separate network namespaces. One test account was present, with default peer-to-peer access removed. Group restrictions with multiple users still need a separate test.

| Check | Result |
| --- | --- |
| Initial cold start | Fixed a lost lab DNS entry. The browser continued waiting and connected. Guest Chromium restarted its network service and showed a blank page until a manual F5 inside the stream. |
| Two subsequent power-offs and launches | The browser displayed the Flutter login without intervention about 68 and 61 seconds after the click. These are two observations on nested KVM, with potentially warm host caches. |
| Three overlapping requests | One Proxmox start task. A reconnect preserved the typed username and the guest service start time. |
| Unknown assignment or direct access with a forged forwarded address | HTTP 403. The VM stayed off. |
| Wrong assigned UUID | HTTP 503 with no start task. The guest installer also rejected a mismatched UUID. |
| End and reopen | Profile removed, stream closed, new login fields empty. |

The example checks connectivity. Automated detection of a blank Flutter page and safe recovery remain open. We did not test a real Google MFA challenge, patient login, physical media, a two-party Jitsi visit or production network conditions. Do not use this lab for clinical care.
