# NetBird lab on one Mac

Use this lab to test the controller, proxy, policy and guest enrollment on Apple Silicon. The [employee bookmark](CONTROLLER-MOVE.md#operating-a-transferred-site) now uses its own controller VM on this Mac. Keep that VM separate. Start with the [local HTTPS test](#choose-how-to-reach-the-mac) for development. The remote client check is optional.

| Location | Retained employee pilot | Isolated lab |
| --- | --- | --- |
| Mac | Login agents, private deployment profile and operator tools, synthetic OpenEMR and MariaDB, workspace SSO module | Lab commands and temporary private SSH link |
| Proxmox manager VM on the Mac | Broker, frontend, access checks, desktop template and two assigned VMs for Flutter and Workspace status | Reuses the idle manager and an unassigned application VM. Keep both employee desktops off during the exercise. The earlier lab network is parked. |
| Dedicated Linux controller on the Mac | NetBird management, embedded identity provider, dashboard, reverse proxy, route reader and Caddy with transferred certificates | Separate VM with its own controller and disposable proxy |
| Former Linux host | Original volume retained with all six pilot services stopped and restart disabled | No dependency |
| External services | Google Workspace login and Directory, certificate issuance and renewal. Five private names resolve to Mac loopback locally. | No Google login, DNS write or public certificate. Initial OS and image downloads need internet access. |

The additional VM has two virtual CPUs, 2 GiB of memory and a sparse 12 GiB disk. The retained manager has 8 GiB of memory for the two-application pilot. Its desktops run **inside** that budget. On the 16 GiB test Mac, keep an eye on host memory pressure when running more builds. Keep the external disk mounted. An outage of that drive can affect both VMs.

## Use the retained lab

Run commands from `examples/openemr-kiosk` on the operator Mac. Use the same login that owns Lima and the installed [deployment profile](SETUP.md#configure-a-site). Set `CONTROL` to the separate Lima controller name and `LABEL` to the saved unassigned [application lab](EMPLOYEES.md#test-the-secondary-vm) label. The December 22 values are `dod-control-test` and `operations`. These are operator inputs. The tool refuses the configured manager or employee controller.

```sh
limactl list
python3 -B pilot/local-controller "$CONTROL" wake
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" check
python3 -B pilot/local-controller "$CONTROL" verify
```

- `wake` checks the template and disk before starting a stopped VM, then brings up the existing Compose project without pulling images. `health` checks the local TLS issuer, three services, restart policies, loopback binding and disabled setup token issuance. Both work without an API token. The current Mac login agents start the employee pilot only.
- `check` reads back policies and object counts through the admin API. `verify` uses disposable clients, an unapproved device flow and a temporary reverse proxy. Expect two permitted TCP paths, two blocked paths and five requests redirected to the correct authorization endpoint with S256. The simulated mobile client is a container. The test never follows a redirect to Google.
- Keep the original lab owner, database volume, SSH identity and private directory together. The Linux service owner is a locked account named `dodcontrol` with Docker access. Treat that access as privileged. The NetBird recovery owner is separate. Lab files live under `/home/dodcontrol/dod-controller-lab` in the guest. Keep secrets out of the checkout and logs.
- The [bootstrap and recovery instructions](../netbird/README.md) cover the one-day setup token and 30-day private localhost certificate. The lab has no automatic certificate renewal. Keep TLS verification enabled.

### Maintain the lab token

Run while the lab is empty. These commands use the pinned SSH connection. The NetBird personal access token stays inside the lab VM. The recovery owner is independent of employee Google sign-in.

```sh
python3 -B pilot/local-controller "$CONTROL" credentials
python3 -B pilot/local-controller "$CONTROL" renew-token
```

`credentials` checks the owner and reports expiry without changing the token. `renew-token` acts only in the last 48 hours of validity. Both `verify` and [guest enrollment](#enroll-a-real-test-guest) run this check before creating test objects. For a deliberate replacement outside that window use `python3 -B pilot/local-controller "$CONTROL" rotate-token`. Run it before shelving a lab whose token would expire during a short break.

The helper accepts only the isolated localhost profile, the expected policies, an empty controller and exactly one recognized token. It uses the [NetBird token API](https://docs.netbird.io/api/resources/tokens) to create a seven-day replacement, confirms the same owner and installs it atomically with owner-only permissions. It retires the previous token only after readback succeeds. Expect `old_rejected` on a successful change. The helper also verifies the old token is refused.

There is no background renewal. While idle, the token can expire. An expired token blocks `check`, `verify`, `sleep` and enrollment even if `health` passes. After expiry or an interrupted rotation, follow [owner recovery](../netbird/README.md#recover-a-retained-lab-token). Never re-enable bootstrap or discard the database to fix access.

### Enroll a real test guest

Use an idle manager with the original lab network enabled, no warm-up in progress, no active desktop, and free space above the configured reserve by at least 512 MiB. The test also checks manager memory. The existing assignment and frontend must pass their normal inventory checks. The lab replaces only the controller connection of this one test guest for the duration of the run.

```sh
python3 -B pilot/install-secondary-network check --lab "$LABEL"
python3 -Bu tests/local_enrollment.py "$CONTROL" "$LABEL"
python3 -B pilot/install-secondary-network check --lab "$LABEL"
python3 -B pilot/local-controller "$CONTROL" check
```

The harness obtains the controller SSH host key through local Lima, pins it under the private Mac profile directory and rejects changes. A temporary Unix socket and a manager loopback relay connect the guest to the lab controller. The guest receives the matching NetBird client through the QEMU agent. Its checksum and version are checked. The installed binary stays on the test disk. Peer identity and temporary key files live on tmpfs.

Require matching peer and guest addresses, one use and removal of the [setup key](https://docs.netbird.io/manage/peers/register-machines-using-setup-keys), and a reconnect with the same identity and no second key. Require a stopped test VM, restored bridge and relay, unchanged roster, zero peers, zero setup keys and no active proxy objects. An interrupted test can leave a peer whose identity could not be confirmed. Inspect the lab owner dashboard, manager and guest before retrying. Never remove a peer based only on its name.

### Rehearse controller certificate rotation with a real guest

Use the idle [test guest](#enroll-a-real-test-guest) and the retained synthetic controller. The operator passes the same two names. The flag selects a temporary test on the Mac. It cannot target the commissioned controller.

```sh
set -eu
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" credentials
python3 -B pilot/install-secondary-network check --lab "$LABEL"
python3 -Bu tests/local_enrollment.py "$CONTROL" "$LABEL" --rehearse-tls
python3 -B pilot/install-secondary-network check --lab "$LABEL"
python3 -B pilot/local-controller "$CONTROL" verify
```

The [controller drill](../netbird/lab_tls.py) holds the lab maintenance lock, requires an empty controller at entry and checks the known Compose definition. Keep other lab operations idle. The original certificate must be valid for at least another hour. The script checks the underlying account and policies through TLS. Only an unassigned lab application guest may participate. The normal enrollment path remains unchanged.

After the one-time setup key is consumed and deleted, the guest disconnects. A temporary Compose override replaces only the two services' certificate mounts and the Caddy key mount. It keeps the original files in place. The replacement key never leaves the controller VM. The controller reuses the same management volume and dashboard. The guest must reject its old trust, verify the new localhost certificate and reconnect with the same peer ID, group and address. The controller restores the original mounts in a cleanup step and the guest repeats those checks in reverse. The test checks mounted bytes, the certificate served over TLS, API readback and an actual disconnected-to-connected transition. It requires no new enrollment key.

Require two successful guest reconnects across the changes, the original mounted and served certificate, a stopped test guest with its relay restored, an unchanged roster, and a clean network verification. See the [recorded run](../TESTING.md#december-22-controller-trust-and-guest-reconnection). This procedure does not extend the lifetime of either installed controller certificate.

**Recovery after a hard interruption.** Check the VM and active processes before intervening. Wait for the original run and its cleanup to end. If the normal lab no longer verifies, connect to the private lab using Lima. As the locked service owner in `~/dod-controller-lab`, confirm that this is the isolated lab, the profile and original `private/tls.crt` and `private/tls.key` are intact, and the Compose project still matches. Keep `private/tls-rehearsal/` until recovery is verified. With no other guests active, restore the original mounts using only the original file.

```sh
docker compose -f compose.yaml up -d --no-build --pull never --force-recreate --no-deps edge management
python3 -B pilot.py verify
```

Check both running mounts against the original certificate, verify the operator's original fingerprint and run `health`. Follow [guest cleanup](#enroll-a-real-test-guest) for any interrupted enrollment. Confirm the test VM is off and its previous network checks pass. Review and retire only the drill's leftover directory after confirming no mounts refer to it. The next drill refuses an existing directory. Never delete the database volume or replace live trust to resolve a lab warning.

### Check registered proxy and peer recovery

From the kiosk checkout on the Mac, run this separately from the guest test. Only the dedicated controller VM needs to be up. Use the empty, localhost-only lab with its original owner and no external provider or existing desktop group. Confirm the [lab credentials](#maintain-the-lab-token) are available. Allow about a minute per run.

```sh
set -eu
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" rehearse-proxy-tls
python3 -B pilot/local-controller "$CONTROL" verify
```

The [proxy rehearsal](../netbird/lab_proxy.py) creates a temporary empty access group using the profile's desktop group name. It enrolls four disposable clients with independent identities and immediately retires their setup keys. The employee proxy launcher runs on a free loopback port with a one-hour lab registration and a separate temporary broker CA. All temporary credentials stay inside the Linux VM.

Require these results on the original certificate, on its replacement and after restoring the original.

- Four original peer IDs, addresses and groups reconnect after a confirmed disconnect. No setup keys remain. The two expected TCP paths work, and the two checks on port 8444 fail.
- The proxy reads the current controller leaf and unchanged broker CA through a read-only mount. Its registration and both service IDs stay the same. Check the target peers, ports, group restrictions and upstream TLS settings.
- All five signed-out requests require S256 sign-in, including the wake request with a supplied identity header. The issuer is the lab controller. The probes finish before authentication.
- At the end only the original three services run. No temporary clients, desktop group, active registration, service routes, cluster or working directories remain. The final verification also uses the original ephemeral enrollment flow.

The [test record](../TESTING.md#december-22-proxy-registration-across-controller-rotation) covers normal rollback and an injected exception. After a hard stop, follow the [controller recovery procedure](#rehearse-controller-certificate-rotation-with-a-real-guest) first. Confirm the operator, profile fingerprint and original served certificate. Inspect the private lab for an interrupted run before retrying. Match any leftover proxy to the random `dod-rotation-` name, profile label and `private/proxy-test-*` mount. Match peer containers by the same run's `dod.netbird.test` label and their enrollment records. Remove only confirmed fixtures, including the two service records, temporary registration and cluster, peer records, remaining one-use keys and empty temporary group. Verify no mounts still reference the temporary files before retiring them. Stop and reconcile any ambiguity. Leave the controller volume and recovery owner intact.

### Test both Caddy paths through a trust change

This extends the [registered proxy rehearsal](#check-registered-proxy-and-peer-recovery) with two real Caddy processes. Use the same empty lab, with the profile's HTTPS port free on the two loopback addresses. Run this command in place of `rehearse-proxy-tls` for a complete proxy and gateway check.

```sh
set -eu
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" rehearse-gateway-tls
python3 -B pilot/local-controller "$CONTROL" verify
```

The harness stages the current platform-aware profile reader, route generator and both Caddyfiles in the VM. It uses the pinned controller Caddy image and private test certificates. Certificate issuance and the clinical Unix socket import are omitted. Only loopback listeners are opened. Each TLS hop verifies its own peer. The outer Caddy stays running throughout both changes. The inner gateway keeps its old read-only controller pin until the test confirms the login failure from both addresses. It is then recreated with the current pin.

On **each** switch expect a successful TLS probe and a valid workspace redirect alongside a 502 response from login discovery, followed by successful discovery, blocked private routes and five signed-out redirects per path. The same [pre-DNS check](CADDY.md#verify-and-roll-back) used on a candidate must reject the stale pin. For hard interruptions, include the two test Caddy containers in the [run-specific cleanup](#check-registered-proxy-and-peer-recovery). Confirm the loopback listeners are gone. Never remove the controller's own Caddy.

See the [recorded result](../TESTING.md#december-22-direct-and-platform-caddy-during-controller-rotation). This exercise does not issue a public certificate, configure Google or start an employee desktop.

### Stop or restart the lab

After verifying no test is active, use `limactl stop "$CONTROL"` for a graceful shutdown of just the lab VM. Run `wake` to start it again. To exercise Docker restart policies independently, use `limactl start --tty=false "$CONTROL"` followed by `health` and `check`. To stop only the empty lab containers, use `python3 -B pilot/local-controller "$CONTROL" sleep`. An explicit Compose stop persists until `wake`. Do not run `down -v`, clone a configured identity, or remove the retained disks.

### Recover from Docker startup order

Management joins Caddy's network namespace. Docker can restore management before Caddy after a Linux restart. The resulting Docker error names the Caddy container, and management stays down even with the `unless-stopped` policy.

New labs install `dod-controller-resume.service` during `retain`. To add it to an existing **idle** lab with a pinned host key, start with all three services running. If the lab is already stuck, run `wake` once first. Installation requires a valid [owner token](#maintain-the-lab-token) to prove the lab is empty. Boot recovery uses no admin API credential.

```sh
python3 -B pilot/local-controller "$CONTROL" install-recovery
limactl shell --workdir=/tmp "$CONTROL" -- systemctl is-enabled dod-controller-resume.service
limactl shell --workdir=/tmp "$CONTROL" -- sudo -n journalctl -b -u dod-controller-resume.service --no-pager
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" check
```

The one-shot runs as the locked lab owner after Docker starts. It checks the lab fingerprint, original Compose file, three pinned images, restart policies, loopback binding and disabled bootstrap. It starts only the existing management container if Docker reports exit 128 with the exact failed network join to the running Caddy ID and the dashboard is running. It then verifies the HTTPS issuer. The service leaves normal starts and explicit stops alone. An unrelated error, changed profile or active certificate rehearsal requires operator review. The service never pulls images, recreates the stack or changes the database.

To check recovery, use the [restart drill](#rehearse-local-supervision-and-both-gateway-layouts). Read the current boot journal before using `wake`, which would mask a failure. Expect a successful one-shot to return to inactive. The [test record](../TESTING.md#december-22-controller-startup-order) distinguishes normal starts from forced recovery.

For rollback, disable just the lab service. The original Docker restart policies remain in effect.

```sh
limactl shell --workdir=/tmp "$CONTROL" -- sudo -n systemctl disable --now dod-controller-resume.service
```

Reinstalling identical files re-enables the service. The installer refuses to overwrite changes. Before an upgrade, compare and archive the existing root-owned `/etc/systemd/system/dod-controller-resume.service` and `/usr/local/lib/dod-controller-resume.py` inside the lab VM, move the old files aside and repeat installation. Keep the employee controller separate.

## First installation on another Mac

Start from a commissioned profile and a recent Lima installation at the path used by the [supervisor](workspace.py). Select a new, unused `CONTROL` and an existing absolute, owner-only `DISK_ROOT` on the mounted storage volume. Allow more than 20 GiB free there for the virtual disk and storage reserve, and more than 8 GiB free on the home volume for staging.

```sh
umask 077
limactl validate pilot/controller.yaml
python3 -B pilot/local-controller "$CONTROL" create --disk-root "$DISK_ROOT"
python3 -B pilot/local-controller "$CONTROL" pull
python3 -B pilot/local-controller "$CONTROL" init
python3 -B pilot/local-controller "$CONTROL" retain
python3 -B pilot/local-controller "$CONTROL" health
python3 -B pilot/local-controller "$CONTROL" verify
```

`create` uses the [pinned Debian Arm64 image](controller.yaml), with no shared host directories or automatic port forwarding. It copies the new stopped disk to a new private folder, compares it byte for byte, then points Lima at the verified copy. [Bootstrap](bootstrap-controller) installs Docker and Compose from Debian packages. A preexisting VM, destination folder or unexpected template stops setup. Inspect a partial installation before recovery. On a new VM where only package installation failed, confirm the exact template, machine and disk, then rerun just the package step.

```sh
limactl shell --workdir=/tmp "$CONTROL" -- sudo -n bash -s -- "lima-$CONTROL" <pilot/bootstrap-controller
```

`pull` checks the pinned Linux Arm64 images, downloading missing digests. `init` creates a separate owner, keys and local-only controller using the site ports and reserved `.invalid` names. It refuses an existing installation. `retain` checks the empty lab before enabling service recovery. No employee secrets, enrollments or Google connector are imported. See the [test record](../TESTING.md#december-22-local-netbird-controller) for the scope of verification.

## Rehearse local supervision and both gateway layouts

`init` pins the guest host key on first installation. Use `pin` on an existing trusted local lab before the first supervisor test. The command reads the public key through Lima, stores it under the Mac profile directory and refuses to replace a different key. The supervisor validates the VM template, retained disk before starting a stopped VM, local port, SSH host key and reported hostname. A changed identity requires investigation.

```sh
python3 -B pilot/local-controller "$CONTROL" pin
python3 -B pilot/local-controller "$CONTROL" supervise-check
```

For a restart drill, first confirm the lab is idle and containers are configured to resume. Stop only that VM with `limactl stop "$CONTROL"`. Repeat `supervise-check` and `check`. An explicit Compose stop still needs `wake`. This exercise leaves the Mac login agents on the installed employee site.

- [Build and retain the Caddy image](CADDY.md#rebuild-and-test-on-apple-silicon) to validate the direct gateway and a private platform in front of it. The Cloudflare-enabled image is separate from the controller's internal listener. [Reuse its full image ID](CADDY.md#repeat-with-the-saved-image) to repeat both route and reload checks without another build.
- Set `DOD_PAIR_CONTROLLER="$CONTROL"` for the [two-clinician tests](../sso/module-tests/README.md#test-the-private-proxy-with-two-clinicians). The isolated proxy runs locally. The two Flutter VMs use the retained manager. Unset the variable to use the installed controller again.

## Prepare a separate controller operator

The first lab keeps its own NetBird identity and uses a locked Docker owner. To rehearse the employee tools, use a second, empty Linux VM where the SSH login owns the controller files, Docker access and private clinic sockets. The pinned reverse proxy runs as Linux UID 1000. The [installer](local-controller) sets this UID in the new VM only. Never change the Mac login, give other users access to a private key or repurpose the original lab.

The new VM uses the same CPU, RAM and disk limits as the first lab. Keep the parked VM stopped between trials to release its RAM. The [disk requirements](#first-installation-on-another-mac) apply to each new VM. The Mac supervisor runs only the installed site automatically. The manual candidate checks can start their own VM.

### First setup

Run from the kiosk checkout on a Mac with the original site installed. Export `NEXT` as an unused Lima name, `OPERATOR` as a new Linux login, `CANDIDATE` as an unused absolute file path under a private directory and `DISK_ROOT` as the existing private directory on the mounted storage volume. Use a lowercase login starting with a letter. The remaining characters can be letters, digits, hyphens or underscores, up to 31 characters total. Treat the account as privileged because it can use Docker and sudo.

```sh
umask 077
export NEXT OPERATOR CANDIDATE DISK_ROOT
python3 -B - <<'PY'
from dataclasses import replace
from pathlib import Path
import json, os
from pilot import deployment
site = deployment.load()
target = replace(site, controller_transport="lima", controller=os.environ["NEXT"],
                 ssh_user=os.environ["OPERATOR"], assignment="https",
                 zone="example.invalid", domain="operator.example.invalid",
                 platform_ip="", additional_desktops=(), peer_prefix="operator-preview")
path = Path(os.environ["CANDIDATE"])
if not path.is_absolute() or path.parent.stat().st_mode & 0o077:
    raise ValueError("Use a private directory and an absolute filename")
with path.open("x") as out:
    json.dump(target.settings(), out, indent=2)
PY
python3 -B pilot/deployment.py plan "$CANDIDATE"
python3 -B pilot/local-controller "$NEXT" create-operator --candidate "$CANDIDATE" --disk-root "$DISK_ROOT"
python3 -B pilot/local-controller "$NEXT" pull-operator --candidate "$CANDIDATE"
```

This creates a synthetic profile. The script derives the other settings from the installed site and imports no credentials. The installer verifies the new disk, renders the template with the requested login and home, installs Docker, and pins the VM's host key. It refuses a preexisting disk, pin, VM or the installed controller and manager names. A changed template, login, UID, home or host key stops the check. Run `pull-operator` again to fetch missing pinned images. Use a fresh SSH connection after group membership changes. An earlier Lima shell can still lack the Docker group until reconnect.

### Repeat the checks

The December 22 candidate was `dod-controller-next` with profile `candidates/controller-operator.json` under the private Mac pilot directory. These values are per installation. Use the name and file selected during first setup.

```sh
python3 -B pilot/local-controller "$NEXT" check-operator --candidate "$CANDIDATE"
python3 -B pilot/local-controller "$NEXT" verify-operator --candidate "$CANDIDATE"
```

- `check-operator` checks the pinned SSH connection, operator identity, home permissions, local Docker daemon and tunnel device. It needs no Google or NetBird login.
- `verify-operator` checks the reserved example zone, cached digests and empty Docker inventory. It creates a private, temporary Compose project, checks device authorization, four peers, service policy and the signed-out reverse proxy. The one-day bootstrap token and controller database belong only to that run. Cleanup targets the random test project. The VM, image cache, original lab and test scripts stay available. After an interruption inspect any remaining project before retrying. Never prune Docker to clear a failure.
- For the [direct and platform gateway tests](CADDY.md#rebuild-and-test-on-apple-silicon) use the verified Arm64 binary. Record the full image ID on the first pass and use it on subsequent runs. The two Docker engines have independent image stores.

```sh
python3 -B pilot/local-controller "$NEXT" edge-operator --candidate "$CANDIDATE" --binary "$BUILDROOT/caddy"
# On later runs use the saved full image ID from this candidate.
python3 -B pilot/local-controller "$NEXT" edge-operator --candidate "$CANDIDATE" --image "$OPERATOR_EDGE_IMAGE"
```

Both exercises require an empty machine with no existing containers, volumes or employee service directories. Run them sequentially. For [two Flutter desktops](../sso/module-tests/README.md#exercise-both-flutter-desktops-against-the-empty-clinic), export `DOD_PAIR_CONTROLLER="$NEXT"` in the test shell and run both assignment orders. The clinic test uses a separate offline Caddy with Unix sockets. It supplies synthetic identities. Unset the variable afterward. Check that both test guests stopped and the controller has no remaining test containers.

### Check both browser paths from the Mac

Run this separately on the same empty candidate using the synthetic profile from [first setup](#first-setup). It uses the pinned controller images. No Cloudflare credentials, DNS changes, browser settings or Mac trust store changes are needed.

```sh
python3 -B pilot/local-controller "$NEXT" browser-operator --candidate "$CANDIDATE"
```

The command starts a temporary NetBird controller, four peers and a registered proxy. From the Mac it sends HTTPS requests over two private Unix sockets through the pinned SSH connection. Inside the VM, one path reaches workspace Caddy directly at `127.0.0.3`. The other goes through platform Caddy at `127.0.0.2`. Both addresses are reserved for this test. Never forward browser requests to `127.0.0.1`, where Caddy allows private clinic operations.

Expect a pass for each path and a cleanup message. Each path verifies the hostnames and its own temporary certificate, checks NetBird discovery and five sign-in redirects including wake, rejects the other gateway's certificate and checks that private routes stay blocked. A successful TLS probe and redirect alone can hide an unavailable issuer. On failure inspect the disposable project before retrying.

This is a [signed-out HTTPS test](../TESTING.md#december-22-mac-gateway-entry) with a local issuer and reserved names. A real browser login still needs a reachable private listener, a trusted site certificate and the employee Google connector.

### Choose how to reach the Mac

Use the first command for local development. It tests a real HTTPS port on the Mac without Tailscale or a second computer. The Mac connects to its own Linux VM through Lima's pinned SSH connection. NetBird still checks desktop access inside the lab.

| Where the browser would run | How the test reaches Caddy | When to use it |
| --- | --- | --- |
| Same Mac | Mac loopback → local controller VM | Local development and repeatable tests |
| A phone or another workstation | Mac's existing private VPN address → local controller VM | Optional reachability test for remote clients with permission to use that address and port |
| Behind the existing platform | [Platform Caddy](CADDY.md) → workspace Caddy → NetBird proxy | Keep the existing platform entry point when deploying there |

Each command also runs the private socket checks. Choose a free `https_port` above 1023 in the synthetic profile. The listener opens only during each test, with one gateway at a time. The command checks the listening process and exact bind address, then checks that it can reclaim the port. It refuses to use the VM's private clinic listener. Mac loopback and VM loopback are separate.

```sh
python3 -B pilot/local-controller "$NEXT" loopback-operator --candidate "$CANDIDATE"
```

The Mac uses `127.0.0.1` with the lab hostname for TLS and HTTP. This tests the request path. Browser DNS resolution, public certificate issuance, Google MFA and an employee session still require a separate installation. Do not point employee names at the rehearsal or add a trust exception.

#### Optional remote access

Only use these commands on a tailnet whose access rules permit sharing this synthetic test with the intended clients. The test listens briefly on the Mac's Tailscale IPv4 address. Other devices allowed by the network policy can reach that port during the test. The existing Serve and Funnel configuration stays unchanged. A port already assigned there stops this test. No additional VPN client runs in the VM.

```sh
# Check the Mac's own VPN address from the Mac.
python3 -B pilot/local-controller "$NEXT" vpn-operator --candidate "$CANDIDATE"
# Independently prove reachability from the installed remote Linux host.
python3 -B pilot/local-controller "$NEXT" vpn-operator --candidate "$CANDIDATE" --from-controller
```

Skip `--from-controller` when the employee controller is bound locally. The second command needs a remote pilot with working pinned SSH. It runs a small read-only probe in memory on that host. The probe checks the HTTPS certificate and hostname, discovery response status and denial of a private clinic request. Only the Mac serves the synthetic workspace. Use the [local command](#choose-how-to-reach-the-mac) for routine development. See the [test evidence](../TESTING.md#december-22-local-and-remote-browser-access).

### Park the candidate

After all tests are idle, park only the candidate with `limactl stop "$NEXT"`. Repeat `check-operator` to test a cold Linux start. The [observed results](../TESTING.md#december-22-mac-controller-operator) cover both Linux identities, Caddy and the paired clinic. The candidate has no permanent network identity, employee listener or private CA. It is ready for another rehearsal.

## Moving the employee bookmark later

The [offline controller transfer](CONTROLLER-MOVE.md) has already run on the retained single-desktop site. Its dedicated VM has the enrolled credentials and must never be used for a lab exercise. See the [verified result](../TESTING.md#december-22-employee-workspace-on-one-mac). The alternative below commissions a new deployment.

1. Keep the distributed installation as a rollback target. Choose a tested offline migration or a separate site with fresh identities. Never run two copies of a controller database. Leave this synthetic lab available for future tests.
2. Provide a private listener reachable before NetBird sign-in. Select [direct or platform Caddy](CADDY.md). The [operator setup](#prepare-a-separate-controller-operator) aligns the controller login, proxy UID and permissions. Use a separate, reviewed employee profile. Never transfer rehearsal keys or use an example domain as a live issuer. The current gateway installer expects a Tailscale address on the Linux gateway. The Mac's own VPN address does not automatically belong to its VM.
3. The supervisor accepts `"controller_transport": "lima"`, with `controller` set to the separate VM name and `ssh_user` set to its Lima login. Pin the host while it is still separate from the installed site. Verify the private gateway, clinic sockets, route reader, proxy and the [full profile](SETUP.md#configure-a-site) on the candidate. The default remote transport remains available. The lab commands intentionally refuse a commissioned employee controller.
4. Commission the matching controller, manager and guests before installing the candidate supervisor. Rehearse the generated issuer and Google callbacks, login with enforced MFA, OpenEMR search, logout, unassigned denial, VM recovery and rollback. Test with Alienware unavailable before retiring any dependency. The Mac reboot remains deferred.
