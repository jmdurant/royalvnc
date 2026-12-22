# Employee administration

The retained HTTPS pilot has one assigned desktop. The employee tools compare its installed records, rehearse rebuilding them and prepare private configurations. The two-employee exercise uses a separate synthetic clinic. Keep the deployed bridge, DNS, routes, OAuth clients and access policies unchanged during that exercise.

## Verify the live assignment

From the Mac application directory run these commands.

```sh
cd "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
python3 -B workspace.py employees
python3 -B workspace.py rehearse-employees
```

The first command is read-only. It checks the pinned profile, active broker invocation and assignment receipt, actual Proxmox UUID, loaded OAuth credentials and scopes, Google binding and reviewed warm-up list. A missing approval and a local suspension have separate counts. A selected VM counts as warm only when eligible, running and connected on its assigned NetBird address. No check starts a VM. Open **OpenEMR Status.html** for a local snapshot. The supervisor runs this check in the background alongside health checks. A failed check, conflicting guest power state or stale observation leaves the panels awaiting another check. No approval decisions use the dashboard.

The optional second command uses the existing read-only Directory credential on the manager to verify the immutable account ID, primary address, active status and both two-step verification fields. It reconstructs the assignment from the installed mapping, compares the generated files and removes the temporary directory under `/run`. It does not create or modify Google users, change OpenEMR registrations, enable a warm-up schedule or grant access. Check OpenEMR registration and NetBird routes separately with the normal clinic and [employee checks](SETUP.md#employee-route-acceptance).

## Install or update

1. Use the commissioned HTTPS profile and the [warm-up job](SETUP.md#prepare-an-assigned-desktop-before-a-shift). Wait for the assigned guest to be idle and stopped. Pause a recurring warm-up timer if one is enabled.
2. From the kiosk checkout on the Mac, run `python3 -B pilot/install-employees --check`. This loads the candidate modules together in a temporary directory, rehearses the live roster with a fresh Directory lookup and removes the candidate files. Then run `python3 -B pilot/install-employees` to update the manager's profile reader, assignment reader, manager commands, roster, employee tools and scheduler. It requires all assigned VMs to be asleep, saves previous files under a private directory, verifies the installed copies and restores replaced files on a failed audit. Keep the backup path. No service restarts. Long-running processes such as the broker keep their loaded code until the next planned restart. Do not change the live roster or profile during this update.
3. Back up the installed Mac copies of `workspace.py`, `status_view.py` and `status.html`. Verify that `deployment.py` matches the installed revision. Deploy the three files from `pilot/` with the original private permissions and restart only the workspace supervisor with `launchctl kickstart -k "gui/$(id -u)/com.desktopondemand.openemr"`. The clinic agent can remain running. To roll back, restore those three files and restart the supervisor again.
4. Run the two commands above, then `python3 -B workspace.py check` and `python3 -B workspace.py routes`. Allow the background checks to finish and refresh the local page. With `CHROME_BIN` and Puppeteer configured, run `node tests/status-view.cjs "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/OpenEMR Status.html"` from the checkout.

## Plan additional desktops

Work on a private **copy** of the HTTPS deployment JSON. Keep the existing top-level desktop as the primary. Add the optional `additional_desktops` array. Each row has exactly five fields. Supply a new desktop DNS label, Proxmox VM number, unused address on the site subnet, dedicated OpenEMR client ID and dedicated NetBird user group. Use the values reserved for your site. This example illustrates one extra row.

```json
{
  "desktop": "east-wing",
  "vmid": 3422,
  "guest_ip": "10.26.0.4",
  "provider_client": "east-clinician",
  "tester_group": "East office staff"
}
```

Set `CANDIDATE` to the private file, `LABEL` to the desired desktop label and `GUEST_PROFILE` to a new private path. Run from the kiosk checkout.

```sh
umask 077
python3 -B pilot/deployment.py plan "$CANDIDATE"
python3 -B pilot/deployment.py guest-profile "$CANDIDATE" --desktop "$LABEL" > "$GUEST_PROFILE"
python3 -B pilot/deployment.py plan "$GUEST_PROFILE"
```

Review the `desktops` list, including every callback, peer name, VM permission path and SSH alias. A guest profile contains only its own desktop. Additional peer prefixes incorporate the VM number. The manager profile covers the full list. Keep identities and client secrets in the private roster. The original single-desktop profile keeps its previous fingerprint. Adding a row changes the manager and controller fingerprint and requires coordinated commissioning.

The limit is eight profiles including the primary, matching the scheduled start list. It does not represent measured capacity. **Keep the live pilot on its current profile.** The [two-profile drill](../TESTING.md#december-21-commissioned-profile-checks) uses isolated VMs. The single-guest DHCP bridge and shared clinic relay cannot be used for this cutover. Separate guest networks, individual clinic sockets, controller policies and verified browser sessions are still required.

### Check NetBird routes before a cutover

For multiple desktops the clinic uses the complete site profile for the manager SSH connection. It also sends the individual desktop fingerprint in the request. The manager resolves the employee independently and rejects a missing or different desktop fingerprint, including during preflight. Use matching versions of `deployment.py`, `clinic.py`, `workspace.py` and `manager.py` when staging this feature. A single desktop retains the existing request format.

First [run the paired clinic checks](../sso/module-tests/README.md#test-the-private-proxy-with-two-clinicians). The isolated exercise creates one private API path per assignment and checks the destination from each VM. The installed single-desktop supervisor refuses a multiple-desktop profile on its shared relay. Keep the live deployment unchanged until the dedicated relays, broker, guest leases and NetBird routes have all been commissioned.

The shared bookmark uses the broker. For each desktop the controller must send `/workspace` to that broker, `/open` to the assigned guest launcher and `/` to the same guest's viewer. Each desktop needs a separate NetBird group and peer. Compare each generated group, peer and DNS name with the approved inventory. Verify the VM-scoped wake grant and exact OpenEMR callback independently.

Use the [controller assignment procedure](SETUP.md#install-the-private-netbird-reverse-proxy) for the primary, provider and blocked test user. For a multi-desktop controller, also create `private/desktop-users.json` in its private pilot directory as an owner-only regular file, mode 0600. It maps **additional** desktop labels to exact primary Google addresses. Do not include the primary desktop, credentials or secrets. The full check requires one active employee per assigned group, a distinct recovery owner, the expected blocked identity and no extra users. Verify those addresses match the manager roster. The separate NetBird and manager checks do not independently prove that the same person owns both records.

From the kiosk checkout on the Mac, run the following with the commissioned profile still active and the [manager update](#install-or-update) in place.

```sh
python3 -B pilot/check-employee-routes
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py certificates
```

The [route rehearsal](check-employee-routes) uses the pinned SSH connections. It stages the candidate reader and route generator in a temporary controller directory, queries the existing NetBird database read-only and compares the resulting Caddy routes and proxy certificate with the edge files. The manager checks the controller's peer addresses against the assigned VMs without publishing a new access decision. The Mac checks the bookmark and four signed-out endpoints per commissioned desktop. A second test validates [two synthetic desktop hosts](../tests/check_employee_edge.py) using the installed Caddy image with networking disabled. No images are pulled, no DNS records change and the deployed services keep running. The single-desktop timing observer still tracks the primary user.

The rehearsal does not activate any new routes. Use a separate deployment for commissioning. For multiple desktops the manager requires a complete controller peer map. The original address-only report is accepted only for a single desktop. Deploy the profile reader together with the matching NetBird and edge scripts. Update the proxy certificate SAN list and both trust copies before enabling new hosts. Avoid rerunning proxy initialization on an occupied controller.

## Prepare a private revision

The [manager tool](employees.py) stages an **inactive** revision. Use this only on a dedicated administrator-controlled Proxmox manager. Keep the input outside the checkout in an owner-only directory, as a root-owned regular file with mode 0600. Never put client secrets into arguments or logs. The top-level JSON object must have these fields.

| Field | Source |
| --- | --- |
| `server` | Fixed OpenEMR HTTPS installation URL, with no trailing slash. |
| `machines` | Array of verified Proxmox inventory objects with `node`, numeric `vmid`, `uuid`, `host`, `peer` and `proxy`. The host is the assigned desktop authority. The peer is the enrolled VM's tunnel IPv4 address. |
| `employees` | Array of records with `email`, string `google_id`, boolean `warm` and a `registration` object. The Google ID must come from a reviewed Directory lookup. |
| `employees[].registration` | Trusted clinic registration with `staffEmail`, OpenEMR user `uuid`, `client`, confidential `secret` and exact HTTPS `callback`. Use a dedicated provider client per assignment. |

Run as root from `/opt/dod-workspace`. Set `INPUT` to the private path. The selected machines must already be enrolled and running for the guest-agent checks. The command checks the node, clone name, UUID and NetBird tunnel. Include every current assignment. The tool rejects missing employees, changed machine identities, altered Google mappings and replacement clients. Use a separate migration for an image or client replacement. The retained deployment profile pins its existing VM and client. The general broker can accept multiple commissioned machines. Do not remove the deployment profile to expand the pilot.

```sh
python3 -B -m pilot.employees stage "$INPUT"
```

Match each registration's callback to the exact desktop authority. Input order is immaterial. Failed or duplicate assignments, extra permissions and missing Directory approvals stop staging. The resulting `/root/dod-rosters/roster-*` directory contains the individual assignments, Directory bindings, clinic handoff credentials and an optional warm-up list. Its contents are sensitive. The staging tool never deploys them. The manager's local administrative log records the action and revision or failure without employee details.

### Remove an employee

1. Apply the existing [local suspension](../access/README.md#suspend-an-assigned-employee) first. Verify the broker denies access, the session and browser profile have ended, and both token types have been revoked. Remove external access through the identity administrator, NetBird policy and dedicated OpenEMR account and client.
2. For a multi-employee revision, use the specific reviewed assignment's asset digest on standard input and the source revision name as the only argument following `retire`. The tool requires a matching local suspension marker. It builds a new version for the remaining employees and rematches their warm-up selections. It refuses to empty the roster. Closing the last desktop requires shutting down that deployment.
3. Verify and drain the old deployment before any cutover. Keep the local suspension in force, remove old routes and VM power grants, and verify stale access is denied. Rebuild before reassigning a retired VM. External account changes, activating revisions and retiring VM disks remain operator steps. Retiring a revision does not revoke a live session by itself.

## Verify two employees

For a separate check of assignment priority before sign-in, run the [one-slot drill](SETUP.md#test-two-assignments-with-one-warm-slot) with both clinic guests stopped. It exercises the scheduler and checks each booted guest's identity. Run the paired clinic exercise afterwards to check API access.

Run the [paired Proxmox exercise](../sso/module-tests/README.md#search-from-two-isolated-proxmox-guests). It uses the same [roster generator](roster.py) with temporary OpenEMR client credentials and synthetic Directory responses. It reverses the machine list before matching, creates both grants, suspends one account and changes only the lab's active revision. The in-memory broker retains the older mapping. The removed employee must fail at the bookmark, guest access, handoff and API. The remaining employee must see a successful empty search, with isolation of the two audit users. The original deployed assignment stays in place.
