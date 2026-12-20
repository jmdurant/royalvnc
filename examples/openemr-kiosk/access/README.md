# Desktop access with Google Workspace

Use the same employee Google account across services. Keep each application's OAuth registration, callbacks and secrets separate. A phone's VPN connection, a browser sign-in, an assigned desktop and an OpenEMR session are four different things. They can end at different times.

This is an opt-in pilot for synthetic users. The [existing NetBird browser setup](../proxmox/workspace.md) still works without a directory or Defguard. Installing the directory checks adds two policy choices per assignment.

| Policy in the private assignment map | What must pass in addition to browser SSO and the exact assignment |
| --- | --- |
| `google` | Google Directory account and two-step verification checks. No Defguard software, token, group membership or server is required. |
| `google+defguard` | The same Google checks and an independent approval from the practice's local Defguard EHR role check. Missing or stale approval denies this desktop. |

A missing binding or unknown policy denies access in directory mode. VPN choice is independent of this table. Someone using the Defguard mobile VPN can use a `google` desktop. A Defguard role does not establish that a request came through its VPN.

## Mobile connectivity

For the first mobile trial, keep the existing web login and use a private HTTPS listener reachable through **one** VPN on the phone. Both [Defguard](https://docs.defguard.net/using-defguard-for-end-users/mobile-client) and [NetBird](https://docs.netbird.io/get-started/install/mobile) offer Android and iOS clients. [Defguard's mobile flow](https://docs.defguard.net/using-defguard-for-end-users/mobile-client/instance-connect) can open Google for external MFA.

1. In a separate phone-reachable test environment, route the workspace and assigned desktop hostnames to the private frontend. Verify DNS, trusted certificates, redirects, HTTPS and WebSocket upgrades through the selected VPN. Keep the management API, guest ports and hypervisor unreachable from the phone. Check both hostnames are unreachable off VPN if private access is required. The Alienware loopback-only Defguard pilot needs a separate reachable endpoint for this trial.
2. Keep the NetBird SSO proxy in front of the broker and Selkies. The backend still uses NetBird peers. A Defguard connection can carry traffic to the frontend without installing NetBird on the phone. The proxy must preserve the host and strip and replace identity headers. [NetBird-Only Access](https://docs.netbird.io/manage/reverse-proxy/authentication) replaces service SSO on that endpoint. Keep SSO and restrict reachability at the network layer. Check that there is no public path around it.
3. Open the same workspace bookmark in Safari on iOS and Chrome on Android. Complete browser SSO, open the assigned desktop, then sign in to the demo app. Test touch, keyboard, rotation, media permissions, camera and microphone release, app switching, lock, Wi-Fi to cellular handoff and reconnect. Try a second test identity. Verify a dropped tunnel cannot keep a session alive beyond the [launcher grace period](../launcher/README.md#session-behavior). Check device indicators after ending a session.

This is a proposed mobile test. The VPN clients do not provide a desktop viewer. The managed browser path uses Selkies. Native VNC and manual grants are outside this policy.

## Install the Google check

Start with a drained, isolated [assigned workspace](../proxmox/workspace.md). Withhold browser routes until both sides are verified. Use the same source revision on the manager and guests. Run commands from `examples/openemr-kiosk`.

1. Configure [Google Workspace via NetBird's embedded identity provider](https://docs.netbird.io/selfhosted/identity-providers/managed/google-workspace) with its own web OAuth client. Require browser SSO on **every** route, a restricted pilot group and the exact assignee. Assign groups explicitly if needed. Standard Google OIDC omits groups. Enforce MFA at Google. Keep OpenEMR and Defguard credentials separate. Follow [Google's OAuth client guidance](https://developers.google.com/identity/protocols/oauth2/policies).
2. On the management peer create root-only `/etc/dod-access` (0700). Provision `google.json` and `access.json` there as root-owned regular files (0600), outside the checkout. Use a dedicated service account with domain-wide delegation limited to `https://www.googleapis.com/auth/admin.directory.user.readonly` for [users.get](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users/get) and a delegated subject with the necessary Directory user read privilege. Keep the key off the guests. A Sheets credential and an interactive OAuth client do not establish Directory access.
3. Obtain the immutable Directory user ID and primary email from the administrator. Privately verify the assignment fingerprint against the commissioned guest's `/etc/dod-kiosk/asset`. Compute it from the same trusted assignment on the manager if needed.

```sh
sudo python3 -B -c 'from pathlib import Path; from broker.assignment import read; from maintenance.identity import asset; import sys; print(asset(read(Path(sys.argv[1]))))' /etc/dod-workspace/assignments/2101.json
```

Example `access.json` with a synthetic fingerprint and account. Replace the key with the complete 64-character fingerprint. Add a new binding after replacing a guest.

```json
{
  "subject": "directory-reader@example.invalid",
  "bindings": {
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef": {
      "policy": "google",
      "google_id": "100000000000000001"
    }
  }
}
```

On the **manager**, install the broker and the independent Google reader.

```sh
sudo apt-get install --no-install-recommends python3-google-auth python3-requests python3-cryptography
sudo ./broker/install-workspace
sudo ./access/install manager
sudo systemctl list-timers dod-access.timer
sudo journalctl -u dod-access.service -n 8 --no-pager
```

Allow the assigned guests to reach the manager on its NetBird IPv4 address at TCP 8445. Keep guest and proxy source addresses distinct. Keep the manager certificate's IP SAN valid. The direct `POST /guest-access` route checks the socket source and assignment fingerprint and cannot wake a desktop. Keep it off public routes. The browser paths still require the trusted proxy.

On each **idle guest**, complete [assignment installation](../proxmox/workspace.md#bind-a-clone). Place the manager's single NetBird IPv4 address in `/etc/dod-kiosk/manager` and the trusted issuing CA in `/etc/dod-kiosk/manager-ca.pem`. Use root-owned files (0600). Keep the assignment's existing `asset` file.

```sh
sudo ./launcher/install
sudo ./access/install guest
sudo systemctl status dod-launch --no-pager
```

Verify the installed service drop-ins require the directory mode file on **both** peers. Without these drop-ins, the default lab setup checks assignments and browser SSO only. Do not override `DOD_ACCESS` in other environment files. Check the number of approvals in the service journal. A successful refresh can approve zero desktops.

## Optional Defguard role check

Skip this entire section for Google-only access, including when using Defguard only as the phone's VPN. This adapter is specific to the practice-stack local pilot. Use it only on a manager colocated with that pilot at `https://localhost:18443`. The installer copies the reviewed policy scripts, local configuration and public CA. It does not change VPN routes, users or roles.

The reader makes GET requests. **Defguard Core 2.2.1's API token carries administrative authority.** Leave this adapter disabled unless a dedicated token can be isolated and that privilege is acceptable. Never supply a recovery password. On the manager, create root-only `/etc/dod-defguard` (0700) with root-owned `defguard.token` and `defguard.json` (0600). Use the token alone on one line and a separate binding for the same fingerprint.

```json
{
  "bindings": {
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef": {
      "username": "pilot",
      "defguard_id": 42
    }
  }
}
```

Use a reviewed practice-stack checkout with the 2.2 flow verifier (tested at `0b07c3da9`). The optional last argument locates the pilot configuration and CA if they are in another checkout.

```sh
sudo ./access/install defguard /absolute/practice-code /absolute/practice-runtime
sudo systemctl list-timers dod-defguard.timer
sudo journalctl -u dod-defguard.service -n 8 --no-pager
```

The reader verifies the pilot's Google provider, external MFA policy and relay ACLs. It checks the active, enrolled account's ID, username, email and EHR role against the group roster. A website-only role is insufficient. During a drain, explicitly change the selected desktop's policy in `access.json` to `google+defguard` and run `sudo systemctl start dod-access.service`. Test denial with the role unavailable before reopening routes. Disabling the adapter never switches its desktops to Google alone.

## Failure and revocation checks

- Each reader has its own service account, systemd credentials, timer and volatile approval file. Refresh runs 15 seconds after each previous run ends. The broker checks the current assignment and rejects approvals aged 45 seconds or more, measured from the start of each read. A handled refresh failure clears that reader's approvals. A blocked or killed process can leave a prior result until expiry. Directory propagation time is additional.
- The [Google attributes](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users) must confirm matching ID and primary email, an unsuspended and unarchived account and both enrollment in and enforcement of two-step verification. These fields cannot prove a fresh MFA prompt, detect browser logout or invalidate an existing SSO cookie. Revoke stale sessions at the proxy and identity provider before reusing an email.
- The launcher rechecks before opening and handing out a grant, on renewal and in the active session monitor roughly every two seconds. A denial or broker outage stops the desktop and can lose unsaved work. Keep the [manual revocation procedure](../launcher/README.md#session-behavior) available. For rollback, block routes, stop the launcher and verify the kiosk is down before reverting both sides.
- Test with two disposable identities. Withdraw each binding separately, remove a test role, suspend a test account and stop each reader beyond expiry. Check active streams, previous grants, direct launcher, wake and reconnect. A Defguard outage must affect only desktops on the combined policy. Google or broker failure must deny all directory-protected desktops. Record elapsed times and confirm restoration requires valid checks again. Keep tokens, account details and raw logs private.
