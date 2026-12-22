# Workspace maintenance pilot

For the retained single-VM HTTPS pilot use the [advisory-only installer](../pilot/SETUP.md#schedule-advisory-checks) instead. It reads the existing QEMU guest agent and shares the scanner and state format. Do not run both schedulers on one manager.

This optional controller runs on the Debian 13 management peer beside the [broker](../proxmox/workspace.md). It uses systemd timers, local files and restricted SSH. It has no HTTP listener. The browser can request its assigned desktop and end a session. It cannot select an image, administer hosts or approve a switch.

| Command | Behavior |
| --- | --- |
| `watch` | Every six hours, retrieve public GitHub advisories for Selkies, NetBird, OpenEMR, Jitsi Meet and lib-jitsi-meet. The first run looks back 30 days. Review these notices against your deployment. Older issues require a separate baseline review. |
| `refresh` | Daily from 03:00 UTC, collect guest packages, signed kernel source version, reboot flag and image release. Compare Debian source versions locally with the Debian tracker and CISA KEV. Unreachable guests retain their last inventory, marked cached, and get rescanned. Guests are never woken for scans. |
| `status` | Show report ages, asset prefixes, release labels, findings, fingerprints and the active replacement phase. Times are Unix seconds. |
| `schedule`, `tick`, `switch`, `cancel` | Manage one prepared replacement at a time. The minute timer advances a scheduled drain. Only the operator can confirm NetBird routing and apply the new assignment. |

## Install in an isolated lab

Use trusted source on both sides. Keep a private backup of assignments, configuration and release records. Use separate restricted test peers, synthetic data and an operator with an independent recovery channel. Perform the initial software upgrade while desktops are idle. Installing the launcher stops the kiosk.

1. On each commissioned guest use the updated [assignment installer](../proxmox/workspace.md#bind-a-clone) or [EC2 procedure](../ec2/README.md#commission-and-assign). That verifies the machine and writes its assignment fingerprint to `/etc/dod-kiosk/asset`. Set `/etc/dod-kiosk/release` as root to one immutable image label, for example `trixie-arm64-20261220.1`. Record the matching image checksum privately. Never bake assignments, host keys or maintenance credentials into the template.
2. On the management machine install `python3-apt`, `openssh-client` and `ca-certificates` alongside the broker prerequisites. From the kiosk directory run `sudo ./broker/install-workspace` then `sudo ./maintenance/install`. The latter installs the controller and units with timers disabled on first installation.
3. Provision a dedicated management key pair privately. Keep the private key at `/etc/dod-fleet/id_ed25519` with mode 0600, owned by root. Only the management peer may reach guest SSH. Use a restricted forced command for its public key on each guest. The example below assumes the existing SSH policy permits this restricted root key. Do not enable passwords, unrestricted root access, general forwarding or public SSH. Keep existing recovery access separate. Replace the sample address and public key.

```text
from="100.95.63.20",restrict,command="/usr/bin/python3 -B /usr/local/lib/dod-kiosk/guest.py" ssh-ed25519 REPLACE_WITH_PUBLIC_KEY
```

4. Through the trusted guest console verify the guest SSH host public key and asset fingerprint. Add a line containing the full asset fingerprint, a space and the verified host public key to the manager's private `/etc/dod-fleet/known_hosts`. Never accept a key automatically. Each replacement requires a new asset entry. The forced command accepts inventory, drain and release requests for its own assignment only. SSH and the system login manager must identify the management session. Other administrator sessions block a switch.
5. From `/opt/dod-workspace` on the management machine run the following individually. Read the reports and connect systemd failure and stale-run monitoring to your existing operator alerts before enabling timers.

```sh
sudo python3 -B -m maintenance.fleet watch
sudo python3 -B -m maintenance.fleet refresh
sudo python3 -B -m maintenance.fleet status
sudo systemctl enable --now dod-fleet@watch.timer dod-fleet@refresh.timer dod-fleet@tick.timer
sudo systemctl list-timers 'dod-fleet@*'
```

Exit 10 means review needed. The unit deliberately reports a failed run so monitoring can distinguish a finding from a clean result. Look at `journalctl -u dod-fleet@refresh.service` and `journalctl -u dod-fleet@watch.service`. Other nonzero exits indicate errors. No email, issue or external notification is sent automatically. Check for missed timers and investigate any incomplete run.

Reports are root-only in `/var/lib/dod-fleet`. Each asset JSON includes the full package inventory, findings and unmatched source names. Keep private history before replacing reports. `refresh.json` tracks the latest scan and `upstream.json` retains advisory IDs, dates and review links. The manager downloads public feeds without sending package lists. It rejects Debian data older than three days and KEV releases older than 14 days. An unchanged but older feed can require investigation. Schedule enough memory for the full tracker. The lab scanner peaked near 510 MiB.

### Verify Arm64 boot files

Refresh the guest inventory code on both VMs before testing a switch. The Arm64 cloud layout requires a mounted FAT EFI partition, the signed Debian GRUB package and byte-for-byte matches for GRUB, shim, the key manager and the installed normal module. Both the default and Debian paths matter. A successful package install can leave stale EFI programs. A different, missing or unreadable file or a legacy inventory without this result blocks replacement. An alternative Arm64 boot layout needs its own verification before use. The AMD64 path retains its kernel and package checks and has no EFI coverage here.

This compares files within a guest, which can report its own state. It does not authenticate the contents of a compromised guest or prove Secure Boot is enabled. The [offline image test](../proxmox/IMAGE-UPDATE.md#build-and-verify-an-independent-debian-template) additionally compares both GRUB programs against a separate package archive verified against the signed index.

## Replace one workspace

1. Build and test a clean clone or AMI using the [maintenance procedure](../MAINTENANCE.md) and [test guide](../TESTING.md). Verify browser input, capture, session cleanup and protected visits separately. Use the standard bind command to place a new assignment in `/etc/dod-fleet/candidates` with the same filename as the active assignment. Keep the same email, host, proxy and provider and, for AWS, the same account and region. Use a new peer, VM identity and certificate. Keep the candidate inaccessible to employees while preparing it. Enroll it as above. Both guests must be reachable during maintenance.
2. Run `refresh` and `status`. Check that the latest completed `refresh.json` lists the candidate asset and the exact fingerprint of its live report. Repeat `refresh` if an older receipt lacks that list. The scan must be less than 24 hours old and cover both the booted Linux source version and Chromium. Inspect the candidate's full report, release identity, external advisories and test results. A report fingerprint covers inventory and findings. It is an operator review check, not a signature or proof of image provenance. Debian package matching can include dormant kernels and bundled code. A KEV match, a fixable Debian high-urgency finding, unknown running kernel, pending reboot, stale or cached evidence, or a changed report blocks promotion. The running kernel’s versioned image package must also match the installed Debian kernel metapackage for its flavour and architecture. The controller checks generic and cloud kernels on Arm64 and AMD64. An unknown selection or a one-time fallback to the older image requires review and blocks a switch even when the guest has no pending reboot flag. Resolve all other findings under the [response policy](../MAINTENANCE.md#proposed-schedule-and-response).
3. Notify the tester and choose a start time inside the approved maintenance window. Replace the sample values. The following schedules a start in 15 minutes. Only one plan can be active.

```sh
sudo python3 -B -m maintenance.fleet schedule 2101.json trixie-arm64-20261220.1 \
  REVIEWED_REPORT_FINGERPRINT --start "$(date -u -d '+15 minutes' +%s)"
sudo python3 -B -m maintenance.fleet status
```

4. The timer checks the candidate before draining the original. A start delayed by an hour is refused. The broker blocks new wake requests and the guest blocks new launches including reconnects. Existing streams, status and **End session** remain available. The existing 30-minute session deadline is unchanged. Draining waits for an inactive kiosk, no pending systemd job or cgroup, no profile or controller grants, and no other login or administrator hold. Close any persistent administrator SSH sessions. The guest marker also inhibits the optional idle shutdown timer. Failure to verify inactivity never triggers a forced stop.
5. At `awaiting-route`, change only the desktop's NetBird `/open` and `/` targets to the new peer. Keep `/workspace` on management. Verify the correct peer, certificate, authorized identity and denial for other accounts. Both guests must remain blocked. The controller cannot verify this proxy change itself. From the manager run `sudo python3 -B -m maintenance.fleet switch --route-verified`. The switch rechecks the candidate and idle state, backs up the previous assignment, atomically replaces the file and restarts the broker. After the broker acknowledges all assignments for this systemd invocation, the controller reads the candidate inventory again. The live inventory, review, scan receipt, both maintenance holds and assignment set must still match before the controller releases the new guest. On failure keep both routes isolated and follow the recovery instructions below. Other launches can briefly pause during restart.
6. Verify login, media, isolation and profile removal. The old guest stays blocked. Retire its routes, access and credentials through the provider administration process. No VM is deleted. Preserve the private job receipt and previous assignment. Complete this check before scheduling the next desktop.

### Recover an interrupted assignment switch

Install this revision only with no pending job. Earlier revisions left empty broker markers. Resolve those with the matching code first. Each new job binds its two broker holds to the same private ticket as the guest holds. The controller refuses a foreign hold and pauses during a roster change. Do not run another assignment writer during replacement or recovery.

- **Before switching**, isolate the candidate, restore and verify the original proxy route and run `sudo python3 -B -m maintenance.fleet cancel --original-route`. Retry after a transport error.
- **During switching**, keep both routes isolated from employees. After correcting the fault either verify the candidate route again and retry the switch, or restore the original below. A changed report requires fresh review and `--reviewed NEW_REPORT_FINGERPRINT` for a forward retry. The checks apply on every attempt.
- **After a completed switch**, use a separately commissioned replacement process. This recovery command is limited to an interrupted switch with a retained original, both holds and the matching private backup. It cannot restore a decommissioned or withdrawn identity.

To return to the original during a failed broker restart, verify the current employee is still approved and the original guest and its pinned SSH identity are intact. Isolate the candidate and put both desktop routes back on the original peer while keeping the employee out. Verify identity, TLS, access policy and both holds using your independent administrator channel. The CLI flag records the operator's confirmation. This utility cannot inspect or modify the NetBird routes.

```sh
sudo python3 -B -m maintenance.fleet refresh
sudo python3 -B -m maintenance.fleet status
# Review the original live report and all findings before using these values.
sudo python3 -B -m maintenance.fleet rollback --original-route \
  "$ORIGINAL_RELEASE" "$REVIEWED_ORIGINAL_FINGERPRINT"
```

The scan includes the saved original even while the candidate occupies the assignment. Recovery verifies the original against the same live release checks, drains both guests, restores the exact previous assignment and requires the broker to acknowledge the restored set. It checks both guests and the assignment again before releasing only the original. The candidate stays blocked for investigation. Verify the original login and session cleanup before reopening access.

If recovery stops in `rolling-back`, the timer cannot switch or release either guest. Recheck the original route and review the original again. Repeat the rollback command. If an identity, marker or receipt is missing, or the original no longer qualifies, keep the routes isolated and investigate manually. Never clear a hold to force a launch. See the [local rollback tests](../TESTING.md#december-22-interrupted-assignment-recovery).

This pilot covers registered Debian guests. It does not build images, patch the hypervisor, manage NetBird routes, inventory unregistered machines, resolve third-party version ranges or certify production readiness. Continue the separate Practice Stack container checks and vendor reviews.
