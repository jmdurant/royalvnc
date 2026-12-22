# Build and check a replacement image

Run this drill in the private Arm64 Proxmox lab. It prepares an **unassigned** Debian 13 template with an approved Chromium upgrade and optional Brotli correction. The existing provider build, Google integration, NetBird setup, assignments, live routes and deployment profile stay where they are. Keep the source, its private VMA, the new template, the checksums and the test clones. The old browser is for offline recovery testing only.

## Prepare the inputs

1. Use the [unassigned template](README.md#restore-the-local-lab-artifact). Verify its provenance and stopped state. Check available memory and disk space on the Mac and the nested manager. A full copy of this image used about 3 GiB plus test overlays. Stop if that would leave insufficient space for normal use. Keep management access independent of both test guests. Schedule an exclusive lab window and leave the employee guest alone.
2. Copy trusted source from the kiosk directory to a private root-owned directory on the manager. Include `proxmox/{__init__.py,provision.py,first-boot,image_guest.py,image_update.py}`, `pilot/browser_update.py`, `tests/{create-offline-pair,offline_pair.py,image_inventory.py}` and `maintenance/{__init__.py,advisories.py,guest.py}`. Use the step below from the Mac with `MANAGER` set to the Lima instance. Run subsequent commands as root in the printed directory on that manager with Python 3.13, `python3-apt`, `genisoimage`, PVE tools and QEMU installed.

```bash
set -eo pipefail
COPYFILE_DISABLE=1 tar --no-xattrs -cf - \
  proxmox/{__init__.py,provision.py,first-boot,image_guest.py,image_update.py} \
  pilot/browser_update.py tests/{create-offline-pair,offline_pair.py,image_inventory.py} \
  maintenance/{__init__.py,advisories.py,guest.py} |
  limactl shell --workdir=/tmp "$MANAGER" -- sudo -n bash -ec '
    umask 077
    dir=$(mktemp -d /root/image-lab.XXXXXXXX)
    cd "$dir"
    tar --no-same-owner -xf -
    echo "$dir"
  '
```

3. Follow the [browser package review](../MAINTENANCE.md#rehearse-a-browser-update-on-the-retained-pilot) through the independent manifest check. Use the manager's absolute review directory as `REVIEW`, its approved manifest digest as `DIGEST` and the source template ID as `SOURCE`. For Brotli, obtain the matching architecture package separately, verify against authenticated Debian metadata and record the absolute package path, old and new binary revisions and independent digest. Review the signed indexes and applicability again for each build. Never use a digest copied from unverified media.
4. Use a unique ISO name. The optional Brotli arguments are all-or-none. The original disk is the rollback copy. Only the new packages go on the ISO. Use Bash and keep the same shell for the remaining manager commands.

```bash
set -euo pipefail
umask 077
stage=$(mktemp -d /root/image-media.XXXXXXXX)
iso="local:iso/$(basename "$stage").iso"
dest=$(pvesm path "$iso")
[[ ! -e "$dest" && ! -L "$dest" ]]
[[ $(sha256sum "$REVIEW/SHA256SUMS" | cut -c1-64) == "$DIGEST" ]]
(cd "$REVIEW" && sha256sum -c SHA256SUMS)
for p in chromium chromium-common chromium-sandbox; do
  deb="$REVIEW/after/$p.deb"
  version=$(dpkg-deb -f "$deb" Version)
  [[ $(dpkg-deb -f "$deb" Package) == "$p" ]]
  [[ $(dpkg-deb -f "$deb" Architecture) == arm64 ]]
  install -m600 "$deb" "$stage/${p}_${version}_arm64.deb"
done
options=()
check=()
if [[ -n ${BROTLI_DEB:-} ]]; then
  [[ $(sha256sum "$BROTLI_DEB" | cut -c1-64) == "$BROTLI_SHA256" ]]
  [[ $(dpkg-deb -f "$BROTLI_DEB" Package) == libbrotli1 ]]
  [[ $(dpkg-deb -f "$BROTLI_DEB" Architecture) == arm64 ]]
  [[ $(dpkg-deb -f "$BROTLI_DEB" Version) == "$BROTLI_NEW" ]]
  install -m600 "$BROTLI_DEB" "$stage/libbrotli1_${BROTLI_NEW}_arm64.deb"
  options=(--brotli "$BROTLI_OLD" "$BROTLI_NEW" "$BROTLI_SHA256")
  check=(--brotli "$BROTLI_NEW")
fi
(cd "$stage" && sha256sum ./*.deb >SHA256SUMS)
genisoimage -quiet -R -V DODUPDATE -o "$dest" "$stage"
chmod 600 "$dest"
```

## Build only after review

```bash
args=("$SOURCE" "$iso" "$REVIEW" "$DIGEST" "${options[@]}")
python3 -B -m proxmox.image_update "${args[@]}"
# Compare the recorded source disk digest and package versions before building.
python3 -B -m proxmox.image_update "${args[@]}" --build
```

The first invocation checks the package review, template layout, local ISO ownership and source disk. The second allocates new IDs. A linked helper boots without networking, using only its own disk. A separate full copy stays powered off. The manager checks that copy has no backing disk or snapshots and moves just its root disk into the running helper's second SCSI slot. Configuration digests guard both ends of each move.

Inside the helper, the guest agent verifies loopback, root device, SCSI slots, uninitialized identity, first-boot hook and lack of enrollment. It checks archives against the independent hashes inside a private mount namespace. The first pass mounts the copy read-only and simulates local APT. The write pass repeats those checks, installs only the reviewed changes, audits packages, removes the inherited seed and journal directories, and unmounts. The manager shuts down the helper, returns the disk, restores the boot order, checks the original checksum, converts the stopped candidate to a template and verifies the new disk checksum. The helper never becomes a template.

**If interrupted**, keep all IDs, logs and volume names. Check `qm status`, `qm config` and `qm config --current` on the printed IDs before deciding what to do. A move can remove the candidate boot disk from its configuration. Never boot either VM with the candidate disk still on the helper. An already running helper may still be installing a package. Wait for the operation to finish and inspect the guest agent, mounted filesystems and Proxmox tasks. Leave incomplete images isolated. A new build allocates fresh IDs. No automatic retry, destruction or assignment occurs.

## Compare the clones

Use `NEW` for the resulting template ID and `SOURCE` for the original. Allocate a new pair once. Allow several minutes for offline cloud-init. Use the printed IDs as `A` and `B` in that order.

```bash
PAIR_CORES=1 tests/create-offline-pair "$NEW" "$SOURCE"
# Set A and B to the printed clone IDs.
reports=$(mktemp -d /root/image-reports.XXXXXXXX)
python3 -B tests/image_inventory.py "$A" "$B" "$reports/pair" "${check[@]}"
```

The comparison checks installed package names, exactly which binary versions changed and the running kernel and its source revision. The manager uses one Debian and CISA feed snapshot for both guests. Review the private JSON records, including known-exploited matches and unmatched sources. A successful inventory run **does not authorize rollout**.

Follow the [pair procedure](../tests/OFFLINE-PAIR.md#run-the-current-provider) with the same verified Customizer release on both sides. Include `--expect-browser "$NEW_VERSION" "$RECOVERY_VERSION"` using the approved new and previous full package versions, plus `--shutdown`. Preserve failed attempts as well as successful repeats. Verify shutdown, service cleanup and both original and candidate template checksums.

The drill proves that an older image can still supply an isolated replacement guest. A real [fleet replacement](../maintenance/README.md#replace-one-workspace) additionally requires current image approval, fresh peer and machine credentials, drain, controlled routing, an authorized user, media and rollback verification. Do not point an employee at the recovery clone or restore a revoked identity.

## Rehearse a kernel update

The [Arm64 kernel rehearsal](../tests/kernel_rehearsal.py) operates on a new linked clone. Keep the source template and the recovery guest. Only the new clone boots and receives packages. Leave the Mac, manager kernel, provisioner default and assigned images in place. The clone receives first-boot identities so it must stay an isolated test machine.

1. Verify the unassigned Debian 13 Arm64 template and its recorded root disk SHA-256. Use the current [storage check](../pilot/README.md#operator-dashboard). Allow at least 10 GiB free on the manager and check the guest's free boot and root space. Pause prewarming and wait for all desktops to stop. Use the pinned Mac connection to the Proxmox manager. From the kiosk checkout copy the rehearsal and its dependencies to a new private directory.

```bash
set -eo pipefail
COPYFILE_DISABLE=1 tar --no-xattrs -cf - \
  tests/{kernel_rehearsal,offline_pair,image_inventory,clinic_guests}.py \
  pilot/{guest_network,browser_update}.py \
  proxmox/{__init__,provision,image_update,image_guest}.py \
  maintenance/{__init__,advisories,guest}.py |
  limactl shell --workdir=/tmp "$MANAGER" -- sudo -n bash -ec '
    umask 077
    dir=$(mktemp -d /root/dod-kernel.XXXXXXXX)
    cd "$dir"
    tar --no-same-owner -xf -
    echo "$dir"
  '
```

2. On the manager, work as root in that directory. Require `sqv`, the Debian archive keyring, `python3-apt`, `genisoimage` and the Proxmox tools. Use current authenticated APT metadata including the uncompressed Arm64 security Packages file. Inspect `apt-cache policy linux-image-cloud-arm64` and `apt-cache show "linux-image-cloud-arm64=$VERSION"`. Choose the reviewed trixie-security revision as `VERSION` and the exact versioned cloud kernel dependency as `IMAGE`. Use the source VM number as `SOURCE` and its recorded root disk hash as `BASELINE`.

```bash
set -euo pipefail
umask 077
mkdir -m 700 archives
(cd archives && apt-get download "linux-image-cloud-arm64=$VERSION" "$IMAGE=$VERSION")
python3 -B tests/kernel_rehearsal.py "$SOURCE" "$BASELINE" "$VERSION" "$PWD/archives"
```

3. The preview checks the Debian security signature, release dates, package index, dependencies, matching build revisions and both archive hashes. It requires the trixie security signing key. An additional signature from another release may be present. Confirm the approved hashes before continuing. The rehearsal verifies the template and resource limits, creates read-only media and a new clone, strips networking and checks the current and pending disk configuration before boot. Run once in a durable manager session. Retain the unit ID and private report path.

```bash
unit="$(basename "$PWD")-rehearse"
systemd-run --unit="$unit" --working-directory="$PWD" --property=UMask=0077 \
  --property=StandardOutput=append:"$PWD/rehearsal.log" --property=StandardError=inherit \
  /usr/bin/python3 -Bu tests/kernel_rehearsal.py "$SOURCE" "$BASELINE" "$VERSION" "$PWD/archives" --rehearse
systemctl show "$unit.service" -p ActiveState -p MainPID -p Result -p ExecMainStatus
tail -20 rehearsal.log
```

4. Expect two offline boots. Each may spend over two minutes waiting for networking. Confirm the final PASS in the log, clean package state, exact inventory delta, new running kernel, original disk checksum and stopped clone. Check `before-scan.json` and `after-scan.json` against the same feed dates. The old kernel remains installed with its boot entry. Inventory totals include that fallback. The separate running-kernel figures describe the kernel at collection time. Review outstanding matches and run the [provider exercise](../tests/OFFLINE-PAIR.md#run-the-current-provider) with a separate recovery clone before planning any release.

If interrupted, inspect the unit, log, printed VM and report. An active unit or an ongoing package transaction must finish before manual intervention. Repeating the rehearsal allocates a different clone. Check the guest's package audit, running kernel and boot entries and confirm the template digest. Leave failed clones isolated. This procedure never promotes or deletes an image.

## Verify a one-boot fallback with the Flutter provider

Use the retained, **unassigned networkless clone** from [the kernel rehearsal](#rehearse-a-kernel-update). Leave the recovery guest off. A one-boot selection changes the clone's GRUB environment. Do not use a template, an enrolled desktop or a guest with a pending selection. This test covers a previous kernel on the same root filesystem. Full image and assignment rollback require their own tests.

From the kiosk checkout on the Mac use the pinned Lima manager and the same private `CANDIDATE` as the [provider pair](../tests/OFFLINE-PAIR.md#run-the-current-provider). This packages the verified Customizer build, mount and test launcher. It excludes Google credentials and employee records.

```bash
set -eo pipefail
MANAGER=$(python3 -B -c 'from pilot.deployment import load; print(load().manager)')
dir=$(COPYFILE_DISABLE=1 tar --no-xattrs -cf - \
  tests/{kernel_rollback,kernel_rehearsal,debian_rehearsal,debian_image,debian_review,image_inventory,clinic_guests}.py \
  pilot/{guest_network,browser_update}.py \
  proxmox/{__init__,provision,image_update,image_guest}.py proxmox/first-boot \
  broker/{__init__,assignment}.py maintenance/{__init__,advisories,guest,fleet,identity}.py |
  limactl shell --workdir=/tmp "$MANAGER" -- sudo -n bash -ec '
    umask 077
    dir=$(mktemp -d /root/dod-fallback.XXXXXXXX)
    cd "$dir"
    tar --no-same-owner -xf -
    echo "$dir"
  ')
echo "$dir"
python3 -B tests/package_pair.py "$CANDIDATE" |
  limactl shell --workdir=/tmp "$MANAGER" -- sudo -n bash -ec '
    umask 077
    cd "$1/tests"
    tar --no-same-owner -xf -
  ' pair "$dir"
shasum -a 256 "$CANDIDATE/web.tgz"
```

As root on the manager work in the printed directory. Use the original rehearsal report directory as `REPORT` and the independently verified web archive digest as `PROVIDER`. Check the source template ID, baseline hash, test VM, media and exact before and after inventories. Record the report digest at review time. Reuse that digest on retries. Do not automatically trust new files after an interruption.

```bash
set -euo pipefail
umask 077
(cd "$REPORT" && sha256sum review.json before.json after.json | sha256sum)
# Set PIN to the reviewed digest. The first run only verifies inputs.
python3 -B tests/kernel_rollback.py "$REPORT" "$PIN" "$PROVIDER"
unit="$(basename "$PWD")-test"
systemd-run --unit="$unit" --working-directory="$PWD" --property=UMask=0077 \
  --property=StandardOutput=append:"$PWD/run.log" --property=StandardError=inherit \
  /usr/bin/python3 -Bu tests/kernel_rollback.py "$REPORT" "$PIN" "$PROVIDER" --rehearse
systemctl show "$unit.service" -p ActiveState -p MainPID -p Result -p ExecMainStatus
tail -20 run.log
```

The [runner](../tests/kernel_rollback.py) starts the clone on the patched kernel and uses [Debian's grub-reboot](https://manpages.debian.org/trixie/grub2-common/grub-reboot.8.en.html) to choose the previous normal entry by submenu and entry ID for one boot. It checks for an ext4 environment block and the expected GRUB instructions, then verifies the selection was consumed. The third boot must return to the patched kernel without another selection. Each boot verifies the full installed inventory, Chromium, boot files, machine and browser identities, staff storage, local viewer TLS and cleanup. The three private JSON reports omit guest credentials. Require the final PASS, unchanged source disk and stopped clone. Allow several minutes per boot for offline networking timeouts.

**Interrupted test.** Check the unit, journal, VM state and log before acting. A stopped unit is different from a stopped VM. A selection may still be pending after the first boot. Inspect `grub-editenv - list` and `uname -r` through the isolated guest console before repeating a drill. If the guest cannot start, select the reviewed normal kernel from its GRUB menu on the test console. Keep the guest isolated if it cannot consume a one-shot entry. Follow the [offline cleanup checks](../tests/OFFLINE-PAIR.md) before a graceful shutdown. Never promote the clone or reset an active test to clear a failed check.

## Rehearse a Debian point and security update

Use a separate private directory prepared as in [the fallback test](#verify-a-one-boot-fallback-with-the-flutter-provider) and the same reviewed `REPORT`, `PIN` and `PROVIDER` values. Run as root on the idle lab manager. The [Debian update runner](../tests/debian_rehearsal.py) requires the same source template and **creates a separate linked clone**, leaving the kernel rehearsal VM and recovery VM untouched. Check disk space first. Retain the unassigned source, new overlay, read-only ISO and report.

1. Identify the Debian stable `trixie` InRelease on the manager, excluding Proxmox and backports. Review its date, point release, origin and digest. Use that SHA-256 as `STABLE`. The runner checks the stable signing key and verifies the signed Packages index. The security index must pass its own trixie signature and validity window. Both indexes must have the uncompressed `main/binary-arm64/Packages` file. A signing key for an additional release may be absent. The configured trixie signature must still verify successfully.
2. Review the preview below against the expected source inventory. It selects upgrades only for installed guest packages in the two Debian indexes. The previous kernel stays installed. The only new package allowed is the exact reviewed cloud kernel. The preview does not allocate VMs or install packages. Each plan binds the reports, stable index, provider and exact binary versions, architectures and hashes. Inspect the full plan before recording `PLAN`.

```bash
set -euo pipefail
umask 077
args=("$REPORT" "$PIN" "$STABLE" "$PROVIDER")
python3 -B tests/debian_rehearsal.py "${args[@]}" >preview.log
tail -1 preview.log
```

3. Supply the listed archives from the manager's Debian cache or pass `--cache /absolute/private/directory`. The cache may contain other packages. Only exact reviewed files enter the ISO. Filenames follow the APT cache convention, including `%3a` for a version epoch separator. Use the previewed Debian versions when obtaining missing files. A default selection on the Proxmox host can choose a hypervisor-specific package.
4. Wait for other guest tests to finish. Run once with the reviewed digest. Monitor the systemd service and its log. If the command is interrupted, retain the evidence and check the original unit, guest config and package state. A new invocation allocates a new clone.

```bash
unit="$(basename "$PWD")-test"
systemd-run --unit="$unit" --working-directory="$PWD" --property=UMask=0077 \
  --property=StandardOutput=append:"$PWD/run.log" --property=StandardError=inherit \
  /usr/bin/python3 -Bu tests/debian_rehearsal.py "${args[@]}" --rehearse "$PLAN"
systemctl show "$unit.service" -p ActiveState -p MainPID -p Result -p ExecMainStatus
tail -20 run.log
```

The first boot compares every package against the baseline, checks the archive hashes inside the clone and simulates the exact local APT transaction with remote repositories disabled. The second boot must match the reviewed binary changes, boot the expected kernel, retain the old boot entry, start the same Flutter provider and clean up. Check the reported source digest, shutdown and both private scans. Compare the two scan files using identical `inputs`. In new reports, `fixable_by_role` splits the installed total into `running`, `fallback` and `other`. The fallback category requires the previous Linux source revision and its exact versioned image still installed on a different running kernel. All three groups count towards the full scan. Feed matches, unmatched sources, previous kernels, compiled dependencies and external components still require review. No test VM receives live credentials or becomes a template.

## Verify a fallback after the full Debian update

Reuse the disconnected clone from the [point and security update](#rehearse-a-debian-point-and-security-update). This specifically exercises the new GRUB packages with both kernels. Only the boot choice changes. The other upgraded packages stay installed. Keep the original kernel-only clone, the source and all recovery disks.

Prepare a fresh runner directory using the [fallback transfer instructions](#verify-a-one-boot-fallback-with-the-flutter-provider). Keep the original kernel report, provider, stable index and plan pins. Set `DEBIAN_REPORT` to the absolute **second** report path printed by the Debian update. Inspect the VM, source hash, media, plan and inventories on the manager. Check the plan digest against the original approval before recording the four-file digest as `DEBIAN_PIN`. Keep it separately for retries.

```bash
set -euo pipefail
umask 077
(cd "$DEBIAN_REPORT" && test "$(sha256sum plan.json | cut -c1-64)" = "$PLAN" &&
  sha256sum guest.json before.json after.json plan.json | sha256sum)
# Set DEBIAN_PIN to the digest just reviewed.
args=(tests/debian_rehearsal.py "$REPORT" "$PIN" "$STABLE" "$PROVIDER"
      --fallback "$DEBIAN_REPORT" "$DEBIAN_PIN")
/usr/bin/python3 -Bu "${args[@]}"
```

Preflight checks both signed indexes, the original kernel review, provider, exact upgrade plan, archives, stopped clone, and source template. If the current indexes no longer reproduce the plan, review a new rehearsal independently. The following command requires the reviewed plan digest again. Keep the `--fallback` arguments in the array. Omitting those arguments requests a new update clone.

```bash
unit="$(basename "$PWD")-test"
systemd-run --unit="$unit" --working-directory="$PWD" --property=UMask=0077 \
  --property=StandardOutput=append:"$PWD/run.log" --property=StandardError=inherit \
  /usr/bin/python3 -Bu "${args[@]}" --rehearse "$PLAN"
systemctl show "$unit.service" -p ActiveState -p MainPID -p Result -p ExecMainStatus
tail -20 run.log
```

Require three boots, three successful Flutter runs, single-use selection, automatic return, a stopped guest and an unchanged source template. Check the final scan result separately. The three private `*-scan.json` files use the same feed snapshot, with each running kernel checked independently. On the middle boot, findings for the previous kernel count as running. All installed source matches still count. A failed or interrupted test needs the [interrupted test checks](#verify-a-one-boot-fallback-with-the-flutter-provider). The result covers one temporary kernel selection on the updated image. Enrolled desktop replacement and image rollback are separate exercises.

## Build and verify an independent Debian template

Keep the enrolled VM and the unassigned source intact. Run this on an idle Arm64 lab manager with local directory storage. This procedure requires the [full Debian fallback test](#verify-a-fallback-after-the-full-debian-update) and the same signed indexes and archives. Upgrading the GRUB packages alone can leave the old executable on the EFI partition. Only this additional procedure installs both copies explicitly and verifies them on a fresh clone.

From the Mac create a **fresh** private runner using the [fallback transfer](#verify-a-one-boot-fallback-with-the-flutter-provider). Enter that directory as root on the manager. Reuse `REPORT` and `DEBIAN_REPORT` and set `BOOTS` to the absolute private results directory printed by the full Debian fallback test. Check the four digests in `inputs.json` against the kernel review, Debian review, plan and Customizer archive. Confirm each kernel selection, stopped state, scan totals, common feed inputs and prior successful log. Inspect the media reference in the reviewed Debian guest record. Retain these checksums separately from the files.

```bash
set -euo pipefail
umask 077
(cd "$BOOTS" && sha256sum inputs.json patched.json fallback.json restored.json \
  patched-scan.json fallback-scan.json restored-scan.json | sha256sum)
media=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["media"])' \
  "$DEBIAN_REPORT/guest.json")
sha256sum "$(pvesm path "$media")"
df -m /var/lib/vz
```

Set `BOOT_PIN` and `MEDIA_PIN` to the reviewed digests in that order. Set `RESERVE` to the site's manager reserve in MiB. Check Mac storage too. The preview budgets for a sparse uncompressed copy plus 1,152 MiB beyond the reserve. The three-boot exercise also needs more than 10 GiB available and a margin above the reserve. Keep provisioning, scheduled starts and other guest workloads out of this maintenance window.

```bash
args=(tests/debian_image.py "$REPORT" "$DEBIAN_REPORT" "$BOOTS"
      "$BOOT_PIN" "$MEDIA_PIN" --reserve-mib "$RESERVE")
/usr/bin/python3 -Bu "${args[@]}"
run_template_step() {
  local step=$1
  shift
  local unit="$(basename "$PWD")-$step"
  test ! -e "$step.log" || return 1
  systemd-run --unit="$unit" --working-directory="$PWD" --property=UMask=0077 \
    --property=StandardOutput=append:"$PWD/$step.log" --property=StandardError=inherit \
    /usr/bin/python3 -Bu "${args[@]}" "$@"
}
run_template_step prepare --prepare
```

A successful `systemd-run` invocation only starts the job. **After every step**, set `step` to the first argument of that invocation, check the unit and read its private log. Require completion and the expected receipt or success line before proceeding. A finished transient unit may be unloaded. Check its journal and the actual disk and guest state before retrying.

```bash
unit="$(basename "$PWD")-$step"
systemctl show "$unit.service" -p ActiveState -p MainPID -p Result -p ExecMainStatus
journalctl -u "$unit.service" --no-pager -n 8
tail -20 "$step.log"
```

1. **Prepare.** The runner reserves a new VM identity, makes an independent compressed disk and compares its logical contents with the source before attaching it to a fresh, disconnected helper. Only the helper runs. Compare `sha256sum prepared.json` to the printed digest and review the two new VM IDs, configuration digests, originals and media. Save the digest as `PREPARED`. Do not boot or change the candidate while its disk is attached to the helper.
2. **Check.** Run `run_template_step check --check "$PREPARED"`. Require the reviewed Debian update check. It mounts the unbooted volumes read-only, verifies the entire package list, checks the EFI paths and simulates APT using only the exact approved archives.
3. **Apply once.** Run `run_template_step apply --apply "$PREPARED"`. The runner repeats preflight, records `started.json`, installs the packages, writes both GRUB paths without editing firmware variables and regenerates the menu. It checks the new and fallback entries, partition ID, package set, EFI partition, loader and module. It shuts down the helper, returns the disk, checks the original digest and seals a new unassigned template. Review `candidate.json`, its printed checksum and both disk hashes. Save that receipt checksum as `CANDIDATE_PIN`.
4. **Test the sealed template.** Run `run_template_step proof --prove "$CANDIDATE_PIN"`. This creates one disconnected linked clone. Require three distinct boots, two installed GRUB copies matching the reviewed archive on each boot, a successful Flutter session and cleanup on every boot, a single consumed fallback selection, automatic return, both templates unchanged and the clone stopped. Inspect `proof/*-scan.json` and the final PASS. Keep all logs and receipts private. No identity, network, release label or employee assignment is issued.

**Interrupted build.** Preserve the directory, disks and helper. Check the journal, guest attachments, package audit, boot files and menu before doing anything else. Never replay APT after `started.json`. The only automated recovery is for a completed package and EFI install with the original one-kernel menu still present. With the original running helper and both receipt pins unchanged, run `run_template_step finish --finish-menu "$PREPARED"`. It verifies the exact post-update inventory, both installed loaders, the old menu and the proposed two-kernel menu before writing only the menu and resuming final checks and sealing. For any other failure keep the disks isolated. An interrupted proof may have a [pending single-use boot](#verify-a-one-boot-fallback-with-the-flutter-provider). Check before powering the clone on again.

The [first run](../TESTING.md#december-22-independent-debian-template) used menu recovery. A [fresh independent run](../TESTING.md#december-22-uninterrupted-debian-build) completed installation and three boots without intervention. Matching EFI bytes do not establish firmware Secure Boot enforcement. A successful offline test still requires advisory review, separate enrollment, route checks, employee sign-in and a full replacement and rollback exercise.

### Trace advisory matches to the installed binaries

Use the private directory of a completed three-boot proof. The [review command](../tests/debian_review.py) reads only the results and signed Arm64 package lists on the manager. It takes the same Debian report path and reviewed candidate pin as the build. Require the final proof PASS and the correct powered-off clone before trusting the receipts. Inspect the original records, record the following digest outside the manager and supply it as `PROOF_PIN`. Keep the order exactly as shown.

```bash
(cd proof && sha256sum inputs.json patched.json fallback.json restored.json \
  patched-scan.json fallback-scan.json restored-scan.json guest.json | sha256sum)
```

Run as root in the same private directory. A successful command means that the review data was produced. It grants no permission to deploy.

```bash
set -euo pipefail
umask 077
set -C
python3 -B tests/debian_review.py "$DEBIAN_REPORT" "$CANDIDATE_PIN" "$PROOF_PIN" > review.json
```

The report checks all three boots against the pinned before and after inventories, the selected EFI payload, the original plan and the same provider build. It lists every known-exploited source match and non-kernel source match with a listed fix. Review each version with its exact binary owners. `source` identifies the source package, while `built-using` identifies an input named by a binary. A listed fix for a compiler can require a new binary build. `newer_available` compares the binary to the two checked Debian indexes, without checking whether a newer build contains the fix. Review kernel counts separately for the running and fallback versions.

An empty owner list, an absent index record or a source missing from the tracker leaves an evidence gap. Check separate vendors such as Selkies, consult the Debian tracker and preserve the raw records. Never remove a finding or disable a fleet check to accept an image. The report describes a point in time. Require fresh [live checks](../maintenance/README.md#replace-one-workspace) before any replacement.

### Retain a verified copy of the test records

For an uninterrupted build, keep the manager runner and also save a copy of its 16 review files on the pilot Mac. Use the previously reviewed candidate and proof pins. Set `RUNNER` to the private manager directory printed during transfer. After reading the final PASS and checking all guests have stopped, run this from the Mac kiosk checkout.

```sh
python3 -B -m pilot.image_evidence "$CANDIDATE_PIN" "$PROOF_PIN" --collect "$RUNNER"
```

Keep the printed directory name and manifest hash separately. The [collector](../pilot/image_evidence.py) uses the deployed manager SSH pin and accepts only the four step logs, three installation receipts, the review, the boot inputs, the clone record and the three pairs of boot and scan records. It saves those files under `image-reviews/` in the private Application Support directory. There are no guest disks, credentials or clinic exports in this file list. Treat inventories and logs as private. A build that needed a separate recovery command requires manual review and cannot be recorded as uninterrupted.

Use the following to verify the saved records later with the manager offline. It compares the hashes and the review against the archived scan, then reports each boot's browser timings. It cannot rerun an appointment, verify an employee sign-in or check for newly published advisories.

```sh
python3 -B -m pilot.image_evidence "$CANDIDATE_PIN" "$PROOF_PIN" \
  --verify "$EVIDENCE_NAME" "$MANIFEST_PIN"
```
