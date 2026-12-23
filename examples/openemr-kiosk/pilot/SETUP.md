# Commission a retained OpenEMR workspace

Use this runbook for a private, synthetic pilot. The names, addresses, IDs and ports below illustrate the December 21 installation. Start in `examples/openemr-kiosk` on the Mac unless a step names another host. The [daily operator guide](README.md) covers normal start, stop and checks. Keep this page with the installers. When a setting changes, record the matching test in [TESTING.md](../TESTING.md).

**Current boundary, December 22, 2026.** The [transferred employee site](CONTROLLER-MOVE.md#operating-a-transferred-site) runs on the Mac. [Safari Private](../TESTING.md#december-22-employee-workspace-on-one-mac) passed fresh Google MFA, the OpenEMR module, search and logout on the search-only release with the original six Linux services off. The controller recovered automatically from a VM stop. [Chrome Guest](../TESTING.md#december-21-chrome-on-the-search-only-release) and [cold Chrome login and revocation](../TESTING.md#december-21-cold-chrome-login-and-live-revocation) were tested before the move. A full Mac reboot remains deferred.

## Choose the starting point

| Situation | First action | What to keep |
| --- | --- | --- |
| Mac login, reboot or brief outage | Run `python3 -B pilot/workspace.py check`. Allow time for the disks, Lima, private links and timer. Split installations also need the remote network. | All existing peers, VM disks, clients and grants |
| Code or module update | Verify the kit and run current tests below. Install only the changed component. | Original baseline and rollback copy |
| Directory unavailable | Inspect the timer and policy results before considering consent again. | Existing OAuth client and credentials |
| Lost manager or new isolated installation | Follow the one-time steps below with new keys. Keep old resources isolated until recovery is verified. | Unassigned template, verified code and private build inputs |
| Move the existing single-desktop controller to the Mac | Use the [retained controller transfer](CONTROLLER-MOVE.md) and a dedicated VM. | Existing deployment, peers, user assignments, callbacks, TLS names and original Linux volume |
| Additional employee | Plan a new assignment and network capacity. Do not copy an enrolled machine. | Current desk and its identity |

## Inventory and one-time prerequisites

| Location | Required inputs | Independent check |
| --- | --- | --- |
| Mac | Apple Silicon with working nested virtualization, Lima, OpenSSH, Python 3, a logged-in macOS user. Tested on M4 with Lima 2.2.1. Allow for host, VMA, template, clone and update space. | `limactl list`, `df -h "$HOME"`, verify external disk mount |
| Transferred site | Dedicated controller VM, its pinned SSH key, private binding, certificates and four local host entries | [Check the existing site](CONTROLLER-MOVE.md#operating-a-transferred-site) |
| Remote Linux host (split only) | Linux, Docker Compose, Tailscale SSH as the pilot owner, Python 3.11+, OpenSSL, private NetBird stack, a locally available Caddy image with the Cloudflare DNS plugin | Check `docker compose ps` from the correct project and `tailscale ip -4`. The Mac must recognize the pinned SSH host. |
| Cloudflare | Active domain, scoped zone read and DNS edit for certificate issuance. The original split site used private DNS-only A records. | For split access, compare records with the remote private listener. On the transferred Mac, verify the local mapping. Never publish the hypervisor or guest. |
| Google | Workspace admin authorized to read users, active tester with enrolled **and enforced** 2-Step Verification, three separate OAuth web clients | Use the exact primary address, stable Directory ID and assigned NetBird group. The tester has no admin role. |
| Proxmox manager | Debian 13 Arm64, KVM, signed Proxmox VE management and QEMU packages, private bridge, Python, Gunicorn, socat, dnsmasq, SSH, NetBird | `test -c /dev/kvm`, `pveversion`, `qm list`, `ss -lnt` |
| Synthetic clinic and provider app | [Module lab tools](../TESTING.md#repeat-the-module-lab), cached Composer dependencies, stock OpenEMR archive, 15 module inputs and matching provider build | Verify the sealed kit below. Use only an empty synthetic clinic. |

The Mac supervisor uses `/opt/homebrew/bin/limactl` and `/usr/bin/python3`. The split site also uses `/usr/local/bin/tailscale` and the remote SSH host and login from the [profile](deployment.example.json). The transferred site uses the separate controller binding and pinned Lima SSH. Both modes need noninteractive SSH and forwarding in both directions. NetBird controls employee access. The pilot does not depend on Defguard.

### Recover remote controller access

For the split deployment, an existing tunnel can stay connected while a new SSH session needs verification. One symptom is a failed **Proxy identity** check while the controller and HTTPS checks still pass. Run this from the Mac checkout to check the pinned operator connection. The verification link, if any, appears only in your terminal.

```sh
python3 -B - <<'PY'
from pilot import deployment, workspace
import subprocess
site = deployment.load()
if site.controller_transport != "tailscale":
    raise SystemExit("This check is for the remote controller only")
ssh, host = workspace.Workspace(site).controller_ssh()
subprocess.run([*ssh,host,"true"],check=True)
PY
```

Complete the Tailscale verification if requested. The supervisor retries automatically. Check `python3 -B pilot/workspace.py check` and `python3 -B pilot/workspace.py routes` after its next refresh. If proxy identity remains missing, use the [recovery drill](#recovery-and-restart-drill) to check the proxy and reader. Keep the identity check enabled. The [one-Mac HTTPS rehearsal](LOCAL-CONTROLLER.md#choose-how-to-reach-the-mac) needs no remote controller login.

## Configure a site

Choose a private, owner-controlled copy of the [example profile](deployment.example.json). One profile describes one retained installation with a single isolated VM and one DHCP lease. A second site can use other names, ports, groups and VM IDs without source changes. An additional employee on the same manager still needs a separate assignment and capacity. Never clone a signed-in VM or reuse its keys.

From the kiosk directory on the Mac, create the profile once. The example describes the existing loopback assignment. On a new private HTTPS site choose `"assignment": "https"` before generating any configuration. Keep the existing installation in `loopback` until its coordinated cutover.

```sh
umask 077
export BASE="$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
mkdir -p "$BASE"
if [ ! -e "$BASE/deployment.json" ]; then
    install -m 600 pilot/deployment.example.json "$BASE/deployment.json"
fi
# Review and edit only the private copy.
python3 -B pilot/deployment.py plan
```

| Settings | What changes |
| --- | --- |
| `zone`, `domain`, `workspace`, `login`, `clinic`, `desktop`, `https_port` | Cloudflare zone, service names, Caddy listeners, browser issuer, bookmark, checks and OAuth destinations. The domain must be in the selected zone. Port 443 has no explicit suffix in URLs. |
| `manager`, `vmid`, `template`, `controller`, `ssh_user` | Lima machine, assigned clone, template, controller hostname or Lima name and SSH user. The private folder and the pinned guest SSH alias use the desktop label. |
| `controller_transport` (optional) | Default `tailscale` for a remote controller. Use `lima` for a separate [local controller VM](LOCAL-CONTROLLER.md#prepare-a-separate-controller-operator) with a pinned SSH key. Complete the [commissioning checks](LOCAL-CONTROLLER.md#moving-the-employee-bookmark-later) before moving the bookmark. |
| `platform_ip` (optional) | Omit for direct private HTTPS. For [platform Caddy](CADDY.md) set the separate private listener IPv4 address and `assignment` to `https`. DNS and browser checks target this address. |
| `provider_group`, `tester_group`, `peer_prefix` | Exact NetBird desktop group checks and names of the three enrolled peers. Preserve the distinct infrastructure roles and verify actual user memberships separately. |
| `assignment`, `loopback_domain`, `loopback_port`, `controller_port`, `clinic_port`, `directory_port` | Select the current assignment authority and internal forwards. Keep the controller reachable on loopback even with the private HTTPS browser issuer. The Directory callback stays on 127.0.0.1. |
| `bridge`, `gateway`, `guest_ip`, `frontend_ip` | Private Proxmox bridge, one guest lease, namespace and relay limits. Use three distinct addresses on an unused private /24. |
| `provider_client` | The OpenEMR provider registration ID. Match the actual Build Customizer output. The generated build supplies the package and web base path. |

Use `plan` to review the DNS names, bookmark, three Google client callbacks, optional regression redirects, OpenEMR redirect and expected app URL. Its `provisioning` section lists the Lima name, Proxmox node, guest, template, VM-specific wake permissions path, peer names, bridge and addresses. It makes no external changes. Use `python3 -B pilot/deployment.py plan /path/to/deployment.json` for a candidate copy. The profile contains no email, password, key, token, clinician ID or Google client secret. Supply the tester address separately and pin the real Directory and OpenEMR identities.

Copy that same validated file as `deployment.json` to each private NetBird and edge directory together with [deployment.py](deployment.py). The controller account must own it. On both Linux VM hosts put the file in the trusted staging tree under `pilot/`, owned by root with mode 0600. Extract staged archives with `--no-same-owner`. The deployed manager profile is `/etc/dod-workspace/deployment.json`. The guest reads a root-controlled nonsecret copy beside its launcher. A changed profile on the Mac causes power commands to fail until the manager matches. Never substitute data from a browser request.

### Changing sites or assignments

1. Preserve the old profile, clinic, deployment files, signed-off kit and enrolled keys. Drain logins and stop the assigned session. Preview the new plan. Check for name collisions and retain the old records until rollback has been exercised.
2. Register exact Google callbacks with the right projects and the desktop callback with the OpenEMR confidential client. Verify the controller issuer, DNS, certificates and employee group. No wildcard or automatic callback approval is used.
3. Use Build Customizer with the expected provider URL and client. Verify the released path and app settings with [check-provider](check-provider). Keep the loopback build for regression. Update the broker assignment and guest identity together. A changed asset fingerprint requires a fresh authorization check. Only the paired HTTPS migration can reuse the grant for the same identity, node, VM, tunnel peers and site. Preserve the original Google grant separately.
4. Recommission the drained services with the matching profile. Update scripts reject different deployed profiles, guest identities and live credentials. Reinstall the supervisor, recheck the Directory policy, launch, verify the callback, test revocation and measure a full dashboard login before opening access. Restore the whole matching set to roll back.

### Preserve the inputs first

```sh
umask 077
export BASE="$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
export DESK="$BASE/$(python3 -B -c 'from pilot.deployment import load; print(load().desktop)')"
export KIT="$BASE/kits/2026-12-21"
mkdir -p "$DESK"
sso/module-tests/replay-pilot --check "$KIT"
python3 -B pilot/check-provider "$KIT"
limactl validate pilot/manager.yaml
```

Obtain the private [baseline kit](../PILOT-PLAN.md#keep-the-harness-between-runs) separately from Git. Keep the signed-off VMA, manifest, generated build profile, web archive, complete module trees including hidden placeholders, source and original driver together. Keep future releases in distinct directories. The verifier checks the pinned inventory and every hash. If the kit is missing, use [template rebuild](../proxmox/README.md#rebuild-the-template-from-scratch) and the [Build Customizer flow](../sso/module-tests/README.md#build-and-stage-the-app) to produce a new versioned baseline. Keep the original checksums intact.

## Register the Google clients

Use the values from `plan`. The table records the current installation. In Google Cloud choose the project, then **Google Auth Platform → Clients → Web application**. Verify the name and client ID against the matching private JSON. Leave JavaScript origins empty. Add the exact URIs below, save, reopen and compare the list. Include the port and preserve case. The original loopback URIs keep the regression harness usable. Do not add a trailing slash, wildcard or a different client's callback.

| Client | Existing project | Authorized redirect URIs |
| --- | --- | --- |
| NetBird local - DesktopOnDemand | `practice-defguard` | `https://localhost:18445/oauth2/callback`<br>`https://login.dod.vr2fit.com:19443/oauth2/callback` |
| DesktopOnDemand OpenEMR pilot | `openemr-463113` | `https://localhost:18449/oauth2/default/workspace-return`<br>`https://clinic.dod.vr2fit.com:19443/oauth2/default/workspace-return` |
| DesktopOnDemand Directory reader | `practice-defguard` | `http://127.0.0.1:18452/directory-return` only |

The shared internal project displays **Practice VPN** on the consent screen. It has distinct clients. In the **reader project**, open **APIs & Services → Library → Admin SDK API → Enable** and verify **Enabled**. The Directory client requests only `https://www.googleapis.com/auth/admin.directory.user.readonly`. This scope permits domain-wide user reads. The pilot looks up the chosen employee and checks the pinned ID. Do not grant write scopes. The browser starts the one-time admin flow at `http://127.0.0.1:18452/directory-start`. Only the return path is registered.

The OpenEMR client's own redirect back to the desktop is a different registration. Use `openemr` from the generated plan for HTTPS. For the isolated regression site, read `callback` from `python3 -B pilot/deployment.py loopback`. A new desk origin requires a matching OAuth registration **in OpenEMR**, broker assignment, guest and module checks. Do not put that URL in Google's list. The Google Cloud console settings, issuer configuration and the actual redirect sent by the app must each be checked. A downloaded client file is a point-in-time copy.

### Private material

Use mode 0700 directories and owner-only 0600 files. Keep all credentials, account addresses, application data, downloaded clients and runtime reports outside Git. Store backups encrypted with the service owner. Preserve signing keys only for recovery of the same installation.

| File or location | Owner and purpose |
| --- | --- |
| Mac `$DESK/reader-web.json` | Dedicated Google reader web client for the one-time grant |
| Mac `$BASE/google-web.json` | Clinic Google client, used only by the synthetic clinic |
| Mac `$DESK/manager_hosts` | Independently verified SSH host key with alias matching `provisioning.lima` |
| Active controller `~/dod-netbird-pilot/private/` and Compose data volume | NetBird state, controller key and certificate, private configuration, recovery owner, Google web JSON. Back up both together. |
| Active gateway `~/dod-private-edge/private/` | TLS material. The split service uses a private ACME account and read-only DNS credential. The transferred gateway serves copied certificates without the DNS credential. |
| Manager `/etc/dod-workspace/` | Assignment, wake token, Proxmox CA, server TLS files and provider profile. Keep the wake token off the guest. |
| Manager `/etc/dod-access/` | Root-only reader client and refresh token in `google.json`, numeric ID and assignment fingerprint in `access.json` |
| Manager and guest `/root/nb/` | Their own peer identities, state and pinned controller certificate. Never share with another machine. |
| Manager `/run/dod-access/` | Volatile access token (0600) and expiring policy (0640). Exclude from backups along with sessions, browser profiles and `/run/dod-pilot/`. |

## Bring up the controller and trusted HTTPS

**Original split installation only.** Skip this section on a transferred site. References to Alienware below identify the original remote host. These instructions describe the retained direct gateway. For an existing platform proxy, first follow [the Caddy deployment guide](CADDY.md). Choose the browser listener before creating the controller. For an existing direct installation, [rehearse both Google sign-in paths](CADDY.md#rehearse-employee-sign-in-before-switching-dns) before planning the switch. Both configurations use the inner gateway. Install `edge-compose.yaml` and `install-edge` together. The shared service command rejects malformed DNS credentials before Caddy validation and startup.

1. On Alienware use the [empty NetBird lab procedure](../netbird/README.md#bring-up-an-empty-lab) once. Pin the server version in Compose. The tested version was 0.85.2. Complete the empty-lab policy tests **before** enrolling real peers. Keep the private state and Docker volume. Never re-bootstrap an occupied controller. Keep the control API on loopback 18445.
2. [Register the dedicated Google connector](../netbird/README.md#optional-google-sign-in), verify the primary email and explicitly approve the tester. Require exactly the regular user role, `DOD users` and `DOD desk 02` memberships. Leave the negative control blocked. On an existing installation use [check-assignment](../netbird/README.md#check-a-second-tester) with the three primary addresses set privately. Check the expected peers and services separately.
3. Copy `pilot/{Caddyfile,edge-compose.yaml,clinic_routes.py,deployment.py,dns.py,install-edge,render-routes}` and the private `deployment.json` into a dedicated `~/dod-private-edge/` directory. On Alienware set `DOD_DNS_FILE` to the absolute private DNS token path and `DOD_CADDY_IMAGE` to the reviewed local image reference. The installer pins the resolved image ID. For multiple clinical VMs, coordinate these changes with the [clinic relay and registration steps](EMPLOYEES.md#connect-a-second-clinical-desktop). Use the following commands in that directory.

```sh
python3 -B dns.py
# Only on first setup when the check reports missing records
DOD_CREATE_DNS=yes python3 -B dns.py
./install-edge
docker compose --env-file private/edge.env -f edge-compose.yaml ps
```

The check refuses conflicting records. The DNS-only records disclose the private listener IP. Caddy obtains Let's Encrypt certificates by DNS-01 and binds the private gateway address on `https_port` (19443 on the retained pilot). Verify from the Mac with its default trust store. Never accept a certificate warning.

```sh
python3 -B - <<'PYTHON'
from pilot.deployment import load, ROLES
import subprocess
cfg = load()
for role in ROLES:
    url = cfg.origin(role) + "/_pilot/tls"
    status = subprocess.check_output(["curl", "-q", "--noproxy", "*", "--max-time", "8",
                                     "-sS", "-o", "/dev/null", "-w", "%{http_code}", url], text=True)
    print(role, status)
    if status != "204":
        raise SystemExit(1)
PYTHON
```

Require four 204 responses. A 503 on the home page means the private edge is still offline for employees. The controller and broker use separately pinned private certificates. Check those independently.

## Switch the browser issuer

Do this once on the retained controller after the guest has been commissioned, with the assigned guest stopped and no proxy services configured. A working controller already advertising the demo issuer needs only the verification steps. Keep the NetBird server at the pinned 0.85.2 release for this migration. The procedure depends on that release's embedded Dex schema.

1. Install the private edge first. It requires the controller running on localhost, its trusted leaf in `~/dod-netbird-pilot/private/tls.crt` and the dedicated Docker network. The installer pins a certificate-only copy and reads the Docker subnet. Verify that only the NetBird edge and dashboard are attached. The controller shares the edge network namespace. Re-run the installer after changing the network or renewing its certificate.
2. Place `netbird/{demo.py,connector_redirect.py,pilot.py,compose.yaml,Caddyfile.in}`, `pilot/deployment.py` and the private `deployment.json` in the private Alienware pilot directory. Use Python 3.11+ with SQLite deserialize support, Compose and the exact pinned Python and Caddy images. Inspect the issuer and account assignments first. The helper requires the existing Google client and all three expected peers. The two management peers must be online.
3. Run in `~/dod-netbird-pilot` on Alienware. On a fresh host, pull the pinned helper image once. The installer runs it without a network.

```sh
umask 077
chmod 644 connector_redirect.py
python3 -B pilot.py configure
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

Read `provisioning` in `python3 -B pilot/deployment.py plan` first. The following commands use the configured Lima name. The `node` field is the Linux hostname. Keep the two names distinct.

```sh
LIMA_NAME=$(python3 -B -c 'from pilot.deployment import load; print(load().manager)')
limactl list
```

1. Confirm there is no existing instance with that name. On a new host only, use `limactl start --name="$LIMA_NAME" pilot/manager.yaml`. The file pins the Debian 13 Arm64 image digest, VZ nested virtualization, 4 vCPUs, 8 GiB RAM, a 36 GiB virtual disk, no host mounts, plain mode and ignored automatic port forwards. If the image ages out, verify the replacement against the Debian release before updating the template.
2. Work through the console or `limactl shell --workdir=/tmp "$LIMA_NAME"`. Give the manager the generated `node` hostname resolving to its own non-loopback address. Use a dedicated single-node Proxmox installation. The tested manager used Debian 13.7, the 6.12 cloud Arm64 kernel, signed trixie PVE packages and `pve-manager` 9.3.1. Confirm `/dev/kvm`, storage `local` accepting images, and loopback-only listeners on 85 and 8006. Set `LISTEN_IP="127.0.0.1"` in `/etc/default/pveproxy`. Keep Lima automatic guest forwarding off. Check the Mac has no listeners for those APIs.
3. In a trusted copy of the kiosk directory on the manager, render [the bridge unit](dod-lab-bridge.service.in) from the root-owned profile with `sudo python3 -B pilot/deployment.py bridge pilot/deployment.json | sudo tee /etc/systemd/system/dod-lab-bridge.service >/dev/null` on the empty manager, then `sudo systemctl daemon-reload` and `sudo systemctl enable --now dod-lab-bridge.service`. Require IPv4 forwarding off. Confirm the generated `bridge`, `subnet`, manager bridge address `gateway`, single lease `guest_ip` and namespace `frontend_ip`. Do not advertise a default route. Expand and isolate the address plan before adding another employee.
4. Transfer the verified VMA and digest to the manager. [Restore the configured template](../proxmox/README.md#restore-the-local-lab-artifact), verify `template: 1`, keep it stopped and [provision a full clone](../proxmox/README.md#provision-a-guest) using the generated `node`, host `localhost`, `vmid` and a fresh SSH public key. Run the read-only check first. Use a dedicated, short-lived provisioning token for the one-time `--apply` step. Check guest agent, cloud-init, unique VM UUID and host keys, `guest_hostname`, two cores, 2048 MiB, `onboot: 0`. Pin the guest SSH alias from `guest_ssh_alias`.
5. Enroll independent NetBird identities for the manager (`DOD broker`), namespace (`DOD frontend`) and guest (`DOD guests`). Use single-use keys and preserve the resulting root-only configurations in `/root/nb/{broker,frontend,guests}.json` on their respective hosts. Install the matching Linux Arm64 NetBird binary in `/usr/local/bin` and the verified controller certificate as `/root/nb/ca.crt`. Use the generated `peer_names` for the three peers. The SSH supervisor forwards `controller_port` to the controller and `clinic_port` to the synthetic clinic. The [bridge helper](bridge) restricts clinic access to the guest address. Never bridge the test network to the LAN.
6. Before creating an assignment with a custom port, run `sudo pilot/install-profile` on both hosts from the trusted kiosk tree. This checks each hostname against the profile. The broker installer grants its service group read access to the manager profile. Run the bind and installation commands from the same staged tree, including the profile loader. Issue separate peer server certificates with the correct tunnel IP in each SAN. Keep the private CA key on the manager. Pin the intended server CA on the clients. [Bind the clone and install the broker and guest](../proxmox/workspace.md#bind-a-clone). Confirm the actual proxy source in a live request before enabling employee traffic. The retained wake token has only `VM.Audit`, `VM.GuestAgent.Audit`, `VM.PowerMgmt` on the generated `wake_acl` path with separated privileges, no scheduled expiry, and no clone rights.
7. Deploy the chosen [provider release](../sso/module-tests/README.md#build-and-stage-the-app) at the generated path. The baseline uses `/staff/` and the synthetic loopback clinic. Install the matching profile and [handoff checks](../sso/README.md#broker-and-guest). Set `DOD_ACCESS=directory` and `DOD_HANDOFF=1` on both hosts. In a trusted checkout, install `access/mode` in `/opt/dod-workspace/access/mode` on the manager and run `sudo access/install guest` on the guest with its manager address, CA and assignment hash present.
8. While drained, run `sudo pilot/install-network` on both enrolled hosts. It enables the required units for boot. Verify the manager key via the local VM console and place the public key under alias matching `provisioning.lima` in `$DESK/manager_hosts`. [Install and load the Mac login agent](README.md#reinstall-the-supervisor). Check the broker loads an empty binding on boot. Check the guest denies access while unapproved.

## Build a separate HTTPS provider release

Use a trusted app checkout with the single-use desktop handoff and the committed `ci/profiles/desktop_on_demand_provider_web.json` profile. Set `APP_REPO` to that checkout. The December 21 candidate used app commit `5ef22a9464183d2ab95120189b97b98c3eab35f7`, Flutter 3.50.3 and Dart 3.14.3. Make the matching Flutter and Dart binaries available on PATH, with the Customizer dependencies cached. Use Python 3.13 for the archive reader.

```sh
umask 077
mkdir -p "$BASE/candidates"
CANDIDATE="$BASE/candidates/https-$(date +%Y%m%d-%H%M%S)"
uv run --no-project --python 3.13 python -B pilot/build-provider "$APP_REPO" "$CANDIDATE"
python3 -B pilot/check-provider "$CANDIDATE" --profile "$CANDIDATE/deployment.json"
(cd "$CANDIDATE" && shasum -a 256 -c SHA256SUMS)
```

For a different site, append `--profile /private/path/deployment.json` to the build command. The [builder](build-provider) exports committed source into a new directory and writes the deployment settings only inside that copy. It invokes the app's `tool/build_release.dart` with the saved Build Customizer profile, web target and strict TLS. The Customizer generates the Flutter command, including the base path. The app package, mount and branding come from the profile. The candidate uses the site's HTTPS clinic URL and provider client ID even while the original VM runs the loopback release. OpenEMR's existing module supports the default site. Keep the OAuth paths on that site.

The wrapper stages the output through [stage-provider-web](../stage-provider-web) with the handoff enabled and checks the package, browser settings, client ID, empty secret, release mount, compiled Wasm and JavaScript. The output includes the exact candidate settings, Git revision, saved profile, private build log and a separate `web.tgz`. Keep the live profile, VM and original kit untouched during this step. A successful build alone does not switch any traffic. Never serve the build workspace or its logs.

### Build and test the search-only provider

For the synthetic clinic, the only required resource is `user/Patient.read`. The builder narrows the **exported** provider manifest and regenerates the Dart scope contract before running the same Build Customizer profile. The main provider checkout, patient profile and saved releases stay intact. The generator requires `offline_access` in the source manifest. The registration and authorization paths remove it. The remaining selectors are `openid`, `api:oemr`, `api:port` and `api:fhir`. The private clinic accepts only a fixed empty test query and an admin capability check. A general Patient read permission alone would allow more than the test query.

```sh
export DOD_SEARCH_CANDIDATE="$BASE/candidates/search-$(date +%Y%m%d-%H%M%S)"
uv run --no-project --python 3.13 python -B pilot/build-provider "$APP_REPO" "$DOD_SEARCH_CANDIDATE" --search-only
(cd "$DOD_SEARCH_CANDIDATE" && shasum -a 256 -c SHA256SUMS)
sso/module-tests/replay-pilot --search-only "$KIT"
```

Use the [browser comparison](#measure-the-provider-startup) with `CANDIDATE="$DOD_SEARCH_CANDIDATE"`. Verify the live grant separately after deployment. Never mix a reduced Flutter build and a broader registered client or broker profile. The one-time HTTPS migration checks the candidate manifest against the clinic scopes and the manager checks its installed profile. Legacy releases have a four-file inventory. New releases include the provider manifest as the fifth file.

### Switch a commissioned pilot to search only

Use a quiet period on the dedicated synthetic pilot. Keep the original signed-in browser closed. The two inputs are private directories containing the original HTTPS build (`FULL`) and the reduced build (`DOD_SEARCH_CANDIDATE`). Keep **both** directories for rollback. Use the same committed app revision, build profile, compiler and site configuration for both. Confirm each release's origin and checksums. The comparison covers the actual compiled JS and Wasm and the installed guest file inventory. It permits only the two compiled files, Flutter bootstrap and build identifier to change.

With the retained clinic and both Mac login agents running, place MariaDB, PHP and PHP CGI on PATH. The guard requires a running, empty guest, an active assigned Directory decision, no pending sign-ins or active grants and 310 seconds since the most recent sign-in or broker restart. A busy guest or mismatched scope list stops the update.

```sh
python3 -B pilot/workspace.py start
python3 -B pilot/observe.py
python3 -B pilot/deploy-search check "$FULL" "$DOD_SEARCH_CANDIDATE"
python3 -B pilot/deploy-search apply "$FULL" "$DOD_SEARCH_CANDIDATE"
python3 -B pilot/workspace.py check
python3 -B pilot/observe.py
# Once the post-restart idle interval has elapsed
python3 -B pilot/deploy-search check-restore "$FULL" "$DOD_SEARCH_CANDIDATE"
python3 -B pilot/check-session --timing
```

The manager and guest hold the existing maintenance locks. The update briefly unloads the clinic login agent, switches the client with stock OpenEMR's `ClientRepository::saveScopes` and revokes previous grants. It verifies the registered scopes, stages the app, restarts the broker with the matching provider profile and reloads the clinic agent. It preserves the site, callback, client ID, client secret, account binding, consent requirements and VM. Run the [employee acceptance test](#employee-route-acceptance) after deployment.

**Rollback.** `check-restore` validates the reverse change and stages a private copy without publishing it. Only if reverting is necessary, use `restore` with the same arguments in the same order. It restores the saved full client privileges, broker profile and previous web release. Revoked tokens stay revoked. The current adapter supports either profile. Repeat the health and login checks after rollback.

**Recovery after interruption.** A three-host deployment can lose contact during the final commit. If its status is uncertain, keep employee routes closed. Compare the Mac `$BASE/clinic/scopes` with the enabled client's scope list and the manager's installed and systemd-loaded `oauth-client-profiles.json` after excluding offline access. Verify the guest against the appropriate web archive. The printed ticket identifies the Mac `$BASE/before-provider-<ticket>`, manager `/root/dod-previous-<ticket>` and guest `/srv/dod-previous-<ticket>` backups for steps that reached installation. Preserve `$BASE/clinic/previous-provider-scopes` as the original limit for rollback. Check that the clinic agent is loaded, both runtime maintenance holds have cleared and all health checks pass before accepting a sign-in.

## Prepare and check the retained clinic

Use the verified kit, cached dependencies, PHP and MariaDB tools in the [module lab prerequisites](../TESTING.md#repeat-the-module-lab). Set `DOD_LAB_EMAIL` privately to the approved synthetic user's primary address. On the Mac run the first command only for an empty installation.

```sh
# Set APP_REPO to the local app-flutter-openemr Git checkout.
export DOD_PROVIDER_REPO="$(cd "$APP_REPO" && pwd -P)"
sso/module-tests/replay-pilot --prepare-clinic "$KIT"
pilot/check-clinic
```

The installer creates `$BASE/clinic` once with a socket-only database, stock OpenEMR, the workspace SSO module and one confidential client for the configured HTTPS callback. It refuses to overwrite any existing clinic. The offline check starts only this database, validates registration and scope, matches the synthetic clinician's UUID and email and stops the database. It does not authorize a session. A successful check still requires browser and broker routing, matching assignment and independent live Google verification. Do not rerun setup to fix a mismatch. Keep the original database for review.

### Install Provider Sync and Credentialing

The retained Flutter build uses the [provider module in app-flutter-openemr](https://github.com/jmdurant/app-flutter-openemr/tree/5ef22a9464183d2ab95120189b97b98c3eab35f7/oe-module-provider-sync). Use an absolute path for `DOD_PROVIDER_REPO` and a clone containing that commit. The installer reads the reviewed Git tree and compares every provider file in the kit with that tree. It ignores the checkout's current branch and local edits. To change the pin, review the module, rebuild the kit and repeat the disposable test before commissioning. Leave the original kit untouched.

The baseline kit contains the module's routes, classes and templates. Without the repository variable the old replay exercises routes only. The module can be active while its database setup is missing. For a credentialing pilot, first rehearse with the same `DOD_PROVIDER_REPO` and `DOD_SEARCH_CANDIDATE` you will use on the Mac.

```sh
sso/module-tests/replay-pilot --search-only "$KIT"
```

The lab adds the module's SQL, listener and CLI migration. It checks for all 12 base tables after the OpenEMR console install. If the console skipped all 12, it invokes OpenEMR's SQL upgrade service with the explicit module SQL path. A partial set stops the run. The module listener and `scripts/install-provider-provisioning.php` perform the remaining setup, including registration of the onboarding read permission. The checks require 18 tables, nine default payers, empty operational tables and no grants of that permission.

For an **existing empty HTTPS pilot**, keep the local clinic and manager available, with all desktops stopped. Run from the kiosk directory with PHP, MariaDB and `mariadb-dump` on PATH. The first command verifies a complete installation or previews the upgrade from the original active, uninstalled state. If it prints a digest, review the changes and set `REVIEW` to that value before applying.

```sh
python3 -B -m pilot.provider_setup --repo "$DOD_PROVIDER_REPO"
python3 -B -m pilot.provider_setup --repo "$DOD_PROVIDER_REPO" --apply "$REVIEW"
python3 -B -m pilot.provider_setup --repo "$DOD_PROVIDER_REPO"
```

Before changing the retained schema, the installer creates a private compressed database dump and checksum in `$BASE/checkpoints`. Protect them like credentials. MariaDB schema changes can commit separately. If setup is interrupted, keep desktops stopped, inspect the installed files and database against the checkpoint, and recover on a separate copy before retrying. Never reseed or automatically downgrade a partially migrated database.

The optional [administrator check](EMPLOYEES.md#verify-a-separate-pilot-administrator) exercises the installed queue. The pilot does not start verification workers, contact external credential sources, create mail jobs or publish a dashboard.

## Connect the retained clinic

Complete the Directory reader step below before serving a retained clinic. The application, credentials and synthetic data stay in the private Mac application directory. Keep the controller's independent Caddy project in `~/dod-private-edge`. The clinic uses its private `private/links/` directory. The service detects an active socket and refuses to replace it. SSH carries the request between Unix sockets. There is no Mac clinic TCP listener for PHP or MariaDB.

1. Verify the private clinic Google client, its project and both callback registrations in Google Cloud. Place its downloaded web JSON in `$BASE/google-web.json` with mode 0600. A prior download may only list the original loopback callback. Test the live registration independently. Install the updated manager helper with `python3 -B pilot/deploy-reader prepare` and check the existing reader with `python3 -B pilot/deploy-reader enable`. Do not re-enroll a healthy reader.
2. With the clinic service stopped, put the installed MariaDB server, PHP and PHP CGI directories on PATH. Run `pilot/check-clinic` followed by `python3 -B pilot/clinic.py configure` once. The second command requires the empty synthetic database, clinician UUID and email, a matching profile and a fresh Directory decision for the assigned employee. It preserves the former synthetic audience in `$BASE/clinic/initial-audience`, configures the dedicated client's ID in this isolated clinic and passes its secret only to the OAuth CGI process. It never edits OpenEMR core. The site has no ordinary browser login route. Existing shared installations must keep their own Google settings.
3. For repeat checks run `python3 -B pilot/clinic.py rehearse` with the clinic stopped. This exercises the deployed module, a synthetic Google interaction-required response, one confirmation and refusal of a repeat. It stops before any Google login. The clinic service holds an exclusive database lock. Routine operation uses the service health check instead.
4. Reinstall the edge using the profile and commands above. Verify the public DNS names resolve to the VPN address. Reinstall both Mac login agents from the kiosk checkout. On first setup use the following commands.

```sh
export DOD_AGENT_PYTHON=/Library/Developer/CommandLineTools/usr/bin/python3
"$DOD_AGENT_PYTHON" -B pilot/workspace.py install
"$DOD_AGENT_PYTHON" -B pilot/workspace.py install-clinic
for name in com.desktopondemand.openemr com.desktopondemand.openemr.clinic; do
    launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$name.plist"
done
python3 -B pilot/workspace.py check
```

Use a local Python 3.9+ binary for both agents. The default is the separate Apple Command Line Tools installation. Set `DOD_AGENT_PYTHON` during both installs to choose a different local interpreter. The macOS `/usr/bin/python3` selector can point at a removable Xcode volume. The installer rejects that selector, a shim launching a different executable, or an interpreter, MariaDB or PHP binary on a different volume from Application Support. Check the paths after moving Homebrew or changing toolchains.

For a running agent use `launchctl kickstart -k "gui/$(id -u)/$name"` after updating scripts. To reload changed plists, first drain the clinic and stop the assigned VM. Confirm zero active grants via `pilot/observe.py`. Back up the installed scripts and plists privately. Use `launchctl bootout "gui/$(id -u)/$name"` for the clinic, wait for `$BASE/clinic/db.pid` and `$BASE/clinic/mysql.sock` to disappear, then unload the workspace job. Bootstrap both plists in the order above. Verify each loaded program with `launchctl print "gui/$(id -u)/$name"`. Stop only the clinic agent for offline checks. Confirm its database stopped before repeating an offline command. The previous supervisor and edge files can be restored from the private pre-clinic backups.

The socket-only MariaDB child sets `UMASK=0600` and `UMASK_DIR=0700` so an unexpected shutdown leaves a private PID file the supervisor can validate. The database directory, its parent and the clinic remain private. Never remove a live database's PID file or socket. Run `"$DOD_AGENT_PYTHON" -B tests/clinic-restart.py` with the installed MariaDB utilities on PATH to exercise recovery in a fresh temporary directory. The test stops only the database it creates.

The `clinic_service` check follows the private TLS connection through Caddy to the Mac service and compares deployment fingerprints. The employee route admits only the module's authorization, callback, confirmation and stock consent paths. The token, synthetic read and service probes require a connection from and to the controller's loopback address. The broker must enable `DOD_CLINIC_RECEIPTS=1` under its private systemd runtime directory. It writes a one-use hash of each sign-in request. The clinic checks the exact request against the broker over SSH and rechecks the live Directory decision for this assignment. During migration, a loopback assignment or missing clinical binding still denies sign-in. Only a full browser exercise proves the account, PKCE, consent, desktop and application work together.

### Refresh the Mac dashboard and agents

From the kiosk checkout run `python3 -B pilot/install-employees --check` and `python3 -B pilot/update-agents` first. Review changes. With the assigned guests asleep, no current sign-ins and the prewarm timer paused, install matching manager tools using `python3 -B pilot/install-employees`. Verify the manager report and allow any unrelated maintenance or roster change to finish. Run `python3 -B pilot/update-agents --apply` only after the holds are gone. Keep the printed backups private.

The updater checks for active holds using the pinned manager session, including on an older installation without an aggregate hold count. A single-desktop clinic checks its assigned identity at startup. A hold prevents that check, including when rolling back a code change. Never overlap these operations or remove an unrelated hold. If an earlier updater already restarted the clinic during maintenance, first verify the original operation has finished and release only its own hold through that operation. Allow launchd to retry. Confirm which files are installed, check both agents, the 19 service checks, the five signed-out routes and the [operator dashboard](README.md#operator-dashboard). Confirm the assignment is eligible again before testing the bookmark.

### Update the launcher

With the private [peer timer](#renew-private-peer-certificates) installed, start the retained VM and allow 310 seconds after the last sign-in or broker restart. Confirm no employee is connected. From the kiosk checkout run the following.

```sh
python3 -B pilot/deploy-launcher
python3 -B pilot/workspace.py check
```

The installer uses the assigned guest and existing maintenance locks. It compares both pages with the checkout and restarts each changed service. Use `python3 -B pilot/deploy-launcher --guest-code` to also update the guest's `launcher.py` and `capture.py` before measuring startup or testing hang-up. Keep the per-host `/root/dod-launcher-*/` backups. If only the guest updated, verify both hosts and retry from the same checkout while idle. Verify the checksums against `shasum -a 256 launcher/{launch.html,launcher.py,capture.py}` before reopening the bookmark.

An explicit handoff failure or refused desktop binding removes the viewer and requests termination of that invocation. Check that **Try again** becomes available and no sign-in is submitted without a click. A slow handoff should continue to show progress. The launcher keeps local browser timing marks named `workspace-open`, `workspace-bound` and `workspace-grant-observed`. They contain no identity or credentials. The last mark is the first poll reporting delivery. Record dashboard usability separately.

The startup page shows the current stage and elapsed time. On the first visit, a missing broker grant leads to the normal module authorization route. On return from the callback it checks approval before waking the VM and again after the guest is ready. An expired approval shows **Sign-in needs another try**. No automatic second Google authorization or desktop start should follow that screen. An unavailable approval service must not trigger new consent. Leaving the page cancels pending browser requests. A power request that already reached Proxmox can still complete. The independent idle and lease limits remain in effect.

### Check session cleanup

The retained empty-clinic adapter checks the local OpenEMR assignment at health checks, browser verification, both sides of token issuance and reads, and each active grant sweep. The commissioned staff ID, UUID, email, active and authorized state, sole Clinicians role, module, empty patient table, confidential client, exact scope string and callback must still agree. The read-only query uses the existing private MariaDB socket. An unreadable or changed registration denies access even with an eligible Google account. On an idle pilot, save the previous installed scripts and clinic plist privately, install the clinic agent from this checkout and reload only that agent. Confirm `clinic_service` is healthy before a login.

The retained clinic is for one synthetic clinician and one dedicated confidential client. Keep the client exclusive to that assignment. Cleanup revokes the entire user/client pair using stock OpenEMR. Never share this registration with another desktop, a mobile app or an ordinary provider login. The implementation does not support multiple simultaneous grants for one pair.

When updating a commissioned pair, drain employee access and preserve the previous broker, manager and Mac agent scripts. Update both ends together. Run `python3 -B pilot/deploy-reader prepare` and `python3 -B pilot/deploy-reader enable` on the Mac. Restart `dod-workspace` on the idle manager to load the new broker. Reinstall both Mac agents as above and reload the clinic agent. For a stuck launchd restart, unload and bootstrap just the clinic plist. Retain the original database, desktop assignment and reader grant. Verify all health checks before reopening access.

The private broker adds a SHA-256 digest of the bound systemd invocation to the token request. Only the loopback token route accepts it. The clinic independently checks the assignment, Google Directory decision, pinned guest, active invocation, controller and 30-second renewable lease before and after issuance and each permitted read. The idle check is due every four seconds while a token exists. Scheduling, ongoing requests and SSH timeouts can add delay. Directory decisions can be cached for up to 45 seconds. Measure offboarding latency separately.

When a lease ends, a check fails or the grant expires, the clinic drops the cached bearer before revoking the dedicated OpenEMR access and refresh tokens. A failed cleanup blocks new grants and fails the clinic health probe until cleanup succeeds. Startup also clears orphaned tokens before accepting traffic. The original kit keeps the client ID in `assigned-desktop`. Later fixtures can also include it in `fixture.json`. The assigned client, registered callback and synthetic UUID must agree.

Run from the kiosk checkout with an idle, enrolled HTTPS assignment. Allow more than 310 seconds after broker startup or any pending sign-in. The drill uses the installed launcher and existing Directory assignment. It cannot complete a Google login or request a clinical token.

```sh
python3 -B pilot/workspace.py start
python3 -B pilot/check-session
python3 -B pilot/check-session --expire
python3 -B pilot/check-session --revoke
python3 -B pilot/check-session --lose-approval
python3 -B pilot/check-session --guard-drill
python3 -B pilot/check-session --idle-check
python3 -B pilot/workspace.py check
```

`--idle-check` only verifies that the running VM has no active kiosk, temporary browser or capture directory, or controller grant. Run it after closing the employee desktop. Check both token counts separately with `pilot/observe.py`. The other drills start an isolated kiosk on the dedicated, unoccupied test assignment. No Google account, membership or clinical record is changed.

`--guard-drill` schedules a six-second transient timer inside the guest for the test kiosk it just created. The original controller lease must have more than sixteen seconds remaining. The drill checks cleanup before that lease could expire and tests that the old session is denied. It uses no clinical grant. The [optional employee trial timer](#time-a-fresh-employee-login) uses the same stop procedure after a real grant.

- `--revoke` creates the guest's local offboarding marker exclusively and verifies the session ends before the existing lease could expire. Only its own unchanged marker is removed on success. If interrupted, keep the guest blocked until an operator confirms the marker belongs to this test, verifies the profile and tokens are gone and checks eligibility again.
- `--lose-approval` requires a single fresh assigned decision. It discards that volatile cache while leaving the normal Directory timer running. It checks the guest no longer has permission and waits for automatic profile destruction, then requests a new check from Google. It never restores cached authorization. Verify `dod-access.timer`, `directory` and `clinic_binding` if interrupted. This measures behavior once approval is unavailable. Actual Directory suspension and propagation remain a separate test.

Expect a live Chromium profile, the configured Selkies restrictions on the running process, acceptance of the bound session and refusal of a different session. The first drill stops its own invocation, checks profile and controller removal and verifies that the former session is denied. The second watches the original guest monotonic lease deadline without renewing it. It checks that the watchdog clears the profile, media runtime and controller after expiry and within 12 seconds of that deadline. The reported delay includes observation overhead. A failed connection before teardown leaves the normal lease watchdog in charge. Test user-visible clipboard and transfer behavior separately with the employee browser.

Use `sso/module-tests/replay-pilot --current "$KIT"` for the complementary disposable OpenEMR test. It exchanges a synthetic grant, reads an empty search, simulates desktop loss, verifies the native token records and retries the identical bearer against unmodified OpenEMR. This test replaces Google and SSH. Keep the full employee login in the acceptance plan.

For the [two-clinician replay](../sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) use the five-scope build with the same pinned kit. Run it before changing an employee assignment. Never disable a real user to exercise the lab.

### Measure the provider startup

Use the [session drill](#check-session-cleanup) with `python3 -B pilot/check-session --timing`. This starts a fresh kiosk on the running guest. The launcher records elapsed milliseconds in its private runtime directory. The timer starts when the launcher makes the handoff available and ends on receipt of the first eligible Flutter request, even when the broker is still waiting for a login. Chromium can start loading before the timer begins. No employee or grant is required. The drill times out if the file never appears. Include failed runs in the record.

For a separate Mac browser comparison, verify the Customizer release and archive before running the same app in fresh Chrome profiles. Set `CANDIDATE` to the selected build, `KIT` to the sealed input kit, `CHROME_BIN` to the Chrome executable and `NODE_PATH` to a directory containing Puppeteer Core. Use free local ports 8765 and 8766.

```sh
python3 -B pilot/check-provider "$CANDIDATE"
(cd "$CANDIDATE" && shasum -a 256 -c SHA256SUMS)
mount="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["webBasePath"])' "$CANDIDATE/desktop_on_demand_provider_web.json")"
manifest="$CANDIDATE/oauth-client-profiles.json"
if [ ! -f "$manifest" ]; then manifest="$KIT/oauth-client-profiles.json"; fi
node tests/desktop-login.cjs "$CANDIDATE/web$mount" "$manifest" "$CANDIDATE/deployment.json" 5
```

The harness blocks external requests and uses a local synthetic token. It measures navigation through the local response, checks one denied launch, then alternates the order of skwasm and CanvasKit across five trials. Neither timer measures authentication through the first usable dashboard action. Keep those employee measurements separate.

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

If access disappears, compare the UTC timestamps from `journalctl --utc -u dod-access.service --since '1 hour ago'` on the manager with **Recent proxy checks** on the Mac. A Directory failure and a missing proxy identity are independent reasons for denial. The journal labels failures at `check`, `freshness` or `publish`. The `reason` is a fixed category, such as `timeout`, `dns`, `tls`, `http-denied` or `http-rate-limit`. The HTTP labels cover Directory lookups. A failed reader token exchange may report `invalid-data`. Successful checks with zero approvals require an assignment and account review. Avoid copying credentials, full requests, responses or exception text into a report.

For an isolated diagnostics update, compare the installed reader files against the known baseline and save a root-only copy of `/opt/dod-workspace/access/refresh.py` on the manager. With the assigned VM stopped, install the reviewed file atomically as root with mode 0644. Leave credentials, assignments, timers and broker files in place. Run `sudo systemctl start dod-access.service`, check the next timer run and confirm both `directory` and `clinic_binding` with `workspace.py check`. If the update fails, restore the saved code, rerun the check and investigate any continuing denial. Never restore an earlier eligibility decision.

## Install local suspension

New broker installations include the [employee suspension tool](../access/README.md#suspend-an-assigned-employee). For a retained HTTPS manager still using the previous policy, stop the idle guest and allow 310 seconds after sign-in or broker startup. Run `python3 -B pilot/install-suspension` from the Mac checkout once. The installer checks the pinned manager, existing assignment, stopped VM, approved Directory and proxy state, broker receipt and original policy hash. It preserves the old policy under `/root/before-suspension-*`, installs the new files under the maintenance lock, restarts the broker and verifies the decision as the broker user. It refuses an already installed suspension directory. Never overwrite populated suspension records or roll back to code that ignores them.

Run `python3 -B pilot/workspace.py check` and `python3 -B pilot/workspace.py routes`. Confirm the assigned VM is still asleep and use the operator's status command on the manager. An intentionally suspended employee will fail the Directory and clinic binding checks even if the reader is healthy. Keep the protected directory in private backups, including when empty.

## Switch the idle pair to HTTPS

Skip this one-time migration for a commissioned HTTPS pair. Keep employee routes closed. Verify the [candidate](#build-a-separate-https-provider-release), [clinic](#connect-the-retained-clinic), [issuer](#switch-the-browser-issuer), [reader](#install-the-directory-reader) and both login agents. The only permitted profile change is `assignment` from `loopback` to `https`. A different site, VM, account or peer set requires a new assignment.

On the Mac, select the reviewed candidate directory. Wait for the guest tunnel after startup. Require no viewer, browser login, pending grant or maintenance operation.

```sh
python3 -B pilot/workspace.py start
python3 -B pilot/cutover.py check "$CANDIDATE"
# Apply only after manager and guest checks pass
python3 -B pilot/cutover.py apply "$CANDIDATE"
```

The [installer](cutover.py) verifies checksums, identity, assignment, OAuth settings, Directory approval and clinic connectivity before updating the pair. It installs the provider build and clinic forwarding, enables one-use broker receipts, checks the new Directory decision, switches the Mac profile and reloads both agents. An interrupted installation can leave partial changes. Inspect each host before any retry.

Use pinned SSH to stage the new Mac `$BASE/deployment.json` privately on the controller. In **both** `~/dod-netbird-pilot` and `~/dod-private-edge`, compare the existing file with the saved Mac loopback profile. Save the matching old file once as `private/before-https.json`. Install the new file by rename with mode 0600. Check both copies match the active Mac file byte for byte. Run `./install-edge` with the DNS settings above and employee routes disabled. Expect incomplete health until the proxy is installed.

**Recovery.** Keep the edge closed. Drain both nodes and stop their launch, broker and reader processes. Compare each root-only `/root/dod-before-https/manifest` with its backup tree. Restore saved files with original ownership and permissions. Identify files created by migration separately, including the new `dod-clinic-https.service`. Disable new units before reverting. The prior guest web directory is `/srv/dod-before-https`. Restore the matching Mac `$BASE/<desktop>/pre-https.json` and both controller-side profiles together. Reload units and agents and check the previous assignment with fresh Directory approval. Never restore decisions, sessions or grants from a signed-in snapshot. This manual rollback still needs an isolated rehearsal.

## Install the private NetBird reverse proxy

Use the dedicated NetBird 0.85.2 controller and its existing volume. Copy `netbird/{pilot.py,demo.py,connector_redirect.py,proxy_check.py,retained_proxy.py,proxy_source.py}` and `pilot/deployment.py` to `~/dod-netbird-pilot`. The controller sends the reader source to an isolated Python process over standard input. Keep source files private (0600). Copy only the manager's **public** `/root/tls/lab-ca.crt` via pinned SSH to `private/broker-ca.crt`. Check the fingerprints. Keep the CA key on the manager. The installer also uses the controller leaf at `private/tls.crt`.

Set `DOD_PILOT_PROVIDER`, `DOD_PILOT_PENDING` and `DOD_PILOT_TESTER` privately to the approved test identities. Choose an unused loopback `PROXY_PORT` (28443 here). In `~/dod-netbird-pilot` run the following.

```sh
umask 077
python3 -B pilot.py check-assignment
docker pull "$(python3 -B -c 'import proxy_check; print(proxy_check.PROXY)')"
# First installation only, with no existing proxy or services
python3 -B retained_proxy.py init --port "$PROXY_PORT"
python3 -B retained_proxy.py check
python3 -B proxy_source.py source >/dev/null
```

The [installer](../netbird/retained_proxy.py) retains a dedicated [registration token](https://github.com/netbirdio/netbird/blob/v0.85.2/management/internals/modules/reverseproxy/proxytoken/handler.go) without scheduled expiry in `private/retained-proxy/credential.json`. Treat Docker access and that file as privileged. Rotate or revoke the token when replacing or retiring the proxy. Use `install` with the saved registration to restore a missing container, then `check`. Never reinitialize an occupied controller. The container uses `unless-stopped`, a private listener and a pinned certificate. Review its expiry and renew trust at both ends in time.

NetBird can replace the [embedded peer](https://github.com/netbirdio/netbird/blob/v0.85.2/proxy/internal/roundtrip/netbird.go) on restart. The [reader](../netbird/proxy_source.py) uses the pinned helper, no network, a read-only volume and a query-only SQLite transaction. It requires a single connected peer, matching registration, recent heartbeats and exactly the approved services, groups and TLS targets. Revalidate the schema before upgrading NetBird. The Mac rechecks over pinned SSH about every 20 seconds. The manager verifies the profile and firewall rule and publishes the current source under `/run/dod-proxy/` for up to 45 seconds. A failed observation invalidates approval. Keep this temporary IP out of the permanent assignment.

The reader checks the local and Google connector inventory. It reads the canonical [NetBird subject](https://github.com/netbirdio/netbird/blob/v0.85.2/idp/dex/provider.go#L554) and [Google ID](https://github.com/netbirdio/dex/blob/0319b501f1a6/connector/google/google.go#L260) from the pinned provider format. It checks for a single active ordinary member in each desktop group with the common workspace group. The manager compares a fresh per-peer digest with the account in both its Directory configuration and the broker's loaded clinic binding. Pinned SSH authenticates the report. The digest keeps raw account IDs out of this relay and provides no independent proof of origin. Keep reports private.

### Reuse a private reader between checks

For a retained controller, install this after the first successful route check. From the private controller directory run the following once. The existing pinned Python image and controller data volume must be present. It needs no additional API credential.

```sh
umask 077
python3 -B proxy_source.py install-reader
python3 -B proxy_source.py source >/dev/null
python3 -B proxy_source.py logins >/dev/null
```

Only the idle process persists. Each read starts a fresh interpreter with isolated Python imports, reads the current databases in query-only mode and exits. The helper runs as UID and GID 65534 with a read-only filesystem, one read-only data volume, no Docker socket, no host source mount, no Linux capabilities and no network. The controller records the container ID in owner-only `private/reader.json` and checks the image digest, deployment fingerprint, command, mounts and isolation on each read. The helper uses `unless-stopped`. A configured reader that is missing, stopped or has a different configuration fails the check. Existing expiry and revocation behavior still applies.

Run `python3 -B pilot/check-employee-routes --installed` on the Mac. Check consecutive updates in the supervisor dashboard. Before changing the profile, image or retiring the lab, run `python3 -B proxy_source.py remove-reader` from the controller directory while the old profile is still installed. This removes the verified helper and marker, retaining the NetBird volume. With no marker the same checks run in a temporary container. Repeat the route and health checks. If the helper was deleted separately, confirm its absence using the recorded full container ID and move the marker into a private backup before reinstalling.

### Enable source verification

For a commissioned pilot, use the [coordinated reader and manager update](EMPLOYEES.md#install-or-update). For first commissioning use the following steps. On the Mac update the reader and broker without enrolling a second grant. With the assigned guest running and idle enable source checks on both nodes.

```sh
python3 -B pilot/deploy-reader prepare
python3 -B pilot/deploy-reader enable
python3 -B pilot/deploy-proxy-check
```

In `~/dod-private-edge` on the controller with the DNS token file and image selected, run `DOD_EMPLOYEE_ROUTES=enabled ./install-edge`. The [route generator](render-routes) verifies the service report and TLS pin and strips incoming identity headers. Reinstall without that flag to close employee routes. On the Mac run `python3 -B pilot/workspace.py check`. Require all booleans true. Check signed-out requests to the bookmark, desktop, launcher, workspace and wake endpoints all require NetBird sign-in. Test a proxy restart while idle. Confirm the old address loses access and the new address is accepted automatically.

## Renew private peer certificates

The private broker and launcher have their own issuing CA. This is separate from the DNS-validated browser certificates, the controller's localhost pin and the reverse proxy's loopback listener. Never install the pilot CA in employee browsers. This procedure preserves existing keys and trust identities. Use fresh enrollment after a key compromise or a change of peers.

Start with an enrolled, matching HTTPS pair. Both Linux nodes need Python 3.11+ and `python3-cryptography` 42 or later. The controller needs Python cryptography 41 or later. Both issued server certificates must be valid, have a single exact tunnel IP SAN and match their local private keys. The manager needs its original CA key at `/root/tls/lab-ca.key` (0600) and the issued public copies at `/root/tls/{lab-ca,broker,guests}.crt`. Use the [pinned SSH setup](#prepare-a-replacement-manager-and-one-guest). Always verify the controller's public CA copy against the manager independently at first installation.

From the Mac checkout with the assigned guest running, run the following. The live check never wakes a sleeping VM. Use `python3 -B pilot/workspace.py start` when a live check is needed.

```sh
python3 -B pilot/renew-peers install --days 90 --renew-before 21
python3 -B pilot/renew-peers check
# Only to renew the private issuing CA, with sign-ins drained
python3 -B pilot/renew-peers renew-ca --ca-days 730 --days 90 --renew-before 21
python3 -B pilot/renew-peers due
python3 -B pilot/workspace.py check
```

**Shared manager with one clinical VM and named applications.** After each roster release, run `python3 -B pilot/renew-peers install` again, then `python3 -B pilot/renew-peers due`. The timer pins the complete site profile. Reusing the earlier single-VM pin causes a profile mismatch. Installation keeps the old script and service definitions in a private backup on the manager. This mode checks the loaded roster, each clone identity, the live broker, its private key and the saved launcher certificates, including application boot records. It never wakes or restarts a guest. The check fails when any certificate enters the configured renewal window. Schedule coordinated replacement before expiry. Automatic renewal of multiple launchers, live guest handshakes in this check, multi-clinician sites and CA rotation on a shared site remain outstanding.

**Single enrolled pair**

- `install` checks both listeners and installs the [renewal service](peer_tls.py) and five-minute systemd timer on the assigned manager. The two validity settings are used by the installed service. Repeat the same options for manual operations. Keep the timer running when the checkout is disconnected.
- `check` compares the VM UUID, assignment, addresses, certificate chain, key pairs, broker and launcher TLS handshakes, manager copies and the live proxy's public trust bundle. It fails when the guest is asleep. The regular workspace health check accepts that idle state.
- `due` exits without waking the desktop outside the renewal window. When renewal is due it requires fresh Directory and proxy decisions, waits for a recent sign-in to clear and may start the assigned guest. It blocks new launches briefly and rechecks the idle lock before any service change. The normal idle timer can shut the VM down afterward. It cannot replace an already expired CA or recover a compromised private key.
- `renew-ca` is a coordinated operator action. It retains the CA key, validates the old leaf certificates under the new CA, updates the dedicated proxy trust bundle and verifies the actual mount after a container restart. Only then does it activate the renewed certificates on the idle pair. The built-in example uses a two-year CA and 90-day server certificates with 21 days of overlap for renewal. Schedule CA work before the remaining CA lifetime is shorter than the next server certificate plus a day.

On the manager inspect `systemctl list-timers dod-peer-tls.timer` and `journalctl -u dod-peer-tls.service --no-pager -n 10`. A refusal leaves the session intact. Check identity, clock, idle state and service connectivity. For a partial CA rollout, preserve `/root/tls/next-ca.crt` and retry the same operation after correcting the failure. Keep the prior public certificates in the manager's `/root/tls/before-*`, the guest's `/root/dod-peer-tls-*` and the controller's `private/retained-proxy/before-*`. Failed local listener checks trigger restoration of the previous files and a service restart. A crash or interrupted SSH deployment may require manual restoration from these matching backups before reopening the pilot. Never discard a different maintenance ticket.

Run `python3 -B pilot/workspace.py certificates` before a pilot window. It checks both private listeners and their edge trust copies over the pinned operator connection and compares the controller certificate with the manager's copy. On a transferred site it also checks local IPv4 resolution and the served TLS chain and hostname for each of the four browser names. The browser date is the earliest of the four. Exit 0 means every checked certificate has more than 30 days remaining. Exit 2 means plan renewal now. A verification failure exits 1. The peer timer does not renew these certificates. [Browser renewal is manual after transfer](CONTROLLER-MOVE.md#operating-a-transferred-site).

On the Mac the HTTPS supervisor writes a separate `certificates` object to `health.json` in the pilot application support directory. It runs the checks in the background once an hour, retries failures after two minutes and leaves the short-lived proxy refresh independent. Expect `pending` at startup. Investigate an error or stale timestamp. Monitor `renew_within_30_days` for each listener even when the service checks pass. Before replacing the controller leaf, plan a coordinated trust update for the edge and all enrolled peers, including stopped guests and other pilots that use that controller. Never replace a pin just to clear a warning.

### Check the controller trust copies

Before maintenance and after a cutover or rollback, run the [read-only check](controller_check.py) from the Mac checkout. It uses the commissioned profile and pinned SSH hosts. It never starts a VM or requests a Google sign-in.

```sh
python3 -B pilot/controller_check.py
```

- Exit 0 confirms the served controller pin, the four read-only Docker mounts and both manager peer paths plus one peer path per assigned guest. Read the expiry warning even when all copies agree.
- Exit 3 means at least one guest was asleep. The report counts verified guests and sleeping guests separately. A mixed roster shows `partial`. Every awake guest must match its assigned profile, VM UUID, asset and peer pin. A mismatch fails the check even if another guest is asleep.
- On the retained single desktop, use `python3 -B pilot/workspace.py start` during a maintenance window, repeat the check and run `python3 -B pilot/renew-peers check`. If the guest began asleep, return it to idle shutdown or use `python3 -B pilot/workspace.py stop` after confirming no active session. For a larger roster use the individual assignment controls. This inventory does not extend the single-desktop rotation command to additional guests.
- Exit 1 means verification failed. Reconcile the profile, services, Docker mounts, guest agent and certificate chain before proceeding. Never copy a private key to troubleshoot a public pin.

The NetBird controller uses a self-signed localhost server certificate. A new certificate changes the exact pin. Include all of the following in a maintenance and recovery plan.

| Consumer | Required public trust |
| --- | --- |
| NetBird edge and management | Controller `private/tls.crt` mounted at `/tls.crt` and `/etc/netbird/tls.crt` respectively |
| Private HTTPS edge | `~/dod-private-edge/private/controller.crt` mounted at `/run/controller.crt` |
| Registered proxy | `private/retained-proxy/roots.crt` mounted at `/trust.crt` with the separate broker CA preserved |
| Manager broker and frontend, assigned guest | `/root/nb/ca.crt` on each machine, used by each NetBird process |

Inventory additional enrolled peers independently, including offline ones. Retain out-of-band console access to the manager and guest. Before a live change, rehearse the cutover and rollback with isolated keys. Drain launches, preserve the old matching key and certificate on the controller and retain the old public copies locally. Single-file Docker bind mounts can keep the old inode after a rename. Recreate affected mounts and reload the consumers, including long-running peer processes. Recheck the served chain, all copies, the peer pair and all workspace checks. If the cutover fails, restore the complete old set while still valid and verify again. The inventory checks the paths visible to the running processes. It cannot attest to cached trust in memory or renew the controller.

### Rehearse the edge trust change

On the Linux controller run `python3 -B netbird/rehearse_trust.py` from this checkout, or pipe [the single script](../netbird/rehearse_trust.py) through the pinned controller SSH connection to `python3 -B -`. It needs Docker, OpenSSL and the existing private edge image. No management password or private pilot configuration is used.

The test generates three temporary localhost server identities. It runs a disposable copy of the installed Caddy image without an external network, exposed ports, existing volumes or live configuration. The test restarts Caddy for each trust set. Require twelve results and exit 0. Only the old identity should work initially and after rollback. Both intended identities must work during overlap. Only the replacement should work after cutover. The unrelated identity must always fail certificate validation. This tests the private edge transport. Next, [rehearse the controller and a real guest together](LOCAL-CONTROLLER.md#rehearse-controller-certificate-rotation-with-a-real-guest). Run the [combined Caddy, registered proxy and four-peer rehearsal](LOCAL-CONTROLLER.md#test-both-caddy-paths-through-a-trust-change) separately. It verifies both directions of the change with the same proxy registration and service IDs. These lab runs leave the installed certificates unchanged. A live change still requires a coordinated rollout across all trust consumers, including the proxy, broker, frontend and every enrolled desktop.

For the transferred single-desktop pilot, use [the coordinated key and trust procedure](CONTROLLER-MOVE.md#rotate-keys-and-controller-trust) after the [isolated restore](CONTROLLER-MOVE.md#rehearse-recovery-in-a-separate-linux-vm). The procedure covers the enrolled peers and keeps the browser certificate schedule separate.

## Schedule advisory checks

Use this on a commissioned HTTPS manager with the current [employee tools](EMPLOYEES.md). Keep the general [fleet controller](../maintenance/README.md) separate. Both use the same state directory. The pilot installer refuses a fleet configuration or a replacement job and never installs the replacement timer.

1. Check the assigned site with `python3 -B pilot/workspace.py check`. Require an operational QEMU guest agent, the installed profile and asset binding, Python with `apt_pkg` on the manager, an accurate clock and outbound HTTPS from the manager to Debian, CISA and the GitHub public advisory API. Keep the existing pinned manager SSH configuration.
2. Arrange a first live inventory for every assigned guest. `python3 -B pilot/workspace.py start` starts the primary only. From the kiosk checkout run `python3 -B pilot/install-audit`. It checks all assignments against the site, node and VM UUIDs before copying five Python files and three units. Keep the printed private backup directory. The installer starts both checks. Rerunning refreshes the baseline with the same timers. An unscanned desktop makes the scan incomplete. If necessary, start guests in groups and repeat the refresh until each has a baseline. Refresh the [Mac agents](EMPLOYEES.md#refresh-the-retained-mac-agents) when the guests are idle and stopped.
3. Run `python3 -B pilot/workspace.py advisories` on the Mac. Verify both timers and `live` are true on the first baseline. The command uses pinned SSH and shows counts and UTC epoch seconds. Exit 0 means current with no scan alerts, 10 calls for review, and 1 indicates incomplete data, an overdue scan, a failed service, inactive scheduling or unavailable infrastructure. Run the [supervisor installation](README.md#reinstall-the-supervisor) to also use the command outside the checkout.
4. On the manager, inspect `systemctl list-timers 'dod-pilot-audit@*'`, `journalctl -u dod-pilot-audit@watch -u dod-pilot-audit@refresh` and root-only reports under `/var/lib/dod-fleet`. The systemd services accept exit 10 as a completed check. Review new notices in the journal after every run. `upstream_changed` is a delta on the latest run only. `upstream_tracked` counts all retained public notices, including those already reviewed. There is no external notification service.

Every six hours the manager checks advisories for NetBird, Selkies, Jitsi Meet, lib-jitsi-meet and OpenEMR. The initial window is 30 days. Daily from 03:00 UTC it rescans Debian 13 source versions against the Debian tracker and CISA KEV. Both timers use jitter and catch up after downtime. An upstream check older than seven hours or a package check older than 26 hours is overdue. A sleeping or unreachable VM is never started. A cached rescan preserves the collection time. After an update, run `sudo systemctl start dod-pilot-audit@refresh.service` on the manager with the desktop awake and verify a new live collection. Missing or mismatched data must be investigated.

The dashboard shows how many assigned desktops supplied live inventories at the last scan and how many used the cache. Times refer to the oldest report. Counts sum source matches across desktops, including repeats. A site report requires a complete scan with a matching receipt for each assignment. Run `python3 -B pilot/workspace.py advisories --desktop "$LABEL"` to review one desktop using its deployment label. To test a single awake guest without updating the saved reports, run `sudo python3 -B -m pilot.package_check collect --desktop "$LABEL"` in `/opt/dod-workspace` on the manager. Neither command wakes guests. A label is mandatory for collection on a multi-desktop site. Scheduled refresh always covers the entire assigned set.

These checks exclude the manager, templates, unassigned guests, the Mac and controller. A source match needs review against the architecture, shipped binaries and configuration. Inspect unmatched sources separately. A guest without a commissioned release label may be monitored but cannot be promoted. No package installation or image switch is scheduled. To suspend monitoring, disable both timers with `sudo systemctl disable --now dod-pilot-audit@{watch,refresh}.timer` in Bash on the manager. Keep the scan history for recovery.

The package panel breaks out matches for each guest's booted Linux source revision at inventory time. The installed totals retain matches for older fallback kernels. If the monitor cannot identify a running kernel or match its source, it reports partial coverage and requests review. The field `kernel_selections_matched` counts guests where the exact running image package revision matches the Debian cloud or generic kernel metapackage for that architecture. A missing package or a different revision flags the desktop for review, even with no pending reboot. Check the last collection time before interpreting cached data. See the [offline kernel rehearsal](../proxmox/IMAGE-UPDATE.md#rehearse-a-kernel-update) and [Debian fallback test](../proxmox/IMAGE-UPDATE.md#verify-a-fallback-after-the-full-debian-update).

For Arm64, compare `efi_grub_matched` with `arm64_desktops`. A missing or lower count requires a live inventory and [EFI file review](../maintenance/README.md#verify-arm64-boot-files). The manager sends the read-only probe through the guest agent. A cached report predating this check cannot establish a match. The [independent template procedure](../proxmox/IMAGE-UPDATE.md#build-and-verify-an-independent-debian-template) checks the signed package archive separately before any enrollment.

## Prepare an assigned desktop before a shift

Use the [employee administration procedure](EMPLOYEES.md) to compare the configured assignment, Directory decision, active broker and pre-warm list before relying on a schedule.

The manager can bring a preassigned Proxmox guest up before the employee opens the bookmark. The job never opens Chromium, starts a viewer, signs in, issues a clinical grant or suppresses [guest idle shutdown](../launcher/README.md#optional-idle-shutdown). The running VM consumes resources even if no one arrives. Use a start time within the configured idle window and keep the ordinary on-demand route available.

1. On the Mac, run `python3 -B pilot/workspace.py check` and check the deployed HTTPS profile, assigned guest and private routes. Confirm that the guest's `dod-idle.timer` is enabled. This first-install command supports one desktop. On an installed two-application roster, keep the reviewed selection and use the existing plan service. Avoid overlap with a cold-start trial, maintenance, a pending sign-in or a deliberate shutdown.
2. Run `python3 -B pilot/install-prewarm` from the checkout. This uses the existing pinned SSH path. The manager checks the clinic client, guest UUID, Directory decision, current broker invocation, proxy observation and absence of a maintenance hold. It installs the [job](../proxmox/dod-prewarm@.service) with the existing VM wake credential and an operator-reviewed list of assignment and identity fingerprints. It runs the plan only. A replacement assignment requires a fresh review and reinstall. No OAuth credentials go to the warm-up job.
3. On the manager, run `sudo systemctl start dod-prewarm@plan.service` to check without starting any VM. For a single start use `sudo systemctl start dod-prewarm@run.service`. Review `sudo journalctl -u dod-prewarm@run.service -n 6 -o cat`. A ready tunnel means the expected VM and NetBird address were observed. Follow with the Mac health check and a [fresh employee trial](#time-a-fresh-employee-login) to test the application.
4. A blocked, pending or deferred desktop makes the job exit nonzero. Check maintenance, assignments, proxy and Directory freshness for a block. Check the tunnel for a pending start. For a deferral, [review node capacity](#warm-up-capacity) before scheduling another attempt. Changed or missing identity data never selects a spare VM. There is at most one start attempt per selected VM. The job does not power anything off if access changes while it is waiting. Access enforcement and the idle timer are independent.

**Optional recurrence.** No schedule is installed by default. For an agreed shift, render the [timer template](../proxmox/dod-prewarm.timer.in) with a reviewed systemd calendar in place of `@SHIFT@`. For example, `Mon..Fri *-*-* 07:55:00 America/New_York` starts five minutes before an 8 a.m. weekday shift. Verify it with `systemd-analyze calendar` and `systemd-analyze verify`. Install the result under `/etc/systemd/system/dod-prewarm.timer`, run `sudo systemctl daemon-reload`, then `sudo systemctl enable --now dod-prewarm.timer`. Check the next start with `systemctl list-timers dod-prewarm.timer`. Missed starts do not run later. Use `sudo systemctl disable --now dod-prewarm.timer` before changing assignments or resuming on-demand operation.

### Warm-up capacity

For two 2,048 MiB guests with the defaults, allow 5,376 MiB **available inside the manager** and four available vCPUs before either guest starts. The current [manager template](manager.yaml) provides 8 GiB. A stopped kiosk can leave its VM running for the idle interval. Budget for overlap even when employees end one app before starting the next.

For an existing Mac manager, drain the clinic and use the disk maintenance procedure below to unload the two agents and stop only the configured manager. Confirm the private configuration and disk path, back up `~/.lima/$LIMA_NAME/lima.yaml`, adjust only `memory` in that file to match the reviewed budget and run `limactl validate` on it. Preserve the disk and VM identity. Reload the agents using the same procedure. Verify the configured memory in Lima, both network relays, employee approvals, signed-out routes and the available memory in the guest. If the change fails, restore the saved configuration with the manager stopped. A Mac restart is a separate test.

The [worker](../proxmox/prewarm.py) chooses from the reviewed list in file order. Each entry stays pinned to its employee and VM. The controller checks policy, UUID and the active broker before starting anything. On a local Proxmox broker (`DOD_PVE_HOST=localhost`) it also checks available RAM and CPU affinity. All assigned Proxmox desktops must belong to the local node. Give the wake token read access to their status through the existing VM-scoped permissions. No node-wide management token is needed.

The optional `/etc/dod-workspace/prewarm-limits.json` on the manager overrides these defaults. Keep all three fields, use positive integers and install as a root-owned regular file with group `dod-workspace` and mode 0640. The warm-up job and employee audit read the file each time. A malformed, linked, unreadable or group-writable file fails the check. To restore the defaults, move the private override outside the configuration directory and repeat the plan.

```json
{"max_running": 8, "reserve_mib": 1024, "overhead_mib": 128}
```

- `max_running` caps the assigned Proxmox desktops that scheduled warm-up may leave running. Choose 1 through 8. The current roster includes two assignments. The dashboard counts only the reviewed selection when reporting planned starts. The limit does not terminate sessions or block employee-initiated starts.
- `reserve_mib` leaves space for the manager. `overhead_mib` adds an allowance per guest to its configured maximum memory. For example, one 2048 MiB desktop needs at least 3200 MiB available with these defaults. Reserve more for heavier workloads after measuring them.
- The worker deducts running assignments' virtual CPUs and potential additional memory, including desktops outside the selected list. It checks every proposed start against a fresh reading, counting earlier start requests even before the guest reports running. A running desktop needs no start and can still report its tunnel status. A deferred assignment stays asleep until an independent request or later job.
- The local broker uses the same reserve and CPU budget for employee launches, including guests outside the warm list. The count limit remains specific to scheduled starts. A shared lock covers the fresh budget check and Proxmox power-on task. A browser may receive **Workspace is busy** while another start is being submitted or when capacity is exhausted. Choose **Try again** after the other guest starts or capacity becomes available. A connection to an already running VM and the read-only readiness polls require no new allocation.
- If a start takes longer than 20 seconds to confirm, the employee request returns to readiness polling. The worker tracks the pending job until PVE reports its result. A failed status lookup is not a confirmed power-on failure. Inspect Proxmox before administrative retries after a worker restart or a timed-out job. The lock covers the local broker and installed warm-up job, not independent administrative commands.
- These are admission estimates. Other processes can change the available memory between checks. CPU counts cover assigned guests, not unrelated workloads. Check the Mac volume and manager image store separately. A remote broker cannot size the node using its own RAM. It keeps the existing reviewed-list behavior and refuses a local policy override.

For the retained lab only, use the [two isolated clinic guests](../sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) for a repeatable capacity check. Use the existing `clinic_guests` shell function and the two saved IDs. Start with all guests stopped, warm-up timer disabled, an eligible assignment and no employee activity. On this manager the two test guests should leave less free RAM than the configured desktop needs.

```sh
clinic_guests pressure "$A" "$B"
```

The [drill](../tests/clinic_guests.py) reads a new systemd plan before, during and after the guest workload. It expects one planned desktop, one capacity deferral and then one planned desktop. It uses the dry run only. On an unloaded host it repeats a verified deferral up to three times, five seconds apart, and reports every sample. A policy denial fails immediately. If a larger host has room throughout the test the expected deferral is unproven. The drill shuts down the test guests on exit and leaves the employee VM off. Check the actual VM inventory after an interruption.

### Repeat the overlapping VM start check

Use the local synthetic site in an idle test window with exactly one clinical desktop and one application assigned to the same approved employee. Both VMs must already be stopped. Only the clinical VM may be on the reviewed warm list. Leave the recurring timer off. Check for pending sign-ins and confirm nobody is using the bookmark.

```sh
python3 -B pilot/workspace.py check
python3 -B pilot/activate-roster check
python3 -B pilot/observe.py
python3 -B tests/overlap-start.py --start-both
python3 -B pilot/workspace.py employees
python3 -B pilot/check-employee-routes --installed
```

The [operator test](../tests/overlap-start.py) starts the installed warm-up service once. It invokes the same capacity function as a browser launch for the second VM while the first is connecting. It checks the live policy, credentials, active broker receipt, guest identities, absence of holds, and the capacity of the pair. It never creates a browser session. The secondary start must finish while the first job is still active. Both tunnels must be ready at the end. Times are measured from the request to start the warm-up service. Keep the guests available for the [employee test](EMPLOYEES.md#one-employee-with-several-applications) or leave the existing idle timers to shut them down. After an interruption, inspect both guests before retrying. The roster preflight requires stopped desktops.

### Test two assignments with one warm slot

Use the same stopped clinic pair and the prerequisites above. The manager needs the matching employee tools and scheduler from `python3 -B pilot/install-employees`. Check the current live assignment and routes before and after the drill. Leave the commissioned VM asleep. The two runs reverse priority to catch accidental selection by VM number or filename.

```sh
python3 -B pilot/workspace.py employees
python3 -B pilot/workspace.py routes
clinic_guests pool "$A" "$B" && clinic_guests pool "$B" "$A"
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py employees
python3 -B pilot/workspace.py routes
```

The drill creates a private roster in a temporary directory under `/run`. It supplies synthetic Directory, proxy and clinic records in the test process only. The installed scheduler uses the node's actual memory and CPU budget, with a one-guest cap for this test. The isolated guest driver checks the selected clone before boot, verifies the hostname and hardware UUID through the guest agent and checks for an unchanged QEMU process on reuse. Here `ready` means the guest finished cloud-init and passed those checks. The [live job](../TESTING.md#december-21-warm-up-capacity) checks NetBird tunnel readiness.

Expect the first guest to boot and the second to wait. A local suspension makes the first ineligible while it still occupies the slot. After a graceful shutdown, only the second guest should start. The test must finish with both stopped. If interrupted, inspect the guest list and relay processes, then use the [clinic cleanup procedure](../sso/module-tests/README.md#search-from-two-isolated-proxmox-guests). Keep both guest disks.

The live job also rechecks the reviewed list during each batch. If it changes, review the new plan before rerunning. An earlier submitted start can still complete. For multiple attempted guests the job checks connectivity again before reporting readiness. A disconnected guest becomes pending without another start. The [isolated test](../TESTING.md#december-21-two-assignments-and-one-warm-slot) covers sequential admission. Multiple simultaneous enrolled starts remain open.

## Recovery and restart drill

**When a Mac restart is scheduled**, first verify the private [operator page](README.md#operator-dashboard) has a startup baseline. End any active desktop. After normal disk unlock and Mac login, leave the agents alone. Open the usual employee bookmark and follow the acceptance steps below. The supervisor records the new boot and the first healthy sample automatically. Refresh the local operator page afterwards. Record whether **Restart observed** appeared, the attempt count, first healthy time, any failed checks and the outcome of sign-in, search and logout. If the machine or page never recovers, preserve the failure before a manual retry. A supervisor or Lima restart alone cannot pass this drill.

| Observation | Check and recovery |
| --- | --- |
| Redirect mismatch | Compare the URI sent by the app with the correct Google client, including scheme, port and path. Recheck the issuer. Leave the historical localhost registration intact. |
| Sign in again — Google could not confirm a recent two-step sign-in | Confirm the displayed address matches the configured workspace bookmark. Save work in any private windows and close them all before starting a new private session. Use the bookmark with the assigned account. Complete the Google second factor and proceed promptly to consent. Refreshing the callback cannot restart the flow. Check the OpenEMR audit decision. Keep the five-minute proof requirement. |
| Clinic form denied | Check the latest private `clinic-refusal.json` flags and the module audit decision. Preserve the clinic's `Referrer-Policy: same-origin` on form pages. Chrome can send a null Origin with `no-referrer`. Never accept a null Origin or log cookies, codes, request bodies or URLs. |
| Consent succeeds, Directory returns 403 | Check Admin SDK API in the reader project and the administrator's Directory privileges. The API was initially disabled in this pilot. |
| Zero of one, missing or expired decision | Check the primary email and ID, suspension, archive state and both 2SV flags. A changed desktop host, VM UUID, proxy, email or peer changes the fingerprint. Recommission the binding explicitly. Do not relax policy. |
| Grant revoked or key rotated | Drain access. Stop the timer and service, remove only their volatile cache and decision, revoke the old grant and quarantine obsolete root-only files. Enroll the replacement in an empty private directory. Verify identity before reopening. |
| SSH key mismatch or manager false | Inspect Lima via the console. Confirm key and machine identity independently. Preserve SSH host keys on the existing manager across cloud-init changes. Never automatically accept an unexpected key. |
| Directory true, clinic binding false | No matching clinic account is active. Verify the provider profile, OAuth callback, user ID and loaded broker binding. The guest should still deny access. |
| TLS false | Check local mapping and SSH forwarding on a transferred Mac or private DNS and ACME on a split site. Verify the served names, chain and validity dates with the certificate check. |
| Control down | Check the pinned controller connection, forwarding processes, Compose services and private data. On the Mac check the dedicated Lima VM and `dod-controller-resume.service`. Only the split installation needs Tailscale SSH. Recover the enrolled controller without creating new identities. |

With the clinic drained, run `python3 -B pilot/workspace.py stop` and verify the guest identified by `provisioning.vmid` is stopped. Leave the login agent loaded. Set `LIMA_NAME` from the [manager setup](#prepare-a-replacement-manager-and-one-guest) and run `limactl stop "$LIMA_NAME"` and let launchd recover it. Check the **new boot** journal and the timestamp in `$BASE/health.json`. Require a new Directory decision without an admin prompt, the same VM UUID, and the guest still stopped. Check the MAC and peer IDs privately. Run `python3 -B pilot/workspace.py start` to test wake separately, then stop when idle. Preserve the manager disk and kit. Do not snapshot a signed-in machine.

### External disk maintenance

The login agents and synthetic clinic can stay under Application Support while the Lima instance's `disk` points to another volume. Keep the original Lima instance directory, SSH keys and settings in place. Treat the disk as sensitive because it holds service credentials. Use encrypted storage with access restricted to the operator. For unattended recovery, verify that the volume mounts and unlocks at the expected path after login.

1. Schedule downtime, pause scheduled warm-ups and drain all sessions. In the installed pilot directory run `python3 -B workspace.py check`. If the assigned guest is running, use `python3 -B workspace.py stop` and respect any busy refusal. Verify **all** guests are stopped with `sudo -n /usr/sbin/qm list` on the manager. Check other VMs sharing the drive too.
2. From the installed directory, unload both login agents before stopping the manager. Stop and investigate any command failure. Record the original disk path, file size and checksum while the VM is off.

   ```sh
   cd "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
   LIMA_NAME=$(python3 -B -c 'import deployment; print(deployment.load().manager)')
   launchctl bootout "gui/$(id -u)/com.desktopondemand.openemr.clinic"
   launchctl bootout "gui/$(id -u)/com.desktopondemand.openemr"
   limactl stop "$LIMA_NAME"
   limactl list
   ```

3. Confirm Lima reports stopped and no processes have the disk open. For relocation, preserve sparse allocation, verify the destination against the offline original and keep a recovery copy. Point `~/.lima/<manager>/disk` at the verified file. Keep separate instances on separate disk files. Never launch two instances against the same disk.
4. Mount the drive and run the following from the installed directory. The first command resolves the configured link and checks for a nonempty readable, writable file. If it fails, fix the volume or link before proceeding. A successful file check alone cannot establish disk identity or integrity.

   ```sh
   python3 -B -c 'import deployment, workspace; print(workspace.Workspace(deployment.load()).manager_disk())'
   launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.desktopondemand.openemr.plist"
   launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.desktopondemand.openemr.clinic.plist"
   ```

5. Allow the manager and proxy time to reconnect. Run `python3 -B workspace.py` separately with `check`, `routes`, `employees` and `storage`. Check the internal drive separately with `df -h "$HOME"`. Run an idle wake and stop drill before restoring any scheduled warm-ups. If the volume mounts late, launchd retries automatically while the job is loaded. Never create a blank replacement for a missing disk.

#### Encrypted manager recovery copy

Use this at step 3 of [external disk maintenance](#external-disk-maintenance), with the manager stopped and both agents unloaded. From the kiosk checkout on the pilot Mac, run the following commands one at a time. Homebrew zstd must already be installed. The current deployment, FileVault home directory, private Lima VZ files and an existing writable disk are required. Pause other administrative work throughout. Never turn the enrolled disk into a distributable image.

```sh
python3 -B -m pilot.manager_archive --create
# Save the printed directory name and wait for PASS. To recheck later, even while running
python3 -B -m pilot.manager_archive --verify "${RECOVERY_NAME:?use the printed directory name}"
```

The [archiver](manager_archive.py) checks for a stopped manager, unloaded agents and a closed disk before and after copying. It creates a new encrypted APFS sparse bundle beside the disk, streams the compressed disk and copies the VZ identity, EFI state and Lima configuration. It detaches the bundle, opens it read-only and verifies the decompressed byte count and hashes against the private Mac receipt. Verification needs the same deployment fingerprint. If a step fails, preserve the directory for investigation. Check for a lingering mount and detach it before retrying. An incomplete copy is unusable.

The key, bundle location and receipt are in `manager-recovery/<directory>/` under the pilot's Application Support folder. Keep them private. Save the encrypted bundle on independent storage and escrow the key and receipt separately before relying on it for disaster recovery. A copy on the same drive cannot cover drive failure. This archive omits the clinic, controller and Mac SSH credentials. Protect those separately. After any restore first isolate the manager, validate identity and reconcile stale service credentials, withdrawals, holds and scheduled jobs against the current roster before reconnecting. Never boot two copies with the same identity.

For capacity growth, first require a verified recovery copy. Record the existing disk path, configured size and deployment. While stopped, use [Lima's disk configuration](https://lima-vm.io/docs/config/disk/) with `limactl edit "$LIMA_NAME" --disk "$NEW_SIZE_GIB" --tty=false` for a larger integer size in GiB. Confirm that only the disk size changed and the original link resolves to the same disk. Start the manager, inspect `lsblk` and `df -m /var/lib/vz` inside it, then resume steps 4 and 5. Do not shrink the file, replace the link or lower the configured reserve to make a build fit. See the [Mac readback and growth test](../TESTING.md#december-22-manager-recovery-copy).

## Employee route acceptance

The [first warm Safari run](../TESTING.md#safari-through-the-retained-https-bookmark) passed through search and cleanup. Keep the other checks below open until recorded.

Run `python3 -B pilot/check-employee-routes --installed` to compare installed code, route membership and certificates and verify login discovery through the employee DNS path. The [gateway rehearsal](../TESTING.md#december-22-direct-and-platform-caddy-during-controller-rotation) showed why a successful redirect alone cannot establish login availability.

From the Mac checkout, run `python3 -B pilot/workspace.py routes` for the signed-out entry points. Expect the bookmark and four checks per desktop to return true and the command to exit 0. The bookmark, desktop page, launcher, viewer and wake POST must require sign-in even with an untrusted identity header. Each request checks the controller VPN address, DNS, public TLS, exact issuer and callback, a single nonempty state and an S256 PKCE challenge. The command sends no Google credentials, saves no cookies and follows no redirects. Repeat with the VM asleep, then use `python3 -B pilot/workspace.py check` to verify that it stayed asleep. A missing redirect is a failure even when the HTTP status is 200.

On the Mac with the retained clinic running and `mariadb` on PATH, run `python3 -B pilot/observe.py --watch 600` before sign-in. Omit the flag for one snapshot. The first line gives the baseline. Subsequent lines contain changes only. The tool validates the selected deployment, assigned user UUID, client and empty patient table. It reads the controller at most once per ten seconds and reports the latest assigned and other login times in UTC without account names. A change to the other timestamp can come from any other login. Confirm the browser outcome with the tester. Clinic request counts do not establish response status or dashboard readiness. Check that both unrevoked counts return to zero and verify guest cleanup independently. Do not save cookies, codes, email addresses or request contents in the test record.

The count `mfa_other` includes every non-accepted MFA decision. Three counters explain common outcomes without exposing the raw audit row. An increase in `mfa_stale` means Google reported an older sign-in. `mfa_unconfirmed` means the expected MFA method was absent. `mfa_expired_during_consent` means the proof expired while the employee was reviewing consent. Other non-accepted decisions still invalidate a timed run. For a shared roster, follow the [two-tab employee check](EMPLOYEES.md#one-employee-with-several-applications).

- Exercise the trusted issuer with the NetBird SSO routes, including WebSockets. Deny forged identity headers and check the real backend source IP. Never proxy the management API or the clinic's private token exchange to the employee.
- Recheck the installed [oe-module-workspace-sso](../sso/oe-module-workspace-sso/README.md) on the stock synthetic OpenEMR clinic. Route the [one-time account confirmation POST](../sso/oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction) and normal consent requests. Connect the guest and broker. Require the same Google identity and reject a wrong user before wake.
- Reboot the Mac, sign in to macOS and open the trusted workspace bookmark. Require ordinary browser trust, Google MFA, the assigned dashboard, an audited empty search and a denied privileged read. Repeat after logout, timeout and revocation.
- Record five warm and five cold runs. For warm measurements time authentication completion through the first usable keyboard-driven Flutter action. Report prompts and interruptions separately. Evaluate functionality and compare timings without a fixed performance cutoff.
- Continue the [employee, security, telehealth and scale checks](../PILOT-PLAN.md#test-in-this-order). Rehearse a rebuild on a separate clean machine before relying on this procedure for recovery.

### Time a fresh employee login

The [observer](observe.py) can follow a single clinical registration alongside nonclinical applications. It keeps the complete roster for the controller and selects the sole clinician for the empty clinic. The [session check](check-session) verifies both profile fingerprints and the assigned clone before a guest call. A second clinician makes an unattributed trial ambiguous. The shared Directory eligibility reset remains restricted to one assigned desktop.

Use the matching [controller reader](../netbird/proxy_source.py) installed with the private proxy. From its directory, `python3 -B proxy_source.py logins` returns two Unix timestamps, the sole employee in the configured desktop group and the latest other human login. The reader verifies the active route, account, group memberships and approval status in a read-only transaction. Missing or ambiguous assignments stop the trial. It needs neither the setup token nor the employee's email. This is an observation of group activity only. The independent Directory and clinic checks still decide access.

Use the dedicated empty pilot. Confirm that the Mac and controller clocks agree, close any earlier desktop and put the VM in the intended state. For a warm run start it and wait for its tunnel to be ready. For a cold run stop the idle guest and let the bookmark wake it. Use the same client, network and browser for the series.

```sh
python3 -B pilot/workspace.py check
python3 -B pilot/observe.py --series safari-search-a --trial warm --watch 600
# For a separate trial starting from a stopped guest
python3 -B pilot/observe.py --series safari-search-a --trial cold --watch 600
python3 -B pilot/observe.py --series safari-search-a --summary
```

Wait for the first snapshot, then open the bookmark in a fresh private browser window. Sign in with the assigned account, note the prompts and immediately use the keyboard to search for `labtest` as soon as the dashboard responds. Confirm the empty result. End the session and run `python3 -B pilot/observe.py` to check both token counts. Verify [guest cleanup](#check-session-cleanup) and close the temporary browser profile. Repeat each scenario five times. Record failures as well as median and slowest successful times.

For a trial, `--watch` limits the wait for a fresh assigned login. The observer starts a second window once it detects that login. It uses the same duration unless you pass `--search-watch`. Each window can run for 1 to 1800 seconds, plus polling and request time. The final login check may wait for the next ten-second controller poll. A plain `--watch` without a trial still uses one window. Neither observation window changes the connection lease or the authentication timestamps.

**Optional protection for unattended testing.** Reserve the empty assignment for one tester. This example waits up to ten minutes for login, observes the search for up to five minutes after detecting login and requests automatic closure three minutes after the guest timer is armed. Use a separate series for guarded runs. The extra management checks can affect timings.

```sh
python3 -B pilot/observe.py --series chrome-guarded-a --trial warm \
  --watch 600 --search-watch 300 --cleanup-after 180
```

The timer is off by default. With `--cleanup-after` (60–900 seconds), the observer requires one fresh login, accepted MFA, one consent submission and one new active grant in the empty clinic. It checks the assignment, issued count, controller and delivered handoff again before scheduling a transient systemd timer on that VM. Wait for **Armed one-time test cleanup** before relying on it. At expiry the guest checks the original kiosk invocation under the launch lock. A closed or replaced session is left alone. The timer survives a browser control or observer interruption after arming. It can close a still-connected test desktop and discard unsaved work. It cannot close the local Chrome window, sign out of Google or recover a stalled automation tool.

If control stalls, resume from the visible page and check the field before sending any more keys. Avoid duplicate verification requests and searches. If arming failed or confirmation is missing, assume the desktop could still be open. End the session through the viewer when available. Check both token counts and the guest before trying again. The normal guest lease and maximum runtime still apply.

**Optional live revocation drill.** Reserve the empty pilot for one tester who expects the desktop to close immediately after one search. Leave media off and save no work. Start this command before opening a fresh browser session. Choose the actual VM state. Keep the viewer connected through cleanup.

```sh
python3 -B pilot/observe.py --trial cold --watch 600 --search-watch 300 --revoke-after-search
python3 -B pilot/observe.py
python3 -B pilot/check-session --idle-check
```

The drill requires a new assigned login, accepted MFA, one permission submission, one new grant and a completed empty search. It checks the profile, counts, identity, delivered invocation and guest controls before applying the guest-local revocation marker to that desktop. The monitor must clear the profile and controller before normal lease expiry. The drill checks both token counts and denial of the original invocation. It changes no Google account or Directory membership. See the [first live test](../TESTING.md#reopening-and-revoking-the-assigned-test-desktop).

Use this option separately from `--cleanup-after`. A failed or incomplete trial can leave a session open. End it through the viewer and check the guest. A failed revocation can leave the guest blocked. Inspect `/etc/dod-revoked` on that guest with the operator before restoring access. Never remove a separate suspension. A completed response may precede rendering in Flutter, so use a separate run to confirm the visible result.

The trial uses NetBird's assigned login timestamp rounded down to a whole second. It records when the Mac first observes issuance and the assigned search request. Completion also requires the clinic to validate an empty HTTP 200 Bundle under an active grant and finish writing its reply to the private socket. The clinic keeps one private `search-timing.json` containing a random process marker, count and last completion time. A restart invalidates an in-flight trial. The observer rejects stale logins, missing health checks, live initial grants, persistent consent, duplicate requests and extra replies. A request without a completed response cannot pass.

Keep the clinic adapter and observer from the same revision. Use a different series name for every browser, build or configuration change. Omit `--series` to leave no benchmark file. The optional series directories under `benchmarks/` in the private application folder are separated by deployment. Each trial records only warm or cold and elapsed response seconds. Failed, interrupted and unfinished attempts keep a null time and appear as incomplete. The summary separates the two start states and reports the median and slowest successful responses for each. Run one observer at a time.

**Interpretation.** The response time includes prompts, human input, clock skew and the one-second precision of the NetBird timestamp. It cannot prove the viewer displayed the result. Independently time the first usable keyboard action and verify the visible result. The operator check also flags a changed metadata setting, nonempty API log bodies and common credential patterns in request fields. These counts do not establish that every service log is clean. A flagged row needs private review. Never copy raw request data into a test report.

## Repeat the configuration checks

Run these from the kiosk checkout. The unit tests use temporary profiles, including a second site with unrelated DNS names, port 443 and another VM. The PHP check exercises callback parsing without a web server. The module replay exercises authorization, exact client registration, consent and token exchange against a disposable database. It leaves the retained clinic and VM untouched.

```sh
uv run --no-project --python 3.13 --with cryptography --with boto3 --with google-auth --with requests python -B -m unittest discover -s tests
php sso/module-tests/check-callback.php
sso/module-tests/replay-pilot --current "$KIT"
python3 -B pilot/check-provider "$KIT"
pilot/check-clinic
python3 -B pilot/workspace.py check
```

The last two commands target the installed site. Run the offline clinic check with its database stopped. The workspace command checks live infrastructure. Expect a nonzero result during a partial cutover. Both `callback_matches_assignment` and `clinic_binding` must be true before attempting the employee login. The browser exercise remains a separate acceptance step.
