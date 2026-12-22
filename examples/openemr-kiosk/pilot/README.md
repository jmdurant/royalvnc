# Retained OpenEMR pilot on the Mac

**For a new installation or recovery**, use the [commissioning runbook](SETUP.md). It lists the three Google clients, exact redirect URIs, host prerequisites, private files, deployment order, tests and known gaps. Use the commands below for daily operation.

The retained demo runs the [search-only provider](SETUP.md#switch-a-commissioned-pilot-to-search-only). Its only resource permission is `user/Patient.read`. Use the empty synthetic clinic and the fixed test query. Keep the original provider and the matching reduced release together.

The [deployment profile](SETUP.md#configure-a-site) selects the site, endpoints, ports and VM. The values below describe the current synthetic lab. Run `python3 -B deployment.py plan` to review the installed settings. Keep the private VM disk and the guest. The December 21 kit is the fallback for rebuilding a lost machine. A routine restart should never restore an archive or enroll the same peers again.

**Where things run.** The [retained employee site](CONTROLLER-MOVE.md#operating-a-transferred-site) is on this Mac. A dedicated Linux VM runs NetBird and HTTPS. The Mac hosts the synthetic clinic and the Proxmox manager VM hosts the assigned desktop. The six original services on Alienware are stopped with restart disabled. Keep the old volume parked. Neither Tailscale nor a second computer is required for the Mac bookmark. Google login and Directory still need internet access. The [isolated lab](LOCAL-CONTROLLER.md) uses separate credentials for rehearsals.

**Keep the recovery data current.** The original transfer files predate live use. [Capture and verify an updated private controller snapshot](CONTROLLER-MOVE.md#capture-the-current-controller) during an idle interval, especially before changing trust or assignments.

**HTTPS deployment options.** Keep the direct private gateway or [put it behind platform Caddy](CADDY.md). For practice-stack, use [the separate private Compose service](CADDY.md#run-beside-practice-stack). The guide includes the import generator, a repeatable Arm64 build, validation on both HTTPS hops and rollback. Adding the platform listener is optional.

## Use the existing setup

The user login agent runs from `~/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/`. It starts the existing Lima VM named by `manager` after macOS login, retries the SSH connections under launchd and writes a health report roughly every 20 seconds in HTTPS mode. The split installation needs Tailscale and SSH access to the configured controller. A completed Mac transfer uses pinned local Lima SSH and a Mac-only hosts entry for the existing bookmark. Both require the retained Lima disks. FileVault unlock and a Mac login remain necessary.

**Keep the drive containing the manager disk connected while Lima is running**, even with the desktop asleep. The source checkout is optional at runtime. If the disk is on an external volume, mount and unlock it at its usual path. The agent checks the disk before starting the manager and launchd retries if the volume is late. See [external disk maintenance](SETUP.md#external-disk-maintenance) before disconnecting the drive.

Run from the local application folder or use the installed launcher. The check returns nonzero if any required dependency is unavailable. A stopped guest is a normal idle state. A check never wakes it.

```sh
cd "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
python3 -B workspace.py check
python3 -B workspace.py routes
python3 -B workspace.py employees
python3 -B workspace.py start
python3 -B workspace.py stop
```

The operator controls apply only to the commissioned VM identified by `vmid`. They compare its name, node and UUID to the existing assignment before acting. The start path reuses the broker's VM-scoped API token. Stop runs the guest idle check under the launcher lock, refuses a busy guest and never forces a shutdown. The guest's own idle timer checks for 15 minutes of continuous inactivity, absence of logins, grants and browser state. It can sleep between appointments. Use the [provisioning CLI](../proxmox/README.md) for a **new** assignment. It refuses to overwrite a VM. The bridge in this pilot has a single guest lease. Expand it before adding another guest.

The installed bookmark is `OpenEMR Workspace.webloc`. Its target comes from the deployment profile. The private edge routes signed-out requests to NetBird. The supervisor checks the workspace and desktop redirects, private clinic service, current reverse proxy source, Directory decision and installed clinic binding. The [clinic login agent](SETUP.md#connect-the-retained-clinic) must also be installed. The [warm Safari acceptance run](../TESTING.md#safari-through-the-retained-https-bookmark) covered Google login, the dashboard, a synthetic search and cleanup.

Use `python3 -B workspace.py advisories` for the [scheduled advisory checks](SETUP.md#schedule-advisory-checks). Review a 10 exit separately from availability. A powered-off desktop can have a fresh scan of an older, cached inventory.

The optional `routes` command tests all five [signed-out entry points](SETUP.md#employee-route-acceptance). It uses the profile's HTTPS hosts, checks each redirect without following it and prints only pass or fail for each path. Run it before opening a pilot window. The supervisor keeps its ordinary two sign-in checks.

## Operator dashboard

**Employee access** shows aggregate assignment, approval, local suspension and missing approval counts. **Desktop warm-up** shows running, selected, eligible and connected desktops. Selected means the desktop is on the reviewed list. Eligible includes a current Directory and proxy decision and no maintenance hold. A running VM can still be connecting. The page indicates recent observations only. Open [employee administration](EMPLOYEES.md) to audit the mapping, rehearse the assignment or prepare private records. No per-user data, login controls or policy changes are exposed through the HTML file.

**Booted expected kernel** counts desktops whose running kernel image and installed kernel metapackage had matching package versions at inventory time. An old kernel can still be running after a successful install. If the count is low, check the individual desktop reports before replacement. Older manager reports show **Check unavailable** until the [monitor is updated](SETUP.md#schedule-advisory-checks). The count alone says nothing about outstanding fixes.

**Arm64 boot files match packages** counts Arm64 guests where both EFI paths, loaders and the installed GRUB module matched their packaged files at inventory time. Missing checks and differences require review. Refresh the [monitor](SETUP.md#schedule-advisory-checks) and collect a live inventory before relying on an older report. A match does not verify firmware settings. The row is omitted for a fleet without Arm64 desktops.

**Can start now** counts the eligible sleeping desktops that fit the [warm-up limits](SETUP.md#warm-up-capacity) at the latest sample. **Deferred for capacity** counts the remaining eligible sleeping desktops. Zero in both rows is normal when the selected desktop is running. The number of eligible employees can exceed current capacity. The manager RAM figure covers the Linux manager inside Lima. The running limit is an operator ceiling, and the actual start count also depends on resource use and the reviewed list.

An optional [pre-shift warm-up](SETUP.md#prepare-an-assigned-desktop-before-a-shift) starts the commissioned VM ahead of sign-in. The default remains on demand. Both paths leave Google authentication and the OpenEMR grant to the employee.

Open `OpenEMR Status.html` in the local application folder. The Mac writes a private snapshot after each HTTPS health check. It includes the 19 named checks, guest power state, certificate dates and advisory counts. It contains no patient or employee details, remote scripts or control buttons. The employee bookmark is separate. Choose **Refresh** to read the latest snapshot. Open pages mark service checks stale after two minutes even if the supervisor stops.

**Under maintenance** counts active assignments whose broker hold is present. Retired machines do not count. When all are held, **Sign-ins paused** takes precedence over the usual desktop status. A partial hold shows the count and a message that some desktops are unavailable. The panel omits stale counts and older manager reports may lack the field. Check the current employee approval and route before relying on a desktop. A green service check alone cannot confirm admission.

Allow a second supervision cycle for the first certificate and advisory results. The Mac reads these independently once per hour and once every five minutes respectively. If collection fails, the supervisor retries after two minutes. A failed or missing probe never counts as a successful check. For details run `workspace.py check`, `workspace.py certificates` and `workspace.py advisories` with Python. If the page itself stops updating, inspect `health.json` and the login agent. This is a service view. Only a fresh login, search and session cleanup can establish employee readiness.

On a transferred site look for **On this Mac**. The browser date is the earliest certificate expiry across the four local names. Schedule [manual renewal](CONTROLLER-MOVE.md#operating-a-transferred-site) even if the private peer timer is healthy.

**Recent proxy checks** shows up to one hour of samples for the current deployment. A missing identity means the manager could not verify the embedded NetBird source. An unavailable manager means the supervisor had no decision to report. Refresh after a failure to distinguish an ongoing issue from a recovery. The historical counts never grant access. They have no samples for intervals when the supervisor was off.

**Mac startup** tracks the first supervisor attempt in the current Mac boot for this deployment. The supervisor saves a private digest of the macOS boot session identifier in `startup.json`. The first installation or a changed deployment shows **Initial baseline**. A different boot on the same deployment shows **Restart observed**. Restarting a service increments the attempt count without resetting the timer. A missing record or a clock change can require another baseline.

The first healthy observation requires both configured login agents running, the saved bookmark matching the site and all 19 service checks passing. It measures wall time from the supervisor's first attempt. It excludes power-on, FileVault unlock and macOS sign-in. The dashboard omits the boot and profile identifiers. Current service checks can fail after the first success. Use the [employee route](SETUP.md#employee-route-acceptance) to verify browser access independently.

**Free space** compares the Mac volume containing this Lima instance's disk with the manager's local Proxmox image store. Each can fill independently. The supervisor samples in the background about once a minute. Missing or stale samples become unavailable. Run `python3 -B workspace.py storage` for current MiB counts. Exit 10 is a low-space warning, exit 1 indicates a failed check. A warning does not interrupt access or change the 19 service checks.

The default warning threshold is 8192 MiB on either volume. To customize it, put a positive integer in `storage-reserve-mib` inside the private desktop directory alongside `manager_hosts`. The next probe picks it up. Keep the file outside Git. Review both actual free space and expected image growth before cloning. The threshold is advisory and does not allocate or reserve space.

## Reinstall the supervisor

From this directory, use `python3 -B workspace.py install` to update the local copy and write the LaunchAgent plist. Use `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.desktopondemand.openemr.plist"` on first install. For an already loaded agent, use `launchctl kickstart -k "gui/$(id -u)/com.desktopondemand.openemr"` to reload the script. For a deliberate maintenance shutdown, unload the agent with `launchctl bootout "gui/$(id -u)/com.desktopondemand.openemr"` before stopping Lima. Verify the guest is stopped first.

The manager host key is pinned in the private `<desktop>/manager_hosts` file under the `manager` alias from the deployment profile. Verify it against the VM console before first use. Do not trust a replacement automatically. Lima must use plain mode, no host mounts and no automatic port forwarding. With the GUI login agent running, both Proxmox API listeners should be loopback-only inside Linux. Check that ports 85 and 8006 are absent on the Mac. Only the controller and synthetic clinic use explicit loopback forwards. The manager and guest trust the controller certificate independently.

## Retain the services

Install the [private certificate timer](SETUP.md#renew-private-peer-certificates) on the manager and keep the original issuing key there. From the kiosk checkout use `python3 -B pilot/renew-peers check` for a full comparison when the desktop is running. This exercises the broker and launcher TLS listeners, including the controller's trust bundle. Check `python3 -B pilot/workspace.py certificates` for controller, proxy and transferred browser expiry. The supervisor records the 30-day warning hourly in `health.json`. Use the [login timer](SETUP.md#time-a-fresh-employee-login) for an assigned test.

Run `install-network` from this directory on the already enrolled guest and manager with access drained. It preserves each existing peer's root-only `/root/nb/` configuration and state. The manager requires [the generated bridge unit](dod-lab-bridge.service.in), the configured private bridge, a verified loopback-only pveproxy configuration and no Lima guest agent. The privilege-separated wake token is restricted to the assigned VM with no scheduled expiry. Rotate or revoke it on reassignment or compromise. The [reader installer](SETUP.md#install-the-directory-reader) installs the manager controls and an independent, renewable read-only Directory check. The initial loopback binding is empty. The [HTTPS migration](SETUP.md#switch-the-idle-pair-to-https) provisions the approved clinical client into a root-owned file. A positive Directory decision alone cannot open a desktop.

**Split deployments only.** Use [the proxy and routing runbook](SETUP.md#install-the-private-netbird-reverse-proxy) on the remote Linux host to enable employee routes after checking both backends. Without `DOD_EMPLOYEE_ROUTES=enabled`, an edge reinstall closes both employee routes. Set `DOD_DNS_FILE` to the private Cloudflare DNS token file. `python3 -B dns.py` checks the four dedicated DNS-only records against the host's VPN address. With `DOD_CREATE_DNS=yes` it creates missing names and refuses to replace existing records. Run `install-edge` from a dedicated directory with the Caddyfile and Compose file. It uses the local Caddy image with the Cloudflare DNS plugin, an independent container and private certificate data. DNS-01 validation is performed by Let's Encrypt. The edge listens on the private VPN address on 19443. The public names disclose that VPN address. Keep keys and generated data outside Git.

Confirm every planned browser name resolves to the expected private listener and `/_pilot/tls` returns 204 without certificate exceptions. The [test record](../TESTING.md) distinguishes the Mac service restart, the guest's network readiness and a real signed-in employee session.
