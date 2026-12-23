# Copy a retained controller onto the Mac

This procedure is for an idle, single-desktop HTTPS pilot with a separate Linux controller. It preserves the enrolled Google connector, issuer, peer registrations, employee groups, broker identity, OpenEMR module, callback URLs and bookmark. It changes which machine serves the site. Keep the original Linux host available for recovery.

The Mac profile and enrolled computers keep the original deployment fingerprint. The operator-only `controller-local.json` binds that exact fingerprint to a verified Lima login and host key. An invalid binding stops the connection. A binding does not create another NetBird identity. [Remote access](LOCAL-CONTROLLER.md#optional-remote-access) and [platform Caddy](CADDY.md) are separate options. This procedure does **not** switch remote workstations or phones. Other clients that still resolve the old address cannot use the parked Linux service.

## Operating a transferred site

The [retained pilot has already moved](../TESTING.md#december-22-employee-workspace-on-one-mac). Use the existing bookmark on the Mac. **Do not run the move launcher again.** Keep the manager disk mounted and unlocked, the controller disk on its encrypted volume and the macOS user logged in. The supervisor starts the two Linux VMs and restores the private connections. Both assigned desktops normally sleep until requested. An operator does not have to prepare it first.

The Mac resolves the workspace, login, clinic and both desktop names locally. The browser reaches the dedicated controller over loopback and pinned SSH. NetBird still authorizes each employee. Google sign-in and Directory need internet access. The controller VM, broker and guest retain their own private trust. Tailscale and the former Linux host can be offline. A phone or a second computer requires a separate private access path.

From `examples/openemr-kiosk`, check the installed site. Adjust the MariaDB client path for the local installation.

```sh
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py routes
python3 -B pilot/check-employee-routes --installed
python3 -B pilot/workspace.py certificates
```

Expect 19 service checks and one signed-out bookmark check plus four per desktop. The current two-application deployment has nine signed-out routes. The separate certificate command reports exit 2 when renewal is due within 30 days. Read the individual dates. Schedule a [coordinated controller trust update](SETUP.md#check-the-controller-trust-copies) separately from browser certificate renewal. Renew the browser names with scoped DNS access before the earliest expiry, validate the replacement names and chains and retain a rollback copy. The copied gateway has no DNS credential. Its browser certificates require manual replacement. Recheck every served name and the dashboard after a change.

When all assigned VMs are stopped and the clinic is idle, run `python3 -B -m pilot.controller_move google` to check the live request through Google's signed-out page. If the desktop is running, use `python3 -B pilot/controller_check.py` to compare the mounted trust and all available peer paths. The latter returns 3 when a sleeping guest cannot be checked. Neither command authenticates an employee.

For an employee test, open the saved bookmark and select the assigned Workspace account. If Safari shows “Check your Google account” without a new sign-in, open the same bookmark in a new Private Window. Complete Google MFA. Expect **My applications** for an employee with two approved assignments. Check that neither VM starts until an application is selected. Open **Workspace status** and verify the clinic token counts do not increase. End that session and allow the guest to shut down before opening **OpenEMR** on a memory-constrained manager. Review any practice permissions. On the empty test clinic, open Patient List and search for `labtest`. Choose End Session. Expect “Your desktop is closed.” Follow the [session checks](SETUP.md#time-a-fresh-employee-login) to verify token revocation and cleanup. Closing a tab alone does not prove either.

Keep the original six containers stopped with restart disabled. Preserve the original volume, the archives, the private binding, the host key and the active controller's current data. The old copy is a recovery reference. It becomes stale as soon as state changes on the Mac. See [interrupted transfer](#interrupted-transfer) before considering any rollback.

### Check a phone over the existing private VPN

The regular bookmark on this Mac works without a VPN. Use the optional [mobile check](mobile_check.py) only for a transferred employee pilot and an existing Tailscale network. It leaves the local supervisor, Google client registrations, NetBird policies and [platform Caddy option](CADDY.md) in place. Run it from the same checkout and environment as the health checks above.

1. Run the Mac self-check. It binds only the Mac's VPN IPv4 address and the deployed HTTPS port, admits the Mac itself and forwards TLS over pinned SSH to the browser listener on the controller. It checks the real certificate for each configured name, login discovery, signed-out redirects and denied clinical routes. It then stops listening. No phone is selected.

   ```sh
   python3 -B -m pilot.mobile_check
   ```

2. Review the exact name mappings privately. The Mac hosts override affects only the Mac. A phone needs the normal site names to resolve to the Mac VPN address before login, including the clinic callback and every desktop name. The preview prints a DNS zone fragment on the operator's terminal. It writes no records.

   ```sh
   python3 -B -m pilot.mobile_check --dns-preview
   ```

   Use a private DNS view for the test device or a separately reviewed [restricted nameserver](https://tailscale.com/docs/reference/dns-in-tailscale) for the pilot domain. Preserve unrelated records and the original values for rollback. Avoid changing a shared zone to point at a temporary listener. Verify what the phone uses, including exit-node or private DNS settings. Set `RESOLVER` to the private IPv4 address of the resolver serving that view. The check queries it directly and rejects aliases, stale addresses, unexpected IPv6 answers and errors.

   ```sh
   python3 -B -m pilot.mobile_check --check-dns "$RESOLVER"
   ```

3. Select the **specific test phone** by stable device ID from the operator's Tailscale inventory. Verify ownership, VPN access to the Mac and port, and the intended Google assignment. Keep the ID and network details private. Set `DEVICE` to that ID. Use an online iOS or Android peer. No changes to Serve, Funnel, VPN ACLs or Google MFA are needed by this command.

   ```sh
   python3 -B -m pilot.mobile_check --check-dns "$RESOLVER" --device "$DEVICE" --seconds 300
   ```

4. Wait for the device prompt. The test first admits only the Mac, closes those streams and then admits only the chosen source IPv4. It periodically rechecks the device ID, address, online status and Mac binding. The transport check cannot authenticate an employee. Sign in on the phone using the saved HTTPS bookmark. Verify the correct Google identity, OpenEMR search, orientation, keyboard, pointer and logout. Record the OS and browser version. Stop on a certificate warning.
5. Sign out before the window closes. The allowed range is 60–600 seconds. Closing the relay or pressing Control-C disconnects the browser and does not revoke the user grant. Check [session cleanup](SETUP.md#check-session-cleanup), remove the temporary DNS view and recheck the Mac bookmark. Use the [synthetic rehearsal](LOCAL-CONTROLLER.md#optional-remote-access) for work that does not require the real employee gateway.

### Verify the original transfer files

Run `python3 -B -m pilot.controller_move baseline-check` on the Mac with the dedicated Linux VM running. It compares the code, configuration and cold database archives with the copies in the VM over pinned SSH. It checks the deployment and proxy identity, code layout and SQLite integrity in a temporary private directory. It never opens the active database or changes service state.

The two copies share a physical Mac. They establish the pre-login baseline and cannot protect against loss of that machine. A passing check cannot establish current approvals or revocations. Keep the latest controller data with its matching private configuration before changing trust or planning recovery. Never use the transfer files alone to roll back an active site.

### Capture the current controller

For the transferred pilot with one clinical desktop and up to one application assigned to that same employee, use the [snapshot tool](controller_snapshot.py) during an idle window. Run from the kiosk checkout as the pilot owner with the same MariaDB client path as above. Leave the dedicated Linux VM, Mac agents and management services up. All assigned desktops must be asleep, with no pending sign-in, grant, persistent approval or unrevoked clinic token. Pause other administration until it finishes.

```sh
python3 -B -m pilot.controller_snapshot --capture
```

The tool checks the installed profile, matching deployment code, browser certificate copies and local controller before capture. The [reader](snapshot_reader.py) runs in the existing non-networked, read-only Linux helper. It holds overlapping SQLite read transactions while copying the pages into memory. It closes those transactions before streaming the archive over the pinned SSH connection. The operator checks the inventory and the clinic again before publishing a validated directory. There is no Compose stop, enrollment or live restore.

Use the UTC identifier printed on success as `SNAPSHOT`. Recheck it from the Mac without starting any VM or contacting the controller.

```sh
python3 -B -m pilot.controller_snapshot --verify "$SNAPSHOT"
```

Verification reads the privately stored files, checks the site fingerprint and SHA-256 manifest, validates the code layout and configuration, checks every SQLite database and reads the archived Google connector, registered proxy, launcher and desktop access groups and eligible owner. It uses private scratch files and prints no account names. This proves what the saved configuration contained. Current Directory access and live route checks are still required before opening a restored service.

- Copies are stored under `~/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/controller-local/snapshots/`. Each successful invocation retains another private directory. There is no automatic deletion. Check disk capacity before repeating.
- This version expects the tested file inventory, rollback journals in DELETE mode, at most 24 MiB of SQLite files and 192 MiB total input. It requires at least 2 GiB of free space. If an active writer changes the inventory, wait for a quiet interval and retry. Investigate persistent failures and changed TLS material before retrying. Do not relax file checks or switch the live journal mode.
- The snapshot includes sensitive keys, identity data and access records. Keep it encrypted and out of Git. It covers the controller only. Preserve the manager, clinical app, Mac binding and operational backups separately. Two directories on the same Mac share a failure domain. An independent encrypted backup and a rehearsal on a separate host are still needed.
- Before a reverse migration, drain access and take a final cold backup. Reconcile offboarding and revoked access against current records before allowing sign-ins. Never start an overlapping controller identity.

### Rehearse recovery in a separate Linux VM

Start with a fresh, verified snapshot of the transferred site. Set `CANDIDATE` to the absolute path of a [separate controller profile](LOCAL-CONTROLLER.md#prepare-a-separate-controller-operator) in the synthetic `example.invalid` zone. Use a dedicated empty VM with pinned SSH, no host shares, no swap, Docker, the pinned NetBird server image already cached and the Python cryptography package. This VM handles sensitive data. Keep the active controller running. Use the same working directory and client path as above.

```sh
python3 -B -m pilot.controller_restore --candidate "$CANDIDATE" --snapshot "$SNAPSHOT"
```

The operator rechecks the snapshot and streams the private configuration and database files into Linux shared memory. Three temporary servers boot in sequence with no external network, host ports or Docker logs. Each must serve discovery over its own loopback. The second boot uses three new secrets and the third restores the original inputs. Require the encrypted field checks and scratch cleanup to pass. This drill does not exercise public DNS, a Google login, the manager or loss of the whole Mac.

### Rehearse with an enrolled application before publishing it

After enrolling one extra application VM, capture a fresh snapshot and verify it as above. Use `LAB` for the dedicated empty controller VM profile described above and `CANDIDATE` for the proposed employee deployment from the [application review](EMPLOYEES.md#match-the-current-tester-to-one-proposed-application). These are different files. Run from the kiosk checkout.

```sh
python3 -B -m pilot.controller_restore --candidate "$LAB" --snapshot "$SNAPSHOT" \
  --staged-application "$CANDIDATE"
```

With only the clinical desktop in the deployed profile the default drill requires three permanent peers. This option checks exactly four against the two profiles. It verifies distinct NetBird addresses, the expected peer groups, the absence of the proposed access group and the original two HTTPS services with exactly four targets. Unexpected network routes, routers or resources stop the drill. A failure at `step=schema` can indicate a changed assignment. Check the snapshot and profiles before retrying. Never remove a peer to make an old drill pass.

Only the isolated VM uses this option. The live key rotation procedure below still requires the original three-peer layout. After publication, capture again under the installed profile. Run the regular recovery drill without either application flag. It checks the shared Google assignment, the three service groups, seven exact targets, four permanent peers and three service keys. For an additional **credentialing administrator**, start with the installed two-app profile and the [reviewed three-desktop proposal](EMPLOYEES.md#assign-a-read-only-credentialing-desktop) in `CANDIDATE`. Use the same `LAB` and command above. The drill requires exactly five enrolled peers and the original three services with seven targets. Both live desktops must have one owner. The additional peer must have no service or access group. These checks cover staging a third desktop. Backing up a live three-desktop release and rotating its live keys require separate verification.

### Rehearse a grant and withdrawal against the NetBird API

Complete the [application review](EMPLOYEES.md#match-the-current-tester-to-one-proposed-application) or the [credentialing VM installation and network checks](EMPLOYEES.md#retain-the-inactive-credentialing-network) first. This optional extension needs the same empty lab, one staged guest and a **fresh** snapshot. Have the lab ready before capture. The NetBird 0.85.2 service manager checks that a proxy reported in the previous two minutes. The offline copy relies on the last saved heartbeat. It never starts a second proxy or changes timestamps. Run these commands together from the kiosk checkout with the clinic dependencies on PATH.

```sh
(
  set -euo pipefail
  SNAPSHOT=$(python3 -B -m pilot.controller_snapshot --capture | awk '/^Controller snapshot saved / {print $4}')
  test -n "$SNAPSHOT"
  python3 -B -m pilot.controller_restore --candidate "$LAB" --snapshot "$SNAPSHOT" \
    --staged-application "$CANDIDATE" --rehearse-access
)
```

Only this option transfers the snapshot's recovery login to the dedicated VM over the pinned SSH pipe. The operator uses private RAM storage outside the container and sends requests to the container's own loopback using standard input. The container has no external network, published ports or Docker logs. The operator checks the local owner and the original Google assignment before writing to the copy. A cold start can omit the provider switch link in the local login form. Only the offline login accepts an empty link. The redirect, state, form action and PKCE checks remain in force.

The [drill](../netbird/access_trial.py) runs five isolated boots.

1. For the first extra application the existing tester receives the new grant. For credentialing, the operator inserts one synthetic blocked, pending reviewer into the **stopped RAM copy only**. The offline server approves this user through its API. It grants the reviewer workspace entry and the new desktop only. Both original assignments stay with the clinician. The operator reads the API after each change, compares the workspace reader's independent result and saves a cold copy in RAM.
2. Boot with replacement keys. Verify the original owners and all targets. The credentialing case has four services, ten targets and separate identity checks for both employees. Swapping their assignments must fail even when the group counts still match.
3. Restore the cold copy with the original keys. Sign in again as the recovery owner. Withdraw the grant before deleting the recorded service and group. Block the synthetic reviewer and verify the clinician retains both desktops.
4. Boot a clean copy of the original backup with replacement keys.
5. Restore that original backup with its original keys. Confirm the scratch data is gone.

A failure discards the disposable copy. If the drill stops at `step=access-proxy`, check the live proxy and snapshot age. Use a fresh capture if the saved heartbeat expired. Remember that each capture retains a private backup.

The [access operator](../netbird/application_access.py) makes at most one API change per call. It reopens a private receipt between changes and compares the original user permissions, guest identities, peer addresses and service IDs. The receipt holds only digests, newly created IDs and progress. A changed or blocked account stops the operation. Withdrawal can also start before the grant completes. A missing create response leaves the new ID unconfirmed. Stop and inspect the controller before recovery. Never adopt or delete a matching name on its own. The drill keeps this receipt in RAM outside the server container and discards it with the copy.

A pass establishes the configuration changes and their reversal on the copy. The offline proxy cannot forward traffic or report a new service as active. It cannot enroll a real Google identity. Check the live manager plan, complete the [administrator enrollment](EMPLOYEES.md#request-a-pending-netbird-account-on-the-mac) for credentialing, then verify both employees and withdrawal during a session after a coordinated release. Keep the administrator registration disabled until that release.

### Rotate keys and controller trust

Use only on the transferred single-desktop pilot with the reviewed NetBird 0.85.2 image and database layout. Schedule downtime, keep testers out and suspend other administration. Run the drill first. Keep the desktop **asleep** during key maintenance. The first command checks readiness. The second changes credentials and invalidates existing controller cookies.

```sh
python3 -B -m pilot.controller_maintenance keys
python3 -B -m pilot.controller_maintenance keys --apply --candidate "$CANDIDATE" --snapshot "$SNAPSHOT"
python3 -B -m pilot.controller_snapshot --capture
```

The operator repeats the isolated drill, compares the private inputs and pauses launches. The controller saves a cold copy under `/root/dod-before-keys-*`, checks a staged database with newly encrypted fields, changes the storage, relay and cookie keys together and verifies service recovery. Preserve configuration and database as a pair. Record the **new** snapshot identifier after each change. Restrict and encrypt all old copies, including any parked service.

Rotate the localhost controller certificate separately. This time the assigned guest must be **running and idle** so every peer can receive the replacement pin. Check the [trust inventory](SETUP.md#check-the-controller-trust-copies) before and after. Omit the apply command when only inspecting readiness.

```sh
python3 -B pilot/workspace.py start
python3 -B -m pilot.controller_maintenance trust
python3 -B -m pilot.controller_maintenance trust --apply --days 365
python3 -B pilot/controller_check.py
python3 -B pilot/renew-peers check
python3 -B pilot/workspace.py routes
python3 -B pilot/workspace.py certificates
```

The change stages both identities in `/root/dod-trust-*` on the controller, temporarily accepts both pins on the peers, checks the served certificate, then requires the replacement alone. A failed cutover attempts to restore the original trust. The browser certificates and broker CA have independent renewal schedules. Once the guest is confirmed idle, return it to sleep with `python3 -B pilot/workspace.py stop`, capture a new snapshot and repeat the isolated restore with that identifier.

If interrupted, preserve any `key-maintenance.json` or `trust-maintenance.json` in the private `controller-local` directory. Keep employees out. Check the service state, matching cold copy, served identity, peer pins and maintenance holds before recovery. A lost SSH reply leaves the result uncertain. Never discard the journal to force another attempt or reconnect a parked controller with retired secrets.

### Check automatic controller recovery

Reserve an idle maintenance window. Ask testers to stay out of the bookmark until the drill finishes. With the same shell and client path, first run the preflight. It requires a current, healthy supervisor report for this deployment, a running login agent, the correct pinned local controller, six services set to resume, the Linux recovery unit, an idle clinic, a stopped desktop and no pending sign-in.

```sh
python3 -B -m pilot.controller_move restart-check
```

The following command briefly interrupts access. It repeats the preflight and requests a graceful stop of **only** the dedicated Linux controller VM. Do not substitute a manager name or stop Docker services individually.

```sh
python3 -B -m pilot.controller_move restart-check --stop-controller
```

The Mac login agent must restore the controller independently. The drill allows 210 seconds after shutdown for a fresh local health sample. It verifies a new Linux boot through pinned SSH and repeats service and signed-out Google checks. It never starts the controller itself. If it times out, inspect the Mac login agent, installed binding, disk and Lima state. On the dedicated VM check Docker and `systemctl status dod-controller-resume.service`. Leave the original Linux host parked. This exercise is separate from the [Mac reboot test](SETUP.md#recovery-and-restart-drill).

## Prerequisites

- Run from `examples/openemr-kiosk` on the Mac that owns the existing pilot. Use the [retained site](SETUP.md#inventory-and-one-time-prerequisites), a current backup and a maintenance window. Stop testing while the copy runs. Keep the manager, clinic, agents and existing private controller running initially. Finish any [remote SSH approval](SETUP.md#recover-remote-controller-access) first.
- Use an encrypted local volume. The site data, TLS keys, controller configuration, registered proxy, database and rollback copies stay outside Git. Never share the archives. The dedicated VM uses Apple Silicon, two virtual CPUs, 2 GiB RAM and a sparse 12 GiB disk. Provide at least 20 GiB free. Leave the empty controller test VMs available separately.
- Prepare the [reviewed Arm64 Caddy binary](CADDY.md#rebuild-and-test-on-apple-silicon) and set `BUILDROOT` to its parent directory. Set `NEXT` to an unused VM name and `OPERATOR` to a new dedicated VM login. The examples require the Mac CLI tools, Lima, Bash, Python and the local MariaDB client. The VM uses UID 1000 for the proxy files.
- The retained pilot needs four distinct site names and an unused unprivileged HTTPS port on Mac loopback. Each transferred browser certificate must match its name and remain valid for more than a week. Check all expiry dates independently. This configuration serves the transferred certificates read-only. It does **not** copy a shared DNS API token or renew public certificates automatically. Plan a separate restricted DNS credential and renewal before expiry.

## Prepare the Mac without interrupting service

```sh
set -eu
umask 077
export NEXT OPERATOR BUILDROOT
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
export STORE="$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/controller-local"
mkdir -m 700 "$STORE"
mkdir -m 700 "$STORE/disks"
python3 -B - <<'PY'
from dataclasses import replace
from pathlib import Path
from pilot import deployment
import json,os
site = deployment.load()
folder = Path(os.environ["STORE"])
target = replace(site,controller_transport="lima",controller=os.environ["NEXT"],ssh_user=os.environ["OPERATOR"])
test = replace(target,zone="example.invalid",domain="migration.example.invalid")
for name,cfg in (("destination",target),("validation",test)):
    with (folder/(name+".json")).open("x") as f:
        json.dump(cfg.settings(),f,indent=2)
PY
python3 -B pilot/local-controller "$NEXT" create-operator --candidate "$STORE/destination.json" --disk-root "$STORE/disks" >"$STORE/bootstrap.log" 2>&1
python3 -B pilot/local-controller "$NEXT" pull-operator --candidate "$STORE/destination.json" >>"$STORE/bootstrap.log" 2>&1
python3 -B pilot/local-controller "$NEXT" edge-operator --candidate "$STORE/validation.json" --binary "$BUILDROOT/caddy" >"$STORE/edge.log" 2>&1
python3 -B pilot/update-agents --apply
python3 -B -m pilot.controller_move prepare
python3 -B -m pilot.controller_move stage
python3 -B -m pilot.controller_move preflight
```

Prepare runs against an empty VM and never starts a second manager. It copies the existing controller configuration, service registrations, browser keys and trust through pinned SSH, and verifies the private archives. The DNS credential, Docker daemon credentials, volatile sockets, old containers and runtime reader IDs are omitted. Stage starts Caddy, checks the four public certificate chains from both Linux and the Mac and confirms that browser requests cannot use the clinic's private routes. The new management container must remain in the **created** state with its restart policy set to **no**. The management restart policy changes only after the new controller and registered proxy pass their checks. Never run `compose up` on this controller to advance the copy.

## Resume a prepared transfer

After an interrupted approval or a normal pause, keep the same destination, disks and files. Start from the checkout on the Mac. Do not run the initial installation again. This preflight checks the original services and assignments, verifies the installed configuration and code, and temporarily opens only the browser port on Mac loopback. It sends no credentials to a browser and closes the temporary forward. It will start a stopped destination VM via the same code as the login agent.

```sh
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
python3 -B -m pilot.controller_move preflight
```

To repeat the [gateway restart check](../TESTING.md#december-22-retained-controller-copy) **before the transfer only**, first confirm the source is up, the destination is staged, and nobody is testing. Use the same `NEXT` value as during installation. Run `limactl stop "$NEXT"` and run preflight again. The three destination gateway services must return without running management. The lab commands refuse this VM once it has private employee files.

To exercise the actual archive and Docker volume commands without moving any enrolled data, run `PYTHONPATH=. python3 -B tests/controller_copy.py` from the kiosk checkout while staged. This creates two private scratch volumes, checks the six synthetic files after restore, refuses a second restore to the occupied volume, then removes the temporary data. It requires the destination management service to be inactive with restart disabled. Both ends of this test use the staged VM.

## Move during a quiet period

**Finder** — Double-click [Move OpenEMR to Mac.command](Move%20OpenEMR%20to%20Mac.command) in the checkout. The launcher lists the four names and waits for Return. Close the window before pressing Return to cancel. The macOS approval timer starts only after preflight succeeds. Stay at the Mac for any recovery prompt and keep Terminal open. The launcher runs the recovery, employee route and signed-out Google checks after the switch. Use the ordinary bookmark for normal work.

**Terminal** — To test the launcher without approval or a transfer, run `"pilot/Move OpenEMR to Mac.command" --check`. For a manual transfer, set the same MariaDB client path as above and run the command below, then follow the verification section.

```sh
python3 -B -m pilot.controller_move move
```

The move runs preflight again under a single operator lock. The Mac displays an administrator prompt to map **only** the four configured browser names to Mac loopback. Check the names using `python3 -B pilot/deployment.py plan`. Approve locally while the prompt is open. If it times out, follow the interrupted transfer checks below. The original hosts file is preserved under the private directory. The tool refuses changed or conflicting entries. No public DNS, Google project, browser, certificate authority or MFA settings change.

After confirmation, the tool rechecks the file hashes and confirms that the clinic and desktop are idle with no pending sign-in. It stops the six named pilot containers on the original machine and disables their automatic restart. The old data volume stays intact. It checks all SQLite databases in the cold archive before transfer to an empty destination volume, validates each restored file by SHA-256 and checks the source is still stopped before starting management. The proxy uses its existing registration. A new read-only route reader checks the transferred database. The migration uses the agent updater to close the clinic cleanly and reconnect through the pinned VM. The supervisor must report fresh, healthy results for the same site. The browser port reaches only the VM's browser listener. The private clinic endpoint stays on its own connection. Leave the six old pilot services stopped. Other workloads on the old host are independent.

## Verify after the agents reconnect

```sh
python3 -B -m pilot.controller_move recovery
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py routes
python3 -B pilot/check-employee-routes --installed
python3 -B -m pilot.controller_move google
```

The recovery command enables an unprivileged startup check for the known Docker namespace ordering failure. Check for 19 passing services, a stopped assigned guest, five signed-out redirects and Google accepting the configured request. The Google check stops at the signed-out sign-in page. Then use the ordinary bookmark with the approved employee, complete MFA, search the empty clinic, sign out and verify revocation and cleanup. Test the controller restart separately from the deferred macOS restart. Keep the rehearsal scripts.

## Interrupted transfer

1. Determine which side is active. Inspect `docker ps -a`, restart policies and the presence of the binding on the Mac. Never run both controllers against the same enrollment. If neither can be verified, leave the other side stopped.
2. Before the original stops, a canceled Mac prompt leaves the source unchanged. If only the hosts mapping changed and there is no binding, confirm the source is active and run `python3 -B -m pilot.controller_move restore-hosts`. Approve the restoration in macOS.
3. A failed database transfer attempts to stop the new controller first, then restore the original services and host mapping. Check the result. Retain the failed copy for investigation. Never prune the production disk or overwrite an existing volume.
4. After accepting live changes on the Mac, take a new cold backup and plan a reverse transfer before returning to the Linux host. A stale source database can lose new assignments or revive revoked access. Preserve the original for recovery until a tested replacement backup exists.
