# From the first OpenEMR desktop to a repeatable pilot

**Current milestone · Phase 5.** The [live Mac release](TESTING.md#december-22-live-two-application-release) assigns one approved employee two on-demand VMs, OpenEMR with search-only access and Workspace status without a clinical registration. [The employee used both at once](TESTING.md#december-22-one-google-login-and-two-live-applications) in Chrome Guest. OpenEMR accepted searches before and after the other guest was closed and again after its access was withdrawn locally. Two [Flutter desktops on separate VMs](TESTING.md#december-22-parallel-clinician-sign-in) reached the same empty OpenEMR clinic, searched under different staff identities and signed out independently. The [operator screen](pilot/EMPLOYEES.md) reads staff groups, stages assignments and supports suspension. Sample providers can exercise these workflows without Google accounts in the isolated clinic. Live acceptance still requires two employees with enforced Google two-step verification, independent registrations and verified routes. Automatic image replacement is disabled. The [controller maintenance procedure](pilot/CONTROLLER-MOVE.md#rotate-keys-and-controller-trust) now covers the enrolled single desktop.

The empty clinic has [a clinician and a separate administrator](TESTING.md#december-22-clinical-and-administrative-roles). Only the clinician has live assignments. Provider Sync is installed. [Two isolated Flutter guests](TESTING.md#december-22-credentialing-on-a-separate-desktop) now exercise a clinician search and read-only credentialing through separate registrations. The [native queue and inactive third desktop](TESTING.md#december-22-native-credentialing-and-third-desktop-staging) passed the mixed-role browser drill and the three-desktop plan check. The retained administrator VM passed [installation, restoration and a separate cold boot](pilot/EMPLOYEES.md#install-and-cold-boot-the-credentialing-vm). It is stopped. Its assignment is staged with a disabled registration. The [first sign-in check](pilot/EMPLOYEES.md#check-the-administrators-first-netbird-sign-in) found no matching NetBird user yet. A [second cold boot on the persistent network](pilot/EMPLOYEES.md#retain-the-inactive-credentialing-network) verified controller-only access. The [private enrollment launcher](pilot/EMPLOYEES.md#request-a-pending-netbird-account-on-the-mac) passed the live redirect check. [Independent NetBird grants and withdrawal](TESTING.md#december-22-credentialing-recovery-and-withdrawal) passed on an isolated snapshot with a synthetic reviewer. The [read-only route comparison](TESTING.md#december-22-administrator-route-review) and [Mac and controller file recovery](TESTING.md#december-22-credentialing-file-recovery) passed before enrollment. Complete the administrator's Google sign-in, repeat the review against the pending account, verify coordinated release and rollback, then test with both real Google accounts. The isolated release points at a test issuer and must stay in the lab.

The [employee pilot now runs on one Mac](TESTING.md#december-22-employee-workspace-on-one-mac). Safari Private passed Google MFA, the OpenEMR SSO module, search and explicit logout before adding the second application. The dedicated controller recovered automatically while the original Linux services stayed parked. Use the [operating procedure](pilot/CONTROLLER-MOVE.md#operating-a-transferred-site). A [current controller snapshot](pilot/CONTROLLER-MOVE.md#capture-the-current-controller) passed an offline assignment check. Keep the original volume until independent recovery and rollback have been exercised. A full Mac reboot remains deferred.

The [isolated lab](TESTING.md#december-22-platform-caddy-and-one-mac-flutter) covers paired Flutter searches and [startup recovery](TESTING.md#december-22-controller-startup-order). [Direct and platform Caddy](pilot/CADDY.md) passed [Mac HTTPS checks](TESTING.md#december-22-mac-gateway-entry). The [platform rehearsal](TESTING.md#december-22-platform-sign-in-through-the-live-gateway) reached Google signed out. A [separate platform service](TESTING.md#december-22-dedicated-platform-listener) passed start, TLS, reload and rollback. [Remote access](TESTING.md#december-22-local-and-remote-browser-access) remains an optional lab path. [Both Flutter assignments passed in both VM orders](TESTING.md#december-22-local-roster-and-paired-browser-replay) after the Mac routing update.

## Five-phase status on December 22

**48 of 67 checks passed within their stated scope.** Each item counts once, regardless of effort. The [test record](TESTING.md) includes failed attempts and timing details.

| Phase | Verified | Next evidence |
| --- | ---: | --- |
| 1. Repeatable workspace | 5/7 | Repeat recovery on independent hardware and run the deferred Mac restart test. |
| 2. Employee experience | 4/7 | Check session endings, [private DNS and physical phones](TESTING.md#december-22-private-mobile-entry), and repeated warm and cold launches. |
| 3. Security | 6/10 | Verify two real Google logins, Directory suspension, device controls and enrolled rollback. |
| 4. Telehealth | 1/5 | Use physical cameras and microphones in a two-party encrypted visit and test recovery. |
| 5. Scale and administration | 32/38 | Add a second employee, benchmark the pool and verify image replacement. |

### 1. Repeatable workspace

- [x] Keep the Proxmox manager, clean template, assigned desktop, Flutter build, [recovery kit](#keep-the-harness-between-runs) and test harness available.
- [x] Automate [VM provisioning](proxmox/README.md), wake on demand, reuse and idle shutdown.
- [x] Install a reusable bookmark and login agents. Verify [recovery after restarting the agents](TESTING.md#december-21-login-agent-recovery).
- [x] Configure dedicated vr2fit.com hostnames through the [deployment profile](pilot/SETUP.md#configure-a-site). Verify trusted HTTPS without browser exceptions in Safari and Chrome.
- [x] Automate health checks and verify the five [signed-out routes](pilot/SETUP.md#employee-route-acceptance).
- [ ] **Deferred by request.** Restart the Mac, log in to macOS, open the bookmark, authenticate with Google, search and sign out without manual setup.
- [ ] Recover on independent hardware. [Snapshot restore, secret rotation, controller certificate replacement and automatic restart](TESTING.md#december-22-controller-recovery-and-rotation) passed on the Mac. The isolated restore and rollback used a second Linux VM on the same hardware.

### 2. Employee experience

- [x] Handle [Google account confirmation in the workspace module](sso/oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction) on stock OpenEMR.
- [x] Reopen during a valid sign-in without another Google prompt. Keep the per-session permission review and verify expired proof is refused.
- [x] Show startup progress. Verify a [cold Chrome launch](TESTING.md#december-21-cold-chrome-login-and-live-revocation), [warm Chrome search and logout](TESTING.md#december-21-chrome-on-the-search-only-release) and [earlier Safari search and logout](TESTING.md#safari-through-the-retained-https-bookmark).
- [x] Measure [concurrent Flutter startup](TESTING.md#concurrent-flutter-timing) and record the live grant and search timeline. There is no fixed time cutoff.
- [ ] Finish the desktop browser checks. Safari Private and Chrome Guest passed login, search and explicit logout on the search-only release. Chrome Guest showed distinct screens for [local application revocation and the OpenEMR time limit](TESTING.md#december-22-one-google-login-and-two-live-applications). Chrome Guest also verified [fresh sign-in guidance after a stale retry](TESTING.md#december-22-restarting-after-the-clinical-time-limit). Repeat in Safari and retest the updated timeout wording.
- [ ] Test the full employee flow on a physical iPhone or iPad and an Android device, including keyboard, permissions and reconnect.
- [ ] Repeat warm and cold trials, separate user prompt time from VM, grant, Flutter and search time, and optimize the slowest measured step.

### 3. Security validation

- [x] Revoke a [live assigned test session](TESTING.md#reopening-and-revoking-the-assigned-test-desktop). Verify kiosk and profile cleanup, token revocation and denial of the old session.
- [x] Verify [two offline browser profiles](TESTING.md#december-21-two-offline-proxmox-guests) are independent and destroyed after use.
- [x] Test two simultaneous synthetic grants from separate VMs. Deny swapped and revoked tokens, discard a response after withdrawal, verify separate audit users and keep the other clinician working.
- [x] Test [clipboard, file transfer](TESTING.md#december-21-clipboard-file-transfer-and-release-timing) and session restrictions in the lab. Reduce the provider to [patient read access](TESTING.md#retained-search-only-release) and check [clinic logging](TESTING.md#december-21-search-completion-and-audit-checks).
- [x] Exercise an isolated [browser rollback](TESTING.md#december-21-browser-update-and-rollback) and launch fresh clones from [candidate and recovery images](TESTING.md#december-21-offline-image-replacement-and-recovery).
- [x] Connect [two Flutter browsers with real launcher leases](TESTING.md#december-22-two-flutter-desktops-on-one-clinic) to the empty clinic. Verify simultaneous searches, separate audit users and independent logout with synthetic Google identities.
- [ ] Sign in two distinct Google users with enforced MFA through the employee bookmark. Search concurrently and end one session while the other continues.
- [ ] Measure live Google Directory suspension through rejection of an existing token. Investigate [proxy and Directory interruptions](TESTING.md#recovery-instructions-and-follow-up-health).
- [ ] Repeat clipboard, transfer, session and profile checks on employee devices. Review OAuth permissions, audit events and sensitive data exposure across all services.
- [ ] Replace an enrolled desktop and roll back while verifying identity, routing and access.

### 4. Telehealth

- [x] Exercise [encrypted calls over the VPN](TESTING.md#vpn-workspace-calls-on-2026-12-20) with synthetic media. Check [managed capture](TESTING.md#december-21-managed-viewer-and-offline-media) and [hang-up timing](TESTING.md#december-21-faster-release-while-capturing).
- [ ] Pass a physical camera and microphone through the workspace to the provider app.
- [ ] Complete a two-party Jitsi E2EE appointment on the current deployment. Verify both directions and encryption at both endpoints. The VM is the provider endpoint.
- [ ] Measure latency, echo, video quality and mute behavior. Verify physical camera and microphone release after hang-up.
- [ ] Interrupt and restore connectivity during a call and check media recovery and final cleanup.

### 5. Scale and administration

- [x] Verify [manager suspension](TESTING.md#december-21-manager-suspension), a [local operator dashboard](pilot/README.md#operator-dashboard), storage alerts and [pre-warming one assigned VM](TESTING.md#december-21-pre-shift-wake).
- [x] Run 24 offline Flutter launches and [concurrent media tests](tests/media/README.md#concurrent-sessions-on-arm64).
- [x] Build and inventory offline images and enable [scheduled advisory checks](TESTING.md#december-21-advisory-monitoring-and-package-correction).
- [x] [Generate an employee roster](pilot/EMPLOYEES.md) from independent VM and clinic records. Test removal and the remaining employee's search through two separate Proxmox guests.
- [x] Rebuild the current assignment in memory with a fresh Google Directory check. Verify assignment, access, handoff and pre-warm records against the installed copies.
- [x] Show aggregate employee approvals, suspensions and warm-up eligibility on the live operator page. Verify sleeping, booting and connected states.
- [x] [Exercise overlapping token exchanges](TESTING.md#december-22-parallel-clinician-sign-in) from two running Flutter desktops in both VM orders. Verify client-specific searches and logout with synthetic external identities.
- [x] [Benchmark two simultaneous clinic searches](TESTING.md#december-21-parallel-clinic-searches). Verify that one desktop can finish a search while the clinic holds the other desktop's result and revokes its access.
- [ ] Automate provisioning and offboarding across Google, NetBird, Proxmox and OpenEMR. Verify the external account and route changes before enabling a new assignment. Drain sessions before removing assignments and retire old guests before reuse.
- [x] [Limit scheduled starts by CPU and RAM](TESTING.md#december-21-warm-up-capacity), show capacity on the operator page and verify deferral under load and recovery on the retained manager.
- [x] [Share one warm slot across two isolated Proxmox guests](TESTING.md#december-21-two-assignments-and-one-warm-slot). Verify assignment priority, process reuse and suspension with synthetic employee records. Each employee retains a dedicated VM.
- [x] [Validate a two-desktop deployment profile](TESTING.md#december-21-commissioned-profile-checks), generate individual guest settings and verify manager selection by assigned hostname, VM and OpenEMR client. Rehearse the installed single assignment against live Directory data.
- [x] [Rehearse controller and guest route checks](TESTING.md#december-21-netbird-route-rehearsal) on the current assignment. Verify distinct NetBird destinations in fixtures and validate the two-desktop edge with the installed Caddy image offline.
- [x] [Verify the private API destination from each Proxmox guest](TESTING.md#december-21-desktop-assignment-and-clinic-routing) with the clinic list reversed. Reject missing or crossed desktop profiles and repeat simultaneous search, withdrawal and offboarding with synthetic accounts.
- [x] [Verify each desktop group against the assigned Google account](TESTING.md#december-22-netbird-desktop-membership), the live Directory decision and loaded OpenEMR binding. Enforce membership on the retained desktop.
- [x] Give one account a [workspace chooser](pilot/EMPLOYEES.md#one-employee-with-several-applications) and keep direct entry for one eligible grant. [Verify which guest starts](TESTING.md#december-22-application-chooser), individual withdrawal and account-wide suspension on two isolated Proxmox VMs.
- [x] [Run an application VM alongside Flutter](TESTING.md#december-22-secondary-application-vm) with isolated networking, WireGuard, independent logout and access withdrawal using synthetic identities.
- [x] [Retain the secondary VM network](pilot/EMPLOYEES.md#keep-a-secondary-network-across-boots) and [exercise automatic relay recovery and two concurrent VMs](TESTING.md#december-22-persistent-secondary-network) on the manager.
- [x] [Refresh the retained Mac agents](pilot/EMPLOYEES.md#refresh-the-retained-mac-agents) and [check one clinical assignment alongside named applications](TESTING.md#december-22-mixed-application-supervisor) in tests. Verify the installed single assignment and operator tools.
- [x] [Select a desktop for package collection and Chromium maintenance](TESTING.md#december-22-desktop-package-monitoring) and check every assignment on scheduled scans. Verify targeting in tests, read a second VM during concurrent Flutter use and check the rollback plan on the assigned guest.
- [ ] Rehearse the browser transaction with two commissioned assignments and pinned SSH aliases. Verify a missing or changed target stops the update and another signed-in employee stays connected. [The application update](TESTING.md#december-22-browser-maintenance-with-openemr-in-use) passed with the same employee using OpenEMR on the other VM. Repeat with a different employee.
- [x] Commission a separate application image and NetBird route. [Installation and rollback](TESTING.md#december-22-retained-application-installation-and-rollback), [two guest boots](TESTING.md#december-22-enrolled-application-network), [controller recovery](TESTING.md#december-22-recovery-before-application-access) and [isolated NetBird grants and withdrawal](TESTING.md#december-22-application-grant-and-withdrawal) passed. [All five names resolve locally and the Caddy rehearsal passed](TESTING.md#december-22-reserved-hostname-and-gateway-check). The [two assignments are live](TESTING.md#december-22-live-two-application-release). The [tester saw both apps](TESTING.md#december-22-employee-chooser-and-first-application-session). Workspace status opened without a clinical handoff and its temporary profile cleared on logout. [Networking recovered after a manager restart](TESTING.md#december-22-two-application-manager-restart). [Recent MFA, concurrent use, separate sign-out and local guest withdrawal](TESTING.md#december-22-one-google-login-and-two-live-applications) passed.
- [x] [Route each clinical VM through a separate private API connection](TESTING.md#december-22-retained-clinic-relays). Verify two registrations on the Mac, exercise isolated searches from two Proxmox guests and recheck the retained single assignment.
- [x] [Prepare disabled OpenEMR clients from the operator screen](TESTING.md#december-22-clinical-onboarding). Check the saved registration against the manager before activation, test retries, rollback, Google refusals and isolation with the installed broker.
- [ ] [Commission another clinical VM](pilot/EMPLOYEES.md#connect-a-second-clinical-desktop) with its own registration and MFA-enabled Google identity. Verify both live route maps, group memberships, relay destinations and assignment isolation before releasing access. Exercise two concurrent browser sessions and withdrawal of one grant.
- [ ] Size and operate the pool with multiple enrolled employee desktops. Measure concurrent Google sign-ins, Flutter searches and appointments on the target hardware. The paired Flutter drill uses synthetic Google identities and real launcher leases.
- [x] [Review desktop assignments on the Mac](pilot/EMPLOYEES.md#review-assignments-on-the-mac) using OpenEMR groups, current Google two-step eligibility, private proposals and an audit log. [Exercise synthetic providers and a reviewer](TESTING.md#december-22-staff-assignment-review).
- [x] [Suspend an employee and stage removal](pilot/EMPLOYEES.md#suspend-access-and-stage-removal) from the Mac. [Verify the two-provider Chrome flow](TESTING.md#december-22-employee-access-controls), including loss of access, token cleanup and the remaining employee's search.
- [x] [Apply a reviewed secondary employee removal](TESTING.md#december-22-coordinated-employee-removal). Keep sign-ins closed during recovery, disable the specific clinical client and check for remaining access before reopening. Live two-employee acceptance is still pending.
- [x] [Stage additions from the operator screen](pilot/EMPLOYEES.md#stage-additions-from-the-operator-screen). [Rehearse a controller-only first start](TESTING.md#december-22-temporary-enrollment-network) on the retained lab VM. [Enroll and reconnect that guest on the Mac](TESTING.md#december-22-local-netbird-controller) using a separate controller. Test private inventory generation, reuse existing assignments, check the new VM and Google identities, and [run a disposable clinic from the resulting roster](TESTING.md#december-22-staged-onboarding-and-clinic-routing). Verify separate site and desktop health responses.
- [x] [Rehearse a paused roster change and recovery](TESTING.md#december-22-roster-activation-and-recovery) on the manager with isolated systemd services. Check the live assignment without changing its roster. Exercise the dashboard warning and two synthetic clinic grants from separate guests.
- [x] [Rehearse separate ownership and revocation](TESTING.md#december-22-credentialing-recovery-and-withdrawal) on a networkless copy of the controller. Verify that a synthetic administrator can receive only Credentialing, retain that assignment through key replacement and lose it without disturbing the clinician.
- [ ] Release Credentialing to the enrolled administrator and verify live removal across the broker, external identities, routes and VMs. Verify both employees and coordinated rollback. The [existing two-app release](TESTING.md#december-22-live-two-application-release) covers one Google employee with both assignments.
- [x] [Rehearse an authenticated kernel update](proxmox/IMAGE-UPDATE.md#rehearse-a-kernel-update) on an offline test clone. Verify the running version, retained boot entry, unchanged source template and [before and after scans](TESTING.md#december-22-offline-kernel-rehearsal).
- [x] [Boot the previous kernel once and return automatically](TESTING.md#december-22-kernel-rollback-and-return). Verify Flutter, identity, sessions and browser cleanup on all three boots of the retained offline clone.
- [x] [Rehearse a Debian point and security update](TESTING.md#december-22-debian-update-and-release-checks) on a networkless clone. Verify the complete package change, [three boots with the updated GRUB packages](TESTING.md#december-22-debian-fallback-and-monitoring), Flutter start, cleanup, unchanged template and separate counts for running and retained code. The package check missed stale EFI programs. The [independent template test](TESTING.md#december-22-independent-debian-template) checks both installed copies against the signed archive.
- [x] Exercise the [optional replacement controller](maintenance/README.md#replace-one-workspace) in local tests. Verify scan coverage, reject an unexpected kernel or unverified Arm64 boot files and refuse release if the candidate inventory, scan receipt or assignment changes across a broker restart. [Restore an interrupted assignment](TESTING.md#december-22-interrupted-assignment-recovery) and keep the candidate isolated.
- [ ] Resolve the remaining release blockers and automate staged image replacement with health checks and rollback. The [uninterrupted build and binary review](TESTING.md#december-22-uninterrupted-debian-build) passed through three offline boots and cleanup. Automatic replacement remains disabled.

**Before the next image build**, check [free space on both volumes](pilot/README.md#operator-dashboard) and the [recovery trial failures](TESTING.md#combined-image-browser-exercise). Reuse the existing networkless guests for diagnostics. Keep the current deployment on its commissioned VM. The new templates remain offline pending advisory review and enrollment checks. Verify the available build allowance before allocating another copy.

## Keep the harness between runs

The first live clone, manager, clinic, forwards and one-use Mac shortcut were removed after the expiry test. The clean starting point is now a private copy outside Git, the build cache and temporary storage. On the pilot Mac it lives at `~/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/kits/2026-12-21/`.

| Keep | Purpose |
| --- | --- |
| Arm64 VMA and digest | Restore the [unassigned lab template](proxmox/README.md#restore-the-local-lab-artifact). This older image still points at `clinic.invalid`. Install the selected provider release on a fresh clone. |
| `web.tgz`, Build Customizer profile and provider scope manifest | Reproduce the locked `/staff/` build for the loopback clinic. Change hosts through the [generated build workflow](sso/module-tests/README.md#build-and-stage-the-app). |
| `stack.tgz` and `baseline/` | Historical guest and broker software, module, isolated test driver and test record. The archive predates the new goodbye page. Deploy the current launcher to **both** the guest and broker for the next UI test. |
| Pinned OpenEMR 8.6 archive and `modules/` | Build the empty test clinic from stock source with the 15 provider module inputs. Keep template directories, including their hidden placeholders. |
| `SHA256SUMS` | Check the 770 saved inputs. Keep later builds in separate versioned directories and compare against this baseline. |

Run from `examples/openemr-kiosk` on the pilot Mac. The [module prerequisites](TESTING.md#repeat-the-module-lab) apply. The module replay uses cached Composer packages and the lab Google transport. It does not boot a VM or contact the live clinic or Google.

```bash
sso/module-tests/replay-pilot --check
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
sso/module-tests/replay-pilot --module
```

The first command only verifies. The second verifies again and runs the **saved** provider tests. Use the [current source procedure](TESTING.md#repeat-the-module-lab) to test changes. Run `node tests/launcher-sessions.cjs` for the current viewer with Node 24, `puppeteer-core` on the Node search path and `CHROME_BIN` set to Chrome. It serves fixture responses inside headless Chrome. No live credentials are needed.

**Pause between tests.** End the desktop, close the dedicated browser profile and verify the viewer, capture, kiosk, profile and old grant are gone. In disposable runs stop the ephemeral clinic and temporary reader. Close disposable test tunnels and remove temporary routes and grants. Keep the [retained services](pilot/README.md), approved reader and enrolled peer identities in place between tests. Record retained private lab peers and remove them when retiring the environment. Keep sanitized timings and failure categories. Never save a signed-in snapshot, database, tokens, OAuth responses, account identifiers or chart data with the kit.

**Reuse the existing Desk 02 lab first.** The pilot Mac now has a separate Lima instance named `dod-desk02` with the stopped template 9200, assigned guest 2102, locked Flutter release, broker, guest launcher and private bridge. These are local runtime resources outside the saved kit. Check `limactl list`, the guest inventory and [Desk 02 procedure](sso/module-tests/README.md#reuse-the-desk-02-lab) before provisioning. Keep the enrolled manager private and never distribute its disk as a template. Verify the VM-scoped wake token and automatic peer reconnection. The VM, web build and registration do not need to be recreated for each test.

**Keep the lab available for the next test.** When rebuilding the manager, save a powered-off, unassigned copy before enrollment. Keep the clean manager, template, build, tools and instructions through retests. Make setup repeatable with fresh credentials. Keep a reusable entry command that checks prerequisites and opens the current verified URL. Retire a baseline only after its replacement passes a restore and the operator agrees. The current kit contains the guest template, not a ready-to-start manager or live environment.

## Test in this order

1. **Reuse the commissioned workspace.** Start with the [operator checks](pilot/README.md#use-the-existing-setup). Use the [commissioning procedure](pilot/SETUP.md) only on a separate new installation or during recovery. Check the actual POST requests in Chrome and Safari. Keep clinic, broker and hypervisor private. Verify a denied account cannot wake the VM. Exercise the module’s one-time Google confirmation when silent login needs interaction. Keep OpenEMR core unchanged.
2. **Prove one complete cold run.** Record bookmark, MFA and consent, wake, guest readiness, first frame, binding, single grant delivery, first usable dashboard, search and closure. Require the intended provider, a successful empty search attributed to that staff member, an administrator-only read denied, no refresh token and no second redemption. Confirm the user can type. Compare the three session endings below on separate runs.
3. **Measure startup before tuning.** Repeat at least five cold and five warm launches on the same host. Separate time spent in prompts from machine time. Record every failure, median and worst observed times, Chromium restarts, CPU, memory and renderer. Change one variable per comparison, starting with graphics settings and then the Flutter renderer. Keep the 45-second claim window, 50-second broker window and 30-second renewable connection lease fixed during comparisons.
4. **Verify isolation and offboarding.** Use two synthetic employees on different assigned desktops. Test wrong account, old bookmark, revoked membership, lost connectivity and signing in after another user. Check whether an already issued access token remains usable after each ending. Record its actual lifetime and close any revocation gap before employee use.
5. **Test actual work.** Run the [direct and remote two-person visit](tests/media/README.md#two-person-visit-on-the-local-demo), then repeat on a physical phone and the intended employee hardware. Check both participants, Jitsi encryption indicators, sound and video in both directions, mute, camera and microphone release, keyboard and reconnection. The VM is the provider's Jitsi endpoint and can see the media. Exercise concurrent users on the target host and verify [updates and rollback](MAINTENANCE.md) before admitting employees.

## Check what the employee sees

| Test | Expected page | Verify independently |
| --- | --- | --- |
| Choose **End session** and receive 204 | **Your desktop is closed** | No viewer or renewed session. Kiosk, profile, camera and microphone stop. |
| The desktop opens but OpenEMR reports a failed handoff | **OpenEMR sign-in didn’t finish** | The viewer closes, the assigned session ends and **Try again** starts a new attempt only on request. If closure cannot be confirmed, expect **Desktop disconnected**. |
| Stop the Directory reader until access returns 403 | **Your session has ended** | Guest also denies access and stops. Reopening requires fresh approval. |
| Reach the configured runtime limit | **Your session timed out** | Check the systemd result. A guest reporting 410 first gets the general session-ended page. |
| Interrupt the stream, block a request or return 503 | **Connection interrupted** | No automatic restart. Verify the independent guest monitor enforces expiry without renewals. |
| Lose the response to **End session** | **Desktop disconnected** | The browser cannot confirm shutdown. Check guest state before declaring it closed. |

Closing the viewer does not sign the employee out of Google or NetBird. A stopped kiosk and a powered-off VM are separate observations. Capture the reason, HTTP status, timing and result for each component without logging request contents.
