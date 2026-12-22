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
