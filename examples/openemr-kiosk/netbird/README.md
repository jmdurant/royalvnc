# Private NetBird pilot

For the retained network, use the [issuer migration and verification instructions](../pilot/SETUP.md#switch-the-browser-issuer). Run `demo.py check` for the private HTTPS issuer. See [reusing the private reader](../pilot/SETUP.md#reuse-a-private-reader-between-checks) for the long-running pilot. The empty lab checks below use localhost.

This is an isolated Linux lab for the [mobile workspace](../access/README.md#mobile-connectivity). Run it from a private directory on a dedicated test machine. It publishes **only 127.0.0.1:18445**. No staging server, public DNS, Google credentials or clinical data are needed for the network and redirect tests. A phone cannot enroll against this loopback address.

For a new employee site behind [platform Caddy](../pilot/CADDY.md), choose the private listener in the profile before `configure`. Keep the generated `compose.platform.yaml` and `.env` with the controller. Run `python3 -B pilot.py check-platform` after startup to verify the internal login mapping. Leave `platform_ip` unset for the standalone lab.

For the [isolated Lima controller](../pilot/LOCAL-CONTROLLER.md#recover-from-docker-startup-order), use its installer and startup check. That check is scoped to the synthetic profile and must stay separate from a commissioned controller.

## Bring up an empty lab

Use Docker Engine with Compose v2 or newer, OpenSSL, Python 3.11 or newer, and a working /dev/net/tun. The proxy fixture expects the host user to have UID 1000 to read the temporary certificate as the image's unprivileged user. The test peers receive NET_ADMIN inside their own containers. Never mount the host network or point these tests at an existing account.

Start in the netbird directory on Linux. Set `DOD_PROFILE` to the absolute path of your private [deployment profile](../pilot/SETUP.md#configure-a-site). The labels and ports in the examples below describe the baseline. Use a fresh destination and a separate Docker host if another project uses the same Compose name.

```sh
umask 077
mkdir -m 700 "$HOME/dod-netbird-pilot"
cp Caddyfile.in compose.yaml pilot.py check_peers.py proxy_check.py ../pilot/deployment.py "$HOME/dod-netbird-pilot/"
install -m600 "$DOD_PROFILE" "$HOME/dod-netbird-pilot/deployment.json"
cd "$HOME/dod-netbird-pilot"
python3 -B pilot.py configure
docker compose pull
python3 -B pilot.py bootstrap
python3 -B pilot.py baseline
python3 -B pilot.py verify
```

Bootstrap creates a recovery owner, encryption keys, a 30-day lab certificate and a one-day setup token. It switches off setup token creation before returning. Keep the private directory and the matching database volume together and out of Git. After token expiry, use the recovery account through the local dashboard to issue a fresh short-lived personal access token. Replace only the token value in `private/pat.json` using a local editor with owner-only permissions. Never print tokens or paste them into shell commands. Stop the lab with `docker compose stop` and resume with `docker compose start`.

Caddy and management share the edge network namespace so that the embedded identity provider can reach its own HTTPS issuer. The backend listens on loopback. Test peers forward their own localhost traffic to Caddy without terminating TLS. This design is specific to the lab.

### Recover a retained lab token

The [Mac controller lab](../pilot/LOCAL-CONTROLLER.md#maintain-the-lab-token) renews a still-valid token when due before tests. For that lab alone, sign in as the recovery owner through the private loopback dashboard if the token expired or a rotation was interrupted. Inspect the owner's token names, IDs and expiry dates. Treat unexpected owners or tokens as a reason to stop and investigate.

- For a single expired token, create a replacement valid for seven days named `dod-controller-lab-` followed by 16 random lowercase hexadecimal characters. As the Linux lab owner, use an owner-only editor on the VM to replace the token value in `private/pat.json`. Keep the single JSON field `token` and mode 0600.
- After an interruption, first check the installed file using `python3 -B pilot.py verify` on the controller. If deletion of the old token might already have started, keep the working replacement. Reconcile the inventory with the dashboard and any `private/pat.next` file. Never copy a token into a command, remove an unidentified entry or assume the most recent one is installed.
- Verify the working credential, retire only the identified superseded entry, and resolve any staged file privately. From the Mac run `credentials` and `check` again. Require one recognized, valid token and an empty lab. No employee controller token is involved.

## Keep private controller streams connected

The pinned controller runs Caddy 2.11.9 on loopback. The default idle read timer can cut off a quiet bidirectional gRPC request after one minute. The [controller template](Caddyfile.in) uses a 30-minute idle read limit only for POST requests with a gRPC content type on the job, proxy mapping and signal streams. No additional routes are exposed. Browser login, viewer leases, the public-facing TLS service and Directory decision lifetimes are independent. See Caddy's [timeout options](https://caddyserver.com/docs/caddyfile/options#timeouts) and [per-request settings](https://caddyserver.com/docs/caddyfile/directives/timeouts).

For the previous retained version, first verify the clinic is idle and the manager has no pending sign-in. Copy the current `netbird/Caddyfile.in` to **`Caddyfile.streams`** beside the existing controller files, leaving both existing files intact. Copy [stream_policy.py](stream_policy.py) beside `pilot.py`. Run as the controller owner from that directory.

```sh
python3 -B stream_policy.py check
python3 -B stream_policy.py apply
python3 -B proxy_source.py source >/dev/null
```

The installer accepts only the reviewed old and new templates and an exact match to the configured port. It validates the candidate in the running container, preserves the previous template under `private/`, updates the bind-mounted file in place and requests a [Caddy reload](https://caddyserver.com/docs/command-line#signals). Verify Caddy reports successful reload. Check private controller health, live proxy decisions, all signed-out redirects and the manager after old streams drain. Count timeout messages by RPC name only. Do not copy raw request logs. If a route fails to recover, run `python3 -B stream_policy.py rollback` from the same directory and check again. A fresh install already has the new template.

## Verify sign-in and isolation

```sh
python3 -B pilot.py check-device
python3 -Bu check_peers.py
python3 -Bu check_peers.py --proxy
python3 -B pilot.py verify
```

The baseline removes the factory all-to-all policy. It requires manual user approval, restricted peer visibility, disabled peer exposure and expiring logins. Only these two directional TCP rules should exist.

| Source group | Destination group | Allowed port | Live negative check |
| --- | --- | --- | --- |
| DOD mobile | DOD frontend | 443 | 8444 |
| DOD guests | DOD broker | 8445 | 8444 |

The device check requests one short-lived code through the public CLI client, verifies the confirmation form and polls the token endpoint once. Expect `authorization_pending` with no tokens or peers. Leave the code unapproved. It expires within five minutes. The check never displays a code.

The proxy fixture also sends a signed-out same-origin `POST /workspace/wake` with an untrusted identity header. All five probes require the pilot's authorization endpoint, expected callback, identity scopes, state and S256 PKCE. The probe stops at the redirect and keeps its parameters out of the log. The separate [assigned clone test](../TESTING.md#assigned-vm-cold-boot-and-bookmark) checks actual power state.

The TCP check starts four NetBird clients with single-use enrollment keys. It verifies each destination listener locally, then tests the allowed port before and after the blocked connection attempt. The proxy check creates a temporary NetBird reverse proxy bound to the frontend's tunnel address and two services under a reserved test domain. It checks the assigned SSO groups, TLS settings and sign-in redirects from the mobile peer for the workspace root and the desktop's /workspace, /open and / paths. Service authorization uses DOD users and DOD desk 01. See [browser routing](../proxmox/workspace.md#set-up-the-two-netbird-services).

On completion, verify zero peers, setup keys, unrevoked proxy tokens, proxy clusters and services. NetBird retains revoked token records. If interrupted, inspect the pilot dashboard and Docker for leftover test objects before retrying. The harness refuses to enroll peers in an occupied pilot. An HTTP redirect proves the sign-in gate responds. It does not exercise a user session, a live desktop backend, WebSocket traffic or a physical phone.

## Optional Google sign-in

Use a dedicated **internal** [Google Workspace web client](https://docs.netbird.io/selfhosted/identity-providers/managed/google-workspace) in a verified organization project. Do not repurpose the OpenEMR or Defguard client. Leave JavaScript origins empty. The loopback lab requires `https://localhost:18445/oauth2/callback`. The retained deployment also registers the [exact private login callback](../pilot/SETUP.md#register-the-google-clients). The local driver still uses localhost. Keep the browser on the machine where this address reaches the pilot and use an isolated test browser with the verified lab certificate trusted. Do not disable TLS verification.

Store the downloaded OAuth web client JSON as `private/google-web.json` with mode 0600. Run `python3 -B pilot.py google` on the empty pilot after network checks. This validates the file and callback, registers the provider and checks the returned client ID. It refuses to overwrite an existing provider. A matching ID does not prove secret validity. Keep the client in approved private storage and clear temporary downloads after verifying installation.

Run `python3 -B pilot.py check-google` to check the live login page and redirect. The check uses the NetBird dashboard flow, selects the configured Google connector and stops before contacting Google. It checks the HTTPS destination, code response, client ID, exact callback, state and identity scopes. It needs a valid pilot admin token and no copy of the downloaded client secret. This check can run after a user joins. The empty-lab device and peer tests must run before the first user joins.

For a browser on another machine, forward only the test port from the browser machine to the Linux host using an existing trusted SSH connection. For example, use `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18445:127.0.0.1:18445 user@workstation`. Confirm the certificate against the pilot's public `private/tls.crt` over that connection. Open `https://localhost:18445` and select **Google Workspace**. Close the tunnel after testing. Never copy the TLS private key to the browser machine.

On first sign-in, expect **Waiting for Approval**. Before approval, run `python3 -B pilot.py verify` and check that the pending count increased while the peer count stayed at zero. Confirm the new user has no assigned groups. Keep the user pending until the access test is authorized. Sign out of NetBird. An existing Google browser session may let the callback complete without a new two-step challenge.

Test a designated allowed user and a denied user. Verify the Google MFA challenge in a fresh session, pending-user approval, explicit user and peer group assignment, cross-user denial and revocation. Keep the separate [Directory account checks](../access/README.md#install-the-google-check) for enforcing access to an assigned desktop. Successfully signing in does not grant a desktop.

After approving the desk 01 provider, check both accounts from the pilot host. Supply the exact Google primary addresses locally. Keep actual addresses out of Git.

```sh
DOD_PILOT_PROVIDER=provider@example.invalid \
DOD_PILOT_PENDING=pending@example.invalid \
python3 -B pilot.py check-assignment
```

This read-only check runs policy verification, then checks two distinct regular users on the configured Google connector. The active provider must have exactly `DOD users` and `DOD desk 01`. The second user must be pending, blocked and unassigned. The check neither enrolls peers nor opens a desktop. Test service access separately after deployment.

## Check a second tester

**Current pilot, December 21.** Both desk memberships are approved. For a repeat check, set all three variables below to the actual primary addresses in a private shell and run `python3 -B pilot.py check-assignment`. Use `check-pending-tester` only during initial enrollment, before creating the second group.

Keep the first provider on Desk 01 and retain the original blocked account as a negative test. Have the new tester sign in once through the private Google connector. At **Waiting for Approval**, log out of NetBird. Use the current `pilot.py` in the private pilot directory with three distinct primary addresses supplied locally.

```sh
export DOD_PILOT_PROVIDER=provider@example.invalid
export DOD_PILOT_PENDING=pending@example.invalid
export DOD_PILOT_TESTER=tester@example.invalid
python3 -B pilot.py check-pending-tester
```

This read-only check requires exactly the recovery owner, the provider assigned to `DOD users` and `DOD desk 01`, and two blocked Google users without groups. It expects Desk 02 to be absent. Check Google Admin for an active, non-admin tester with two-step verification on and enforced. A returning Google session can skip the challenge, so record fresh MFA separately.

After explicit approval to provision a separate tester, use a dedicated empty `DOD desk 02` group. Give the tester only the user role, `DOD users` and `DOD desk 02`. Leave the original provider and denied account unchanged. With the same three variables set, run `python3 -B pilot.py check-assignment`. Both checks reject crossed or additional memberships, duplicate identities and an unexpected roster. Neither command changes access.

The group check covers NetBird user assignments only. Before publishing a route, bind a distinct guest, hostname, Directory ID and synthetic clinician. The temporary Directory reader handles one assignment per isolated manager. Use a separate manager for a single tester or the multi-assignment reader for a concurrent test. Check that each account is refused at the other's desktop, including wake, stream and renewal. Never grant Desk 01 to the tester to reuse its route.

## Before mobile enrollment

Use a separate deployment with a phone-reachable HTTPS issuer, trusted certificate, dedicated OAuth callback and [native gRPC and relay routing](https://docs.netbird.io/selfhosted/external-reverse-proxy). Reserve the required connectivity ports and check for conflicts with existing TURN services. Keep the dashboard, administration API, broker, guest and desktop listeners private. Test off-VPN denial and follow the [device checklist](../access/README.md#mobile-connectivity). Do not forward the localhost dashboard to the public internet.

## Optional staging host check

From Mac Terminal with Tailscale connected, substitute the Linux user's name and the workstation's Tailscale name.

```sh
tailscale ssh user@workstation 'ssh -tt practice-staging'
```

The staging alias and SSH agent live on Alienware. From an Alienware shell, use `ssh practice-staging` directly. Approve the 1Password request on that machine if prompted. To check an existing shared connection, run `ssh -O check practice-staging` there. A missing control socket means there is no cached connection. Start a normal SSH session to authenticate again. No private key needs to move between machines.
