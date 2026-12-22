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
2. From the kiosk checkout on the Mac, run `python3 -B pilot/install-employees`. It verifies the installed manager and broker, tests the staged and installed code and saves replaced files under a private directory on the manager. No service is restarted. Keep the backup path. Restore the previous copies to their original locations if needed.
3. Back up the installed Mac copies of `workspace.py`, `status_view.py` and `status.html`. Verify that `deployment.py` matches the installed revision. Deploy the three files from `pilot/` with the original private permissions and restart only the workspace supervisor with `launchctl kickstart -k "gui/$(id -u)/com.desktopondemand.openemr"`. The clinic agent can remain running. To roll back, restore those three files and restart the supervisor again.
4. Run the two commands above, then `python3 -B workspace.py check` and `python3 -B workspace.py routes`. Allow the background checks to finish and refresh the local page. With `CHROME_BIN` and Puppeteer configured, run `node tests/status-view.cjs "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/OpenEMR Status.html"` from the checkout.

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
