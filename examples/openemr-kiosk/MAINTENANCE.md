# Keeping employee workspaces current

**Proposed operating procedure, 2026-12-20.** The [optional fleet controller](maintenance/README.md) adds scheduled checks, session draining and operator-confirmed replacement of prepared guests. Use a designated operator and a private management machine independent of the desktops. The build host and the employee browser should never need fleet administrator credentials. These checks can run without GitHub Actions.

## Inventory once, check again as advisories change

Keep a private release record for each build and a separate list mapping each active or stopped machine to what it actually runs. Include host and architecture, image ID or digest, base image checksum, package versions, running kernel, application and configuration revisions, last successful scan, reboot status, owner and retirement date. Include backup templates eligible for restore. Exclude secrets, visit links, user data and credentials. If a machine changes in place, refresh its inventory.

| Component | Source and update path |
| --- | --- |
| Proxmox hosts, broker and NetBird infrastructure | Track host packages, firmware, hypervisor, network services and their running versions independently. Plan a host maintenance window or move guests to tested spare capacity. A guest rebuild cannot patch its host. |
| Debian guest and templates | Use [Debian security notices](https://www.debian.org/security/) and [the package tracker](https://security-tracker.debian.org/tracker/). Cover the kernel, Chromium and sandbox, X11, TLS, VNC, Python and audio libraries. Check Debian package revisions because [fixes can be backported](https://www.debian.org/security/faq). Rebuild the [Proxmox template](proxmox/README.md#rebuild-the-template-from-scratch) or [EC2 image](ec2/README.md#prepare-aws-when-available) from clean inputs. |
| Remote access | Watch [Selkies advisories](https://github.com/selkies-project/selkies/security/advisories) and [NetBird advisories](https://github.com/netbirdio/netbird/security/advisories) and releases. Track the client, proxy, management service and dashboard separately. Selkies is a manually downloaded package in this lab. Update its version and verified checksums for each architecture together. |
| Web app and visit | Track the hosted Flutter release separately from the VM. Rebuild both roles through the Build Customizer for relevant SDK or dependency fixes. Review Dart, JS, PHP and native dependency inventories and the protected Jitsi bundle against the deployed Jitsi version. Record the actual served release after a fresh browser launch. |
| Backend containers | Reuse Practice Stack's release lock, image preservation and `cli/data/image-release-inventory.py` with the required CISA catalog. Follow `docs/IMAGE-RELEASE-INVENTORY.md`, `docs/program/IMAGE-VULNERABILITY-ACCEPTANCE.md` and `docs/program/JITSI-UPGRADE.md` there. Review database migrations and restore compatibility independently. |

The Practice Stack adapter accepts preserved Docker archives. It does not inspect a Proxmox backup, AMI, mounted application files or a running guest. For each clean guest build, inventory the package database and generate a software bill of materials (SBOM) from its offline root filesystem in a protected build environment. Keep that separate from the container adapter. [Grype can rescan saved SBOMs](https://oss.anchore.com/docs/guides/vulnerability/scan-targets/). Check vendor advisories separately for bundled or manually installed software that package tools miss.

## Proposed schedule and response

- **On advisory and daily** refresh trusted feeds and scanner data on the management host. Check [CISA's Known Exploited Vulnerabilities catalog](https://github.com/cisagov/kev-data), Debian and vendor alerts against every eligible release. Rescan retained inventories with current data even if no code changed. Alert the operator on new matches, missing coverage, a failed scan or stale data. Record feed dates and successful checks. A missed run is unknown status.
- **Immediately** investigate known exploitation and exposed critical issues. Follow the existing Practice Stack rule against deployed KEV matches. Block affected builds from release and isolate affected services or desktops promptly. Revoke access if containment requires it. Use a safe alternate desktop or clinical downtime process when necessary. If a fix is unavailable, disable or isolate the affected component and track the vendor issue. Never mark mitigation as a patch.
- **Suggested pilot targets** are to fix or contain other critical issues within 24 hours, resolve high risks within seven days and review remaining issues at least monthly. Count from notice of applicability. Escalate missed targets and record the owner, evidence, mitigation, expiry and next review for unresolved items. Keep existing stricter release gates.
- **Weekly and after urgent fixes** rebuild affected images, update verified source pins and produce fresh inventories. Prefer small independent changes. Test a new image before promoting it. Keep prior safe versions available for recovery. A new template only affects future full clones.

## First check on Debian 13

The [nested lab](proxmox/startup.md#nested-vm) recorded Chromium 156.0.8078.149. [DSA-6723-1](https://security-tracker.debian.org/tracker/DSA-6723-1) lists `156.0.8078.159-1~deb13u1` as the fixed Debian 13 version. Use the latest applicable advisory when repeating this check. The historical browser string does not establish the current package state on any guest.

Run inside a disposable Debian 13 clone or on an authorized guest. These commands read installed versions and the local APT cache. They do not refresh package indexes or install changes.

```sh
uname -r
dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' | sort
apt-cache policy chromium chromium-common chromium-sandbox
systemctl is-active dod-kiosk.service
```

Refresh APT metadata separately on the build machine or during maintenance. Verify the appropriate security repository and candidate versions. Use Debian version ordering with `dpkg --compare-versions`. After installing a fix, restart the affected processes or reboot as appropriate. Verify the live browser and kernel again. A stopped guest cannot apply updates while powered off.

## Rehearse a browser update on the retained pilot

Download packages on a trusted Debian manager with the same architecture. Keep the guest isolated. Select the security-suite version from authenticated, unexpired APT indexes and verify it against the [Debian Chromium tracker](https://security-tracker.debian.org/tracker/source-package/chromium). Record the exact current guest versions too. Stop if they differ across the three packages, signatures are unavailable or the approved candidate changes.

1. Create a new root-owned directory with `mktemp -d /root/dod-browser-review.XXXXXXXX`. Make two private subdirectories `before` and `after` with mode 0700. Save `chromium.deb`, `chromium-common.deb` and `chromium-sandbox.deb` in each. Use `apt-get download PACKAGE=VERSION` on the manager. For an older package no longer in the manager index, obtain the exact Filename and SHA256 from the guest's authenticated security index. Fetch only from the approved Debian security mirror. Verify every file against the respective index before proceeding. Keep both sets for recovery.
2. Rehearse on a new clone of the unassigned template. Allocate a free ID with `pvesh get /cluster/nextid`, then `qm clone "$TEMPLATE" "$ID" --full 0 --name "dod-offline-$ID"`. Confirm the template, single interface and ID first. Remove networking **before first boot** with `qm set "$ID" --delete net0,ipconfig0 --onboot 0`. Confirm no network devices remain. Use the QEMU guest agent to confirm only loopback, completed cloud-init, no assignment and a disabled kiosk. An offline guest can spend two minutes waiting for its network. Mask the network wait unit only on this isolated test clone if needed. Keep it offline permanently.
3. Put only the three reviewed candidate packages and a checksum manifest on a read-only ISO. Attach it to a free drive on the stopped test clone. Create a disk-only snapshot with `qm snapshot "$ID" prebrowser --vmstate 0`. Boot it, verify hashes again, simulate the local upgrade and check that only the three expected packages change. Apply it using absolute archive paths. Check `dpkg --audit`, all three versions and a local scripted render as the unprivileged kiosk account. Shut down the clone, then `qm rollback "$ID" prebrowser --start 0`. Boot, verify the original versions and render again. Reapply, test, shut down, detach the update ISO and retain the clone. Never roll back an enrolled machine's disk or attach the test clone to the employee network.
4. From the manager review directory run `LC_ALL=C sha256sum before/*.deb after/*.deb > SHA256SUMS` and record `sha256sum SHA256SUMS` independently on the Mac after comparing the manifest with the reviewed package hashes. The digest detects changes after review. It cannot establish the publisher of the archives.
5. Install the current [advisory tools](pilot/SETUP.md#schedule-advisory-checks) on the manager. For a clinical desktop verify the manager's pinned SSH alias for the target guest. On the Mac, from the kiosk checkout with MariaDB on PATH, set `REVIEW` to the manager directory and `DIGEST` to that reviewed manifest hash. Use a quiet window with no outstanding sign-in or grants. The following sequence is for a single clinical desktop.

```sh
python3 -B pilot/workspace.py start
python3 -B pilot/browser_update.py check "$REVIEW" "$DIGEST"
python3 -B pilot/browser_update.py apply "$REVIEW" "$DIGEST"
python3 -B pilot/browser_update.py check-restore "$REVIEW" "$DIGEST"
python3 -B pilot/check-session --timing
python3 -B pilot/workspace.py check
```

On a site with several desktops, append `--desktop "$LABEL"` to each browser command, including any restore. Choose the exact label from the site deployment. Use the guest's existing start procedure first. The workspace start button controls the primary only. The updater refuses an unknown, unassigned or sleeping desktop. The manager rechecks the site, selected guest, assignment, UUID, access and route after acquiring that guest's hold. The guest independently verifies its own profile and checks for an idle session. For a named application verify its actual launcher, viewer, sign-out and cleanup instead of using the single-clinic timing command. Refresh the scan while the guest is awake and check `python3 -B pilot/workspace.py advisories --desktop "$LABEL"`. Verify that other sessions and versions have stayed unchanged.

For a **secondary application**, use the private operator key matching the public key installed during commissioning. Set `OPERATOR_KEY` to its absolute path on the Mac, owned by the operator with mode 0600. Set `GUEST_USER` to the image's SSH login. From the trusted console of the assigned guest, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` and compare with the commissioning record. Set `GUEST_FP` to the reviewed `SHA256:…` fingerprint. Resolve discrepancies before continuing. The Mac pins this guest via the manager's isolated network namespace. The operator key stays on the Mac and no extra listening port is needed.

```sh
review_application_browser() {
    python3 -B pilot/browser_update.py "$1" "$REVIEW" "$DIGEST" \
        --desktop "$LABEL" --operator-key "$OPERATOR_KEY" \
        --guest-user "$GUEST_USER" --guest-fingerprint "$GUEST_FP"
}
review_application_browser check
# After reviewing the plan and confirming the target guest is idle
review_application_browser apply
review_application_browser check-restore
```

The manager rejects pending roster changes and checks for recent sign-ins before streaming both package sets. Wait until sign-in activity has settled, including the five-minute broker receipt window. The guest verifies the hashes and package versions again. If a connection drops, check the guest and both holds before retrying. [Repeat the chooser and search test](pilot/EMPLOYEES.md#verify-the-deployed-chooser) after maintenance.

The [updater](pilot/browser_update.py) takes the existing manager and guest maintenance locks, verifies the guest identity and both package sets, then limits APT to local files. The checks simulate the forward or reverse transaction. Only `apply` and `restore` install packages. A failed installation can leave `/etc/dod-maintenance` marked `inspect-browser-…`. Keep access closed, inspect the package state and logs and verify all versions before releasing that hold. Use `restore` with the same arguments only for a reviewed rollback from a complete new set. It can reintroduce known risks. Mixed versions need manual repair. This updates the assigned browser only. Qualify a fresh template before provisioning additional desktops.

## Refresh the base image

Follow the [offline replacement and recovery procedure](proxmox/IMAGE-UPDATE.md) with the approved packages. It creates an independent Arm64 template and compares a fresh clone with a clone of the original using a shared feed snapshot. The [assigned guest monitor](pilot/SETUP.md#schedule-advisory-checks) does not cover those templates. Keep the release decision and any route change separate from the build.

## Release without interrupting routine visits

1. **Build and test.** Use a new template or AMI ID, with no assignee, machine credentials or profile. Qualify a fresh clone with the [retest guide](TESTING.md). Check boot, rendered login, correct assignment, denied access, reconnect and cleanup. For browser, graphics, media, proxy or Jitsi changes also run the synthetic media test and a protected two-person demo. Keep backup and restore tests separate.
2. **Try one dedicated test desktop.** Confirm the expected versions and full operating path before moving to a small group. Do not install over an active session. [launcher/install](launcher/install) stops the kiosk. Restarting the launcher also affects a [bound kiosk](launcher/managed.conf).
3. **Drain a desktop.** For routine changes coordinate the window with its user. Keep the current visit connected through hang-up and **End session**. Confirm the kiosk is inactive and its grants and profile are gone. Block new access at both the broker and direct guest proxy before changing the machine. Verify the block and recheck inactivity. Use the [scheduled drain](maintenance/README.md#replace-one-workspace) on enrolled guests. If access cannot be isolated safely, use a planned outage. A closed tab or stopped VM is insufficient evidence of cleanup.
4. **Replace or patch.** For a replacement generate new machine credentials, enroll a fresh NetBird peer, issue its certificate and [bind the new identity](proxmox/workspace.md#bind-a-clone) or [commission EC2](ec2/README.md#commission-and-assign). Remove the old route and assignment before enabling the new one. Never duplicate one assignment across two enabled guests. For an in-place emergency patch also refresh the template so the next clone receives the fix.
5. **Verify each batch.** Confirm the broker targets the right machine, the previous path is denied, the actual running version is fixed, media works and profiles clear. Compare failures and time to usable input with baseline. Stop rollout on a regression. Revert only to a still-approved version or keep access closed until repaired. Revoke retired peer identities, certificates and grants. Prevent superseded images from launching or returning via restore.
6. **Close with evidence.** Record affected assets, advisory ID, fixed versions, before and after inventories, test results, restarts, exceptions and operator sign-off. Reconcile all online and stopped desktops. Keep any unverified desktop out of service until it passes. Track the running fleet separately from the replacement image.
