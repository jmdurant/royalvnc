# Employee administration

The retained HTTPS pilot has two assignments for one employee. OpenEMR and Workspace status each have a dedicated VM. Only the first has a clinic registration. The employee tools compare its installed records, rehearse rebuilding them and prepare private configurations. The two-employee exercise uses a separate synthetic clinic. Keep the deployed bridge, DNS, routes, OAuth clients and access policies unchanged during that exercise.

## Review assignments on the Mac

Use **Workspace Administration.command** on the operator's Mac for onboarding review. The screen shows linked OpenEMR staff, their direct ACL groups and the retained desktop inventory. Existing assignments are locked. You can propose a person for each additional desktop, including another application for the same person, and request that the VM be kept warm. **Save for review** creates an inactive proposal. It grants no access and leaves the running deployment untouched.

Run these commands from `examples/openemr-kiosk` on a commissioned pilot with the [employee tools](#install-or-update) and local clinic available. Update the employee tools first when the profile reader changes. Use the label from [the secondary VM exercise](#test-the-secondary-vm) for a lab review.

```sh
umask 077
python3 -B -m pilot.admin --check
python3 -B -m pilot.admin --lab "$LABEL" --install
```

Open the command beside **OpenEMR Pilot.command** under `~/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/`. The launcher uses a private, versioned copy of the review code. Reinstall it after updates. The server listens on a random loopback port. Launch it again to open a fresh browser session after reloading or closing the page. End it with Control-C in its Terminal window. Keep this launcher and the operator's SSH access on the administration Mac.

1. Filter by OpenEMR group, then choose a person and a warm preference for each proposed assignment. The [SSO module](../sso/oe-module-workspace-sso/README.md#staff-directory-for-assignment-review) supplies linked accounts. OpenEMR patient search requires provider authorization and exactly the **Clinicians** group. [Credentialing](#assign-a-read-only-credentialing-desktop) requires provider authorization off and exactly the **Administrators** group. Mixed memberships qualify for neither. Other linked staff can be reviewed for separate applications. No group automatically assigns a desktop.
2. Save the proposal and keep its revision. The manager looks up only selected addresses in Google Directory. An exact primary address, consistent account ID, active account, two-step enrollment **and** enforcement are required. Local holds and invalid staff links also block selection. A sample provider can exercise the disposable tests without a Google account. Do not weaken the live checks to accommodate sample users.
3. Protect the `administration` directory inside the pilot folder. Its private `proposal-*.json` files contain employee details. The local `audit.jsonl` records operations without email addresses. Recheck a lab revision with `python3 -B -m pilot.admin --lab "$LABEL" --verify "$REVISION"`. Lab proposals cannot be compared to a deployable roster.

### Verify a separate pilot administrator

The empty retained pilot has one assigned clinician and a second OpenEMR account for role checks. **My applications** lists explicit workspace assignments. A role can determine eligibility and the actions the server permits inside an app. An OpenEMR administrator gets no desktop automatically. The separate Workspace status app has no clinical OAuth registration. A proposed application title such as Credentialing creates no route or authorization.

For the dedicated empty test clinic only, keep all sessions closed and take a private database checkpoint before creating an account. Supply an unused local username beginning with `pilot` and the approved primary Google address through private shell variables. Use an account with two-step verification enrolled and enforced. The helper refuses existing users, existing assignments and role conversion. It checks Directory again on apply, creates an active OpenEMR **Administrators** member with provider, portal and calendar flags off, and discards a random local password. This is a privileged test identity.

```sh
printf '%s\n' "$GOOGLE_PRIMARY" | python3 -B -m pilot.pilot_admin --username "$LOCAL_USER"
# Review the account and site, then set REVIEW to the printed digest.
printf '%s\n' "$GOOGLE_PRIMARY" | python3 -B -m pilot.pilot_admin --username "$LOCAL_USER" --apply "$REVIEW"
```

For an already created, unassigned administrator, use only these checks. If an apply was interrupted, inspect the local audit and verify the record before doing anything else. Run the second check after [installing Provider Sync](SETUP.md#install-provider-sync-and-credentialing).

```sh
printf '%s\n' "$GOOGLE_PRIMARY" | python3 -B -m pilot.pilot_admin --username "$LOCAL_USER" --verify
printf '%s\n' "$GOOGLE_PRIMARY" | python3 -B -m pilot.pilot_admin --username "$LOCAL_USER" --capabilities
```

The CLI uses the registered clinician's UUID and the reviewed administrator's record. It exercises OpenEMR's scope parser and provider module controllers in process. It expects the administrator's own UUID, a denied clinician and denial of both administrative resources with the patient-search scope. It checks the empty installed queue, then tests a synthetic review item in a connection-local temporary table and verifies the permanent queue is still empty. It never issues a bearer token. A separate administrator login, scoped client and browser exercise are still needed.

### Assign a read-only credentialing desktop

This is a separate OpenEMR registration for the empty pilot. The isolated pair has exercised the Flutter workflow. The retained administrator registration is staged and disabled. Keep the primary OpenEMR assignment and any named applications. Add a secondary desktop to the private candidate profile using the site's own values for `desktop`, `vmid`, `guest_ip`, `tester_group` and a unique `provider_client`. Set `"clinic_access": "credentialing"` and omit `application`. The title is reserved. An ordinary application has no login handoff.

1. Verify the [provider module installation](../sso/module-tests/README.md) and the linked administrator above. Check the employee's primary address and Google two-step enrollment and enforcement. The operator screen lists eligible staff and requires an explicit choice. The assignment does not grant or modify an OpenEMR role.
2. Export the individual desktop with `python3 -B pilot/deployment.py guest-profile "$CANDIDATE" --desktop "$LABEL" > "$GUEST_PROFILE"` in a private folder. Run `python3 -B pilot/build-provider "$APP_REPO" "$NEW_RELEASE" --profile "$GUEST_PROFILE" --revision "$(cat "$DOD_SEARCH_CANDIDATE/revision")"` with Python 3.13. Build the provider from the pinned application revision using the same Build Customizer profile, SDK and web base path. The marker selects the credentialing contract in `pilot/build-provider`. Never substitute a patient-search archive for this client. The Flutter handoff compares the exact granted scope set with its compiled contract.
3. Use the [second client procedure](#connect-a-second-clinical-desktop) with the administrator role and the restricted build. Stage a disabled client and review its callback, registration and deployment fingerprints before activation. The broker keeps the primary search profile and selects a separate permission set from the installed VM binding. The new client uses `openid api:oemr api:port api:fhir user/LicenseVerification.read user/ProviderOnboarding.read`. Flutter's generator requires the protocol selectors and an `offline_access` entry. The broker strips the latter and refuses refresh material. The gateway exposes no portal endpoint.
4. Check the dedicated listener before release. It permits the administrator capability check and exact list filters for ready, pre-review and active queues. It rejects writes, arbitrary queries and patient searches. Only empty results are accepted. Real rosters, external spreadsheets, license checks and approval decisions are outside this test. Withdraw the assignment and retire its registration before reusing the VM.

Flutter has three ways to reach administration in the workspace app revision.

| Entry | Behavior |
| --- | --- |
| Regular provider home | `HomePage` adds **Admin Tools** after the session check. Open **Unified Verification → Approval Queue** for credentialing. |
| Build Customizer → Features → Launch Admin Tools | A provider build with `enableAdminMode` set to true launches `AdminApp` directly. The administrator session check still applies. Keep this off for both workspace handoffs. |
| Dedicated Credentialing desktop | The restricted provider OAuth contract selects the read-only **Approval Queue** directly after the handoff. `AdminSessionGate` checks access before loading the queue. |

The Firebase path matches the administrator claim to the signed-in provider. The workspace build has Firebase disabled. It reads `LicenseVerification/access` from OpenEMR and requires an explicit administrator flag and the same OpenEMR user ID. The workspace assignment, the Flutter menu and the server permissions are separate decisions.

The dedicated build opens the restricted queue. Its first tab reads the native OpenEMR review list. It makes no Google Sheets requests and exposes no approval, verification or invitation controls. The desktop requires a successful single-use sign-in and an administrator identity matching the signed-in OpenEMR user. The ordinary app retains its administration menu.

Repeat the [mixed-role drill](../sso/module-tests/README.md#test-a-clinician-and-a-credentialing-administrator) before touching the retained site. Keep the assigned build and the disposable test archives separate. Verify the assigned build against the exported guest profile with `python3 -B pilot/check-provider "$NEW_RELEASE" --profile "$GUEST_PROFILE"`.

For a retained Mac with an existing application, use this order.

1. Keep a private copy of the installed site and the proposed profile. [Update the readers](#install-or-update) and [capture the current controller](CONTROLLER-MOVE.md#capture-the-current-controller). Preserve a private clinic database checkpoint as well.
2. Check the new desktop against the stopped clone's UUID and the guest profile. [Stage its browser certificate](#prepare-a-new-desktop-certificate-from-the-original-issuer), [stage the private proxy](#prepare-the-internal-proxy-for-one-additional-application) and [check the gateway](#check-the-application-gateway-with-the-installed-browser-certificates). Keep the additional host inactive.
3. Use [inventory-only enrollment](#sign-in-locally-and-reconnect-a-staged-guest) once. Save the inventory basename and a fresh controller snapshot. Confirm that the key was removed and the guest stopped. Use the reconnect command with the saved inventory for subsequent boots.
4. During reconnect open the [operator review](#stage-additions-from-the-operator-screen). Select the approved non-provider administrator and the newly enrolled VM. Save the proposal and stage it once. Keep the revision in the private operator folder. Wait for the VM shutdown acknowledgment.
5. Run `python3 -B pilot/activate-roster check` and `python3 -B pilot/activate-roster plan "$REVISION" --candidate "$CANDIDATE"`. The live roster and proposed roster should differ by one VM. Keep the client disabled while preparing the clinical guest, independent employee routing and the rollback rehearsal. The single-employee application switch assumes a shared owner and cannot activate this second employee.
6. After verifying the installed guest and its persistent network, [rehearse recovery, grant and withdrawal](CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) with the same proposed profile and an independent controller lab. Check that the synthetic reviewer received only Credentialing and lost it after a cold start. This can run before the administrator's first Google sign-in.

### Install and cold-boot the credentialing VM

Follow the [staging steps](#assign-a-read-only-credentialing-desktop) through the three-desktop plan check. The current pilot has two installed desktops. Supply the approved `CANDIDATE`, `LABEL`, `INVENTORY` basename, `REVISION` and the private `RELEASE` directory built from the assigned **single guest** profile. A disposable test build points to a different issuer. Keep the old deployment installed, both current VMs stopped, warm starts paused and the clinic running. Check the manager and controller readers against this checkout. Install the employee tools and review the shared certificate timer (`pilot/renew-peers install` with the site's current validity options). The manager must understand credentialing boot receipts before the verification run.

```sh
umask 077
credentialing_step() {
    python3 -B pilot/commission-status "$@" --candidate "$CANDIDATE" \
      --desktop "$LABEL" --inventory "$INVENTORY" --revision "$REVISION" \
      --controller-login --credentialing-release "$RELEASE"
}
credentialing_step rehearse
credentialing_step rehearse --begin "$REHEARSAL_REVIEW"
credentialing_step install
credentialing_step install --begin "$INSTALL_REVIEW"
credentialing_step verify
credentialing_step verify --begin "$VERIFY_REVIEW"
```

For each pair, check the action, VM and source digest, then use its review digest in the second command. Require identical source digests across all three pairs. A failed command requires checking Proxmox power, the guest backup and the manager's receipt before another action. Never repeat enrollment or discard the original snapshot to retry. Keep the source checkout and sealed release for subsequent verification.

The guest uses the saved NetBird peer and a temporary controller-only bridge. The Mac checks the Customizer path, site, OAuth contract, compiled entry points and package inventory. It sends the reviewed web archive through pinned SSH. The manager checks the archive and transfers bounded chunks through the Proxmox guest agent. No clinic secret is installed on the guest. The VM generates its TLS private key locally. Rehearsal installs the release, verifies it, restores the original web directory, configuration, service files and hostname settings, then rechecks isolation before shutdown. Installation keeps those originals in `/root/dod-credentialing-before` on the guest.

Verification starts the stopped guest without sending a new build. Require the original certificate fingerprint, the exact web file inventory, a local sign-in preflight for the configured mount, denial for an unrelated origin, no upstream clinic or default route and refusals from the broker for both access and sign-in. After shutdown the manager records `credentialing.json`, `application.json` and `verified-boot.json` beside the verified clone. The shared certificate check can read this evidence without waking the VM. Verify the current assignments with `python3 -B pilot/activate-roster check`. Keep the registration disabled through independent employee routing and recovery rehearsal.

### Retain the inactive credentialing network

After the temporary boot check, use the same checkout with the manager's networking tools updated. The review receipt and approved revision bind the inactive network to the exact release, identity, VM and desktop profile. The manager's installed roster determines whether a clinic relay is permitted. A pending assignment gets only the controller connection. Use the previous shell function and variables.

```sh
credentialing_network() {
    python3 -B pilot/install-secondary-network "$1" "$LABEL" \
        --candidate "$CANDIDATE" --revision "$REVISION"
}
credentialing_network install
credentialing_network check
credentialing_network restart
credentialing_step verify --managed-network
credentialing_step verify --managed-network --begin "$MANAGED_REVIEW"
credentialing_network check
python3 -B pilot/activate-roster check
```

Use the review digest from the first managed verification. Require the same source digest and certificate as the original cold boot. This second boot leaves the guest stopped with the manager bridge and relay running. Repeat `verify` with `--managed-network` while that network is installed. The temporary variant refuses existing pins. Use `credentialing_network stop` only on the stopped inactive guest to disable the network while retaining its pin. Use `install` to bring it back. Preserve the candidate, disabled registration, original profile, manager revision and clone receipts for boot and recovery.

At a future coordinated release, keep the guest stopped and sign-ins held. After the manager and Mac have the candidate profile and the dedicated clinic socket is ready, rebuild this guest's network with the installed roster. Omit the candidate arguments. The ordinary `restart` command checks for the new listeners before stopping the old ones, so it cannot switch between these two configurations.

```sh
python3 -B pilot/install-secondary-network stop "$LABEL"
python3 -B pilot/install-secondary-network install "$LABEL"
python3 -B pilot/install-secondary-network check "$LABEL"
```

Require the controller and the guest's own clinic listener before release. For rollback under the hold, run the same `stop` command while the candidate is still installed. The relay also exits if the installed roster withdraws its assignment. Keep the new network disabled while restoring and verifying the original deployment. Release the original roster after it passes all checks. Only then, with all desktops drained, run `credentialing_network install` and `credentialing_network check` to restore controller-only access. Inactive installation refuses an active maintenance hold. The full switch and rollback still need a coordinated rehearsal.

### Check the administrator's first NetBird sign-in

Use the retained Mac, the private candidate file and the review revision from the preceding steps. Run this before enrollment and again after the employee signs in. It works with the VM stopped and the registration disabled.

```sh
python3 -B -m pilot.credentialing_identity "$REVISION" --candidate "$CANDIDATE"
```

The check compares the saved assignment, current SSO module link, Provider Sync installation, disabled OAuth client and Google Directory identity with two-step verification enrolled and enforced. The pinned reader compares the exact Google subject on the installed connector and workspace account. Only a fixed status comes back from the controller. It creates no account, session, group or grant.

| Result | Next step |
| --- | --- |
| No NetBird identity | Use [Workspace Enrollment](#request-a-pending-netbird-account-on-the-mac) for one Google sign-in. Keep the dashboard and management API off the employee gateway. |
| Pending approval | Confirm the selected employee is blocked and has no groups. Leave the request pending until the independent assignment has been reviewed. |
| Blocked | Investigate the existing block with the operator. Do not clear it automatically. |
| Enrolled without a desktop group | Review the independent assignment and recovery plan before granting access. |
| Unable to verify | Recheck the candidate, the clinic and Directory, and the controller. The check refuses an existing group, privileged NetBird role, service account, ambiguous account or unexpected identity state. |

In the pinned NetBird version, the [workspace callback](https://github.com/netbirdio/netbird/blob/v0.85.2/management/server/http/handlers/proxy/auth.go#L98-L114) requests a session using an [existing user record](https://github.com/netbirdio/netbird/blob/v0.85.2/management/internals/shared/grpc/proxy.go#L1815-L1857). New membership goes through the [management account flow](https://github.com/netbirdio/netbird/blob/v0.85.2/management/server/account.go#L1617-L1644). The employee remains a regular NetBird user even if OpenEMR grants administrator privileges. The separate VM enrollment registers a device only. Keep private management TLS pinned and the trusted employee gateway unchanged. The old split-host dashboard instructions are specific to the earlier installation.

### Check the proposed administrator route

Run from the kiosk checkout with both installed desktops and the candidate stopped, warm starts paused, the credentialing network installed and the new OpenEMR registration disabled. Use the private profile and revision from the operator review.

```sh
python3 -B -m pilot.credentialing_identity "$REVISION" --candidate "$CANDIDATE" --routes
```

Repeat after the first Google sign-in. The read-only operator compares the existing two routes to the clinician and checks the third peer, its groups, VM, browser certificates, private relay and the proposed service. The manager matches the assignment to the disabled OpenEMR registration and a different Directory identity. The controller checks the administrator address and Google subject together. An absent user, a blocked pending request and an approved user without groups have distinct results. An existing block without a request, extra memberships, conflicting addresses or an identity change during review stop the check.

An outstanding sign-in means the routing inputs passed and the employee has yet to enroll. A pending approval still grants no access. The command reports the state without returning a release digest or changing the live routes. Keep using the original two-desktop site until the independent release and rollback are verified.

### Rehearse the Mac and controller files

Before reserving a new name, keep the same preconditions as the route check. The current Mac hostname block must still match the installed site. Run this from the checkout with the reviewed candidate and a working local controller.

```sh
python3 -B -m pilot.credentialing_identity "$REVISION" --candidate "$CANDIDATE" --rehearse
```

The operator checks current and proposed routes, then uses private copies to recover from all eight combinations of old and new deployment, destination and controller binding files in both directions. It rechecks the original files and hostname block. On the controller, the installer runs against a copy in shared memory with swap disabled. Twelve file positions cover the new certificate pair, private proxy and routes, two deployment copies, Caddy settings, token registration and the extra clinic listener configuration. The controller credential file stays outside the validation containers.

Expect three networkless Caddy starts. The first uses the original files. The second uses the new files and exercises each clinic listener's allowed and denied requests. The third verifies rollback, including removal of the new certificate pair and listener file. A missing backend in the test container is intentional. The separate mixed-role browser drill tests OpenEMR responses. A failure leaves the installed files alone. Investigate a mismatch before retrying.

This command cannot reserve a hostname, publish a NetBird service, approve a pending employee, enable an OpenEMR client or pause sign-ins. Repeat it after any change to the proposal or installed configuration.

### Request a pending NetBird account on the Mac

Use this once for a **missing** administrator identity with a prepared, disabled registration on the retained pilot. The regular workspace bookmark expects an existing NetBird user. This separate operator command uses the Google connector registered on this site. No change to Google redirect URIs, local trust, Caddy or NetBird groups is required.

1. Keep the candidate file and saved proposal in their private locations. Ensure that the controller Python has PyJWT with cryptography available. The Mac uses the existing pilot interpreter. Run the following from the kiosk checkout.

   ```sh
   python3 -B -m pilot.employee_login "$REVISION" --candidate "$CANDIDATE"
   python3 -B -m pilot.employee_login "$REVISION" --candidate "$CANDIDATE" --install
   "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/Workspace Enrollment.command" --check
   ```

   These checks stop at the redirect to Google. The installed launcher is bound to the proposal. It includes the controller template and a local copy of the code alongside the administration console. Reinstall after changing the code or choosing a different proposal.
2. With the employee present, open **Workspace Enrollment.command** in the pilot folder. The employee signs in on this Mac using the reviewed primary Google account. If the browser automatically selects a different account, switch profiles before retrying. The callback listens only on the Mac's loopback interfaces at the registered CLI address for up to five minutes. Close the tab after **Sign-in received**. The operator must check the terminal result.
3. Recheck with `python3 -B -m pilot.credentialing_identity "$REVISION" --candidate "$CANDIDATE"`. Require **pending approval**, blocked and no groups. If the operation was interrupted or the terminal reported a failure, run this read-only check first. An existing or blocked identity cannot be enrolled again. Check the browser account, the disabled registration, Directory status, the controller's approval settings and availability of its registered callback port before repeating a missing sign-in. Keep sign-in URLs and codes private.

The operator uses a private read-only NetBird session to check for a duplicate address before login and again before exchanging the code. Keep this separate from the Google subject lookup in the database, where email addresses are encrypted. The helper uses a fresh state, nonce and S256 PKCE challenge. After the callback it rechecks the proposal, OpenEMR, Directory and NetBird settings. The controller verifies the signed identity and access tokens against its pinned issuer, the CLI audience, Google connector, verified primary address and Directory subject. Only then does it request the employee's own user record through the controller's private management listener. This can create a pending user. The separate reader verifies the stored record even when the API denies access. No refresh token is requested or retained. The operator log records the revision and enrollment stage without an email or token. The helper cannot approve a request, enroll a device, add a group, release a desktop or enable an OpenEMR client.

### Test staff without Google two-step verification

Use [the disposable clinic](../sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) for sample providers. Its OpenEMR accounts and access groups are real records in a temporary database. The Google Directory decisions are test inputs. This covers group filtering, shared applications, separate desktops, synthetic searches and withdrawal. A sample record does not need a Google account to participate in this exercise.

Use the [two-browser drill](../sso/module-tests/README.md#exercise-both-flutter-desktops-against-the-empty-clinic) to exercise two Flutter provider sessions on Proxmox with these temporary staff records. Each client has its own Customizer build. The test uses synthetic Google responses and verifies each real OpenEMR search and logout. Keep sample records out of the deployed employee roster.

On the operator Mac, a staff listing confirms the clinic link only. Saving checks the selected addresses. When one chosen employee lacks two-step enrollment or enforcement, the whole proposal is refused. If eligibility changes after saving, staging checks again before preparing a new clinical client. Refresh the list and submit a new selection after the employee enrolls and Workspace enforces two-step verification. To proceed with other staff, use a profile covering their desktops and select only eligible people. An unselected sample user does not block onboarding. Keep existing assigned employees eligible as well.

Run `python3 -B -m unittest discover -s tests -p test_onboarding.py` in the kiosk test environment to repeat the mixed-account checks without a live sign-in. Two simultaneous employee logins still require two separate Google identities that pass the live checks and have matching OpenEMR records and commissioned routes.

### Stage one full clone on the Mac pilot

The single-node Arm64 pilot can prepare one extra desktop through the Mac’s pinned manager SSH connection. Use this procedure or the [pool-based provisioner](../proxmox/README.md#stage-an-additional-desktop) for a given VM. Keep the linked rehearsal machines for testing. Never use an employee disk as the source.

1. [Update the manager tools](#install-or-update) and start with a healthy, idle site. Prepare a private copy of the active deployment as `CANDIDATE`. [Append one desktop](#plan-additional-desktops) with an unused VM number, static guest address, label and group. The manager derives a separate bridge from the VM number. Set `PUB` to the path of the dedicated operator’s Ed25519 **public** key for this VM. Keep the private key with the operator in protected storage outside Git.
2. Run the preview from the kiosk checkout. Check the source against your image inventory and update policy. Record the reviewed hashes and confirm the VM number, profile and operator. A match proves continuity from review to copy. It says nothing about outstanding advisories or suitability for employee release.

   ```sh
   python3 -B -m pilot.stage_clone --candidate "$CANDIDATE" --ssh-public-key "$PUB"
   ```

3. Set `STAGING_REVIEW` to that preview digest. The apply step checks the installed assignments, template disk hashes and configuration, free space on both filesystems, existing bridge and IP reservations and wake privileges again. It budgets both full virtual disks plus 1 GiB beyond the configured reserve. It creates a full copy with a new identity, no autostart, static networking, no default gateway and no external resolver. It grants the existing wake user and its token only the primary role on the new VM path with propagation disabled. The API lists the privilege names as keys and reports inheritance in the values, as defined in [Proxmox AccessControl](https://raw.githubusercontent.com/proxmox/pve-access-control/master/src/PVE/API2/AccessControl.pm). An unexpected privilege stops the check even if its flag is zero. No pool or new provisioning token is needed.

   ```sh
   python3 -B -m pilot.stage_clone --candidate "$CANDIDATE" --ssh-public-key "$PUB" --apply "$STAGING_REVIEW"
   python3 -B -m pilot.stage_clone --candidate "$CANDIDATE" --ssh-public-key "$PUB" --verify "$STAGING_REVIEW"
   ```

4. Save the printed UUID privately. After an interruption, inspect the Proxmox task, VM power, permissions and root-only records under `/root/dod-full-clones/<vmid>/`. The manager writes `review.json` before cloning, `clone.json` before granting access and `verified.json` on a successful apply. The read-only `--verify` step can independently recheck a stopped clone with its first two records and completed grants. It compares the original review, active site, actual VM configuration and UUID, disk independence and exact permissions. It never repairs ACLs, overwrites a previous attempt or starts a guest. Resolve any discrepancy before proceeding.
5. Use the [manual review](#prepare-unassigned-desktops) below and check that the returned VM and UUID match. For an unattended boot test, set `REVIEW` to this **new** setup digest. The manager separately checks CPU, RAM and storage before startup. If deferred, wait for capacity and repeat the review.

   ```sh
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --begin "$REVIEW" --probe-only
   ```

   Require the final shutdown and network removal acknowledgment. The guest checks cloud-init, routing, closed clinical and management ports and trusted controller TLS. The command never requests a peer key or stages an assignment. Leave the clone stopped until ready for [enrollment](#automated-enrollment-for-new-clones). Setup retries only a capacity deferral, at most three times with a two-second pause. It releases the employee lock between attempts. Allow memory to recover before rerunning a deferred startup.

### Prepare unassigned desktops

Use a temporary controller connection for the first start. The admin screen needs a running peer to stage an assignment. Leave the current site profile installed throughout this step. Once an application passes its first installed cold boot, you can [retain its controller connection](#retain-the-network-of-an-inactive-application) before releasing access. Clinical guests still require an active assignment for their permanent network.

1. Set `CANDIDATE` to the private [site profile](#plan-additional-desktops) on the operator Mac. It must preserve every installed desktop in order and append at least one new desktop. [Provision a stopped full clone](../proxmox/README.md#stage-an-additional-desktop) for each addition. Keep the UUIDs from provisioning. Use this path only with the reviewed Arm64 template, local disks, serial console and the pilot's isolated bridge layout. Give the existing manager wake token only `VM.Audit`, `VM.PowerMgmt` and `VM.GuestAgent.Audit` on each additional VM. Verify the [manager tools](#install-or-update), supervisor and controller are ready.
2. Run the read-only review from the kiosk checkout. Compare each VM number and UUID against the provisioning record. Check the template and the operator key separately. The check rejects an existing network pin, shared bridge, linked lab clone, pending configuration, unexpected wake permissions or insufficient capacity. If a check fails, correct the issue and repeat the review.

   ```sh
   python3 -B pilot/deployment.py plan "$CANDIDATE"
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE"
   ```

3. Set `REVIEW` to the displayed digest. It covers the active site and assignments, proposed profile, frontend address and each reviewed VM configuration. Keep this terminal open.

   ```sh
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --begin "$REVIEW"
   ```

4. The manager starts the reviewed VMs with a controller relay only, including clinical guests. It checks the guest identity, first boot, network isolation and controller TLS through the gateway and a transient localhost listener. The probe uses a temporary copy of the public CA. It does not install NetBird or configure permanent trust.
5. From the trusted guest administration console, follow the [guest enrollment procedure](SETUP.md) for each new peer. Verify the controller certificate independently and install it on the guest. Use the displayed localhost controller origin and per-VM peer name, the assigned guest group and a separate one-time key per VM. Store the peer configuration privately. Keep setup keys out of the Mac prompt, inventory and logs. Verify each peer is connected to the intended controller. Never reuse another VM's identity.
6. Enter `read` on the Mac. The manager checks the VM identity and unique tunnel address twice, then writes a private `setup-<digest>.json` inventory under `/root/dod-roster-inputs/`. The Mac opens the [admin screen](#stage-additions-from-the-operator-screen) directly. Continue at step 4 of that procedure. The console rechecks each peer and Google eligibility before staging. Use test staff without MFA only with the disposable clinic.
7. Wait for the staging result and record the revision. Press Return in the terminal to close the console, shut down the setup VMs and remove the temporary relays and bridges. Pressing Return instead of `read` exits without staging. After interruption, confirm each VM's identity and power state and inspect the temporary network before retrying. A changed identity or uncertain shutdown requires operator review. No force-stop is requested. A saved peer, inventory or staged roster survives shutdown. Follow the separate [release procedure](#load-verify-and-release-an-application-assignment) and applicable [clinical steps](#connect-a-second-clinical-desktop) before allowing sign-ins.

#### Automated enrollment for new clones

To have the manager install the guest client and register its peer, use the following commands in place of steps 2 and 3. Keep step 1 and the same provisioning and capacity requirements. This option is for new, stopped full clones without a peer identity. It requires authorized API access on the configured employee controller. A working bookmark alone does not establish that the admin credential is current.

The automatic review reads the controller policy, guest group, existing peer and key names and certificate pin before manager review. It issues no key. If the management API returns 401 or 403, check the recovery operator’s account, permissions and token status through the private NetBird dashboard. Follow [NetBird’s authentication guide](https://docs.netbird.io/api/guides/authentication) if a new personal access token is needed. Replace only the token value in `private/pat.json` on the employee controller, using a private editor and mode 0600. Keep it out of shell history, logs and chat. Verify the review again and retire only the recognized superseded credential. Preserve the enrolled account and keep empty-lab bootstrap and token tools off this controller.

```sh
python3 -B pilot/deployment.py plan "$CANDIDATE"
python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --enroll
# Check each VM and UUID and the manager client checksum. Use that review digest.
python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --enroll --begin "$REVIEW"
```

The automatic review also covers the controller certificate and client checksum. It cannot be reused with the manual command. On `--begin` the operator first checks the configured controller, policies, group and certificate. The manager conducts step 4, then uses the guest agent to install the matching client and verified CA. Each reviewed guest receives a separate single-use setup key through private pipes. The controller confirms the peer name, group, connection and address and removes the key. The manager checks the addresses against guest interfaces before publishing the private inventory. The admin screen opens without the manual console or `read` step. Review and stage on the screen and finish with step 7. Release remains separate.

An interruption after registration can leave enrolled peers and private files under `/root/nb` in a stopped VM. Check the controller for unused keys and partially enrolled peers. Reconcile their IDs with the VM records before retrying. Never duplicate peer identities or reset the VM as a shortcut. The [one-Mac lab](LOCAL-CONTROLLER.md#enroll-a-real-test-guest) exercises volatile state. The [full clone trial](../TESTING.md#december-22-persistent-enrollment-and-roster-plan) verified persistent enrollment and two reconnects before release.

#### Sign in locally and reconnect a staged guest

For the transferred pilot with the original private recovery owner, use `--controller-login` on both the review and the approved run. The default still uses the operator access token. The command never switches authentication methods on its own. Reserve the owner option for an authorized operator on this dedicated pilot. For routine organization-wide automation, provision a service identity following the [NetBird authentication guide](https://docs.netbird.io/api/guides/authentication).

The controller performs a local dashboard authorization-code login with S256, using the configured issuer, registered localhost callback, saved owner and pinned HTTPS certificate. It validates the current owner and uses the bearer token inside the single SSH process. It requests no refresh token, stores no session and stops if the dashboard requires interaction or presents a different login flow. The token can remain valid at the issuer after the command exits. The employee’s Google login, MFA policy and private dashboard network exposure stay unchanged. Never pass owner credentials on a command line or add the login helper to a web route.

1. Save and verify a [controller snapshot](CONTROLLER-MOVE.md#operating-a-transferred-site) and compare the new clone with its provisioning records. To stop after recording inventory, run these commands in place of the automatic pair above. Read the UUID, client checksum and digest from the first command before setting `REVIEW`.

   ```sh
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --controller-login --enroll --inventory-only
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --controller-login --enroll --inventory-only --begin "$REVIEW"
   ```

2. Keep the private inventory basename as `INVENTORY`. Confirm the controller shows the intended peer offline and no matching setup key. Never rerun initial enrollment for that guest. To test a new boot without issuing keys, use the following pair with a **fresh** digest as `RECONNECT_REVIEW`.

   ```sh
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --controller-login --reconnect "$INVENTORY" --inventory-only
   python3 -B pilot/setup-desktops --candidate "$CANDIDATE" --controller-login --reconnect "$INVENTORY" --inventory-only --begin "$RECONNECT_REVIEW"
   ```

3. The controller requires an offline, non-ephemeral guest in the expected group. The manager checks the saved inventory against the proposed site, UUIDs, relay and addresses. After boot the client binary and CA must still match. The guest uses its protected identity from disk. The controller verifies the same peer ID and address twice. The manager compares the resulting inventory with the original before shutting down. Run the second command without `--inventory-only` to open the [operator screen](#stage-additions-from-the-operator-screen) while the VM is online. An inactive proposal still requires a separate release.

Automatic enrollment and reconnect require the controller to report the guest firewall enabled and client and server routes, DNS configuration, built-in SSH and VNC servers and remote jobs disabled. For a separate application, the manager [checks isolation again with the VPN online](../TESTING.md#december-22-application-isolation-during-reconnect) before accepting inventory. If this check fails, keep the change inactive and verify the guest image, peer settings and enrollment relay before retrying. An enrolled identity can persist after a failed check.

**Network-only rehearsal.** On an idle manager with an unassigned, retained [application lab VM](#test-the-secondary-vm), set `LABEL` to its saved label. Run `python3 -B pilot/setup-desktops --lab "$LABEL"`. This starts a background job and prints the private manager log path. Check the final result with `sudo tail -n 20 "$LOG"` on the manager and run `python3 -B pilot/install-secondary-network check --lab "$LABEL"` on the Mac. Require successful controller probes, a stopped VM, restored lab network and unchanged assignments. The harness temporarily stops only the identified lab network. It uses a separate lab identity check and never enrolls a peer. The production command must continue to refuse that VM.

### Stage additions from the operator screen

If the [setup tool](#prepare-unassigned-desktops) opened the console, skip to step 4. Otherwise use the manual inventory procedure for independently prepared VMs. Keep the existing profile installed. Set `CANDIDATE` on the Mac to a private [site profile](#plan-additional-desktops) that appends new desktops in priority order. The [manager tools](#install-or-update) must match this checkout. The operator's Mac needs a working clinic directory, the existing manager SSH connection and the candidate profile. The manager needs read access to the new VMs' configuration and guest agents. Start the new VMs and verify their NetBird enrollment. Existing VMs may stay asleep.

1. From the kiosk checkout, inspect the candidate settings and obtain the exact profile fingerprint.

   ```sh
   python3 -B pilot/deployment.py plan "$CANDIDATE"
   python3 -B -c 'import sys,pathlib; from pilot.deployment import load; print(load(pathlib.Path(sys.argv[1])).fingerprint())' "$CANDIDATE"
   ```

2. Prepare a private inventory **only for the additions** on the manager under `/root/dod-roster-inputs/`. Use a root-owned directory with mode 0700 and a root-owned regular file with mode 0600. Set `BASENAME` on the Mac to the filename, including `.json`. Never pass a secret as a command argument. Supply these values in the JSON file.

   | Field | Source |
   | --- | --- |
   | `profile` | Candidate fingerprint from the previous step |
   | `desktops` | Object keyed by each new desktop label from the profile |
   | `desktops.<label>.uuid` | Verified SMBIOS UUID of the dedicated Proxmox clone |
   | `desktops.<label>.peer` | IPv4 address of the enrolled guest on `wt0` |
   | `desktops.<label>.proxy` | Retained frontend peer IPv4 address verified against the installed HTTPS assignments and `DOD_ENTRY_PROXY`. The controller checks the rotating embedded proxy separately at release. |
   | `desktops.<label>.registration` | For OpenEMR set `"prepare"` for [automatic registration](#connect-a-second-clinical-desktop) or supply the exact five-field object for a pre-existing disabled client. Omit this field for a named application. |

3. Check the connections and open the local console. Use `--install` on the second command to replace the review launcher with this configuration. Keep the candidate file available at its original path.

   ```sh
   python3 -B -m pilot.admin --candidate "$CANDIDATE" --enrollment "$BASENAME" --check
   python3 -B -m pilot.admin --candidate "$CANDIDATE" --enrollment "$BASENAME"
   ```

4. In **Onboarding**, select a group, employee and warm preference for every new VM. Choose **Save for review**. Google enrollment means the employee has set up two-step verification. Enforcement means their Workspace policy requires it. Both must be true. A refusal saves no proposal. Correct the indicated issue, then refresh and review again. Partial proposals can be saved for later review but cannot be staged.
5. Read the confirmation and choose **Stage roster** once. Refreshing the screen cancels confirmation. For automatic registration, the confirmation names the VMs that will receive disabled OpenEMR clients. The manager rebuilds current grants from loaded records, keeps warm-up order, resolves new Google IDs, and checks the current and proposed assignments. It verifies new clone UUIDs, tunnel addresses and each clinical callback, client and linked staff UUID. The provisional profile is used only during the private build. The running broker continues to enforce its installed profile.
6. Match the revision in the private Mac audit to `sudo journalctl -t dod-access-admin` on the manager. Keep `/root/dod-rosters/roster-<revision>/` private. It contains the assignments, Directory bindings, clinic credentials, optional warm list and a `review.json` receipt for the old and proposed configurations. If the operation is unconfirmed, check both the audit and this directory before retrying. Reusing a completed revision is refused.

**Staging grants no access.** Confirm the OpenEMR registration and scopes against the actual clinic, guest identity, power permissions, proxy source, NetBird memberships, routes and TLS before a coordinated cutover. Each additional clinical assignment needs a [separate registration and private API connection](#connect-a-second-clinical-desktop). The [two-provider exercise](#verify-two-employees) changes only a disposable roster.

### Preview roster changes on the transferred Mac

A transferred pilot has one additional binding on the Mac. Before pausing access, review the proposed profile with the operator logged in. For an existing unassigned application use the first command alone. For a real addition or removal use the second command with the exact private file intended for that change.

```sh
python3 -B -m pilot.mac_roster --lab "$LABEL"
python3 -B -m pilot.mac_roster --candidate "$CANDIDATE" --save
```

The [preview](mac_roster.py) compares the installed site, pinned controller, exact Mac hosts block, gateway configuration and browser certificates. It accepts appended desktops or deletion of secondary desktops. It rejects changes to the primary, existing assignments, domain, port, manager and controller. Exit 3 identifies a new browser name without a certificate. Obtain a matching trusted chain and private key through the site's existing certificate process and verify them on the controller before continuing. Keep the DNS credential outside the controller. The addition steps `plan` and `load` repeat the check on a transferred site. This does not block suspension or emergency removal.

With `--save`, a private `review-*` folder under the Mac's `controller-local` directory contains the two deployment profiles, local binding, proposed hosts file and rendered Caddy configuration. A second export compares every byte. Keep the directory private because the hosts preview includes unrelated local names. Nothing is installed, no DNS record changes and no employee is enrolled. For a removal use a freshly staged certificate directory keyed to the remaining host order. Do not reuse a numbered key slot for another name.

The preview is one prerequisite for a coordinated change. Complete the controller, proxy, network and VM work under the manager hold. Compare the live hosts file again immediately before any authorized change. Keep the matching profiles, binding and host block together for restoration. Verify the signed-out checks and separately verify the employee's own identity and access before release. The [controller snapshot](CONTROLLER-MOVE.md) also supports the two-desktop site with one employee. Validate recovery for the expanded site before enabling additional employees.

#### Prepare the internal proxy for one additional application

Once all browser names pass the [Mac preview](#preview-roster-changes-on-the-transferred-mac), prepare the separate certificate that Caddy uses to reach NetBird on the controller's loopback interface. This procedure accepts one additional application or a credentialing desktop when the current site has one clinical client. Existing application bindings must be preserved in order. The controller needs OpenSSL and Python with cryptography 42 or later. Use the same private candidate file as the operator review.

```sh
python3 -B -m pilot.proxy_certificate --candidate "$CANDIDATE"
# Compare the deployment and intended application. Save the printed digest as PROXY_REVIEW.
python3 -B -m pilot.proxy_certificate --candidate "$CANDIDATE" --stage "$PROXY_REVIEW"
python3 -B -m pilot.proxy_certificate --candidate "$CANDIDATE"
```

The first command reads the active certificates and routes. The digest binds both profiles, the active proxy certificate, port and exact employee routes. Staging writes a fresh key, certificate, Caddy trust copy, employee routes and review record under `~/.dod-workspace-rosters/<candidate fingerprint>/` on the Mac's controller VM. The key stays there. Preserve that private directory separately from the active site snapshot. On retry the tool verifies the files and performs local TLS handshakes for the bookmark and each desktop. A changed active profile, route, certificate or incomplete preview stops the check. Keep any stale preview for investigation and review the profiles again.

For this addition, `activate-roster plan` reports a missing preview and can continue with guest setup. `load` requires a verified preview before pausing sign-ins. Neither preview command changes NetBird services, user groups, trust on the running edge or Mac hostnames. The [coordinated release](#load-verify-and-release-an-application-assignment) still requires a backed-up gateway, the approved group, service, network and a matching installation of both trust copies under the hold. Never rerun proxy initialization over the existing registration.

#### Prepare a new desktop certificate from the original issuer

This optional path is for a transferred Mac site with the original Linux gateway stopped and still reachable over pinned SSH. The issuer must match the original primary profile exactly. The Mac must match the current full profile, including previously added desks. The tool checks the issuer and recipient independently. Keep the original private DNS credential, ACME account and pinned Cloudflare-enabled Caddy image on the issuer. The running Mac site has no dependency on that machine for normal sign-in. Use `CANDIDATE` with exactly one appended desktop and no other changes.

```sh
python3 -B -m pilot.desktop_certificate --candidate "$CANDIDATE"
# Verify the single DNS name and the selected profile before setting CERT_REVIEW.
python3 -B -m pilot.desktop_certificate --candidate "$CANDIDATE" --apply "$CERT_REVIEW"
python3 -B -m pilot.mac_roster --candidate "$CANDIDATE" --save
```

The issuer checks the active zone and requires the new DNS name and its challenge record to be unused. A temporary Caddy container binds only its own loopback with no ports published. The [DNS challenge](https://caddyserver.com/docs/automatic-https#dns-challenge) creates a temporary TXT record. Issuance makes the requested hostname visible in certificate transparency logs. No browser A or AAAA record is needed. The command checks DNS cleanup and saves the pair under the issuer's private `pending-certificates/<name>/`. A retry reuses a verified copy. If interrupted, check the private certificate folder, the challenge record and the isolated job before trying again.

The client transfers only the new certificate chain, private key and Caddy metadata over pinned connections. The recipient checks the key match, exact single hostname, trust and at least seven days of validity before adding the private folder. The active numbered files, Caddy process, DNS address records and Mac hosts file remain unchanged. Back up both copies. Include the new name in your renewal procedure before release. This command never overwrites a certificate or renews existing names.

### Match the current tester to one proposed application

For a transferred site with one clinical desktop, use this additional check before granting its employee a second desktop. Finish the [internal proxy preview](#prepare-the-internal-proxy-for-one-additional-application) and [managed application boot](#retain-the-network-of-an-inactive-application). Keep both VMs stopped. Use the same operator review as the installation. Run from the kiosk checkout with the clinic available.

```sh
python3 -B -m pilot.application_route --candidate "$CANDIDATE" --revision "$REVISION"
# Save the printed digest as ROUTE_REVIEW after checking the selected revision.
python3 -B pilot/activate-roster plan "$REVISION" --candidate "$CANDIDATE" --route-review "$ROUTE_REVIEW"
```

The [controller review](../netbird/application_route.py) uses the existing private owner login with read-only API access. It checks the current assignment and services, Google tester, connected broker and frontend, two offline guest identities and availability of the new group name. The proposed service uses the existing target generator. A fresh comparison value lets the [manager](application_route.py) verify the Google identity against both grants. The manager also checks the approved roster, Directory decisions, absence of clinical handoff for the application, guest certificate and enabled network.

The digest binds the existing and proposed roster, service plan, peer addresses, configured groups, service identities and proxy review. Planning can run without the digest. Loading this first extra application on the transferred Mac requires the digest and the verified local name below. Review alone creates no application group, membership or service. Verify the live route and membership separately during release.

Before publishing the group or service, [rehearse the grant and withdrawal](CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) on a fresh controller snapshot. This includes the [recovery checks](CONTROLLER-MOVE.md#rehearse-with-an-enrolled-application-before-publishing-it). Keep the lab VM profile separate from the proposed deployment. Keep both employee guests stopped for the route review.

#### Check the application gateway with the installed browser certificates

Run after staging the private proxy certificate and the new browser certificate. This check works before or after the Mac name reservation. Keep the original deployment active and the additional application inactive.

```sh
python3 -B -m pilot.proxy_certificate --candidate "$CANDIDATE" --check-gateway
```

The [gateway check](proxy_preview.py) verifies the running Caddy image, private controller trust, current route files and deployed hostname order. It starts separate Caddy processes for the original, proposed and original configurations in sequence. It uses the real browser certificate chains and keys from the controller in private RAM on a VM with swap disabled. No keys travel back to the Mac. Only the selected files are mounted read-only. No ports are published. The temporary container uses its own loopback addresses and normal CA trust store. TLS must succeed for every name. Checks cover browser restrictions on the clinic token, patient and onboarding paths, the login service and the private desktop listeners. For a credentialing addition, the probe uses each private Unix socket with TLS, checks the allowed reads and rejects crossed patient and onboarding reads, writes and token requests. No live upstream is attached, so a selected backend can only return a gateway error. Employee authentication and proxy forwarding need separate checks.

#### Reserve the application name on the Mac

Before pausing sign-ins, use the candidate, revision and route review above. This applies to one new application joining one clinical desktop on the transferred Mac. Keep the original assignment active for this step. Run from the kiosk checkout with the clinic dependencies on PATH.

```sh
python3 -B -m pilot.mac_roster --reserve-name --candidate "$CANDIDATE" \
  --revision "$REVISION" --route-review "$ROUTE_REVIEW"
```

macOS requests administrator authentication for the change to `/private/etc/hosts`. The [name tool](mac_roster.py) checks the current controller, approved manager review, existing certificates and saved Mac hostname block before asking. It preserves the current three Mac files, original block and review digest under `controller-local/before-roster-$REVISION/`. Use that directory's `deployment.json` as `ORIGINAL`. Keep the matching private `review-*` preview. The hosts file can include unrelated private names. Never commit either copy.

A retry accepts the original block or its exact reviewed replacement. All five names must resolve exclusively to Mac loopback. A public IP, an additional IPv6 answer, a changed unrelated line or a different roster stops the operation. A canceled prompt leaves the original roster available. This step publishes no route. Recheck the result by repeating the command. If the change is abandoned, run the same command with `--undo-name` in place of `--reserve-name` after the three machines are back on the original deployment.

#### Switch the transferred controller for one application

Start with one clinical desktop and one proposed application for the same Google employee. Complete the fresh [access recovery drill](CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) and [reserve the application name](#reserve-the-application-name-on-the-mac). Keep the original profile installed. Run this before loading the manager.

```sh
python3 -B -m pilot.controller_rollout prepare --candidate "$CANDIDATE" \
  --revision "$REVISION" --route-review "$ROUTE_REVIEW"
```

[Preparation](controller_rollout.py) rechecks the application approval, private proxy preview and isolated gateway. It verifies the API and independent ownership reader, exercises replacement and reversal in RAM and saves the original configuration and review under `~/.dod-workspace-rosters/before-$REVISION/` on the controller. This directory contains a registration credential and key material. Keep it private, outside the live mounts and out of Git. A repeat must match the saved copy. Do not regenerate a mismatched backup over it.

During [the coordinated change](#load-verify-and-release-an-application-assignment), load the manager at step 3 with the same route review. At step 4 run this command before switching the Mac.

```sh
python3 -B -m pilot.controller_rollout candidate --candidate "$CANDIDATE" \
  --revision "$REVISION" --route-review "$ROUTE_REVIEW"
```

The operator checks the held manager revision, stopped desktops and employee, then matches the plan before each API change. It adds the separate service and grant, switches the proxy and gateway, checks the replacement reader and updates the local controller restart service. Verify the [Mac switch](#switch-the-mac-under-a-confirmed-manager-hold) before release. Keep scheduled starts off. After release take a new private controller backup and repeat the recovery drill under the installed profile.

For rollback before release, first restore the original manager as in step 5. Keep the hold in place. Repeat the controller command with `original` in place of `candidate`. The access operator withdraws only the new grant before removing its service and group. Restore the Mac using `--outcome original`, verify the original assignment, then release the original manager. A lost API response, a missing reader, a failed container start or unrelated configuration drift requires inspection before proceeding. Keep both the deployment backups and the access receipt. Do not remove the hold by hand.

#### Switch the Mac under a confirmed manager hold

Use this procedure at step 4 of [the coordinated change](#load-verify-and-release-an-application-assignment), after loading with `--route-review "$ROUTE_REVIEW"`, installing the corresponding NetBird services, controller, edge and startup unit, and verifying their private paths. Do not start the hold solely to test these commands. For rollback, restore the original manager and controller while leaving sign-ins closed, and use `original` instead of `candidate`. Keep the fifth Mac name until the rollback has passed.

```sh
python3 -B -m pilot.mac_application --candidate "$CANDIDATE" --revision "$REVISION" \
  --route-review "$ROUTE_REVIEW" --outcome candidate
python3 -B -m pilot.mac_application --candidate "$CANDIDATE" --revision "$REVISION" \
  --route-review "$ROUTE_REVIEW" --outcome candidate --apply
```

The [Mac switch](mac_application.py) requires matching versions of the installed agents, the operator's private backups, the controller route report and the matching revision held on the manager. It compares the stopped assignments and loaded broker, then checks that every grant belongs to the intended employee. Only `--apply` changes files. It installs the local controller destination, binding and deployment, restarts the agents, verifies TLS, clinic and signed-out paths, then repeats the held review. It never releases sign-ins. After an interruption, use the same commands for the desired outcome. Each installed file must still match either the reviewed version or the backup. Investigate any other value before proceeding.

### Load, verify and release an application assignment

Use [activate-roster](activate-roster) from the kiosk checkout during a planned maintenance window. **Keep the retained demo on its current assignment.** The live preflight has passed with one employee. The change and recovery drills used disposable assignments. The command handles manager changes for clinical desktops and named applications. The operator commissions the actual VM, network, controller, edge and Mac. For clinical additions, also follow [the registration and relay steps](#connect-a-second-clinical-desktop) throughout this procedure. For an employee leaving the organization, use the [removal procedure](#apply-a-secondary-employee-removal). Changing a grant for a current employee requires a separate migration.

1. Install matching [manager tools](#install-or-update) and [Mac agents](#refresh-the-retained-mac-agents). Reinstall the admin launchers after updating the checkout. Set up PHP and MariaDB on the operator's PATH. Save a private copy of the original Mac deployment file as `ORIGINAL` and preserve the existing controller, edge, agent and VM network settings. Set `CANDIDATE` to the new profile. Use a fresh [operator review](#stage-additions-from-the-operator-screen) and keep its 24-character `REVISION` without the roster prefix. Older receipts lack the current file fingerprints.
2. Complete staging with each new VM online for the tunnel check. Then sign out of the desktops, check that tokens and saved approvals are clear, pause scheduled warm-ups and shut down the assigned and proposed VMs. Verify the operator can restore the previous configuration. Check the current site and plan the change without loading it.

   ```sh
   python3 -B pilot/activate-roster check
   python3 -B pilot/activate-roster plan "$REVISION" --candidate "$CANDIDATE"
   ```

   If the isolated Docker check times out, leave the roster unchanged and check the controller's disk load and Docker response time. A healthy workspace alone cannot authorize a change. The check uses a single temporary validator with networking disabled and the label `dod.route-check`. A delayed create can finish after a timeout. The next check also removes abandoned validators once it verifies their image, user, command, isolation settings, mounts and missing temporary directory. If cleanup is unconfirmed, inspect `docker ps -a --filter label=dod.route-check` on the controller. Verify the exact check, mounts and state before removing an unstarted validator. Retry the preflight when Docker responds normally.

   The check compares the installed route reader, TLS, NetBird memberships, current Google decisions, broker receipt and clinic configuration. The plan checks the selected OpenEMR group again, both sets of files, the current provider permissions, each VM UUID and power state, local suspensions and both Google two-step fields. The candidate network is checked at release. Any changed enrollment, identity or guest setup requires a fresh review.
3. After the manager's 310-second idle window, explicitly load the reviewed files.

   ```sh
   python3 -B pilot/activate-roster load "$REVISION" --candidate "$CANDIDATE"
   # For the transferred Mac's first application, append --route-review "$ROUTE_REVIEW" to the load command.
   ```

   The manager saves the original files in its private `/root/dod-rosters/before-<revision>/rollback.json`. Protect it like the clinic credentials. It creates `/etc/dod-workspace/maintenance/roster.pending` before stopping the broker and reader. Sign-ins and scheduled starts stay paused across restarts. It reloads both services, checks the broker invocation, the credentials loaded by systemd and the exact files. Failure triggers a restore attempt with access still closed. A power loss can require an explicit rollback. An interrupted SSH request gives an uncertain result. Inspect `sudo journalctl -t dod-roster`, the hold and the installed profile before retrying. Never remove the marker by hand.
4. With the hold in place, [switch any added clinic clients](#connect-a-second-clinical-desktop) and finish the [secondary network](#keep-a-secondary-network-across-boots), group and route commissioning, including any required network pin migration. Install the matching profile on the controller, edge and Mac and restart the corresponding services. Verify the intended hosts, group membership, proxy trust, TLS and [signed-out routes](#check-netbird-routes-before-a-cutover). Review the enrolled guest's application restrictions and the operator's original choices. Reopen only after those checks.

   ```sh
   python3 -B pilot/activate-roster release "$REVISION" --outcome candidate
   python3 -B pilot/activate-roster check
   ```

   A failed check keeps the hold. The dashboard shows **Sign-ins paused** when a current employee report is available. Release checks the matching profile, the installed network for every secondary guest, the fresh Directory and proxy decisions, exact Google group owners, clinic, signed-out routes and the loaded assignment set. Verify both choices in an employee session before resuming scheduled starts.
5. To recover **before release**, restore the previous manager files with the original Mac profile. The command can run while the candidate profile is incomplete or the clinic is down.

   ```sh
   python3 -B pilot/activate-roster rollback "$REVISION" --original "$ORIGINAL"
   ```

   For a clinical addition, [restore the original enabled clients](#connect-a-second-clinical-desktop) while the hold remains in place. Restore the original deployment on the Mac, controller and edge, including its network paths. Remove unneeded external routes and power grants. Verify that every previous check passes before reopening.

   ```sh
   python3 -B pilot/activate-roster release "$REVISION" --outcome original
   python3 -B pilot/activate-roster check
   ```

   The revision is single-use. An old backup cannot be replayed after release. Recovery never clears an account suspension. If access was already released, use [suspension and removal](#suspend-access-and-stage-removal) and a separately reviewed migration.

For the repeatable test, run the [isolated service drill](../sso/module-tests/README.md#rehearse-a-roster-change-on-linux). It uses the installed broker and separate, private systemd invocations.

### Connect a second clinical desktop

Use this with the [roster release procedure](#load-verify-and-release-an-application-assignment) for an empty pilot clinic. The retained installation still has one employee. [Rehearse the service](../sso/module-tests/README.md#rehearse-the-retained-clinic-with-two-registrations) and the two-VM exercise separately before a live change. Neither exercise adds users to the deployed clinic.

1. **Prepare while the original profile is installed.** Follow [Install or update](#install-or-update) including the Mac agent update. Save both hosts' backups and the previous deployed profile. The manager installer updates `/usr/local/sbin/dod-bridge`. On the manager create a dedicated empty system group once.

   ```sh
   getent group dod-clinic-link >/dev/null || sudo groupadd --system dod-clinic-link
   ```

   Leave the group without members or primary accounts. The secondary clinical relay receives this group only while it runs. Application relays never receive it.
2. **Reserve the VM and choose an employee.** Give each new clinical desktop a unique `provider_client` in the candidate profile. Commission its own clone, peer and NetBird group. Keep the primary registration, shared clinic origin and Google callback intact. For search, use an authorized staff record with only the `Clinicians` group. For [Credentialing](#assign-a-read-only-credentialing-desktop), use a non-provider with only `Administrators`. Both require an active account, unique UUID and the same primary address in Google. Directory must confirm enrollment and enforcement of two-step verification. Sample records without Google accounts are for the disposable exercise.
3. **Prepare the client during staging.** In the manager inventory set `"registration": "prepare"` on the new clinical row alongside the independently verified `uuid`, `peer` and `proxy`. Omit the field on a named application. Select the employee in the [operator console](#stage-additions-from-the-operator-screen). Check the listed VMs carefully before choosing **Stage roster**. The Mac reads the account again through the SSO module, generates a secret and saves the assigned profile and registration under `clinic/registrations/<vmid>/`. The private CLI uses OpenEMR's client repository to register a confidential user client with authorization code, consent enabled, the exact guest callback and the selected desktop's restricted scopes. It keeps the client disabled in the same transaction. The console sends the registration to the manager over the pinned SSH connection. There is no secret to copy or paste.

   A failed SSH request may leave a disabled registration on the Mac. Check the audit and manager revision before retrying. A new review with the same assignment can reuse the same disabled registration. A changed identity, client, secret or callback stops staging. Preserve the private files for recovery. A failed database batch can also leave local files awaiting retry. Do not hand them to a different employee.

   For a pre-existing disabled client, supply the five [registration fields](#prepare-a-private-revision) instead of `"prepare"`. Keep the identical record as `clinic/registrations/<vmid>/fixture.json` and the output of `python3 -B pilot/deployment.py clinic "$GUEST_PROFILE"` as `assigned-desktop` in the same folder. Use the [single-guest profile](#plan-additional-desktops). Use pilot-owned regular files with mode `0600` and directories with mode `0700`. Leave primary files directly under `clinic`. Keep disabled clients disabled during staging, plan and load. The plan and load commands compare each registration digest with the manager and check the enabled clients still match the current roster.
4. **While access is paused after load**, stop the two Mac agents from the kiosk checkout. Keep the Proxmox manager running. Keep `ORIGINAL` and `CANDIDATE` as separate, unchanged files. The client command starts the private MariaDB instance exclusively for this operation, asks the manager to verify the hold, revision, loaded files, stopped desktops, Google eligibility and registration digests, then enables the reviewed additions together. Sign-ins stay closed.

   ```sh
   job="gui/$(id -u)"
   launchctl bootout "$job/com.desktopondemand.openemr.clinic"
   launchctl bootout "$job/com.desktopondemand.openemr"
   ```

   Wait for the clinic to finish shutdown. Then run the switch from the same checkout.

   ```sh
   python3 -B pilot/activate-roster clients "$REVISION" \
       --original "$ORIGINAL" --candidate "$CANDIDATE" --outcome candidate
   ```

   If a command fails, keep the hold and inspect the manager and agent state. An interrupted client command can be repeated with the same inputs while the manager is still on that held roster. Install the candidate profile and [secondary network](#keep-a-secondary-network-across-boots). Run `sudo systemctl restart dod-bridge-clinic.service` on the manager so the primary also uses its own socket. Apply the matching controller, NetBird and [edge configuration](SETUP.md), including `clinic_routes.py`. Once the matching Mac profile is in place, restart both agents.

   ```sh
   launchctl bootstrap "$job" "$HOME/Library/LaunchAgents/com.desktopondemand.openemr.plist"
   launchctl bootstrap "$job" "$HOME/Library/LaunchAgents/com.desktopondemand.openemr.clinic.plist"
   ```

5. **Check before release.** For a previously [staged credentialing network](#retain-the-inactive-credentialing-network), switch the listener set under the hold. Verify `python3 -B pilot/check-employee-routes --installed`, signed-out redirects and clinic health. The shared sign-in path handles the browser and token endpoints. Each clinical VM has a separate API path. Candidate release checks the running primary bridge destination, socket set, owner, group, permissions and TLS response for each desktop as an unprivileged user. After release, sign in independently with both employees and verify their tiles, searches and audit identities. Suspend one and verify the other stays connected. The service can still identify a suspended registration for token cleanup on restart.
6. **To roll back before release**, keep the hold, stop the two agents if running and disable the added secondary network while the candidate is installed. Restore the original manager files before restoring the clients. If the candidate may have been enabled, match the saved registration digests against that same rollback record and disable just the additions.

   ```sh
   python3 -B pilot/activate-roster rollback "$REVISION" --original "$ORIGINAL"
   python3 -B pilot/activate-roster clients "$REVISION" \
       --original "$ORIGINAL" --candidate "$CANDIDATE" --outcome original
   ```

   Restore network, profiles and routes. Restart `dod-bridge-clinic.service` again for the restored profile. Inspect `/run/dod-clinic-guests` on the manager and `~/dod-private-edge/private/links` on the controller for obsolete sockets. The supervisor refuses unexpected entries, links and live listeners. Only move positively identified, inactive sockets owned by the forwarding account after confirming the SSH forwards have stopped with `ss -xl`. Restart the original agents and repeat the original release checks. Never clear a maintenance marker by hand.

### Compare a separately prepared roster

If a [complete roster input](#prepare-a-private-revision) already exists on the manager, use the following read-only comparison instead. Supply its filename as `BASENAME`. Run the first command, review and save, then exit the server and set `REVISION` to the saved identifier.

```sh
python3 -B -m pilot.admin --candidate "$CANDIDATE"
python3 -B -m pilot.admin --candidate "$CANDIDATE" --verify "$REVISION" --compare-roster "$BASENAME"
```

Verification refreshes the staff, desktop and Google checks and compares the proposed recipients and warm choices with the complete input. If the details changed, review them again. A match still requires VM commissioning, enrollment, client validation, staging and a separately approved cutover. The review never sends roster secrets to the browser.

To repeat the Chrome check, set `CHROME_BIN` to the Chrome executable and make `puppeteer-core` available to Node. Run `python3 -B tests/check-admin "$LABEL"` with a single eligible clinician and the retained secondary lab VM. This checks the live read paths and saves to a temporary directory. See the [disposable pair](../sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) for multi-user testing.

## Suspend access and stage removal

**Workspace Access.command** is a separate live control for the operator Mac. Keep **Workspace Administration.command** for reviewing proposed assignments. The review server has no live action endpoints. Neither launcher belongs on employee desktops.

1. Install the matching [manager tools](#install-or-update). From `examples/openemr-kiosk` run `python3 -B -m pilot.admin --access --install`. This checks the commissioned inventory and places the access launcher beside the review launcher. Reinstall after code updates. Run `python3 -B -m pilot.admin --access --check` to read counts without opening a browser.
2. Open **Workspace Access.command**. Choose **Review suspension** and check the list of affected VMs. This blocks **every application for that Google identity on this manager**. It can interrupt work. To cancel, use **Cancel**. To proceed, type the exact primary email and choose **Suspend access** within two minutes. A confirmation is single-use. A refresh cancels it.
3. Refresh and verify **Suspended** on each affected desktop. Confirm the session stopped, the browser profile was removed and the clinical grants were revoked. Follow [external offboarding](#remove-an-employee) separately. If the result is unconfirmed, inspect the current state before retrying. If the clinic or the Mac is unavailable, use the [manager suspension tool](../access/README.md#suspend-an-assigned-employee) directly. Only that tool can restore access after the required checks.
4. With at least one other employee remaining, choose **Review removal** for a suspended employee. Confirm the address again. This stages a private `/root/dod-rosters/roster-*` revision on the manager from the current records. It excludes all of that employee's desktops, Directory bindings, clinic handoffs and scheduled starts. The remaining accounts must still pass Directory checks. This does not activate a new configuration, erase a VM or lift a suspension. Retain the revision name for cutover.

The manager compares the commissioned identities, assignment files and current suspension before acting. A change requires a fresh review. Check the private Mac `administration/audit.jsonl` and `sudo journalctl -t dod-access-admin` on the manager. Match the Mac revision to the manager operation ID. The entries record the action and count without the employee email. Use the manager's sudo logs for operator attribution. Close the Terminal server with Control-C when finished.

### Apply a secondary employee removal

Use this for an employee leaving the organization who has only secondary desktops. The primary clinical VM anchors the shared clinic. Removing its owner requires a separate migration. The operator can save that proposal but cannot apply it here. Do not use employee removal to withdraw one app from someone keeping other assignments.

1. [Install matching tools](#install-or-update) before suspension. Keep a backup of each host's settings. Suspend the employee, drain their sessions and grants, and stage removal as above. Record the operation ID as `REVISION` (24 hex characters, without `roster-`). The Mac saves `before-`, `remaining-` and `removal-` files under its private `administration` folder. Check the manager journal against the same ID. Do not edit these files.
2. Pause scheduled starts. Sign everyone out, revoke saved approvals, check both token types and shut down the assigned VMs. Keep the clinic running for the plan and initial load. From the kiosk checkout, use the assigned desktop label for each retiring VM. Run the network stop once per retiring label while the old profile is still installed. The stop leaves its VM and pin in place. For a secondary VM staying in the roster, the manager compares the installed network record against the original site, desktop label, member profile, assigned clone UUID and network mode. During a held addition or removal it updates only the site fingerprint for that VM. Recovery accepts either reviewed fingerprint and restores the previous one. A missing or changed pin requires investigation.

   ```sh
   ADMIN="$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/administration"
   ORIGINAL="$ADMIN/before-$REVISION.json"
   REMAINING="$ADMIN/remaining-$REVISION.json"
   python3 -B pilot/activate-roster plan-removal "$REVISION"
   python3 -B pilot/install-secondary-network stop "$LABEL"
   ```

3. After 310 seconds without sign-in activity, run `python3 -B pilot/activate-roster load-removal "$REVISION"`. This takes the manager backup, closes sign-ins for the site and loads the smaller roster. The checks cover the exact suspension, all of that employee's VMs, current registrations and the remaining employees' Directory eligibility. The retiring clones must still match their names and UUIDs and have automatic boot off. Leave the suspension in force.
4. Stop both Mac agents with the [clinical change commands](#connect-a-second-clinical-desktop). For a clinical departure run `python3 -B pilot/activate-roster disable-removed "$REVISION"`. The Mac starts its private database under a lock and confirms the held revision with the manager. The command checks the retiring client's registration and outstanding grants, disables that client and checks the remaining client count. It is safe to repeat under the same hold. Skip this command for an application-only departure.
5. Complete the external changes with the responsible administrators. Suspend, archive or delete the departing Google user. Block the corresponding NetBird user and remove all group assignments, or remove the user. Retire their guest peers and services, remove the old routes, and revoke all broker permissions on each retired VM. Verify the dedicated OpenEMR staff account has been offboarded separately. The commands do not disable staff or directory accounts or destroy disks.
6. Apply `$REMAINING` to the Mac, controller and edge using the [deployment guide](SETUP.md). Refresh the clinic bridge and check each surviving network, API socket and private route. Start both Mac agents, then run the following from the checkout.

   ```sh
   python3 -B pilot/check-employee-routes --installed
   python3 -B pilot/activate-roster release-removal "$REVISION"
   python3 -B pilot/activate-roster check
   ```

   Release requires a fresh controller report. The manager checks every remaining Google account against that report and refuses a departed account that remains unblocked or has group memberships. It also checks for retired guest peers, VM permissions, active relays, leftover devices, enabled clients and mismatched registrations. A failed check keeps access paused. Verify denial for the former employee and an independent sign-in and search for each remaining employee before resuming warm-ups. Quarantine retired disks and registration files until approved disposal.

**Recovery before release.** For an external check failure, correct the affected service and retry release under the hold. If the manager files need recovery, stop both Mac agents and run `python3 -B pilot/activate-roster rollback "$REVISION" --original "$ORIGINAL"`. Verify the previous manager files and the sign-in hold. Restore the original Mac profile and leave both agents stopped. Run `python3 -B pilot/activate-roster retry-removal "$REVISION"`, then repeat steps 4–6. The retry uses the private database lock and can inspect a stopped clone locally after its broker permissions are gone. Do not re-enable clients or restore accounts, networks or VM rights. The old roster cannot be reopened through this removal. A completed release needs a fresh review for any further change.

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
2. From the kiosk checkout run `python3 -B pilot/install-employees --check`. The command stages the reader, compares routes and certificates, runs a fresh Directory rehearsal and verifies the staged manager against live desktop memberships. The rehearsal removes its temporary files.
3. Run `python3 -B pilot/install-employees` during the idle window. It repeats the rehearsal, upgrades the controller and edge readers together and verifies the installed code. The installed check includes both copies of deployment.py, the edge clinic route module and the route renderer. A changed render-routes executable requires separate review. The manager then holds launches, checks for pending sign-ins, rechecks VM state, updates the employee tools and restarts the broker if its code changed. It checks the loaded assignment receipt, membership and inventory before releasing the holds. Eligibility may show zero during the holds. Keep the two backup locations. Do not change the roster during this operation.
4. Each host restores its changed files on local verification failure. If the manager update fails after the controller update, the previous peer-aware manager still accepts the new report. For a full rollback while idle, restore `previous-bridge` to `/usr/local/sbin/dod-bridge` and the manager's other `previous-*` files to the paths in [FILES](install-employees) and restart `dod-workspace.service` first. Only then restore changed reader files from the controller's `private/before-route-reader-*` directory. Restore files beginning with `edge-` under `~/dod-private-edge/` after removing that prefix from the filename. Restore other files to `~/dod-netbird-pilot/`. An address-only reader cannot serve the new manager.
5. Run `python3 -B pilot/check-employee-routes --installed` from the checkout. After two supervisor refreshes run `python3 -B pilot/workspace.py check`, `python3 -B pilot/workspace.py employees` and `python3 -B pilot/workspace.py routes`. Verify the assigned desktop is eligible if selected, approved and unrestricted. Check the local dashboard for missed refreshes before allowing sign-ins.
6. [Refresh the Mac agents](#refresh-the-retained-mac-agents) from the matching checkout.

## Refresh the retained Mac agents

Use an idle maintenance window with no pending sign-ins, active grants or saved approvals. Pause scheduled warm-ups and keep employees signed out. Start with both launch agents healthy and the manager already updated. Use the Mac account that owns the installation. Make the pilot's PHP and MariaDB clients available on `PATH`. From the kiosk checkout run the preview first.

```sh
python3 -B pilot/update-agents
python3 -B pilot/update-agents --apply
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py routes
python3 -B pilot/workspace.py employees
```

Save the printed backup path. If code changed, the updater backs up seven code and status files plus the controller VM template when present in a private `before-agents-*` directory, stops the clinic, checks again for launches, replaces the files and restarts the agents. It waits for a new healthy report for this deployment and repeats the preflight checks. It attempts to restore the previous code on failure. The backup excludes the database, settings, launch jobs and credentials. Keep their separate backups.

A refresh also installs `controller.yaml` on older Macs so the installed supervisor can verify a local controller against the same template as a fresh installation. It does not create a VM or change the controller transport. Older backups may omit the template. Restoring one on a remote-controller installation removes only the known template added by the updater. A local controller requires the original template or its exact [operator configuration](LOCAL-CONTROLLER.md#prepare-a-separate-controller-operator) for the selected login. An older supervisor without operator support cannot be restored onto that configuration.

For a planned rollback on a healthy idle installation, set `BACKUP` to the full printed path and run `python3 -B pilot/update-agents --restore "$BACKUP"`. Review the changes and repeat with `--apply`. If health fails to recover, keep sign-ins closed and investigate before reopening. Verify the status page with `CHROME_BIN` and Puppeteer configured using `node tests/status-view.cjs "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/OpenEMR Status.html"`. Resume scheduled warm-ups after verification.

The retained Mac agents support one OpenEMR registration per clinical VM alongside named applications. The manager checks those applications' VM identities, network services, proxy sources and Google permissions without starting stopped guests. The primary power control stays scoped to OpenEMR. With a single clinical VM the existing clinic socket remains in use. With multiple clinicians, each API listener checks its own registration and VM.

## One employee with several applications

An employee uses the same bookmark and Google account for all assigned VMs. With one eligible grant, the broker forwards straight to that desktop. With several, it shows **My applications**. Loading the list starts no VMs. Selecting a tile goes to a configured host where the broker checks the employee, group, current assignment and availability again. With no eligible grant the broker denies access. A warm-up job may separately start a selected VM.

The [live two-application release](../TESTING.md#december-22-live-two-application-release) serves one clinical VM and one Workspace status VM. Each card asks the browser for a new tab or window. **My applications** stays open. A tab has no reference to the chooser and sends no referrer. Tabs in the same browser profile can still share Google sign-in. The [chooser exercise](../TESTING.md#december-22-application-chooser) uses two isolated guests and a synthetic employee. The [concurrent session exercise](../TESTING.md#december-22-secondary-application-vm) keeps Flutter open while testing a separate read-only application.

### Verify the deployed chooser

1. Run `python3 -B pilot/observe.py --search-receipts --watch 600` on the Mac with the empty pilot clinic and MariaDB available. Note the initial counts. Confirm that the [health and assignment checks](README.md#use-the-existing-setup) pass.
2. For a fresh test, open the installed workspace bookmark in a new Chrome Guest session or a fresh private Safari session. Complete Google sign-in with the approved employee and open **OpenEMR** promptly. Opening another tab in the same profile cannot refresh the age of a Google sign-in. The module checks the signed time of that sign-in as described in [Google’s security bundle](https://developers.google.com/identity/siwg/security-bundle).
3. Confirm that the original tab still shows the chooser. Complete OpenEMR consent with **Remember Me** off. Search for exactly `labtest` in Patient List and leave the desktop open. Confirm that both `search_requests` and `completed_searches` increase. An empty list alone is inconclusive. Compare changes because the completion count starts over when the clinic restarts. From the chooser, select **Workspace status**. Open the second desktop and use its refresh button. Switch back and verify another search in the first tab. Record any additional prompts, lost sessions or reconnects. A powered-on guest alone does not count as a working desktop.
4. End **Workspace status** and check that OpenEMR remains usable. End OpenEMR and verify that both active token counts return to zero. Use `python3 -B pilot/check-session --idle-check` while the clinical VM is still running. Check the status guest’s temporary profile separately. End sessions before closing tabs. Sign out of the shared identity services on shared machines.

For a [paired session drill](../TESTING.md#december-22-one-google-login-and-two-live-applications), keep OpenEMR open after step 3. Set `LABEL` to the exact secondary desktop label in the site profile. This exercise requires a single synthetic clinical registration, the same employee on both guests and no other grant. Run the first command with both sessions open. For a separate withdrawal drill, end and reopen the status desktop, check it again and then run the second command.

```sh
python3 -B pilot/check-session --check-application "$LABEL"
python3 -B pilot/check-session --revoke-application "$LABEL"
```

The first command checks the application controller, guest restrictions and temporary profile and verifies that the clinical lease and grant stay the same. The second command **ends the selected application session**. It briefly creates `/etc/dod-revoked` on that guest and waits for its normal monitor to clear the controller and temporary profile before lease expiry. It removes only its own unchanged marker after cleanup. If it fails, inspect the guest, session and marker with the administrator before restoring access. Never clear an existing offboarding decision. The drill leaves Google, NetBird and roster assignments unchanged. Confirm the session ending on screen, run another `labtest` search in OpenEMR, then finish step 4.

### Install the Workspace status application

Use [commission-status](commission-status) for a **single, newly appended** application on the dedicated full clone. This installs a small diagnostic web app with a live check of its own local server and screen size. It has no provider configuration or operator data. Use the separate [application instructions](#configure-a-second-application) for other software.

Complete [enrollment](#sign-in-locally-and-reconnect-a-staged-guest), the operator review and the browser certificate preview. Leave the proposed assignment inactive, keep both VMs stopped and run the following from the kiosk checkout. Supply the candidate profile, exact application host label, private inventory basename and staged revision. For this transferred pilot, add `--controller-login` on each invocation. Omit that option when using a working operator token.

```sh
umask 077
status_step() {
    python3 -B pilot/commission-status "$@" --candidate "$CANDIDATE" \
        --desktop "$LABEL" --inventory "$INVENTORY" --revision "$REVISION" --controller-login
}
status_step rehearse
# Compare the action, VM and source digest. Use the review digest from this command.
status_step rehearse --begin "$REHEARSAL_REVIEW"
status_step install
# Check the source digest still matches the rehearsal.
status_step install --begin "$INSTALL_REVIEW"
status_step verify
status_step verify --begin "$VERIFY_REVIEW"
```

The commands run the roster plan, compare employee eligibility and the full clone record, check the manager issuer and match the stopped NetBird peer. Each action has its own review digest. Rehearsal installs and restores the preexisting guest files before shutdown. Installation retains a private backup in the guest at `/root/dod-status-before` and a public certificate and private assignment receipt on the manager at `/root/dod-full-clones/<vmid>/status.json`. The private key stays in the guest. The application leaf lasts 90 days. The current primary renewal tool does not renew this additional leaf.

Verify performs a fresh boot with the permanent guest services and a temporary controller-only bridge. Compare the two certificate fingerprints. The assigned employee must still be denied while the roster is inactive. After installation use `verify` for further pre-release checks on the same source tree. The unassigned guest guards in `setup-desktops` intentionally reject a commissioned VM.

After a successful shutdown, the manager records the checked installation in `application.json` and the result in `verified-boot.json` beside the clone record. A repeated check accepts identical evidence only. The manager checks application identity, clone UUID, guest profile, manager address, private CA, server certificate and remaining validity during release and routine health checks. Both CA and leaf must have more than two days left. These checks run while the VM sleeps. They verify the recorded installation and cannot detect a later change to files inside a stopped guest.

If a command stops midway, check the VM and private receipt first. Do not repeat enrollment, replace keys, delete the rollback folder or load the roster to clear an error. The rehearsal tests an orderly restore. A loss of power during installation requires inspecting the original guest files and any partial service configuration before recovery. Keep the installed site active on the primary profile until the [coordinated change](#load-verify-and-release-an-application-assignment).

The [recorded trial](../TESTING.md#december-22-retained-application-installation-and-rollback) includes the installed VM and a separate Chrome page test. Repeat the page test with `CHROME_BIN` and `puppeteer-core` available to `node tests/application-status.cjs`.

### Configure a second application

The status installer is the first implementation. For other applications the installer must verify a real boot and use `pilot.manager.record_application_boot` with the matching private installation, source digest and clone record after clean shutdown. The release check rejects missing proof. Custom images still need an installer that exercises their own application before recording this result.

1. Keep the primary OpenEMR desktop. Add an entry to the site profile's `additional_desktops` array. For a named application use `application` in place of `provider_client`. Supply a distinct VM, address, host label and NetBird group. Use a short unique display name. These sample values are illustrative.

   ```json
   {
     "desktop": "office",
     "vmid": 3423,
     "guest_ip": "10.26.0.5",
     "application": "Billing & Reports",
     "tester_group": "Billing staff"
   }
   ```

2. Generate the [guest profile](#plan-additional-desktops). Its callback and provider client should be absent or null in the plan. Review the VM identity, peer, isolated network, firewall, certificate, proxy routes and VM-specific power permission. Deny the guest access to the clinic relay. Do not clone a commissioned clinic disk or copy OpenEMR credentials. Add the desktop label to the controller's private `desktop-users.json` with the same primary Google address. Assign the employee to the separate application group and verify the subject.
3. Add its machine to the [private roster](#prepare-a-private-revision) and append a row to `employees`. Use the same primary email and immutable Google ID as the clinical grant. Copy the exact desktop authority from the plan, including the port if shown. Use the same application name. This row must have no `registration`. Verify the asset appears in Directory bindings and is absent from the `clinic.json` bindings.

   ```json
   {
     "email": "employee@example.invalid",
     "google_id": "123456",
     "host": "office.team.example.invalid",
     "application": "Billing & Reports",
     "warm": false
   }
   ```

4. On a fresh, idle, enrolled browser VM, prepare the [base guest and certificate](../proxmox/workspace.md#bind-a-clone). Use the matching root-owned kiosk checkout. Place the individual profile at `pilot/deployment.json` and run `pilot/install-profile`. Provision the [manager address and CA](../access/README.md) **before** installing the guest assignment. Set the following literal lines in `/etc/dod-kiosk/config`. Replace the sample URL and tunnel IP with the approved guest settings. The employee cannot choose a destination URL through the bookmark.

   ```ini
   DOD_APPLICATION=Billing & Reports
   DOD_INTERFACE=wt0
   DOD_HOST=100.80.0.8
   DOD_MEDIA=browser
   DOD_EMBEDDED_PROXY=1
   DOD_ACCESS=directory
   DOD_HANDOFF=0
   DOD_URL=https://reports.example.invalid/
   ```

5. With the guest's own private assignment JSON in `ASSIGNMENT`, run `python3 -B -m broker.assign install-guest "$ASSIGNMENT"` as root. The application installer runs `access/install guest` before starting the launcher. On the retained network layout with a dedicated guest path, run `pilot/install-network` to install the guest control relay without a clinic relay. Keep external routes closed until the [route checks](#check-netbird-routes-before-a-cutover) pass. This procedure still needs a complete trial with an enrolled second application VM.
6. Verify selection and direct links, simultaneous sessions, independent logout, blocked camera and microphone capture on the second VM and the absence of clinical handoff. Google access to the workspace does not sign the employee into the second application. Configure and test its own authentication independently.

To remove one grant, withdraw that application's NetBird membership. Confirm the manager has observed the change, the previous direct link and running session lose access, and the other desktop still works. A local suspension blocks **all** assignments for that identity. Check all sessions and any application-specific tokens before completing [offboarding](#remove-an-employee).

## Plan additional desktops

Work on a private **copy** of the HTTPS deployment JSON. Keep the existing top-level desktop as the primary. Add the optional `additional_desktops` array. Each row has exactly five fields. For another OpenEMR employee, supply a new desktop DNS label, Proxmox VM number, unused address on the site subnet, dedicated OpenEMR client ID and dedicated NetBird user group. Use the values reserved for your site. This example illustrates one extra row.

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

The limit is eight profiles including the primary, matching the scheduled start list. It does not represent measured capacity. **Keep the live pilot on its current profile.** The [two-profile drill](../TESTING.md#december-21-commissioned-profile-checks) uses isolated VMs.

Each additional VM uses a private bridge named `vmbr<vmid>`, a static address and its own isolated network namespace. There is no default route or external DNS resolver. The same site gateway address can appear in separate namespaces. Only the controller relay is available to an application. A clinical guest also requires an individual clinic socket. Never share the primary DHCP bridge or clinic relay. The [full clone option](../proxmox/README.md#stage-an-additional-desktop) stages a stopped VM. Before cutover, check network startup, NetBird enrollment and browser sessions independently.

### Keep a secondary network across boots

The [installer](install-secondary-network) runs from the Mac over the existing pinned manager SSH link. It reuses the guest profile, saved VM identity and bridge checks. Use a stopped VM, current Mac and manager profiles, and an idle maintenance window. For the isolated application test, use the existing lab receipt created in [Test the secondary VM](#test-the-secondary-vm). Set `LABEL` to the desktop label from that receipt.

```sh
python3 -B pilot/install-secondary-network install --lab "$LABEL"
python3 -B pilot/install-secondary-network check --lab "$LABEL"
python3 -B pilot/install-secondary-network restart --lab "$LABEL"
python3 -B tests/check-secondary session "$LABEL"
python3 -B pilot/install-secondary-network check --lab "$LABEL"
```

The manager saves a root-only pin in `/etc/dod-workspace/networks/<vmid>.json`. The enabled `dod-secondary-relay@<vmid>.service` pulls in `dod-secondary-bridge@<vmid>.service` before guest startup. The relay runs independently of the VM and can restart without rebuilding its bridge. A different clone UUID, profile, network or bridge owner stops startup. The VM itself stays on demand. This does not enroll a peer, enable an external route or grant anyone access.

Run `check` after the next manager boot. Run `restart` only while the guest is stopped to exercise network teardown and creation. For rollback, run `python3 -B pilot/install-secondary-network stop --lab "$LABEL"`. The bridge and relay stop, boot activation is disabled, and the pin and VM remain. Use `install` to bring back the same network. Different installed code or pins require a separate drained change. Keep the prior files with the deployment backup. Never replace a live pin to repurpose a guest.

For an already commissioned secondary profile, omit `--lab`. This mode reads the full assignment set and has not yet been tested on an enrolled secondary guest. It requires that guest's dedicated VM assignment and the corresponding manager profile. Clinical guests use a per-VM socket at `/run/dod-clinic-guests/<vmid>.sock`. Its private clinic connection must be installed and tested separately. The network check verifies listener topology only. Keep access closed until the clinic and NetBird checks pass.

#### Retain the network of an inactive application

Use this after [installing and verifying the status guest](#install-the-workspace-status-application) and staging the [internal proxy preview](#prepare-the-internal-proxy-for-one-additional-application). Keep the original site installed. Update [the manager tools](#install-or-update) first. Use the same private candidate, label, inventory, revision and `status_step` function as the installation. The candidate must append exactly one application. Leave scheduled starts paused and both VMs stopped.

```sh
application_network() {
    python3 -B pilot/install-secondary-network "$1" "$LABEL" \
        --candidate "$CANDIDATE" --revision "$REVISION"
}
application_network install
application_network check
application_network restart
status_step verify --managed-network
# Compare the VM, action and source digest. Use the new review for this network.
status_step verify --managed-network --begin "$NETWORK_REVIEW"
application_network check
python3 -B pilot/activate-roster check
```

The installer checks the live roster, Google eligibility, VM configuration, installation and boot receipts, private certificate and idle state. It saves the network pin for the proposed site. Before activation the boot services can use the local review and matching installation to restore the controller listener without waiting for an employee or Google. After activation the assigned network reader must derive exactly the same pin. The guest has no default route or clinic listener. No NetBird group, application service or broker grant is added.

A managed verification starts and shuts down just this guest. It leaves the manager bridge and relay running. Repeat verification with `--managed-network` and a fresh digest. Earlier temporary-network commands refuse an installed pin. To park the network before assignment, use `application_network stop` while the VM is stopped. This retains the pin and receipts. Use `application_network install` to resume. Keep these records until rollback is no longer needed. Park any single-site lab networks with the matching `--lab` command before changing the installed profile. Check all enabled services again after an actual manager restart.

### Test the secondary VM

Use the retained Arm64 lab with a single HTTPS assignment, idle manager, paused warm-up, current Mac health report, pinned manager SSH connection and unassigned template. Run from the kiosk checkout. Use the existing label if the clone already exists. For a **new** lab VM only, set `LABEL` to a unique desktop label, `GUEST_IP` to an unused site address, `TITLE` to a display name and `GROUP` to a distinct test group. These values describe a private fixture. The test does not create a Google account or a NetBird group.

```sh
python3 -B tests/check-secondary create "$LABEL" --guest-ip "$GUEST_IP" --title "$TITLE" --group "$GROUP"
```

Creation allocates a linked clone, saves its UUID, configuration and site fingerprint in the manager's private `/root/dod-application-lab/<label>.json`, then runs the connectivity check. Retain the template and receipt. Inspect the Proxmox task log and inventory after an interrupted creation before attempting another. Never use a commissioned VM for these tests.

```sh
python3 -B tests/check-secondary check "$LABEL"
python3 -B tests/check-secondary session "$LABEL"
```

The first command checks the bridge, guest and controller TLS. The second also exercises the launcher, viewer, logout and access withdrawal. It loads a read-only snapshot of aggregate health from the Mac. The manager checks the Arm64 WireGuard tools package against the Debian package index and caches it for reuse. The guest mounts temporary settings in memory and may retain the launcher service account. Tunnel keys, test certificates and grants are disposable. No live enrollment or change to the primary is required.

To keep the current Flutter provider running alongside the second VM, set `A` to one of the [networkless pair](../tests/OFFLINE-PAIR.md#run-the-current-provider) and `RELEASE` to its reviewed Build Customizer release directory. The manager must already have the matching `/root/pair-run.*/web.tgz` in a private cache. The runner compares its digest with the selected release before using it. Keep the synthetic provider identity confined to the networkless VM.

```sh
python3 -B tests/check-secondary session "$LABEL" --provider "$A" --release "$RELEASE"
python3 -B pilot/check-employee-routes --installed
python3 -B pilot/workspace.py check
```

Expect both lab VMs to finish stopped. The test removes temporary tunnels and listeners. It preserves the manager's bridge and controller relay when the persistent network is installed. Otherwise the temporary bridge is removed too. If cleanup fails, inspect the saved UUID, VM status, bridge ports and namespace processes before retrying. Keep the live assignment separate.

### Check NetBird routes before a cutover

For multiple desktops the clinic uses the complete site profile for the manager SSH connection. It also sends the individual desktop fingerprint in the request. The manager resolves the employee independently and rejects a missing or different desktop fingerprint, including during preflight. Use matching versions of `deployment.py`, `clinic.py`, `workspace.py` and `manager.py` when staging this feature. A single desktop retains the existing request format.

For sites with multiple clinical desktops, the shared clinic listener can process [independent sign-ins concurrently](../TESTING.md#december-22-parallel-clinician-sign-in). The maximum number of simultaneous handlers matches the number of registered clinical desktops. A client shares one lock across its sign-in, patient reads and revocation checks. The single-desktop service keeps its original combined listener.

First [run the paired clinic checks](../sso/module-tests/README.md#test-the-private-proxy-with-two-clinicians). The isolated exercise creates one private API path per clinical assignment and checks the destination from each VM. The installed supervisor checks a dedicated API path for each clinician when the site has multiple clinical desktops. Named applications have no clinic connection. Keep the live deployment unchanged until the dedicated relays, broker, guest leases and NetBird routes have all been commissioned.

The shared bookmark uses the broker. For each desktop the controller must send `/workspace` to that broker, `/open` to the assigned guest launcher and `/` to the same guest's viewer. Each desktop needs a separate NetBird group and peer. Compare each generated group, peer and DNS name with the approved inventory. Verify each VM-scoped wake grant and each clinical callback independently. Named applications have no clinical callback.

Use the [controller assignment procedure](SETUP.md#install-the-private-netbird-reverse-proxy) for the primary, provider and blocked test user. For a multi-desktop controller, also create `private/desktop-users.json` in its private pilot directory as an owner-only regular file, mode 0600. It maps **additional** desktop labels to exact primary Google addresses. An address can repeat for named applications. Each employee has at most one clinical desktop. Do not include the primary desktop, credentials or secrets. The full check requires one active employee per assigned group, a distinct recovery owner, the expected blocked identity and no extra users. Verify those addresses match the manager roster. The installed reader compares the Google subject behind each group with the immutable ID bound to that desktop on the manager.

From the kiosk checkout on the Mac, run the following with the commissioned profile still active and the [manager update](#install-or-update) in place.

```sh
python3 -B pilot/check-employee-routes --installed
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py certificates
```

The [route rehearsal](check-employee-routes) uses the pinned SSH connections. It stages the candidate reader and route generator in a temporary controller directory, queries the existing NetBird database read-only and compares the resulting Caddy routes and proxy certificate with the edge files. With `--installed` the check also compares the deployed reader code and runs that copy. The manager checks peer addresses, Google memberships, live Directory decisions and loaded clinic bindings without publishing a new access decision. The Mac checks login discovery, the bookmark and four signed-out endpoints per commissioned desktop. A second test validates [two synthetic desktop hosts](../tests/check_employee_edge.py) using the installed Caddy image with networking disabled. No images are pulled, no DNS records change and the deployed services keep running. The single-desktop timing observer still tracks the primary user.

If the isolated check times out, first inspect the controller's Docker service and disk pressure. The 60-second host limit covers creating, running and removing the isolated container. Caddy itself still has 15 seconds to validate the configuration. Check live redirects and the current reader separately, then repeat the complete route check before release. A timeout leaves the result unverified.

The rehearsal does not activate any new routes. Use a separate deployment for commissioning. Every deployment requires a complete peer map and a verified owner for each desktop, including a single desktop. Deploy the profile reader together with the matching NetBird and edge scripts. Update the proxy certificate SAN list and both trust copies before enabling new hosts. Avoid rerunning proxy initialization on an occupied controller.

## Prepare a private revision

The [manager tool](employees.py) stages an **inactive** revision. Use this only on a dedicated administrator-controlled Proxmox manager. Keep the input outside the checkout in an owner-only directory, as a root-owned regular file with mode 0600. Never put client secrets into arguments or logs. The top-level JSON object must have these fields.

| Field | Source |
| --- | --- |
| `server` | Fixed OpenEMR HTTPS installation URL, with no trailing slash. |
| `machines` | Array of verified Proxmox inventory objects with `node`, numeric `vmid`, `uuid`, `host`, `peer` and `proxy`. The host is the assigned desktop authority. The peer is the enrolled VM's tunnel IPv4 address. |
| `employees` | One row per assignment with `email`, string `google_id`, boolean `warm` and either a clinical `registration` object or the named application fields `host` and `application`. The Google ID must come from a reviewed Directory lookup. |
| `employees[].registration` | Clinical desktops only. Trusted clinic registration with `staffEmail`, OpenEMR user `uuid`, `client`, confidential `secret` and exact HTTPS `callback`. Use a dedicated provider client per assignment. |

Run as root from `/opt/dod-workspace`. Set `INPUT` to the private path. The selected machines must already be enrolled and running for the guest-agent checks. The command checks the node, clone name, UUID and NetBird tunnel. Include every current assignment. The tool rejects missing employees, changed machine identities, altered Google mappings and replacement clients. Use a separate migration for an image or client replacement. The retained deployment profile pins its existing VM and client. The general broker can accept multiple commissioned machines. Do not remove the deployment profile to expand the pilot.

```sh
python3 -B -m pilot.employees stage "$INPUT"
```

Match each registration's callback to the exact desktop authority. Input order is immaterial. Failed or duplicate assignments, extra permissions and missing Directory approvals stop staging. The resulting `/root/dod-rosters/roster-*` directory contains the individual assignments, Directory bindings, clinic handoff credentials and an optional warm-up list. Its contents are sensitive. The staging tool never deploys them. The manager's local administrative log records the action and revision or failure without employee details.

### Remove an employee

1. Apply the existing [local suspension](../access/README.md#suspend-an-assigned-employee) first. Verify the broker denies access, the session and browser profile have ended, and both token types have been revoked. Remove external access through the identity administrator, NetBird policy and dedicated OpenEMR account and client.
2. For a multi-employee revision, use the specific reviewed assignment's asset digest on standard input and the source revision name as the only argument following `retire`. The tool requires a matching local suspension marker. It removes every grant for that account, builds a new version for the remaining employees and rematches their warm-up selections. It refuses to empty the roster. Closing the last desktop requires shutting down that deployment.
3. Verify and drain the old deployment before any cutover. Keep the local suspension in force, remove old routes and VM power grants, and verify stale access is denied. Rebuild before reassigning a retired VM. For a reviewed secondary departure, follow [the held transition](#apply-a-secondary-employee-removal). External account changes and disk retirement remain operator steps. Retiring a revision does not revoke a live session by itself.

## Verify two employees

For a separate check of assignment priority before sign-in, run the [one-slot drill](SETUP.md#test-two-assignments-with-one-warm-slot) with both clinic guests stopped. It exercises the scheduler and checks each booted guest's identity. Run the paired clinic exercise afterwards to check API access.

Run the [paired Proxmox exercise](../sso/module-tests/README.md#search-from-two-isolated-proxmox-guests). It uses the same [roster generator](roster.py) with temporary OpenEMR client credentials and synthetic Directory responses. It reverses the machine list before matching, creates both grants, suspends one account and changes only the lab's active revision. The in-memory broker retains the older mapping. The removed employee must fail at the bookmark, guest access, handoff and API. The remaining employee must see a successful empty search, with isolation of the two audit users. The original deployed assignment stays in place.
