# Desktop access with Google Workspace

For the retained Desk 02 manager, use the [renewable Directory reader](../pilot/SETUP.md#install-the-directory-reader). Choose a single reader per manager. The delegated service account and temporary online reader below are independent alternatives.

Use the same employee Google account across services. Keep each application's OAuth registration, callbacks and secrets separate. A phone's VPN connection, a browser sign-in, an assigned desktop and an OpenEMR session are four different things. They can end at different times.

This is an opt-in pilot for synthetic users. The [existing NetBird browser setup](../proxmox/workspace.md) still works without a directory or Defguard. Installing the directory checks adds two policy choices per assignment.

| Policy in the private assignment map | What must pass in addition to browser SSO and the exact assignment |
| --- | --- |
| `google` | Google Directory account and two-step verification checks. No Defguard software, token, group membership or server is required. |
| `google+defguard` | The same Google checks and an independent approval from the practice's local Defguard EHR role check. Missing or stale approval denies this desktop. |

A missing binding or unknown policy denies access in directory mode. For the mobile pilot, use `google` for every protected assignment and leave the optional role service uninstalled.

The [optional assigned desktop integration](../sso/README.md) uses the current Directory ID as an additional binding. The private, volatile approval file now records this identifier alongside the mode. Protect it as account data. Replace the broker before the reader when upgrading an existing pilot. The ordinary login still accepts prior mode-only approvals. Desktop sign-in requires a fresh approval with an ID.

## Mobile connectivity

**Use NetBird as the only VPN** on the phone, management peer and guests. The browser displays the desktop through Selkies. Google Workspace supplies the employee identity. Keep the existing browser SSO and OpenEMR login. There is no Defguard enrollment, server, token or role check in this trial.

Start with the [private NetBird lab](../netbird/README.md) to check TCP access and sign-in redirects. The following device steps require a separate reachable endpoint.

1. Set up the [NetBird SSO routes](../proxmox/workspace.md#set-up-the-two-netbird-services). Make the NetBird sign-in and enrollment endpoints reachable before the phone connects. Restrict access to the workspace and desktop HTTPS listeners to the authorized NetBird peers using private DNS, network policy and firewall rules. Allow the phone to reach the frontend on TCP 443. Keep the guest ports, broker backend and hypervisor private.
2. Keep service SSO on every path, including WebSocket upgrades. Preserve the host and let the trusted proxy strip and replace identity headers. Leave the proxy's [NetBird-Only Access](https://docs.netbird.io/manage/reverse-proxy/authentication) setting off. That setting replaces browser SSO with peer authentication and can supply a peer name when an owner's email is unavailable. This pilot requires the signed-in user's exact email.
3. Install the official [iOS](https://docs.netbird.io/get-started/install/ios) or [Android](https://docs.netbird.io/get-started/install/android) client. Enroll the device against the pilot management server using the assigned test identity. Confirm that both workspace and desktop hostnames are inaccessible with the tunnel disconnected, even with a cached sign-in. Connect NetBird and verify DNS, trusted certificates and redirects for both names.
4. Open the shared workspace bookmark in Safari on iOS or Chrome on Android. Complete browser SSO, open the assigned desktop and sign in to the demo app. Confirm a second test identity cannot open the first desktop. Test touch, keyboard, rotation, camera, microphone, app switching, lock and Wi-Fi to cellular handoff.
5. Disconnect the phone's VPN during the sole active viewer session. Confirm the stream drops, the guest stops after the [launcher grace period](../launcher/README.md#session-behavior) and the old grant fails after reconnect. Verify device indicators after ending the session.

This is a proposed physical-device test. Native VNC and manual grants are outside this policy.

## Install the Google check

Before commissioning a desktop, check both [two-step verification fields](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users) for the exact primary account. A user can complete an MFA challenge while Workspace still allows them to turn two-step verification off. The broker requires both enrollment and enforcement. See the [pilot result](../TESTING.md#google-directory-provider-check). An administrator can scope [enforcement](https://knowledge.workspace.google.com/admin/security/deploy-2-step-verification) to a pilot configuration group after checking enrollment and recovery options.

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

## Temporary reader for the assigned VM test

Use this only on a disposable manager with one assigned synthetic desktop. The [pilot reader](pilot.py) uses an administrator's short-lived **online** grant. The requested scope can read users across the domain. The reader only calls [users.get](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users/get) for the one pinned ID. Never give the browser, guest, proxy or clinic the administrator token.

1. With the broker in directory mode and no other reader installed, verify denial. Use an approved, separate Google web client with the sole redirect `http://127.0.0.1:18452/directory-return`. Use authorization code with S256 PKCE, random state, `access_type=online` and `include_granted_scopes=false`. Require exactly `https://www.googleapis.com/auth/admin.directory.user.readonly`, a Bearer token valid for at most one hour and no refresh token.
2. Read the approved primary email once. Check the exact primary address, numeric ID, active status and both 2SV flags. Pin that ID for this run. Provision `/run/dod-pilot/pilot.json` over private stdin with a root-only directory and mode 0600. Its only fields are `asset` (the independently verified fingerprint of this clone), `email`, `google_id`, `scope`, `access_token` and `expires` (integer Unix time, conservatively calculated from before the exchange). Never log the response, put tokens in command lines or write an approval manually.
3. Install the normal broker and its access drop-in first. With a dedicated unprivileged `dod-access` user, install `access/{refresh,pilot}.py` alongside `policy.py`, plus the standard service and timer. Install [pilot.conf](pilot.conf) in `/run/systemd/system/dod-access.service.d/`. Reload systemd and **start** the timer and service for this boot only. Verify repeated successful checks and the guest's direct response. The reader rejects grants with 45 seconds or less left. A failed check removes the decision and a stopped reader loses approval within 45 seconds.
4. Stop the timer and service, observe denial, and destroy the temporary manager and credential. Remove only the test OAuth client and its local download. Keep all production and shared OAuth registrations unchanged.

## Optional Defguard role check

Skip this separate compatibility experiment for the NetBird pilot. This adapter is specific to the practice-stack local pilot. Use it only on a manager colocated with that pilot at `https://localhost:18443`. The installer copies the reviewed policy scripts, local configuration and public CA. It does not change VPN routes, users or roles.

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

## Suspend an assigned employee

For a Directory-protected broker, the [local operator tool](suspension.py) can stop access when the assigned VM is asleep or Directory is offline. Use a trusted console on the manager. It prompts for the exact assigned email privately. Run only the action intended for that employee.

```sh
cd /opt/dod-workspace
sudo /usr/bin/python3 -B -m access.suspension status
```

- **Suspend** with `sudo /usr/bin/python3 -B -m access.suspension suspend`. This may discard unsaved work. The manager uses the Google Directory identifier in the existing binding and writes a persistent root-only marker under `/etc/dod-workspace/suspensions`. Repeating the command leaves the original record intact. Check status again. Verify the kiosk stopped and clinical grants were revoked separately.
- **Restore** with `sudo /usr/bin/python3 -B -m access.suspension restore` only after reviewing the assignment and revoking stale provider sessions. The tool requires the same desktop assignment, at least 310 seconds for old sign-in requests to expire and a new successful Directory decision including any additional role check. A manager reboot starts the wait again. If the reader cannot refresh or the assignment changed, the suspension stays in place.
- **Audit** with `sudo journalctl -t dod-access-admin`. Confirmed actions record an assignment hash prefix and result. Retain sudo records to identify the operator. The command never needs a password, OAuth grant or employee email as an argument.

The block follows the same Directory identity on this manager, even on a different assigned desktop. It takes effect on the next broker check, including guest renewal, scheduled warm-up and clinical handoff. A pending request can already be in progress. The operator can still boot a VM for maintenance. A local suspension does not disable Google, NetBird or OpenEMR, revoke their SSO cookies or administer another manager. For full offboarding, suspend on each manager first, withdraw proxy and network access, revoke the provider sessions and tokens, disable the clinical account, then remove bindings and retire the isolated machine. Keep the suspension records with private recovery inputs. Never reuse a departed employee's enrolled VM or email with active sessions.

New broker installations create the protected directory. For an existing retained HTTPS pilot follow the [one-time update](../pilot/SETUP.md#install-local-suspension). Directory mode denies access if the suspension directory is missing, linked, writable by the group or unreadable, or if an old approval lacks a Google ID. Unprotected lab brokers do not implement this control.

## Failure and revocation checks

- Each reader has its own service account, systemd credentials, timer and volatile approval file. Refresh runs 15 seconds after each previous run ends. The broker checks the current assignment and rejects approvals aged 45 seconds or more, measured from the start of each read. A handled refresh failure clears that reader's approvals. A blocked or killed process can leave a prior result until expiry. Directory propagation time is additional.
- The [Google attributes](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users) must confirm matching ID and primary email, an unsuspended and unarchived account and both enrollment in and enforcement of two-step verification. These fields cannot prove a fresh MFA prompt, detect browser logout or invalidate an existing SSO cookie. Revoke stale sessions at the proxy and identity provider before reusing an email.
- The launcher rechecks before opening and handing out a grant, on renewal and in the active session monitor roughly every two seconds. A denial or broker outage stops the desktop and can lose unsaved work. Keep the [manual revocation procedure](../launcher/README.md#session-behavior) available. For rollback, block routes, stop the launcher and verify the kiosk is down before reverting both sides.
- Test with two disposable identities. Withdraw each binding separately, remove a test role, suspend a test account and stop each reader beyond expiry. Check active streams, previous grants, direct launcher, wake and reconnect. A Defguard outage must affect only desktops on the combined policy. Google or broker failure must deny all directory-protected desktops. Record elapsed times and confirm restoration requires valid checks again. Keep tokens, account details and raw logs private.
