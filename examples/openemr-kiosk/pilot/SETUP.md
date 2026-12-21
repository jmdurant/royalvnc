# Commission a retained OpenEMR workspace

Use this runbook for the private, synthetic Desk 02 pilot. Start in `examples/openemr-kiosk` on the Mac unless a step names another host. The [daily operator guide](README.md) covers normal start, stop and checks. Keep this page with the installers. When a setting changes, record the matching test in [TESTING.md](../TESTING.md).

**Current boundary, December 21, 2026.** The retained manager, template, guest, VPN peers, Google Directory renewal and four trusted TLS endpoints have been checked. Google accepted the two new demo callback settings. The employee bookmark still returns 503. The live NetBird issuer and Google redirect now use the private login name. The clinic and authenticated proxy routes still need deployment and validation. A fresh Mac install and reboot have yet to be rehearsed. The [earlier full employee test](../TESTING.md#assigned-desktop-with-a-recurring-directory-check) used a different desk and loopback URLs.

## Choose the starting point

| Situation | First action | What to keep |
| --- | --- | --- |
| Mac login, reboot or brief outage | Run `python3 -B pilot/workspace.py check`. Allow time for Tailscale, Lima, the private links and the timer. | All existing peers, VM disks, clients and grants |
| Code or module update | Verify the kit and run current tests below. Install only the changed component. | Original baseline and rollback copy |
| Directory unavailable | Inspect the timer and policy results before considering consent again. | Existing OAuth client and credentials |
| Lost manager or new isolated installation | Follow the one-time steps below with new keys. Keep old resources isolated until recovery is verified. | Unassigned template, verified code and private build inputs |
| Additional employee | Plan a new assignment and network capacity. Do not copy an enrolled machine. | Current desk and its identity |

## Inventory and one-time prerequisites

| Location | Required inputs | Independent check |
| --- | --- | --- |
| Mac | Apple Silicon with working nested virtualization, Lima, Tailscale CLI, OpenSSH, Python 3, a logged-in macOS user. Tested on M4 with Lima 2.2.1. Allow for host, VMA, template, clone and update space. | `limactl list`, `tailscale status`, `df -h "$HOME"` |
| Alienware | Linux, Docker Compose, Tailscale SSH as the pilot owner, Python 3.11+, OpenSSL, private NetBird stack, a locally available Caddy image with the Cloudflare DNS plugin | Check `docker compose ps` from the correct project and `tailscale ip -4`. The Mac must recognize the pinned SSH host. |
| Cloudflare | Active vr2fit.com zone, a dedicated credential with zone read and DNS edit for this zone, private DNS-only A records | Query all four names and match the Alienware VPN IP. Never publish the hypervisor or guest. |
| Google | Workspace admin authorized to read users, active tester with enrolled **and enforced** 2-Step Verification, three separate OAuth web clients | Use the exact primary address, stable Directory ID and assigned NetBird group. The tester has no admin role. |
| Proxmox manager | Debian 13 Arm64, KVM, signed Proxmox VE management and QEMU packages, private bridge, Python, Gunicorn, socat, dnsmasq, SSH, NetBird | `test -c /dev/kvm`, `pveversion`, `qm list`, `ss -lnt` |
| Synthetic clinic and provider app | [Module lab tools](../TESTING.md#repeat-the-module-lab), cached Composer dependencies, stock OpenEMR archive, 15 module inputs and matching provider build | Verify the sealed kit below. Use only an empty synthetic clinic. |

The Mac supervisor expects `/opt/homebrew/bin/limactl`, `/usr/local/bin/tailscale`, `/usr/bin/python3`, the Tailscale host named `james-alienware-aurora-r12` and remote user `james`. Review [workspace.py](workspace.py) when porting. SSH needs both forwarding directions and noninteractive access. Keep the infrastructure link separate from the employee's NetBird authorization. The pilot does not depend on Defguard.

### Preserve the inputs first

```sh
umask 077
export BASE="$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
export DESK="$BASE/desk02"
export KIT="$BASE/kits/2026-12-21"
mkdir -p "$DESK"
sso/module-tests/replay-pilot --check "$KIT"
limactl validate pilot/manager.yaml
```

Obtain the private [baseline kit](../PILOT-PLAN.md#keep-the-harness-between-runs) separately from Git. Keep the signed-off VMA, manifest, generated build profile, web archive, complete module trees including hidden placeholders, source and original driver together. Keep future releases in distinct directories. The verifier checks the pinned inventory and every hash. If the kit is missing, use [template rebuild](../proxmox/README.md#rebuild-the-template-from-scratch) and the [Build Customizer flow](../sso/module-tests/README.md#build-and-stage-the-app) to produce a new versioned baseline. Keep the original checksums intact.

## Register the Google clients

In Google Cloud choose the project, then **Google Auth Platform → Clients → Web application**. Verify the name and client ID against the matching private JSON. Leave JavaScript origins empty. Add the exact URIs below, save, reopen and compare the list. Include the port and preserve case. The original loopback URIs keep the regression harness usable. Do not add a trailing slash, wildcard or a different client's callback.

| Client | Existing project | Authorized redirect URIs |
| --- | --- | --- |
| NetBird local - DesktopOnDemand | `practice-defguard` | `https://localhost:18445/oauth2/callback`<br>`https://login.dod.vr2fit.com:19443/oauth2/callback` |
| DesktopOnDemand OpenEMR pilot | `openemr-463113` | `https://localhost:18449/oauth2/default/workspace-return`<br>`https://clinic.dod.vr2fit.com:19443/oauth2/default/workspace-return` |
| DesktopOnDemand Directory reader | `practice-defguard` | `http://127.0.0.1:18452/directory-return` only |

The shared internal project displays **Practice VPN** on the consent screen. It has distinct clients. In the **reader project**, open **APIs & Services → Library → Admin SDK API → Enable** and verify **Enabled**. The Directory client requests only `https://www.googleapis.com/auth/admin.directory.user.readonly`. This scope permits domain-wide user reads. The pilot looks up the chosen employee and checks the pinned ID. Do not grant write scopes. The browser starts the one-time admin flow at `http://127.0.0.1:18452/directory-start`. Only the return path is registered.

The OpenEMR client's own redirect back to the desktop is a different registration. The current loopback test uses `https://desk02.dod.localhost:18443/workspace/callback`. A new desk origin requires a matching OAuth registration **in OpenEMR**, broker assignment, guest and module checks. Do not put that URL in Google's list. The Google Cloud console settings, issuer configuration and the actual redirect sent by the app must each be checked. A downloaded client file is a point-in-time copy.

### Private material

Use mode 0700 directories and owner-only 0600 files. Keep all credentials, account addresses, application data, downloaded clients and runtime reports outside Git. Store backups encrypted with the service owner. Preserve signing keys only for recovery of the same installation.

| File or location | Owner and purpose |
| --- | --- |
| Mac `$DESK/reader-web.json` | Dedicated Google reader web client for the one-time grant |
| Mac `$BASE/google-web.json` | Clinic Google client, used only by the synthetic clinic |
| Mac `$DESK/manager_hosts` | Independently verified SSH host key with alias `dod-desk02` |
| Alienware `~/dod-netbird-pilot/private/` and Compose data volume | NetBird state, controller key and certificate, private configuration, recovery owner, Google web JSON. Back up both together. |
| Alienware `~/dod-private-edge/private/` | Independent ACME account and certificate storage. Mount the DNS token file read-only. |
| Manager `/etc/dod-workspace/` | Assignment, wake token, Proxmox CA, server TLS files and provider profile. Keep the wake token off the guest. |
| Manager `/etc/dod-access/` | Root-only reader client and refresh token in `google.json`, numeric ID and assignment fingerprint in `access.json` |
| Manager and guest `/root/nb/` | Their own peer identities, state and pinned controller certificate. Never share with another machine. |
| Manager `/run/dod-access/` | Volatile access token (0600) and expiring policy (0640). Exclude from backups along with sessions, browser profiles and `/run/dod-pilot/`. |

## Bring up the controller and trusted HTTPS

1. On Alienware use the [empty NetBird lab procedure](../netbird/README.md#bring-up-an-empty-lab) once. Pin the server version in Compose. The tested version was 0.85.2. Complete the empty-lab policy tests **before** enrolling real peers. Keep the private state and Docker volume. Never re-bootstrap an occupied controller. Keep the control API on loopback 18445.
2. [Register the dedicated Google connector](../netbird/README.md#optional-google-sign-in), verify the primary email and explicitly approve the tester. Require exactly the regular user role, `DOD users` and `DOD desk 02` memberships. Leave the negative control blocked. On an existing installation use [check-assignment](../netbird/README.md#check-a-second-tester) with the three primary addresses set privately. Check the expected peers and services separately.
3. Copy `pilot/{Caddyfile,edge-compose.yaml,dns.py,install-edge}` into a dedicated `~/dod-private-edge/` directory. On Alienware set `DOD_DNS_FILE` to the absolute private DNS token path and `DOD_CADDY_IMAGE` to the reviewed local image reference. The installer pins the resolved image ID. Use the following commands in that directory.

```sh
python3 -B dns.py
# Only on first setup when the check reports missing records
DOD_CREATE_DNS=yes python3 -B dns.py
./install-edge
docker compose --env-file private/edge.env -f edge-compose.yaml ps
```

The check refuses conflicting records. The DNS-only records disclose the private IP. Caddy obtains Let's Encrypt certificates by DNS-01 and binds the private VPN address on port 19443. Verify from the Mac with its default trust store. Never accept a certificate warning.

```sh
for name in workspace login clinic desk02; do
  curl -q --noproxy '*' --max-time 8 -sS -o /dev/null -w "$name %{http_code}\n" \
    "https://$name.dod.vr2fit.com:19443/_pilot/tls"
done
```

Require four 204 responses. A 503 on the home page means the private edge is still offline for employees. The controller and broker use separately pinned private certificates. Check those independently.

## Switch the browser issuer

Do this once on the retained controller after the guest has been commissioned, with VM 2102 stopped and no proxy services configured. A working controller already advertising the demo issuer needs only the verification steps. Keep the NetBird server at the pinned 0.85.2 release for this migration. The procedure depends on that release's embedded Dex schema.

1. Install the private edge first. It requires the controller running on localhost, its trusted leaf in `~/dod-netbird-pilot/private/tls.crt` and the dedicated Docker network. The installer pins a certificate-only copy and reads the Docker subnet. Verify that only the NetBird edge and dashboard are attached. The controller shares the edge network namespace. Re-run the installer after changing the network or renewing its certificate.
2. Place `netbird/{demo.py,connector_redirect.py,pilot.py,compose.yaml}` in the private Alienware pilot directory. Use Python 3.11+ with SQLite deserialize support, Compose and the exact pinned Python and Caddy images. Inspect the issuer and account assignments first. The helper requires the existing Google client and all three expected peers. The two management peers must be online.
3. Run in `~/dod-netbird-pilot` on Alienware. On a fresh host, pull the pinned helper image once. The installer runs it without a network.

```sh
umask 077
chmod 644 connector_redirect.py
docker pull python@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f
python3 -B demo.py check
# One-time switch from the localhost issuer only
python3 -B demo.py apply
python3 -B demo.py retain
python3 -B demo.py check
```

The Google connector has its own stored redirect. [NetBird's update API mapping](https://github.com/netbirdio/netbird/blob/v0.85.2/management/server/identity_provider.go) omits it, and [Dex retains omitted fields](https://github.com/netbirdio/netbird/blob/v0.85.2/idp/dex/connector.go). The pilot tool stops management, backs up configuration and the volume in `private/before-demo-issuer/`, rehearses an exact round trip on a memory copy, then changes only the callback in the existing connector in one SQLite transaction. This is an offline lab migration. Preserve the owner-only backup. Avoid manual SQL edits and never delete and recreate the identity provider. Its ID binds existing staff accounts. Use `python3 -B demo.py restore` during a drained maintenance window to reverse the callback and issuer while retaining peer data. Verify after rollback. Keep the backup even after a successful rollback.

[NetBird derives signaling and relay addresses from exposedAddress](https://github.com/netbirdio/netbird/blob/v0.85.2/combined/cmd/config.go). Keep `server.exposedAddress` at `https://localhost:18445` for these three peers and set only `server.auth.issuer` to `https://login.dod.vr2fit.com:19443/oauth2`. The test guest has no default route. Advertising the browser host for signaling stranded it. The controller's own proxy callback is `https://login.dod.vr2fit.com:19443/api/reverse-proxy/callback`. Google instead returns to `/oauth2/callback`.

`demo.py check` verifies discovery, the live redirect and requested scopes, stopping before Google login. From the Mac require 200 for `/oauth2/.well-known/openid-configuration` and `/oauth2/keys`. Verify that `/api/users`, `/oauth2/auth/local`, `/oauth2/userinfo` and `/oauth2/token` stay closed to employee browsers. `retain` sets `DOD_RESTART=unless-stopped` in the isolated Compose environment and reads back the running restart policies. Existing empty-pilot labs retain the original defaults. Recheck after a real Alienware restart.

## Prepare a replacement manager and one guest

Skip this entire section for a working manager. These are operator steps for an **empty** host. The new YAML is a validated starting template. The original machine was built interactively and subsequently put into plain mode. A fresh rebuild with these files still needs a separate rehearsal.

1. Confirm `limactl list` has no existing `dod-desk02`. Use `limactl start --name=dod-desk02 pilot/manager.yaml`. The file pins the Debian 13 Arm64 image digest, VZ nested virtualization, 4 vCPUs, 5 GiB RAM, a 36 GiB virtual disk, no host mounts, plain mode and ignored automatic port forwards. If the image ages out, verify the replacement against the Debian release before updating the template.
2. Work through the console or `limactl shell --workdir=/tmp dod-desk02`. Give the manager a unique hostname `lima-dod-desk02` resolving to its own non-loopback address. Use a dedicated single-node Proxmox installation. The tested manager used Debian 13.7, the 6.12 cloud Arm64 kernel, signed trixie PVE packages and `pve-manager` 9.3.1. Confirm `/dev/kvm`, storage `local` accepting images, and loopback-only listeners on 85 and 8006. Set `LISTEN_IP="127.0.0.1"` in `/etc/default/pveproxy`. Keep Lima automatic guest forwarding off. Check the Mac has no listeners for those APIs.
3. In a trusted copy of the kiosk directory on the manager, install [the bridge unit](dod-lab-bridge.service) with `sudo install -m644 pilot/dod-lab-bridge.service /etc/systemd/system/`, then `sudo systemctl daemon-reload` and `sudo systemctl enable --now dod-lab-bridge.service`. Require IPv4 forwarding off. The isolated `vmbr91` uses 10.96.91.1/24, one lease at .28, no gateway and a frontend namespace at .51. Expand and isolate the address plan before adding another employee.
4. Transfer the verified VMA and digest to the manager. [Restore template 9200](../proxmox/README.md#restore-the-local-lab-artifact), verify `template: 1`, keep it stopped and [provision a full clone](../proxmox/README.md#provision-a-guest) using node `lima-dod-desk02`, host `localhost`, VMID 2102 and a fresh SSH public key. Run the read-only check first. Use a dedicated, short-lived provisioning token for the one-time `--apply` step. Check guest agent, cloud-init, unique VM UUID and host keys, `dod-2102`, two cores, 2048 MiB, `onboot: 0`. Pin the guest SSH alias `desk02`.
5. Enroll independent NetBird identities for the manager (`DOD broker`), namespace (`DOD frontend`) and guest (`DOD guests`). Use single-use keys and preserve the resulting root-only configurations in `/root/nb/{broker,frontend,guests}.json` on their respective hosts. Install the matching Linux Arm64 NetBird binary in `/usr/local/bin` and the verified controller certificate as `/root/nb/ca.crt`. The SSH supervisor forwards 18445 to the controller and 18449 to the synthetic clinic. The [bridge helper](bridge) restricts clinic access to the guest address. Never bridge the test network to the LAN.
6. Issue separate peer server certificates with the correct tunnel IP in each SAN. Keep the private CA key on the manager. Pin the intended server CA on the clients. [Bind the clone and install the broker and guest](../proxmox/workspace.md#bind-a-clone). Confirm the actual proxy source in a live request before enabling employee traffic. The retained wake token has only `VM.Audit`, `VM.GuestAgent.Audit`, `VM.PowerMgmt` on `/vms/2102` with separated privileges, no scheduled expiry, and no clone rights.
7. Deploy the chosen [provider release](../sso/module-tests/README.md#build-and-stage-the-app) at the generated path. The baseline uses `/staff/` and the synthetic loopback clinic. Install the matching profile and [handoff checks](../sso/README.md#broker-and-guest). Set `DOD_ACCESS=directory` and `DOD_HANDOFF=1` on both hosts. In a trusted checkout, install `access/mode` in `/opt/dod-workspace/access/mode` on the manager and run `sudo access/install guest` on the guest with its manager address, CA and assignment hash present.
8. While drained, run `sudo pilot/install-network` on both enrolled hosts. It enables the required units for boot. Verify the manager key via the local VM console and place the public key under alias `dod-desk02` in `$DESK/manager_hosts`. [Install and load the Mac login agent](README.md#reinstall-the-supervisor). Check the broker loads an empty binding on boot. Check the guest denies access while unapproved.

## Install the Directory reader

Use the [Google web-server grant](https://developers.google.com/identity/protocols/oauth2/web-server) separately from employee login. This is the retained pilot's only reader. The delegated service account and the historical online-only test driver are alternatives. Do not install either over this reader.

On the Mac, with the enrolled manager running and pinned, use a trusted checkout. Set `DOD_LAB_EMAIL` privately to the assigned primary tester address.

```sh
python3 -B pilot/deploy-reader prepare
# Only for the first enrollment with an empty /etc/dod-access
python3 -B pilot/authorize-reader
# Open the printed local URL as the approved Workspace administrator.
# Confirm only the request to see information about domain users.
python3 -B pilot/deploy-reader enable
python3 -B pilot/workspace.py check
```

The wrapper deploys a fixed file list over the pinned SSH connection. The reader refuses to replace credentials, verifies the assignment on both sides, then independently renews and reads the [Directory user](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users/get) before saving. The pilot checks the primary email, ID, active state, enrollment and enforcement. It never stores the admin password or an employee browser session. For code updates use **prepare and enable only**.

On the manager, check `systemctl is-enabled dod-access.timer`, `systemctl is-active dod-access.timer` and `journalctl -b -u dod-access.service --no-pager -n 10`. Expect `Policy check passed for 1 of 1 assignments`. Checks repeat 15 seconds after each run. A cached reader access token is renewed with 90 seconds remaining. Employee decisions expire after 45 seconds and a failed check removes approval immediately. A revoked reader may retain a valid cached access token until it expires or is rejected. Do not rely on grant revocation alone for immediate offboarding.

## Recovery and restart drill

| Observation | Check and recovery |
| --- | --- |
| Redirect mismatch | Compare the URI sent by the app with the correct Google client, including scheme, port and path. Recheck the issuer. Leave the historical localhost registration intact. |
| Consent succeeds, Directory returns 403 | Check Admin SDK API in the reader project and the administrator's Directory privileges. The API was initially disabled in this pilot. |
| Zero of one, missing or expired decision | Check the primary email and ID, suspension, archive state and both 2SV flags. A changed desktop host, VM UUID, proxy, email or peer changes the fingerprint. Recommission the binding explicitly. Do not relax policy. |
| Grant revoked or key rotated | Drain access. Stop the timer and service, remove only their volatile cache and decision, revoke the old grant and quarantine obsolete root-only files. Enroll the replacement in an empty private directory. Verify identity before reopening. |
| SSH key mismatch or manager false | Inspect Lima via the console. Confirm key and machine identity independently. Preserve SSH host keys on the existing manager across cloud-init changes. Never automatically accept an unexpected key. |
| Directory true, clinic binding false | No matching clinic account is active. Verify the provider profile, OAuth callback, user ID and loaded broker binding. The guest should still deny access. |
| TLS false | Compare DNS to the VPN address, check Caddy and ACME, then verify the chain and validity dates. The private_tls check flags less than 48 hours remaining on the controller, lab CA, broker or staged guest certificate. Check the actual guest copy separately. Verify the dates with `openssl x509 -in FILE -noout -dates`. |
| Control down | Verify Tailscale SSH, the two SSH tunnel processes, the controller Compose project and its private data. Recover existing services before considering enrollment. |

With the clinic drained, run `python3 -B pilot/workspace.py stop` and verify `qm status 2102` is stopped. Leave the login agent loaded. Run `limactl stop dod-desk02` and let launchd recover it. Check the **new boot** journal and the timestamp in `$BASE/health.json`. Require a new Directory decision without an admin prompt, the same VM UUID, and the guest still stopped. Check the MAC and peer IDs privately. Run `python3 -B pilot/workspace.py start` to test wake separately, then stop when idle. Preserve the manager disk and kit. Do not snapshot a signed-in machine.

## Employee route acceptance

Treat the steps below as open until recorded in [TESTING.md](../TESTING.md).

- Exercise the trusted issuer with the NetBird SSO routes, including WebSockets. Deny forged identity headers and check the real backend source IP. Never proxy the management API or the clinic's private token exchange to the employee.
- Install [oe-module-workspace-sso](../sso/oe-module-workspace-sso/README.md) on the stock synthetic OpenEMR clinic. Route the [one-time account confirmation POST](../sso/oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction) and normal consent requests. Connect the guest and broker. Require the same Google identity and reject a wrong user before wake.
- Reboot the Mac, sign in to macOS and open the trusted workspace bookmark. Require ordinary browser trust, Google MFA, the assigned dashboard, an audited empty search and a denied privileged read. Repeat after logout, timeout and revocation.
- Record five warm and five cold runs. For warm measurements time authentication completion through the first usable keyboard-driven Flutter action. Report prompts separately. The target is under 30 seconds and has yet to be measured on this route.
- Continue the [employee, security, telehealth and scale checks](../PILOT-PLAN.md#test-in-this-order). Rehearse a rebuild on a separate clean machine before relying on this procedure for recovery.
