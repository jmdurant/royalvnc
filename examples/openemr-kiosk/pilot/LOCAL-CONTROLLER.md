# NetBird lab on one Mac

Use this lab to test the controller, proxy, policy and guest enrollment on Apple Silicon. The employee bookmark still reaches the original two-host installation. Leave it running during this rehearsal.

| Location | Retained employee pilot | Isolated lab |
| --- | --- | --- |
| Mac | Login agents, private deployment profile and operator tools, synthetic OpenEMR and MariaDB, workspace SSO module | Lab commands and temporary private SSH link |
| Proxmox manager VM on the Mac | Broker, frontend, access checks, desktop template and assigned Flutter kiosk VM | Reuses the idle manager and an unassigned application VM. The employee desktop stays off during the exercise. |
| Alienware Linux host | NetBird management, embedded identity provider, dashboard, reverse proxy, route reader and Caddy with Cloudflare DNS support | None of those live services is replaced. The new VM has its own controller and disposable proxy. |
| External services | Google Workspace login and Directory, Cloudflare DNS, certificate issuance and the existing private access network | No Google login, DNS write or public certificate. Initial OS and image downloads need internet access. |

The additional VM has two virtual CPUs, 2 GiB of memory and a sparse 12 GiB disk. The retained manager has 5 GiB of memory. Its desktops run **inside** that budget. On the 16 GiB test Mac, keep an eye on host memory pressure when running more builds. Keep the external disk mounted. An outage of that drive can affect both VMs.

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
- The [bootstrap and recovery instructions](../netbird/README.md) cover the one-day admin token and 30-day private localhost certificate. Renew admin access through the recovery owner when necessary. Expiry can block `check`, `verify`, `sleep` and enrollment even while the services are healthy. Do not re-enable bootstrap, discard the volume or disable TLS verification. The lab has no automatic certificate renewal yet.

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

### Stop or restart the lab

After verifying no test is active, use `limactl stop "$CONTROL"` for a graceful shutdown of just the lab VM. Run `wake` to start it again. To exercise Docker restart policies independently, use `limactl start --tty=false "$CONTROL"` followed by `health` and `check`. To stop only the empty lab containers, use `python3 -B pilot/local-controller "$CONTROL" sleep`. An explicit Compose stop persists until `wake`. Do not run `down -v`, clone a configured identity, or remove the retained disks.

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

## Moving the employee bookmark later

1. Preserve the distributed installation as a rollback target. Decide whether to migrate the existing controller with a tested offline backup or commission a separate site with new peer identities. Never serve two copies of the same controller state.
2. Provide a private address reachable before NetBird sign-in. The existing pilot uses Tailscale for this. Prepare the Arm64 Caddy image with the Cloudflare DNS plugin, private TLS gateway, restricted clinic sockets, route reader and retained proxy. The lab's standard Caddy image provides only the internal listener.
3. Teach the supervisor and operator checks to select the local VM, pin the appropriate host key, and start and supervise it after the external drive mounts. Keep the remote option for a split installation. Verify the generated hostname, issuer and callback plan against Google before changing any DNS records.
4. Rehearse a separate trusted HTTPS site and rollback. Check every signed-out route, the intended Google identity with enforced MFA, workspace SSO, OpenEMR search, logout, denial for an unassigned employee and recovery after a VM restart. Only then schedule a controlled switch and test with Alienware unavailable. The full Mac reboot remains deferred.
