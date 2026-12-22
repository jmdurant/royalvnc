# OpenEMR desktops on Proxmox VE

Use the Proxmox API to prepare one dedicated VM per lab tester. Then [connect the clone to a shared NetBird sign-in URL](workspace.md). The management service can wake an assigned VM. The [browser launcher](../launcher/README.md) handles the session **inside** that VM. Keep provisioning and power management credentials separate and off the desktop.

For a repeatable browser isolation and startup check without a login, use the [offline two-guest harness](../tests/OFFLINE-PAIR.md). Keep those linked clones separate from any employee assignment.

To update the browser in a fresh base and verify that the recovery template still boots, follow the [offline image procedure](IMAGE-UPDATE.md). The build creates an independent template without touching the assigned desktop.

## What ran

We installed the signed Proxmox VE 9.3.1 management and QEMU packages on Debian 13 Arm64 in a disposable Apple M4 Lima VM. We kept the Debian 6.12 cloud kernel. The outer VM had nested virtualization enabled, four virtual CPUs, 5 GiB RAM and a private bridge for the guests. We verified hardware-backed KVM and two running Arm64 guests. This is a functional lab. Consult [Proxmox's current Arm64 hardware requirements](https://github.com/proxmox/pve-docs/blob/master/pve-system-requirements.adoc#64-bit-arm-arm64-support) for server selection. The M4 configuration is outside the named enterprise platforms.

| Test | Observed |
| --- | --- |
| Two full clones from VM 9000 using a privilege-separated API token | Both clone tasks completed, in 6 and 5 seconds respectively. This excludes boot and application startup. Reusing an occupied ID was refused. |
| First boot | Separate machine IDs, MACs, SSH host keys, operator public keys, TLS keys, media passwords and VNC credentials. The kiosk stayed disabled and stopped in both clones. |
| Two independent OpenEMR sessions | After a restart we captured [VM 2101](dod-2101.png) and [VM 2102](dod-2102.png) simultaneously through each guest's Selkies screenshot API. We entered distinct test strings via X11. No sign-in submitted. |
| End one session | Stopping the first kiosk removed its profile and closed its ports. After shutting that VM down, the second screenshot still showed its own username. |
| Export and restore | The stopped template passed VMA verification and restored as template 9200. A fresh full clone 2103 completed cloud-init, generated its own credentials and rendered the same OpenEMR login screen. |

The first simultaneous cold start was slow. One Chromium network process restarted. On the successful repeat we restarted the first kiosk and rebooted the second VM with one virtual CPU. Both used 2 GiB RAM. The two guests fetched the login logo about 85 and 103 seconds after their respective kiosk starts. This is **not** a controlled CPU comparison or a capacity estimate. The guest agent, HTTP 200 and a listening Selkies port all preceded a usable screen. Check the rendered page and input before marking a desktop ready.

The restored clone ran alone and also showed a Chromium network service restart on its first launch. After manually restarting the kiosk, the login logo loaded in about 130 seconds. Prepare desktops ahead of time and repeat these measurements on the intended hardware. An automated application readiness check and recovery remain open.

The [follow-up startup tests](startup.md) measure the browser separately and check typing with Selkies running. The saved archive and Lima image predate the new dual Flutter build. To try it on a disposable clone, keep the kiosk stopped, copy the [new build](../README.md#build-the-lab-app) to a fresh directory, then swap it in for `/srv/dod-web` while preserving the old directory for rollback. Avoid mixing the two sets of assets.

These initial checks used loopback Selkies with the same Flutter lab build as the [NetBird lab](../browser.md). The guests had outbound network access. The subsequent [integrated test](workspace.md#observed-on-arm64) exercised NetBird SSO, VM power-on and browser access together. No desktop was published publicly and no clinical data, Google MFA, live two-party Jitsi or physical camera was used here.

## Restore the local lab artifact

The saved file and its SHA-256 sidecar are under `.build/openemr-kiosk/` on the build machine. They are ignored by Git and may be lost during a build cleanup. Keep this test image private. It contains the provider application and a lab configuration pointing to `clinic.invalid`. It is an Arm64 template, with no assigned NetBird identity, user or production certificate. It is not a sanitized distribution image.

Copy the two files to private storage on an **Arm64** Proxmox node. Check that the destination ID is free. Choose storage that accepts VM images. Replace the example bridge, lab DNS and search domain with values for your isolated test network before booting a clone. Use an isolated DHCP network with outbound access as needed for the app's web dependencies.

```bash
archive=vzdump-qemu-9000-2026_12_20-05_42_25.vma.zst
sha256sum -c "$archive.sha256"
zstd -dc "$archive" | vma verify -
qmrestore "$archive" 9200 --storage local --unique 1
qm config 9200
qm set 9200 --net0 virtio,bridge=vmbr91 --nameserver 10.96.91.1 --searchdomain example.invalid
```

Expected archive SHA-256 is `fde81490d353492b5471309b50df678cad6c0ccfe8edf0581960cc9bd9eb18ad`. The restored guest must show `template: 1`. The archive retains `vmbr91` and `10.96.91.1` from this lab. Do not assume either exists on another server. See [Proxmox's restore instructions](https://github.com/proxmox/pve-docs/blob/master/qmrestore.adoc).

## Provision a guest

Run [provision.py](provision.py) from a trusted management machine with Python 3 and TLS access to the node on port 8006. This command targets a **single existing** template on the specified node. Use a dedicated pool and an expiring [Proxmox API token with separated privileges](https://github.com/proxmox/pve-docs/blob/master/pveum.adoc#api-tokens). Assign these permissions to both the service user and token, with propagation on the destination pool. The paths below use the restored template's ID. The original test used `/vms/9000`.

| Path | Permissions tested |
| --- | --- |
| `/vms/9200` | `VM.Audit`, `VM.Clone` |
| `/pool/dod-lab` | `VM.Allocate`, `VM.Audit`, `VM.Config.Cloudinit`, `VM.PowerMgmt`, `VM.GuestAgent.Audit` |
| `/storage/local` | `Datastore.AllocateSpace` |
| `/sdn/zones/localnetwork/vmbr91` | `SDN.Use` |

Store the value `USER@REALM!TOKENID=VALUE` alone, in a file owned by the calling user with mode 0600 outside this repository. Obtain the cluster CA through a trusted channel. Supply an Ed25519 **public** key for the Debian guest administrator. Keep the private counterpart with the administrator. Use different guest keys for independent assignments.

```bash
python3 provision.py --host pve.example.invalid --node pve \
  --ca /private/pve-ca.pem --token-file /private/dod.token \
  --pool dod-lab --template 9200 --vmid 2101 \
  --ssh-public-key /private/dod-2101.pub
```

The default is a read-only template and VMID check. It cannot verify every write permission or reserve an ID. Append `--apply` to make a full copy, configure the public key, start the VM and wait for the guest agent's IPv4 address on the cloned NIC. Inspect the VM and task history after an error. The script never deletes, replaces or automatically retries a creation request.

Use your trusted guest administration channel to verify `cloud-init status --wait`, `sudo test -f /etc/dod-kiosk-ready` and `hostname` inside the clone. Check that `dod-kiosk` is inactive. The marker means the local installer finished. For a browser session, enroll **each clone separately** with a [one-off NetBird setup key](https://docs.netbird.io/manage/peers/register-machines-using-setup-keys), issue its VPN certificate and configure [its proxy, launcher and assignment](../launcher/README.md#configure-the-guest-and-proxy). Keep the Proxmox token and NetBird administrator credentials off the guest.

### Stage an additional desktop

For an extra desktop, append `--site "$CANDIDATE" --desktop "$LABEL"` to the full command above, using the **manager** [candidate profile](../pilot/EMPLOYEES.md#plan-additional-desktops). Supply the matching node, template and destination VM number. Review the proposed private bridge and IP before adding `--apply`. Check `VM.Config.Network` on the destination and `SDN.Use` for the new bridge in addition to the permissions above. The secondary API path has been tested with recorded input shapes and a mock API. Verify permissions on the target node.

In this mode the clone keeps its newly allocated MAC address and receives a static IP on its own bridge with autostart disabled. The script verifies the saved settings and leaves the guest **stopped**. Record the reported VM ID and UUID. Use the [temporary enrollment network](../pilot/EMPLOYEES.md#prepare-unassigned-desktops) to verify the clone and reach the controller before staging. Install the permanent bridge, relay and policy as part of the coordinated release. Do not boot it on the template network if any step fails. The [retained lab exercise](../pilot/EMPLOYEES.md#test-the-secondary-vm) uses a separate linked clone and a temporary bridge.

## Rebuild the template from scratch

Start from a fresh Debian 13 genericcloud Arm64 disk. Verify its distribution checksum. The test used the 20261001-2618 release. Create a VM with `arch=aarch64`, `machine=virt`, `cpu=host`, UEFI (OVMF), an EFI variables disk, a VirtIO NIC, 2 cores and 2048 MiB RAM. Use `virtio-scsi-pci`, a boot disk on `scsi0` (9 GiB in the lab) and the cloud-init drive on `scsi2`. The usual `ide2` cloud-init example failed with `Bus 'ide.1' not found` on this ARM machine. Use an isolated bridge, DHCP, a serial console, `onboot=0` and the guest agent. Leave `ciuser` unset to use Debian's default account. Setting it explicitly generated a deprecated cloud-init field. See [Proxmox cloud-init support](https://github.com/proxmox/pve-docs/blob/master/qm-cloud-init.adoc).

Boot the build VM with an operator public key. Install `qemu-guest-agent`, `python3-gunicorn`, `polkitd`, the [guest dependencies](../README.md#start-in-the-guest) and [Selkies 2.3.1](../README.md#optional-camera-and-audio). Place the [lab build](../README.md#build-the-lab-app) in `/srv/dod-web` and a root-owned, non-writable-by-others copy of this entire example in `/usr/local/share/dod-kiosk`. Leave the kiosk uninstalled. Never enroll the build VM in NetBird or add any user assignment, credentials or medical data.

Only on that disposable image, remove the build account's authorized keys and inherited SSH host keys, clear cloud-init state including the machine ID with [`cloud-init clean --logs --machine-id --seed --configs network`](https://docs.cloud-init.io/en/latest/reference/cli.html#clean), then install [first-boot](first-boot) as `/var/lib/cloud/scripts/per-instance/10-dod-kiosk` with owner root and mode 0755. Power it off immediately. Remove the build SSH key from the VM's Proxmox configuration, verify the agent is enabled, convert the stopped VM to a template and test a new clone. Verify the identities are fresh and no desktop ports are listening before assigning access.
