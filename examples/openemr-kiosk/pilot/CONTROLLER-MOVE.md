# Copy a retained controller onto the Mac

This procedure is for an idle, single-desktop HTTPS pilot with a separate Linux controller. It preserves the enrolled Google connector, issuer, peer registrations, employee groups, broker identity, OpenEMR module, callback URLs and bookmark. It changes which machine serves the site. Keep the original Linux host available for recovery.

The Mac profile and enrolled computers keep the original deployment fingerprint. The operator-only `controller-local.json` binds that exact fingerprint to a verified Lima login and host key. An invalid binding stops the connection. A binding does not create another NetBird identity. [Remote access](LOCAL-CONTROLLER.md#optional-remote-access) and [platform Caddy](CADDY.md) are separate options. This procedure does **not** switch remote workstations or phones. Other clients that still resolve the old address cannot use the parked Linux service.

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

After confirmation, the tool rechecks the file hashes and confirms that the clinic and desktop are idle with no pending sign-in. It stops the six named pilot containers on the original machine and disables their automatic restart. The old data volume stays intact. It transfers a cold archive into an empty destination volume, validates each file by SHA-256 and checks the source is still stopped before starting management. The proxy uses its existing registration. A new read-only route reader checks the transferred database. The migration uses the agent updater to close the clinic cleanly and reconnect through the pinned VM. The supervisor must report fresh, healthy results for the same site. The browser port reaches only the VM's browser listener. The private clinic endpoint stays on its own connection. Leave the six old pilot services stopped. Other workloads on the old host are independent.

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
