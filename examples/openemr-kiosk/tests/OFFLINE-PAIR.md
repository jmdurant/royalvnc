# Repeat the two-VM browser check

For simultaneous API requests from real guests, use the [separate clinic pair](../sso/module-tests/README.md#search-from-two-isolated-proxmox-guests). Keep this browser pair offline.

Use a private Proxmox test manager with the [unassigned template](../proxmox/README.md#restore-the-local-lab-artifact), QEMU guest agent, Chromium, Selkies and the template's original loopback Flutter fixture. The test VMs must never have network adapters, assignments, real accounts or real data. Their local HTTP claim endpoint returns a synthetic, unsigned identity for the browser test. It cannot contact Google, the broker or the clinic. Do not install the fixture in an employee VM or a template.

## Prepare once

On the manager as root, provide the template number as `TEMPLATE`. Run the creation command **only for a new pair**. It allocates two new IDs, removes networking before boot, disables autostart and starts both linked clones. It leaves the original template and every existing VM in place. If creation stops, inspect the printed IDs and configuration before retrying. Keep the template for the life of the clones.

```sh
tests/create-offline-pair "$TEMPLATE"
```

For an image recovery drill, use `tests/create-offline-pair "$NEW" "$RECOVERY"` instead. It checks both templates first. The new image goes to A and the recovery image goes to B. The default is two virtual CPUs and 1152 MiB each. Prefix the creation command with `PAIR_CORES=1` to test a single virtual CPU per guest. Keep memory and CPU identical on both sides. Record any changes between runs and keep the timing series separate.

Set `A` and `B` to the two printed IDs. On repeat visits, check both configurations before starting the stopped test guests. Each must have the exact name `dod-pair-<id>`, no NIC, no host devices, no hooks or custom arguments, and autostart disabled. Wait for cloud-init and the kiosk installation marker. An offline boot on this image can spend two minutes waiting for network setup. The test does not change the network wait policy.

```sh
for vm in "$A" "$B"; do
    qm guest exec "$vm" -- /bin/bash -ec 'cloud-init status && test -f /etc/dod-kiosk-ready && test "$(ls /sys/class/net)" = lo'
done
```

For a baseline run against the old loopback app, run `python3 -B tests/offline_pair.py "$A" "$B"` as root on the manager. This uses the template launch scripts and checks the first frame and storage. No provider identity is issued in this mode.

## Run the current provider

From the kiosk checkout on the build machine, set `CANDIDATE` to the private [search-only provider release](../pilot/SETUP.md#switch-a-commissioned-pilot-to-search-only). The packaging step verifies the archive inventory, five granted scopes, provider settings and Customizer path. The tar contains the compiled web archive, its mount path and the test and launcher scripts. Keep it private. Do not copy the deployment configuration or Google credentials to a clone.

With the pilot's Lima manager running, set `MANAGER` to its instance name and `A`, `B` to the retained pair. The following command creates a private copy on the manager, prints its path for future runs, then exercises five simultaneous starts plus an independent restart on each VM.

```bash
set -eo pipefail
python3 -B tests/package_pair.py "$CANDIDATE" |
  limactl shell --workdir=/tmp "$MANAGER" -- sudo -n bash -ec '
    umask 077
    dir=$(mktemp -d /root/pair-run.XXXXXXXX)
    echo "$dir"
    cd "$dir"
    tar xf -
    python3 -B offline_pair.py --provider --rounds 5 --shutdown "$@"
  ' pair "$A" "$B"
```

For the same code and release, repeat the final Python command from the private directory on the manager with the two VM IDs. The runner waits up to four minutes for setup. The first transfer uses QEMU guest-agent chunks and takes longer. Each guest keeps a root-only copy of the compressed archive and verifies its checksum before extraction. The transfer is outside the measured interval.

The temporary systemd override mounts the extracted release and launcher inside the kiosk service. Debian mounts `/run` with `noexec`. The probe keeps that protection and uses a private root-owned executable directory. The harness adds a same-origin script to the temporary entry page, preserves the provider's content security policy and loads the actual compiled app. It uses the launcher's request validator with a single synthetic grant per session. It checks the expected staff ID in Flutter storage and requires one successful claim. The same released OAuth client runs on two isolated loopbacks with separate generated staff identities. The [shared-clinic replay](../sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) separately tests distinct registered clients and real grants on an empty clinic.

## Interpret and close the run

For the [kernel rehearsal](../proxmox/IMAGE-UPDATE.md#rehearse-a-kernel-update), use the retained updated clone and an unchanged recovery clone from the same source template. Take the expected kernel releases from the `kernel` fields in `after.json` and `before.json` in the manager's private report. Supply `--expect-kernel "$NEW_KERNEL" "$PREVIOUS_KERNEL"` to the provider runner in that order. The check compares the running release, installed cloud kernel and metapackage and verifies the corresponding initramfs and GRUB entry before either browser starts. Use the same reviewed Chromium version for both guests. Record memory and core settings separately before comparing timings.

For the image drill add `--expect-browser "$NEW_VERSION" "$RECOVERY_VERSION"` to the Python runner before the VM IDs. Use the full approved Debian package revisions. It checks all three packages, the executable, package consistency and distinct Ed25519 SSH host keys. Also [compare the inventories](../proxmox/IMAGE-UPDATE.md#compare-the-clones) before starting the provider.

The runner prints each completed browser result independently. A missing or failed partner still fails the round. A staff timeout means the expected storage entry did not appear in 600 polling attempts. A staff state error means the entry failed validation or its read failed. Other failure categories distinguish browser storage, renderer detection, a missing probe with or without a recorded Chromium network-service crash, and guest-agent contact. Do not include raw browser data, profile files or guest logs in a report.

To verify the reporting code separately, set `CHROME_BIN` to Chrome, make `puppeteer-core` available to Node and run `node tests/pair-probe.cjs` from the kiosk checkout. It exercises five local browser fixtures with the actual probe. It does not start a VM or sign in.

For a timing investigation, pass `--memory` to the pair runner. It reads the current Proxmox QEMU process's resident, anonymous huge-page and swapped KiB after each browser observation, even on failure. The sample is taken outside the measured guest interval. A missing sample is reported separately. These are host process observations, not a peak or a measurement of browser memory. Compare repeated boots in both orders with the same images, CPU and RAM settings, cached archive, number of launches and manager workload. Record the manager's [existing page policy](../proxmox/startup.md#why-the-host-matters).

- The frame and saved identity times start at browser navigation. The service time uses the guest's monotonic clock from the systemd process start through the first successful probe entry in that invocation's journal. It includes browser startup and both probe conditions. Neither clock measures Google, VM boot, viewer connection or a working search. Memory is the live kiosk cgroup sample, including charged file cache. Do not treat it as total VM memory or a capacity estimate.
- Each session must start without the previous cookie, local storage marker, provider ID or IndexedDB key. The probe writes and reads all three storage types. The test verifies the Selkies HTTPS listener against its own certificate and checks the controller token and systemd invocation are distinct.
- During independent restarts the other guest must retain its invocation and grant. After stopping the service the profile, capture directory, processes, active grant and listeners must be gone. Session stops exercise systemd cleanup. Browser logout and lease expiry require their own [session tests](../pilot/SETUP.md#check-session-cleanup).
- Expect both final cleanup messages. On interruption, record the failure and inspect both guests. Never attach a NIC for recovery. If the agent stops responding, recheck the VM names and isolation and use a graceful `qm shutdown "$ID" --timeout 95 --forceStop 0` on each test guest. Confirm both stopped. After restarting just these guests, confirm the volatile profiles, tokens and overrides are gone. On the next launch the harness removes only stale extracted `current` and `bin` directories under its marked root-only provider cache. It stops on an active kiosk, leftover runtime override, unexpected ownership or symbolic link. The compressed release is retained and verified before extraction. A successful retry does not erase the failed trial.
- With `--shutdown` the runner checks both kiosks are inactive, the test overrides and profiles are gone and the ports are closed before requesting graceful shutdown. Confirm both stopped. When running without this option, use `qm shutdown "$A" --timeout 90` and the same for `B` after those checks. Keep the harness, test IDs, version and aggregate results outside temporary storage. Leave the assigned employee guest alone.
