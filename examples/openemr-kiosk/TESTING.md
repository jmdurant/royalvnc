# OpenEMR workspace test record

## December 22 credentialing file recovery

Ran the [combined rehearsal](pilot/EMPLOYEES.md#rehearse-the-mac-and-controller-files) twice with the installed two-desktop Mac and the inactive third desktop. The operator recovered from every partial state of the three Mac files in both directions, for 16 cases per run. Each reconstructed profile loaded with its intended controller binding. The original Mac files and hostname block remained unchanged. The installer now checks all original files before its first replacement.

The previous Caddy rehearsal rendered its own private clinical listeners while the file installer handled just one clinic connection. The updated test starts Caddy using the installed files in the controller's temporary copy, including the new private listener file. The first attempt failed a comparison between JSON arrays and Python tuples. Comparing the exact serialized deployment bytes fixed the check. Both combined runs verified the proxy certificates and the original five browser names, six candidate names and five restored names. Each private listener accepted its own resource and rejected the other resource, writes and token requests. Restoring the original twelve file positions removed the new listener configuration and certificate pair. The live gateway kept its container ID and original files.

775 Python tests passed. Live checks confirmed the original two approved assignments, both stopped, no hold and nine signed-out route responses. The administrator had no matching NetBird account. The combined rehearsal does not switch any live service, change DNS or establish employee access.

## December 22 Flutter administration entry points

Checked the [three Flutter entry points](pilot/EMPLOYEES.md#assign-a-read-only-credentialing-desktop) against the exact commit and saved Build Customizer profile in the staged Credentialing release. The regular provider home can show Admin Tools. The **Launch Admin Tools** feature selects the full administration app at startup. Both assigned workspace workflows keep this off. The credentialing handoff uses the existing approval queue with its separate read-only client.

Added checks for `enableAdminMode` in the saved profile and `ADMIN_MODE` in the generated configuration. Both must be explicitly false for these handoffs. These are packaging checks. Server permissions and the Flutter session check still apply. The staged archive and three retained releases passed the assignment-aware checker. The original recovery kit also had both settings off. It has no deployment profile in its archive directory and was checked only for these settings. No web release or VM was replaced.

All 772 workspace Python tests passed. The default SDK could not compile a Dart 3.14 dependency. Used the Flutter 3.50.3 SDK recorded in the workspace checkout and regenerated the missing native hook from the existing dependencies. All 14 focused Flutter tests passed against `c91d97be`. To repeat from that app checkout with the matching SDK, run

```sh
flutter test --no-pub test/services/admin_access_policy_test.dart \
  test/admin_session_gate_test.dart test/credentialing_desktop_test.dart
```

The tests cover denied or changing permissions, absent and mismatched user IDs, late replies, rejected queue shapes and read-only controls. Real administrator sign-in and a live two-employee session remain outstanding.

## December 22 administrator route review

The [independent route check](pilot/EMPLOYEES.md#check-the-proposed-administrator-route) passed twice on the Mac before enrollment. The controller confirmed the same clinician owned both active routes and the third guest was enrolled, stopped and unassigned. The manager matched the staged registration, separate employee, VM, certificate and controller-only listener. All six browser names had verified certificates. The administrator's Google subject and address were absent from NetBird. The check produced no release approval. Its original single-employee counterpart still refuses a second employee.

The 770-test Python suite passed. Local cases included a pending request and an approved user with no groups, duplicate addresses, mismatched identity and client, a changed route owner and enrollment during a review. Reinstalled the enrollment launcher and checked it outside the checkout, stopping at the redirect to Google. The three-desktop manager plan and all nine live signed-out route checks passed. Two existing assignments remained approved and stopped, with no maintenance hold. A real pending account, a coordinated release and two simultaneous real sign-ins remain open.

## December 22 credentialing recovery and withdrawal

Ran the [controller recovery drill](pilot/CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) with the existing two-desktop Mac and a third enrolled, inactive guest. Verified all five databases. The three-boot baseline passed with 11 encrypted fields, three new keys and rollback. A separate five-boot exercise used the pinned NetBird 0.85.2 server with networking disabled. Only its temporary RAM copy received a synthetic pending reviewer. No production identity or login was used for the reviewer.

The server approved the reviewer, then assigned workspace entry and Credentialing only. The clinician retained OpenEMR and Workspace status. The cold copy had four services and ten targets. The replacement boot verified 14 encrypted fields. After restarting from the original keys the operator withdrew both new memberships, removed the new service and group, blocked the reviewer and rechecked the clinician. The final two boots used the unchanged original snapshot. A second run pinned both owners independently and passed all five discovery checks. Repeated the three-boot baseline. Verified that the recovery VM had no containers, volumes or shared memory files, then stopped it.

**Limits and checks.** 765 Python tests passed, including swapped owners, missing or extra memberships, privileged, blocked or ambiguous reviewers and a changed destination. All 19 live service checks and nine signed-out route checks passed. The two existing desktops remained assigned and stopped. The live administrator has no NetBird identity yet. The offline API rehearsal cannot establish real Google enrollment, proxy forwarding, a live three-desktop restore or concurrent access by two real employees.

## December 22 native credentialing and third desktop staging

**Flutter.** The regular provider home checks the session and adds Admin Tools for a confirmed administrator. The read-only desktop uses the same administrator gate and approval queue. App commit `c91d97beed8c8c21a83004eaae60b048e6bba4c9` on `codex/kiosk-wasm` selects this mode only when the generated provider contract contains exactly the two credentialing reads. The credentialing web build requires the local desktop handoff. The first tab uses the OpenEMR review list instead of the spreadsheet approval workflow. The full provider app keeps its existing menu. Seventy-seven Flutter tests passed, including a denied session, a role change with pending reads, mismatched queue results, synthetic rows, hidden contact information, absent write controls and tab refreshes.

**Paired browser test.** Rebuilt the clinician and administrator releases from that commit with Flutter 3.50.3. The saved Customizer profile, clinician scopes and web path matched the previous build. Checked JavaScript and WebAssembly for the selected permissions and rejected the earlier administrator interface. Ran the [isolated browser exercise](sso/module-tests/README.md#test-a-clinician-and-a-credentialing-administrator) with both VM orders. Both used CanvasKit, synthetic Google and Directory replies, the real SSO module, Provider Sync, OAuth, Caddy, Chromium and two separate launcher leases. Each run recorded one administrator capability check, three automatic empty list reads and exactly one extra read after refreshing each tab. The administrator had no patient or spreadsheet reads or FHIR writes in the API log. After administrator logout the clinician searched a second time. Both grants, profiles, overlays and temporary listeners cleared. Both clones were stopped and retained.

**Retained Mac.** The controller backup exposed a stale edge copy of deployment.py and clinic_routes.py. Both matched the previous snapshot. Updated the installer to check and back up both locations. Verified rollback on simulated membership failure, installed the matching files and captured a new snapshot. Enrolled the previously unassigned full clone, confirmed removal of the one-time setup key, captured another snapshot and verified all five databases. On the next boot the clone reconnected with the same identity. No new enrollment key was issued. The operator code verified the administrator, Google two-step enrollment and enforcement and saved a single on-demand proposal. Took a private clinic checkpoint before registration. OpenEMR confirmed the disabled client and its callback. The manager verified the plan for three desktops. A separate site-specific Flutter archive passed the assignment, permissions and inventory checks.

**TLS.** The parked issuer still holds the original primary profile. The active Mac also has the status app. The certificate helper now verifies each exact profile separately. Staged a new browser certificate and a separate private proxy pair. Verified five original hosts, six proposed hosts and five original hosts again in isolated Caddy containers. Tested the private Unix listeners with TLS and no backend. Each selected its own allowed reads and rejected the other role's resource, writes and token requests. This tests Caddy routing. The paired browser test above supplies the independent backend evidence.

**First sign-in.** The [read-only identity check](pilot/EMPLOYEES.md#check-the-administrators-first-netbird-sign-in) matched the disabled client, administrator link and live Google Directory identity. The installed NetBird reader and the post-enrollment snapshot both found no corresponding user on the Google connector. No administrator sign-in was attempted. Local fixtures covered blocked, pending, unassigned, privileged, misassigned and ambiguous identities.

**Retained guest.** Verified the saved clone and registration against the proposed roster. The first rehearsal stopped when the hosts helper imported a launcher module too early. Moved the dependency to the verification step and confirmed shutdown, no installed assignment and a clean retry. The second rehearsal on VM 125 transferred the 26,241,294-byte release through the Proxmox guest agent, installed it, verified its tree and role-specific local listeners, obtained denials from the installed broker and restored the original guest. Updated the manager, activation and certificate readers with backups. A permanent install and separate cold boot matched the rehearsal's source digest, and the guest certificate fingerprint was unchanged at boot. Independently matched both installation receipts, boot proof and issuer against the proposed roster after shutdown. [Repeat the VM procedure](pilot/EMPLOYEES.md#install-and-cold-boot-the-credentialing-vm) with the private inventory and site-specific release.

**Persistent network.** Enabled the retained guest's separate systemd bridge and relay, checked them, tore them down and recreated them from the saved pin. A second cold boot on that network matched the original certificate and source digest. After shutdown we disabled the network, retained its pin, reinstalled and checked it again. The manager verified the exact clone and found one controller listener, no clinic socket and both network units active. All current Directory, broker and route checks passed with both existing assignments unchanged and no holds. [Repeat the retained network check](pilot/EMPLOYEES.md#retain-the-inactive-credentialing-network) before a roster release. This did not reboot the manager or Mac.

**Employee enrollment.** Installed [Workspace Enrollment](pilot/EMPLOYEES.md#request-a-pending-netbird-account-on-the-mac) on the operator Mac. An initial install check caught a missing controller template before publishing the command. Included the template and verified the installed launcher from outside the checkout. The private controller confirmed manual approval, one configured loopback callback and no matching Google subject. An early address check compared an email hash to encrypted storage. Replaced it with a read-only management API check on the controller before login and again before exchange. The live check rejected the assigned clinician's address and accepted the unused administrator address. The refreshed installed launcher passed again. The browser-facing HTTPS login returned the expected redirect to Google without following it. Two synthetic signed-token tests passed with the controller's installed PyJWT 2.10.1, including refusal of another account before any management request. The Mac tests covered the callback listener, failure after an assignment change and independent verification of a pending account. No employee Google login or live pending account creation was attempted.

**Release boundary.** 762 Python tests passed. All 19 live service checks and nine signed-out route checks passed. Both live assignments still belong to the clinician. No active token records, persistent approvals, pending holds or running desktops were found. The third VM is installed and stopped. Its new name and clinic client are inactive. The [staged administrator assignment](pilot/EMPLOYEES.md#assign-a-read-only-credentialing-desktop) needs separate NetBird employee routing, recovery rehearsal and a coordinated release before testing both real Google accounts. No real provider data, external sheet, approvals or clinical writes were exercised.

## December 22 credentialing on a separate desktop

[Reproduce the tests](sso/module-tests/README.md#test-a-clinician-and-a-credentialing-administrator). Used the local pilot's isolated Proxmox pair, an empty socket-only stock OpenEMR clinic with Provider Sync installed, workspace SSO, a private Caddy test instance and two assigned Flutter web sessions. The identity provider and Directory replies were synthetic. No employee Google sign-in, real roster or live route change was involved.

- In Chrome, the administrator matched only the non-provider Credentialing policy. Missing two-step enrollment or enforcement prevented staging. A fresh retained-layout drill exercised disabled registration, rejected an invalid secret, switched clients, rolled back, restarted the service twice and retired the additional client after deactivating the employee.
- The paired API exercise refused crossed bearers, access from the shared listener and unapproved filters. It accepted three empty administrator queue queries. Removing the administrator ACL invalidated the active grant and both token record types while the clinician could still search.
- The existing search-only Flutter build rejected the credentialing grant. The pinned app's desktop login checks exact compiled scopes. Generated a separate provider archive with Flutter 3.50.3, the same pinned source, saved Build Customizer profile and `/staff/` base path. The generated provider contract requires `api:port` and `offline_access`. Registration omits offline access. Only the two credentialing resource reads are allowed. The browser received no refresh token.
- With both VMs online, the browser drill verified two different staff IDs, one synthetic patient search and two completed ProviderOnboarding reads for the administrator from **Admin Tools → Unified Verification → Approval Queue**. The administrator logged out first. The clinician searched again. Both access and refresh records were revoked and the two browser profiles, temporary overlays and test listeners were removed.
- The Flutter build still presents the normal provider home screen, including tiles the restricted client cannot use. Credentialing needs a dedicated landing page. The external spreadsheet, real provider data, approval actions and the full verification workflow were not tested. This is an empty-queue pilot.

**Repeat and restore.** Both orders of the two isolated guests passed. The harness observed both stored identities in 11.47 and 12.49 seconds from starting the launcher step. Those times exclude Google and consent. The paired search and menu navigation took 13.42 and 15.38 seconds including input and audit checks. The two assignments followed their roles in both orders. Both unregistered clones were stopped and retained.

**Operator checks.** 733 Python tests and 29 Chrome launcher scenarios passed, including a credentialing viewer with camera and microphone disabled. Replayed the two-clinician workflow and the mixed-role registration and Caddy tests. Refreshed the idle manager, controller reader and Mac agents with rollback copies. Verified the installed reader, nine signed-out routes, all 19 service checks, two existing assignments approved, both guests stopped, no maintenance holds, zero active token records or persistent approvals and no logged bodies or sensitive parameter matches. The administrator remains unassigned on this site.

## December 22 clinical and administrative roles

**Retained pilot.** The workspace SSO module returned one authorized clinician and one administrator with provider and calendar flags off. The new administrator's primary Directory identity passed two-step enrollment and enforcement checks. The check for a duplicate account refused it. The operator preview rejected the administrator for a clinical desktop and accepted an inactive proposal for a separate application. Both live assignments remain with one employee. No additional OAuth client, route, worker or assignment was enabled.

**Module setup.** The old replay kit had registered Provider Sync as active with `sql_run=0`. Its 79 installed files matched the retained provider revision. The SQL, install listener, provisioning migration and onboarding controller also matched GitHub master at `79d5ad4b`. On a disposable database, the console initially marked the module installed with zero provider tables. Passing the explicit module SQL path to OpenEMR's upgrade service created the 12 expected base tables. The listener and required migration completed setup. On the retained database, the console found all 12 immediately. Both installs passed the module checks for 18 tables, nine default payers, empty operational tables and zero grants of the new onboarding read permission. A repeat check made no installer changes. The private pre-install database checkpoint passed its checksum. See the [setup procedure](pilot/SETUP.md#install-provider-sync-and-credentialing).

**Repeatability.** The kiosk suite passed 726 tests. During one disposable replay the running shell script was edited. Output showed the refusal checks running again after successful token exchanges, and the zero-prior-consents assertion failed. A clean, checksum-verified search-only replay with unchanged scripts passed module setup, both MFA policies, consent and identity refusals, scope limits, administrative denial, desktop close, token revocation, the observer and native module deactivation. Keep the scripts unchanged during a run.

**Role checks.** The [administrator test](pilot/EMPLOYEES.md#verify-a-separate-pilot-administrator) used the actual OpenEMR staff entries with in-process requests and explicit test scopes. The module returned only the administrator's own ID in its access response. The default approval queue returned zero records, then one synthetic review item in a temporary table. The clinician received a forbidden response on both controller paths even with their test read scopes. The module refused the patient-search scope for both resources. The persistent queue was still empty. No identity tokens or employee credentials were needed for these component checks.

**Application inventory.** The retained provider archive passed the Customizer path check. Its JavaScript and WebAssembly output both contain Admin Tools, Unified Verification and Provider Approval. The search-only clinical release explicitly denies administration. The Alienware practice stack had a healthy internal Python verification service, a separate patient Flutter web portal and provider Android debug packages. No separate deployed credentialing Flutter web image was identified. Keep the service internal. The provider dashboard defaults to OpenEMR server calls. Verify the exact requested resources on an isolated administrative client before enabling any selected workflow. A working administrator workspace, external verification and simultaneous live employees remain unverified.

**Infrastructure.** A spare full clone passed independent disk and identity checks, a temporary controller connection and shutdown. No enrollment or assignment was made. After the module install, the retained pilot passed 19 service checks, nine signed-out route checks and both gateway validations. Both assigned VMs were stopped. The clinic reported zero active access tokens, refresh tokens and saved approvals.

## December 22 one Google login and two live applications

On the retained Mac, started a clean Chrome Guest session at the trusted employee bookmark. NetBird used Google Workspace with two-step verification. Opened **OpenEMR** first. The OpenEMR SSO module accepted the fresh identity. The tester approved the search-only scopes once and left **Remember Me** off. Flutter reached the provider dashboard and Patient List. **My applications** stayed open and **Workspace status** opened in a third tab. Neither application requested another password or verification code.

| Check | Result |
| --- | --- |
| Both desktops in use | The clinic completed the first `labtest` search while the status VM was active. **Check again** advanced the status time over six minutes after the first render. Both tabs still worked after the operator connection was interrupted. |
| Employee ended Workspace status | Chrome showed **Your desktop is closed** and the guest cleared its temporary profile. The second search completed 18 seconds later on the original OpenEMR session. |
| Reopen after maintenance | The status VM showed the revised tab instructions and refreshed again. The [paired check](pilot/EMPLOYEES.md#verify-the-deployed-chooser) found two distinct live sessions, one clinical grant and the expected restrictions on the application guest. |
| Local withdrawal | The status VM's normal monitor stopped its controller and removed the profile in **2,202 ms** before the lease expired. Chrome showed **Your session has ended**. The clinical session retained the original lease identity and grant. A third search completed after withdrawal. |

At the clinical desktop's configured 30-minute limit Chrome showed **Your session timed out** and offered **Open desktop** with a reminder to sign out of Google and NetBird on a shared device. No operator action ended this session. The guest reported the expected systemd timeout. The idle check confirmed cleanup of the profile, capture state and controller. Both guest profiles were gone. The passive observer first reported zero unrevoked access and refresh tokens five seconds after the deadline. This was a maximum session lifetime test, independent of the idle shutdown timer.

Only the exact synthetic search was counted. An unrelated query also showed an empty list but never reached the clinic. The request count advanced from four to seven and the clinic recorded three successful responses. The accepted MFA count rose once, issued grants rose once and persistent approvals remained zero. The metadata checks found zero logged bodies and zero sensitive parameter matches. The control interruption prevents a reliable startup benchmark. This exercise covered one employee and a temporary guest revocation marker. Google Directory suspension, NetBird group removal and two independent Google employees remain separate tests.

## December 22 restarting after the clinical time limit

After both profiles cleared, both VMs shut down through their guest idle checks. The retained manager installed the updated launcher and broker. In the same Guest window the refreshed application tab showed **Workspace status** and **Open Workspace status**. On the original OpenEMR timeout screen the tester chose **Open desktop**. The broker reported the VM ready around 20 seconds after the click. The guest launcher service was active, but Chrome still showed the connection step at 50 seconds. The controller logged a peer event before the authorization request. These observations do not establish what caused the wait. The browser requested new authorization and the OpenEMR module rejected the age of the Google verification. Chrome displayed **Sign in again** and the correct bookmark with fresh sign-in instructions. The stale audit count increased by one. Accepted MFA, consent and issued grants stayed unchanged. The idle check passed again. The test Guest window was closed.

The follow-up launcher now advises employees to use a fresh private window at the clinical time limit, before they decide whether to retry. It reports automatic retries after transient gateway responses and records separate VM and launcher readiness marks in the browser. The Chrome tests use local responses for the revised wording and delayed readiness. All 28 launcher cases passed. The chooser kept three tabs independent at 320, 390 and 1024 pixels. The status page passed keyboard retry, server recovery and resize checks. The local Python suite passed all 715 tests. The retained broker installed the follow-up page after its normal quiet period. Both assignments were approved and stopped with no maintenance holds. All 19 health checks, nine signed-out route checks and both Caddy configurations passed. Repeat the live timeout with the new wording during the next employee trial.

## December 22 browser maintenance with OpenEMR in use

The commissioned status VM still had Chromium `156.0.8078.149-1~deb13u1`. The clinical VM already had `156.0.8078.159-1~deb13u1`. The [application procedure](MAINTENANCE.md#rehearse-a-browser-update-on-the-retained-pilot) used the [previously reviewed packages and manifest](#december-21-browser-update-and-rollback). The Mac verified the manager and the guest separately. An unknown label and a changed host fingerprint each stopped the operation before installation. Neither left a maintenance hold. With the status session closed, the forward check, upgrade of all three packages and reverse check succeeded. The application reopened and refreshed. After the clinical session timed out, the clinical VM also passed the reverse check using its original pinned manager alias. Both live VMs stayed on the newer version. No downgrade was performed.

In a separate maintenance step through the guest agent, checked the reviewed archive against the manager's package metadata and upgraded only `libbrotli1` from `1.1.0-2+b7` to `1.1.0-2+deb13u1`. Installed the revised status page and kept the prior page and version in a root-only backup on the guest. Both inventories agreed on the browser and Brotli versions. The package audit and stale mapping check were clean. The status VM dropped from two raw known-exploited source matches to one. Both VMs still reported the previously reviewed OpenSSH match. These counts do not certify a clean image. The base template was unchanged.

## December 22 overlapping starts on the retained manager

The broker now checks the local RAM reserve and assigned CPU budget before an employee starts a stopped VM. A new start competes with the warm-up worker for the same lock. Reconnecting to a running guest or polling readiness never requests a new allocation. The count cap remains specific to the scheduled list.

The first live run exposed an unnecessary wait. During the clinical warm-up the application returned a busy result twice, even though both VMs fit. It started on retry after the worker finished at 18.6 seconds. Moved the lock to the individual power-on task. The [repeatable check](pilot/SETUP.md#repeat-the-overlapping-vm-start-check) then started both stopped VMs with the usual idle protection in place. The manager had 5,983 MiB available at the start.

| Observation | Seconds from the warm-up request |
| --- | ---: |
| Second power-on confirmed during the first job | 1.46 |
| OpenEMR tunnel ready | 19.60 |
| Workspace status tunnel ready | 19.76 |

The manager reported 5,046 MiB available at completion. Both idle timers were active. Neither kiosk was running, neither temporary profile existed and no new clinical grant was issued. All 19 health checks and nine signed-out routes passed. Employee inventory showed two approvals and two running guests. The separate roster preflight had passed with stopped guests and correctly refused a check while they were running. The scheduled certificate check passed again. These are network readiness times from one run, not an employee login benchmark.

All 708 Python tests passed. The 26 Chrome launcher scenarios with local responses included a capacity refusal and a successful retry. The [observer](pilot/observe.py) now reports three aggregate MFA refusal categories. The three most recent real clinical attempts reused stale Google verification. A fresh employee session using both apps remains unconfirmed.

## December 22 two-application manager restart

Parked the idle rehearsal controller, kept the employee controller and used each guest's idle lock before shutdown. All 27 VMs were stopped. Updated the chooser on the broker, retained the manager configuration, clinic and LaunchAgent backups, unloaded the two Mac agents and gracefully stopped the Proxmox manager. Changed only its memory from 5 to 8 GiB. Validated the configuration, preserved the 52 GiB disk and installed the updated clinic recovery page. Loading the agents brought the manager and both secondary network services back. No Mac reboot took place.

During startup the clinic and proxy approval were initially unavailable. The agents recovered without intervention. All 19 checks, both assignment matches, all nine signed-out routes, the Caddy rehearsal and the Google S256 redirect passed. The local plan admitted both VMs with 5,971 MiB available. The subsequent live requests started OpenEMR and Workspace status seven seconds apart. The clinical request still used stale MFA and issued no clinical token. The second desktop was active with handoff disabled. Power overlap alone does not demonstrate two usable sessions.

The private certificate timer was still pinned to the old one-desktop profile. Updated the [timer installation](pilot/renew-peers) to verify the complete profile, the live broker and the recorded launcher credentials. The manual check and the installed systemd service both passed. The timer remained active with zero failed manager units. The shared check raises an error when renewal is due. Only a single enrolled pair supports unattended replacement. All 699 Python tests passed.

## December 22 employee chooser and first application session

The tester saw both choices after signing in at the workspace bookmark. Neither VM started on the chooser. Selecting Workspace status started only its assigned VM. The tester confirmed the page worked. The active guest reported a temporary profile, disabled clinical handoff and no clinic service. The broker had no OpenEMR registration for this VM. After the session ended, the kiosk was inactive and the profile directory was gone. The guest stayed powered on while idle.

The same browser started the OpenEMR VM. The module recorded stale Google MFA and issued no clinical token. The second NetBird login did not renew the original Google verification. Both VMs were running with about 1.4 GiB available on the manager. This was sequential desktop use, not two live sessions.

The original chooser replaced itself. Each card now opens a separate browsing context with no opener or referrer. The [Chrome check](tests/application-chooser.cjs) used the actual rendered broker pages on separate local origins with fixture responses. At 320, 390 and 1024 pixels the keyboard and pointer left the chooser and two independent tabs open. Ending the secondary session preserved the other pages. The recovery page directs the employee to open OpenEMR first after a new Google verification. The Python suite passed 698 tests. Repeat with the deployed bookmark and fresh Google MFA before claiming simultaneous use.

## December 22 clinical observer after adding an application

The observer initially treated the full roster as a clinical registration and stopped. The [updated monitor and session drill](pilot/SETUP.md#time-a-fresh-employee-login) select the single registered clinician with the manager and controller still pinned to the full deployment. They refuse an ambiguous clinician. The Directory cache reset remains disabled when an application shares the employee.

A read-only live check confirmed the clinical subject and zero active access tokens, active refresh tokens, persistent approvals, logged request bodies and sensitive parameter matches. No login or session termination was requested by the monitor. The suite passed 698 tests. Guest cleanup on this new roster still needs an active desktop.

The manager had four vCPUs and 5 GiB allocated, with roughly 3.2 GiB available while both 2 GiB guests slept. The scheduled plan selected one eligible VM. The reserve and overhead settings apply to the warm-up worker. A separate employee request could still start the other VM. Keep the pilot sequential pending a capacity check for on-demand starts.

## December 22 live two-application release

The [coordinated change](pilot/EMPLOYEES.md#switch-the-transferred-controller-for-one-application) published OpenEMR and Workspace status for one approved employee on separate retained VMs. Parked the old isolated lab network and kept the lab VM and its identity. Verified both commissioned guests were stopped and kept scheduled starts off. The manager loaded the two assignments and held sign-ins closed.

The reader imported the deployment port into its environment, which stopped the first gateway restart. The controller had recorded the grant and switched its files. After checking the port, resumed under the same hold without duplicating the grant. Compose now gets a clean copy of the environment. The replacement proxy reused the existing registration. The active reader confirmed both owners. The controller restart unit, Mac agents, clinic binding and all nine signed-out routes passed before release.

After release, verified two approved assignments, no suspension or hold, all 19 health checks, nine signed-out routes, the signed-out Google response, isolated Caddy validation for both gateway modes and sufficient disk space. The first snapshot attempt stopped at the agent's idle check because the in-memory list of applications was a tuple. Passing it through the same JSON representation as the installed file fixed that check. A fresh capture verified all five databases and the same Google owner on both services. Its isolated restore passed three boots including key replacement and rollback for 11 encrypted fields. The empty recovery VM was stopped. All 696 tests passed.

Verify the employee-facing chooser and launch each application with the same Google login. Confirm the nonclinical guest cannot obtain a clinic session. Concurrent use, individual withdrawal, a second enrolled employee and physical reboot testing remain separate. A signed-out route check does not establish an employee session.

## December 22 controller switch preparation

The [controller operator](pilot/EMPLOYEES.md#switch-the-transferred-controller-for-one-application) verified the running gateway and proxy against the installed Compose mounts. Only the ingress directory permits writes. Confirmed the live Docker network, read back the actual Google owner through the API and independent route reader, then replaced and reversed 11 files on a private RAM copy. Repeated preparation against the saved backup. The live manager refused both switch directions without a hold. Both employee guests remained stopped. The 694-test suite passed, including mixed-file recovery, changed files, linked files and missing approvals.

## December 22 recovery with both applications assigned

The [expanded drill](pilot/CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) ran on a fresh snapshot of the transferred Mac controller in the separate recovery VM. With the additional service assigned, it checked all seven targets, four permanent peers and three service groups, then started with replacement keys for 11 encrypted fields. A new server restored the saved two-app copy under the original keys. A fresh owner login verified the assignment and withdrew only the added service and group. Both remaining boots checked the original backup with 10 encrypted fields. All five discovery responses matched. The recovery VM removed scratch data.

All 689 tests passed, including refusal of split ownership, a missing group, a wrong guest, changed trust settings and a missing or unexpected service key. A live backup after the two-app release, browser launch of both tiles and a live withdrawal are still outstanding. Live key maintenance remains limited to the original three-peer layout.

## December 22 interrupted application changes

Ran the [application access rehearsal](pilot/CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) on another fresh controller snapshot. It reloaded the private receipt after each write and verified the Google desktop owner independently on every entry. All six writes and the three restore boots passed. No live memberships changed.

The 685-test suite also covered interruption after each write, partial rollback, missing create replies, changed user and guest state, conflicting service and group identities, stale review values, concurrent operators and private receipt handling. The rehearsal still used one running NetBird server for the full grant cycle.

## December 22 reserved hostname and gateway check

After the initial prompt timed out, the operator authenticated with macOS. All five browser names now resolve exclusively to Mac loopback. Verified the exact backup and proposed files and installed then reversed the three Mac file changes on a private copy. The manager rejected an incorrect review and accepted the original digest for the two-desktop plan. One desktop remains live.

Ran the [gateway check](pilot/EMPLOYEES.md#check-the-application-gateway-with-the-installed-browser-certificates) twice, before and after reserving the new name. The installed Caddy image loaded the real chains and keys and served all four original, five proposed and four original names again on isolated loopback. Each HTTPS probe passed with the container's normal CA trust. Browser token and patient requests returned 403. The management API was unavailable on the login host. All expected employee handlers were selected with no upstream attached. The running gateway retained its container identity. No temporary validators or RAM directories remained.

All 681 tests, 19 live health checks, five signed-out checks and signed-out Google discovery passed. The live proxy and assignment still require a coordinated change, followed by an employee login and withdrawal test.

## December 22 Mac application switch

The first four browser names resolved to Mac loopback. The proposed application name resolved to a public IPv4 address. No browser request was sent to that address. The [Mac name reservation](pilot/EMPLOYEES.md#reserve-the-application-name-on-the-mac) matched five browser certificates, the active controller, the saved private preview, the two-desktop manager review and the original hostname block. It saved all three original profile files, the hostname block and the route review. The administrator prompt timed out. Verified the installed block remained unchanged and the preview still matched.

The [Mac switch](pilot/EMPLOYEES.md#switch-the-mac-under-a-confirmed-manager-hold) read the original route report over pinned local SSH. The manager had no pending revision and refused a switch. Tests covered all eight combinations of old and new files in both directions, conflicting changes, stale previews, the approval digest and mixed public and loopback resolution. All 679 tests passed at this stage.

## December 22 application grant and withdrawal

Ran the [NetBird access rehearsal](pilot/CONTROLLER-MOVE.md#rehearse-a-grant-and-withdrawal-against-the-netbird-api) with the pinned server and a real copy of the transferred controller, with networking disabled. The first attempt stopped before credential submission. On a cold start the Dex login form returned an empty link for switching providers. The offline operator now accepts that case. The live operator still requires the validated link. A repeat with an expired proxy heartbeat stopped before group creation.

On fresh copies, the recovery owner created the separate group and service with the three intended targets. The tester received the new group last and lost it first during withdrawal. API checks compared all user memberships, approval, blocking and role fields and each service and target after every operation. The workspace ownership reader independently confirmed the same Google subject on both grants, then just the original grant. The service and empty group were removed. Repeated this complete check twice. The original backup, replacement keys and rollback passed their boot checks. The empty recovery VM was stopped.

The live manager refused an incorrect review digest and accepted the unchanged two-desktop plan with all five browser names. The retained roster still reported one desktop. All 19 health checks and five signed-out checks passed. The suite passed 673 tests. No live access was granted. Proxy forwarding, a two-tile Google session and live session withdrawal remain open.

## December 22 recovery before application access

The [isolated restore drill](pilot/CONTROLLER-MOVE.md#rehearse-with-an-enrolled-application-before-publishing-it) initially stopped at the peer count. The application had enrolled after the original three-peer snapshot. Verified all five databases in both backups. The original snapshot passed the default drill. The new one still stopped before boot without an explicit proposal, then passed with the matching application profile. Both successful runs booted the pinned NetBird server on the separate Linux VM from original, rotated and restored inputs. Each verified ten encrypted fields and three signed-out discovery responses and removed the temporary containers and scratch files.

Afterward the retained Mac passed all 19 health checks, the one-desktop roster check, five signed-out route checks and Google discovery. The live keys and services stayed unchanged. Both backups are on the same Mac. Google sign-in to two tiles, withdrawal of the new service and recovery after losing the Mac remain open.

## December 22 application route review

The [controller and manager comparison](pilot/EMPLOYEES.md#match-the-current-tester-to-one-proposed-application) passed on the retained Mac. The existing Google tester owned the proposed application assignment. Both NetBird guests were offline. The saved frontend, broker route, peer address, original guest assignment, proposed application, enabled network, staged proxy and live Directory approvals agreed. The new group name was available. The controller had two active services and one connected proxy.

The two-desktop plan passed twice with the stored review digest. An intentionally incorrect digest stopped before manager confirmation. A subsequent live check verified one active desktop. No new NetBird group, membership or service was published. The two-tile Google session remains untested.

## December 22 enrolled application network

Installed the [persistent controller relay](pilot/EMPLOYEES.md#retain-the-network-of-an-inactive-application) for the verified application on VM 124. The manager matched the inactive review to the installed application, checked the original VM configuration, checked current Google eligibility and verified the guest certificate. Systemd enabled the relay. Stopped and re-created the bridge and relay from the saved identity while the VM was stopped. The separate linked lab guest retained its own network.

The first startup review deferred the VM before it booted. In a diagnostic run, two extra Proxmox CLI configuration reads coincided with a decline from 3,229 MiB available to 3,168 MiB. Available memory recovered to 3,223 MiB three seconds later. This guest requires 2,048 MiB plus 128 MiB overhead and the existing 1,024 MiB reserve. Reused the existing Proxmox API and verified both current and saved configuration against the node file and clone receipt. The next review measured 3,267 MiB available at the decision. The reserve and guest settings were unchanged.

Two managed cold boots passed, with another network restart between them. The enrolled peer reconnected, the launcher served the original certificate and refused access, the broker denied renewal and clinical handoff, and the guest shut down. The first run retained the same relay invocation before, during and after the boot. The second included the new check for boot activation and both running units. The original deployment and live assignments stayed in place. Neither test restarted the Proxmox manager or the Mac. Testing recovery of the complete stack and access through the employee chooser remains open.

## December 22 internal proxy preview

The current Mac controller had two NetBird services and the exact active employee routes. All five browser names in the proposed profile passed validation. The private certificate for the Caddy connection to NetBird covered only the bookmark and original desktop. The [private preview](pilot/EMPLOYEES.md#prepare-the-internal-proxy-for-one-additional-application) staged a separate pair and trust copy for the three internal hosts. The installed renderer generated the candidate routes. A second read verified the same files. TLS handshakes over a local socket pair succeeded for all three names, rejected the original trust copy and rejected the clinic and login names. The repeatable check also exercises TLS in memory. No port was opened.

Checked the original tester's two groups, Google identity and active status through the controller. Both active services matched the configured destinations. The secondary peer was enrolled, offline and absent from active routing. The single-assignment health check, five signed-out checks, Google redirect, isolated Caddy checks and updated two-desktop plan passed. The existing employee retained the original assignment throughout. The pending routes have not served a login. The permanent VM network, NetBird group and service, gateway change and live chooser test remain outstanding.

## December 22 application boot evidence

The first [installed reboot](#december-22-retained-application-installation-and-rollback) confirmed the guest directly. The manager had an installation record but no durable result covering the reboot. A repeat cold start verified the same peer, certificate and broker denials. After shutdown and bridge cleanup, the operator tool rechecked the deployed site, guest configuration and installation record and saved a private boot receipt.

Installed the updated manager checks with a backup. The active single-desktop check, signed-out routes and two-desktop plan passed. The offline certificate check matched the staged application and failed at a synthetic date 89 days ahead with less than two days left. This exercise did not change any clocks or issue replacement keys.

A third post-installation cold boot verified the shared application receipt format. Compared the generic and status-specific private records on the manager. The installed code matched the checkout, the check passed against the actual staged grant, and the manager rejected the expiry case. The live site still had one assignment with all five signed-out checks passing. No sign-in was attempted.

## December 22 retained application installation and rollback

The staged application [reconnected on its original full clone](#december-22-application-isolation-during-reconnect). Its base image already contained a Flutter web tree including an OAuth callback. The [status installer](pilot/EMPLOYEES.md#install-the-workspace-status-application) moves that tree into a root-only backup and serves only the dedicated status page. This application shows the current viewport and checks its own loopback web service. Employee sessions never receive the operator report.

On VM 124 the installer generated the guest key locally, obtained a single-address server certificate from the manager and installed the checked application assignment, Directory enforcement, launcher, idle timer, NetBird services and per-guest profile. The rehearsal checked HTTPS on the launcher and verified the broker refused both guest renewal and clinical handoff. It restored the original configuration, certificate, key, web tree and launcher files, removed the added services and repeated the online isolation check.

The retained installation passed with the same source digest. After shutdown, a new boot started the installed services without the enrollment helper or a new setup key. The controller confirmed the same peer, the launcher presented the same CA-verified certificate and refused an unsigned request, and the broker again returned HTTP 403 for both requests. The guest stayed idle with the kiosk stopped. The manager kept the installation receipt. Both VMs were stopped after the test and the temporary relay namespace, bridge and permanent network pin were absent. Live checks passed for the one active assignment and all five signed-out routes.

Chrome on the Mac loaded the rendered status page on loopback. The initial keyboard test assumed the button kept focus while disabled. Explicitly focusing it before Enter exercised keyboard retry after HTTP 503. Recovery, resize, the narrow viewport and the absence of cookies on the service checks passed. This is a separate page test. No employee launched the installed application in this trial. The permanent manager network, multi-desktop routes, chooser, independent withdrawal and physical devices still need verification.

## December 22 application isolation during reconnect

Reconnected the staged [full clone](#december-22-persistent-enrollment-and-roster-plan) for a third time using its own stored NetBird identity. Verified the controller’s client flags offline and online. The controller reported that its firewall was enabled and client and server routes, DNS configuration, built-in SSH and VNC servers and remote jobs were disabled.

While the VPN was connected, the manager verified its controller-only relay. The VM still had the reviewed private bridge route, the expected tunnel address and no IPv4 or IPv6 default route. Connections to the gateway’s configured clinic, Proxmox API and broker ports were refused. Checked that the clinic unit, handoff markers, launch credentials and local application and clinic listeners were absent. The controller confirmed the same peer and the manager returned the same inventory. The VM shut down and the temporary namespace disappeared. The original desktop stayed stopped. The installed single assignment and five signed-out routes passed follow-up checks.

This test covers an unassigned VM on the temporary enrollment network. Repeat the checks relevant to the running application with the permanent network, active routes and employee session before accepting the second desktop.

## December 22 persistent enrollment and roster plan

The [full clone](#december-22-full-application-clone) is now a persistent, unassigned NetBird guest. The original setup token returned HTTP 401. The commissioned controller’s existing private owner completed a dashboard authorization-code login with S256 over verified localhost TLS. The operator helper confirmed the current owner, Google provider and policy readback. It used the access token in memory. No replacement personal token, refresh token or change to employee authentication was required.

Repeated review with two new Proxmox CLI processes exhausted the small margin above the startup reserve. Compared the saved and current API views with the complete node-local flat configuration. The installed pilot returned the same fields after excluding the API digest and normalizing numbers. The updated review rejects pending differences, extra sections and mismatched fields. The original capacity and identity checks remain in force. The local CLI is still available for the staging window before the wake grant.

VM 124 passed the automatic review with the recorded UUID and the manager’s NetBird 0.85.2 checksum. The controller verified registration, consumption and removal of its one-time key. The manager captured the private guest inventory. After shutdown, the controller showed four peers, the additional guest offline in the designated guest group and no matching setup key. Two more boots used the retained identity without a new setup key. Each rechecked the controller certificate, exact client, guest UUID, isolated relay, peer ID and tunnel address. The first repeated the inventory. On the second, the operator code linked the current tester’s single clinical role to the proposed application, checked Google Directory and staged a cold application assignment alongside the existing warm clinical desktop. The operator actions used the administration code directly. This was not a browser interaction test.

The first release plan stopped at the missing application certificate. The original Linux issuer was online with all original services stopped. A disposable Cloudflare Caddy invocation failed to execute with all capabilities dropped. Matching the pinned executable’s bind capability fixed validation. [Certificate staging](pilot/EMPLOYEES.md#prepare-a-new-desktop-certificate-from-the-original-issuer) then passed. Verified DNS cleanup, no address records, original services stopped and all five browser names trusted in the preview. The DNS token stayed on the issuer. The saved change passed the read-only release plan. Both VMs were stopped and the temporary bridge and namespace absent. Verified private controller snapshots before and after enrollment. Live checks passed for the one active assignment, signed-out Google redirect, clinic, membership, TLS and five existing browser routes.

Remaining work includes commissioning the application image and service, its persistent network, the additional access group and proxy routes, coordinated Mac activation and rollback, real Google chooser and withdrawal tests, and a separate clinical employee. No new browser host was made live. The new guest contains an identity and must never be used as a template.

## December 22 full application clone

The Mac pilot retained its assigned desktop and linked application rehearsal VM. The new [staging tool](pilot/EMPLOYEES.md#stage-one-full-clone-on-the-mac-pilot) created full clone 124 from the configured Arm64 template 9200. Both guest disks were independent qcow2 files without backing images. The operator kept the candidate, dedicated key, source hashes, review and setup receipts privately. Storage after the exercise was 21,264 MiB free on the manager against an 8,192 MiB reserve. The new VM occupied about 2.9 GiB.

The first apply stopped after the VM-scoped permission changes. Proxmox reported all three effective privileges with propagation disabled. Enrollment had counted only truthy flags and activation had required ones. Updated both checks to compare exactly the three names and validate the flags. Staged and installed the manager tools with backups. The independent verification then matched the original digest, UUID, configuration, grants and disk layout without repeating the clone or changing ACLs.

The manager deferred some checks at the startup RAM reserve. A subsequent review passed with the same limits. The first boot reached the controller TLS probe but the manual prompt received EOF. Verified shutdown and removal independently. The new unattended probe repeated boot, checked the unassigned guest identity, network isolation and trusted TLS, and acknowledged graceful shutdown. The bridge, relay namespace and network pin were absent afterward. Both the assigned VM and the unassigned clone were stopped.

The default guest budget was 2,048 MiB plus 128 MiB overhead and the 1,024 MiB reserve. Available memory moved across the 3,200 MiB threshold during repeated Proxmox configuration checks. A bounded retry releases the employee lock for two seconds and repeats the full review, up to four attempts. Under sustained pressure the manager still refused to start the guest. After capacity recovered the same review passed a second unattended TLS, isolation and shutdown cycle. The stopped-clone verification does not require boot capacity. These trials do not establish concurrency capacity.

The separate NetBird management request returned HTTP 401. Automatic review now reports the credential failure before asking the manager to start the VM or requesting a one-time key. The live employee check passed for one assignment, including Directory, clinic, controller and five signed-out routes. Both Caddy configurations passed isolated validation. The Google check covered the signed-out redirect, scopes and PKCE. No new employee login, peer, application certificate, roster activation or persistent route was tested. Leave this clone unassigned pending image review and commissioning.

## December 22 uninterrupted Debian build

Repeated the [independent template procedure](proxmox/IMAGE-UPDATE.md#build-and-verify-an-independent-debian-template) from unassigned source 110 with a fresh runner, candidate 121 and disconnected helper 122. The preview verified the signed indexes, 39 approved packages, prior three-boot report, plan, provider, read-only ISO and source at the same pins as the [earlier attempt](#december-22-independent-debian-template). The signature checker warned about additional keys while accepting the required Debian keys. The manager had 25,994 MiB available before copying and kept its 8,192 MiB reserve. The new root disk passed logical comparison.

The read-only check and one normal installation passed. The updated boot menu contained both kernels. No menu recovery command ran. Prepared and started receipts both hashed to `0e769c558ab4ea8fa5d9b49b7e1cf3614f7d915dab33f7e6f231099ae4712a08`. The source retained its original hash. The new unassigned disk SHA-256 was `2d7a179d4f67191ab29bd94aa6948dfcf012fed161a8813a286887263dfd3c6f`, with candidate receipt `93055f019bb71a88832b8c667a1dcebdc024a7da97f52232d18e52e992cbbcb5`.

Networkless clone 123 booted the new version, consumed the previous-kernel selection once and returned automatically. Every boot matched both signed EFI copies, the installed GRUB module and the expected 531 packages. The same Build Customizer archive ran on all boots. Separate Flutter sessions cleared profiles, grants, listeners and runtime files. The first boot copied the web archive. Subsequent boots used the verified cache. Browser times start at navigation, service times include browser startup and all exclude Google authentication and VM startup.

| Boot | Linux source | Flutter frame | Test staff saved | Service to probe | Kiosk |
| --- | --- | ---: | ---: | ---: | ---: |
| Updated | 6.12.122-1 | 12.145 s | 13.020 s | 18.591 s | 572 MiB |
| Fallback once | 6.12.111-1 | 2.944 s | 3.207 s | 5.899 s | 572 MiB |
| Automatic return | 6.12.122-1 | 3.087 s | 3.420 s | 7.231 s | 571 MiB |

The [eight-record proof](proxmox/IMAGE-UPDATE.md#trace-advisory-matches-to-the-installed-binaries) had digest `0f6bbfaf0d1804092129ee96c268ae3fe9a117cf7e2bd0e3b217a426a2e1b71c`. The [Mac copy](proxmox/IMAGE-UPDATE.md#retain-a-verified-copy-of-the-test-records) passed a separate readback of 16 private files with manifest digest `888787c93a6fbcc1154fb75a1057609d419469af7de1291b05eb1aeb6033aa0e`. Keep the originals and sealed template for comparison.

### Source review for the new image

The Debian feed from December 22 at 19:55 UTC and CISA catalog 2026.12.22 yielded 6,127 source matches. Of the 3,693 with a listed fix, 3,689 applied to the older Linux source and four to a Rust build input. The new kernel source had 839 matches without a listed fix and zero known-exploited matches. There were 139 source names without tracker coverage. These are inventory counts. The older kernel is still bootable.

- The signed package lists matched 530 installed package versions. Selkies 2.3.1-1 needs separate vendor review. The only binary recording the affected Rust revision was `sqv 1.3.0-3+b2` through `Built-Using`. The signed indexes had no newer version of this binary. Debian associates two findings with the tar library ([33055](https://security-tracker.debian.org/tracker/CVE-2026-33055), [33056](https://security-tracker.debian.org/tracker/CVE-2026-33056)) and two with Cargo ([5222](https://security-tracker.debian.org/tracker/CVE-2026-5222), [5223](https://security-tracker.debian.org/tracker/CVE-2026-5223)). The package list contained neither Cargo nor rustc. Build metadata alone cannot establish whether affected code shipped in sqv. Keep the findings for binary review.
- One catalog match remained on OpenSSH. The installed packages matched the Debian builds. [Debian's applicability note](https://security-tracker.debian.org/tracker/CVE-2026-123158) excludes its binaries. This guest contains glibc and PAM. No scanner exception was added.

All 26 VMs stopped before releasing the test hold. The retained employee guest then woke on demand with its tunnel ready after 23.9 seconds. Its controller pin, four mounted copies, three peer trust paths, live certificates and empty kiosk state passed. We shut it down cleanly. The Mac stayed up. No employee login, image enrollment, live assignment change or automatic release was part of this run.

## December 22 maintenance visibility and Mac restart guard

During an isolated template build the health checks were green but the assigned desktop was held. The previous dashboard still described it as available on demand. The manager now counts only holds on current assignments and exports no ticket or identity. The [operator dashboard](pilot/README.md#operator-dashboard) shows **Sign-ins paused** for a full hold, distinguishes partial maintenance and omits stale counts.

The first dashboard refresh restarted the clinic during the hold. The manager refused the single-desktop startup identity lookup. The updater restored the prior code and launchd brought the clinic back after the build window closed. The new [agent preflight](pilot/SETUP.md#refresh-the-mac-dashboard-and-agents) refused the same live hold and succeeded once it was gone. The identity check was unchanged. The manager installer reported one held assignment during its own update and zero afterward. The sole approved assignment was eligible again. The subsequent Mac refresh verified both agents and trusted routes. The installed status page passed isolated Chrome checks at five widths including full and partial maintenance, stale counts and no external requests. The suite passed 616 tests.

## December 22 interrupted assignment recovery

[The optional replacement controller](maintenance/README.md#recover-an-interrupted-assignment-switch) now keeps the saved original in the scan inventory during an interrupted broker reload. Local tests exercised the real assignment files, holds, scan receipts and job transitions with simulated SSH and broker restart responses. An interrupted switch restored only the original, preserved an unrelated assignment and left the candidate blocked. A second timeout required an explicit retry. A changed original, missing report coverage, mismatched approval, changed backup, busy desktop, another administrator's hold or a concurrent roster change prevented release. An application owner change was rejected even with the same application name. The local suite passed 611 tests.

The retained single-desktop manager uses advisory monitoring. This test did not install the optional controller, edit live NetBird routes or replace an enrolled VM. An operator still verifies routing and the employee's current approval.

## December 22 manager recovery copy

The manager lacked room for another independent template at the existing 8,192 MiB reserve. With warm-ups paused, the one assignment held, no pending sign-ins and all 23 VMs stopped, we unloaded the two Mac agents and shut down the manager. We confirmed launchd had actually removed the services after an initial asynchronous stop. The Mac stayed up.

We saved the original 36 GiB disk, EFI state, identifier and Lima YAML in an encrypted APFS sparse bundle beside the disk. The compressed stream took 11,417 MiB. The key and receipt stayed on the FileVault home volume. After detach and remount all 38,654,705,664 decompressed bytes matched the offline disk hash. Only the configured size changed. The existing external disk grew to 52 GiB and the ext4 root reported 52,204 MiB. The manager reported 25,994 MiB available after startup. We released the hold and reloaded both agents. The supervisor restored the proxy source on its next check. All 19 checks, the single-assignment audit, five signed-out routes, the two Caddy configuration checks and the signed-out Google redirect passed.

The [reusable archiver](pilot/SETUP.md#encrypted-manager-recovery-copy) subsequently verified the same archive through a read-only mount. A disposable 3,932,160-byte disk exercised actual encrypted creation, attachment, readback and detachment with the offline-state check stubbed. Negative tests covered a running manager, busy or uninspectable disk, invalid file permissions and links, changed receipts and metadata, wrong profile and corrupt or incomplete streams. This establishes readback on this Mac. The live external volume still lacks encryption. Independent backup, key escrow, restore on other hardware and a full Mac restart remain open.

## December 22 assigned guest trust coverage

The [read-only trust check](pilot/SETUP.md#check-the-controller-trust-copies) reported four verified mounts and two manager paths while the enrolled guest slept. It returned exit 3 with one unchecked guest. The assigned guest tunnel became ready in 18.5 seconds. A second check verified its individual profile, asset, UUID and certificate pin, for a total of three running peer paths. The trust preflight confirmed an idle kiosk, cleared browser profile and capture state, peer certificates and signed-out Google entry. No keys changed in this check.

The expanded inventory tests use distinct guest profiles, a sleeping guest between two running guests, a changed clone and incomplete or misidentified reports. A multi-guest live trust inventory and rotation remain unverified.

## December 22 private mobile entry

The [Mac VPN self-check](pilot/CONTROLLER-MOVE.md#check-a-phone-over-the-existing-private-vpn) reached the enrolled gateway through its separate browser address. All configured names passed normal TLS verification. Discovery, S256 redirects and private clinic denials passed. The temporary port was reclaimed and the usual signed-out Google check still passed. The Mac agents reported healthy and the desktop stayed asleep.

The private DNS preview parsed as four exact address records. The existing records still pointed to the parked host and neither configured private resolver passed the new destination check. No DNS, access policy, Serve or Funnel settings were changed. No phone was selected. Live iOS and Android tests remain pending. A separate socket test exercised rejection of another source, bidirectional forwarding and termination of an open connection.

## December 22 Mac roster preview

The live manager validated the retained, unassigned application clone against the current single-desktop deployment. The [Mac preview](pilot/EMPLOYEES.md#preview-roster-changes-on-the-transferred-mac) verified all four existing browser names and identified precisely the additional certificate still needed. A temporary export round-tripped the two profiles, controller binding and Mac host mappings to the original configuration. The installed hosts file, DNS, service configuration and employee roster stayed unchanged. Existing roster acceptance still passed. Tests also cover mixed clinical and application additions, incorrect controller identity, edited previews, hostname conflicts and missing or malformed certificate reports.

## December 22 local roster and paired browser replay

The installed Mac supervisor now keeps each desktop probe on the verified site connection. An isolated Caddy container booted the Mac configuration with five synthetic certificate pairs, a launcher, two desktops and two private clinical listeners. Each name passed a separate HTTPS request. The browser address denied the token and patient API paths. The desktop routes selected the intentionally absent proxy only on the browser address. The other address refused those routes. A missing key, mismatched key and different hostname each failed before browser keys were installed. The existing DNS-enabled configuration passed validation separately.

The first Chrome onboarding run uncovered an accidental dependency on the operator's installed Mac profile in the test harness. After isolating that directory, the retained clinic drill passed. It loaded the stock OpenEMR module, refused both missing Google two-step enrollment and missing enforcement, staged disabled registration through the operator screen, retried activation and rollback and removed the second account after deactivation.

| Two Proxmox guests and two search-only builds | Both identities observed, including probes | Two audited searches |
| --- | ---: | ---: |
| Original assignment order | 11.09 s | 6.57 s |
| Test guests exchanged | 10.37 s | 4.82 s |

Each run observed different grants and audit users. Logout revoked one grant while the other browser completed another search. Both profiles, guest overlays, relays and temporary controller processes were cleared. Both test VMs stopped and were retained. The [paired drill](sso/module-tests/README.md#exercise-both-flutter-desktops-against-the-empty-clinic) uses synthetic external identities, the real module and a separate empty database. The timings exclude a real Google login.

The employee gateway renderer and Mac agents were backed up and refreshed. The existing configuration and browser files matched before installation. The installed roster preflight, all five signed-out checks and a new snapshot restore passed. The employee site still serves one assignment.

## December 22 controller recovery and rotation

- Restored a current private controller snapshot in a separate Linux VM on the same Mac. Booted the pinned NetBird 0.85.2 server with the saved configuration, staged replacements and original data again. All three isolated discovery requests passed. Ten encrypted values were checked. The first attempt could not read private inputs with capabilities dropped. Matching the unprivileged file owner fixed that without widening file access.
- Rotated the relay, session cookie and storage secrets on the employee controller. Verified changed keys, readable encrypted fields, registered services, assignments and signed-out Google redirects. Retained the old cold copy under restricted access.
- Replaced the private controller certificate with one expiring December 22, 2027. Checked the served identity, broker, frontend, desktop, gateway, proxy and peer renewal state. The idle desktop had no active profile or capture. Returned it to sleep. Repeated the isolated restore with a new post-change snapshot.
- Restarted the dedicated controller Linux VM. The first fresh healthy sample arrived by 57.3 seconds and all checks completed by 59.9 seconds. All six services recovered. The supervisor reported 19 passing checks. Maintenance holds were released.
- The earlier Safari search and logout preceded this rotation. The post-change checks stop at signed-out Google. The drill did not exercise a second physical host, a live rollback or a Mac reboot. See the [operator procedure](pilot/CONTROLLER-MOVE.md#rehearse-recovery-in-a-separate-linux-vm).

## December 22 employee workspace on one Mac

The [controller transfer](pilot/CONTROLLER-MOVE.md#operating-a-transferred-site) finished on the retained employee deployment. Only the four site names on the operator Mac changed resolution. The browser uses trusted HTTPS over Mac loopback and a pinned SSH forward to the dedicated Linux controller VM. The clinic has a separate private listener. No change to public DNS, browser trust, OAuth redirects, VM enrollment or the application build was needed. The Mac still needs Google and the external disk. Other computers and phones cannot use this loopback mapping.

**Transfer and recovery.** The six original pilot containers were stopped with restart disabled. All six files in the 64,052,736-byte cold archive matched their SHA-256 digests after restore. The original volume stays parked. All six Mac services ran with restart enabled and the Linux startup recovery unit passed. With no sessions or pending sign-ins and the desktop stopped, we stopped only the dedicated controller VM. From the stop request, shutdown took 11.6 seconds, the VM was running by 23.8 seconds, and the Mac supervisor recorded 19 passing checks by 54.3 seconds. Fresh signed-out checks including Google finished by 56.8 seconds without a manual start. The five redirects, installed route checks, four trust mounts and three peer paths passed, including the assigned guest after wake. The Mac itself was never rebooted. Returning live state to the original host has not been tested.

**Repeatable restart drill.** The [saved restart check](pilot/CONTROLLER-MOVE.md#check-automatic-controller-recovery) passed first without a stop and then with a deliberate controller VM stop. The second shutdown took 12.1 seconds. The first sample during reconnection still failed the clinic and proxy checks. The drill waited for a complete new sample, confirmed a different Linux boot ID over pinned SSH and observed 19 healthy checks by 56.3 seconds. The signed-out Google and service checks finished by 59.1 seconds. Both times include shutdown. No employee desktop started.

**Retained transfer files.** After the employee session and controller restart, the [baseline check](pilot/CONTROLLER-MOVE.md#verify-the-original-transfer-files) compared three Mac archives against the copies in the controller VM. All three matched. All five archived SQLite files passed integrity checks. A deliberately truncated test database with the correct SQLite header was refused before transfer or restore. The test directory was cleaned after success and failure. The full suite passed 569 tests. This check verifies the original pre-login copy. It does not capture later changes.

**Current controller snapshot.** A [read-only capture](pilot/CONTROLLER-MOVE.md#capture-the-current-controller) after the login, logout and restart produced a 64,440,320-byte volume archive with six files. Three database digests differed from the transfer baseline. One private snapshot was retained. Its independent offline check passed for all five SQLite databases, the Google connector, registered proxy, both service groups and an eligible desktop owner. A repeat stream passed the same database and assignment checks in scratch space. The live route checks, Google response and administration check passed afterwards with one assigned desktop. The tests reject a blocked owner, changed service policy, wrong registration, a different profile, damaged data, an unexpected journal and file changes during a read. The local suite passed 575 tests. No controller was restored or enrolled during these checks.

**Safari on the search-only build.** The normal window showed “Check your Google account” without a fresh login. The cause was undetermined. In a new Private Window the assigned tester completed Google MFA. The assigned VM had already shut down on idle, so the planned warm trial was incomplete. The cold trial reached the OpenEMR SSO module, an explicit permission review with Remember Me left off and the Flutter provider dashboard. The module recorded one authentication. A keyboard search for `labtest` returned the expected empty list. The clinic recorded 59.9 seconds from login to search, including the VM wake, permission review, clicks and typing. This is not a Flutter startup measurement.

**Session cleanup.** End Session showed “Your desktop is closed.” The clinic reported zero unrevoked access or refresh tokens and zero persistent approvals. The idle check confirmed removal of the temporary browser profile and captures and release of the session. The desk was stopped after it drained. The ordinary window was left alone. Repeat the timeout, account-selection and remote-device checks independently.

**Operations.** After updating both Mac agents, 19 service checks, five signed-out routes, the installed employee routes, Google sign-in request and the dashboard checks passed. The hourly certificate report now verifies the chain and name on all four local browser routes and shows their earliest expiry. The internal controller pin expires January 19, 2027 UTC and needs a coordinated update. The earliest browser certificate expires March 21, 2027 UTC and needs manual renewal. The separate proxy leaf expires December 21, 2027 UTC. See [trust inventory](pilot/SETUP.md#check-the-controller-trust-copies). The local suite passed 567 tests.

## December 22 retained controller copy

The [transfer procedure](pilot/CONTROLLER-MOVE.md) prepared a dedicated Apple Silicon Linux VM on the encrypted internal Mac disk. The installed profile and VM assignments are unchanged. The new machine has its own SSH host key. All 34 private deployment files matched the retained archive and all 16 code files matched the checkout. The database is excluded from this comparison and requires a cold transfer. No public DNS, Google project, enrollment or certificate trust settings changed.

The gateway verified all four original HTTPS names inside Linux, including the login path from the controller network. On the Mac the real browser port reached the same four names over a pinned loopback connection. It returned 204 for the four TLS probes and 403 for the private clinic status, site, API and token requests. After a graceful stop of the destination VM, the supervisor startup routine returned in 8.9 seconds. The Mac browser checks finished at 9.2 seconds from that start. Three gateway services recovered automatically. The destination management container remained in the created state with automatic restart disabled. This measures a staged gateway restart only. The Mac did not reboot.

The first macOS approval expired before any data moved. The six original services stayed active and no host mapping or binding was installed. The 19 service checks, five signed-out routes and preflight passed again with the desktop asleep. We [resumed from preflight](pilot/CONTROLLER-MOVE.md#resume-a-prepared-transfer) and completed the [employee switch](#december-22-employee-workspace-on-one-mac) after approval.

### Copy and recovery checks before the switch

The [disposable copy test](tests/controller_copy.py) found that Docker could populate a new volume with an empty Caddy directory. The strict restore would then reject it. All three mount operations now disable Docker volume population. With two new scratch volumes and the pinned image on the staged VM, two consecutive runs each restored and compared five synthetic SQLite files and one auxiliary file. The second restore into the occupied volume was refused. Both scratch volumes were removed after each run. No employee database was read into the scratch volumes.

The original gateway returned a signed-out authorization request matching the copied Google client ID, callback and scopes. Google returned a sign-in redirect. No account was authenticated. The [Finder launcher](pilot/CONTROLLER-MOVE.md#move-during-a-quiet-period) passed its check-only mode and canceled cleanly before prompting. A unit test forced a failed Mac health check and verified that the destination stops before the original restarts and the original hostname mapping returns before the agents check service health. A separate failure test confirmed that an uncertain stop blocks the original restart. The 557 local tests passed. These checks leave a real cutover and live rollback unverified.

## December 22 local and remote browser access

The [single-Mac HTTPS test](pilot/LOCAL-CONTROLLER.md#choose-how-to-reach-the-mac) passed with the synthetic controller and no VPN calls in the test. The Mac bound its loopback address and forwarded only to the two browser listeners inside Linux, one at a time. Direct and platform Caddy passed the same four hostname checks, discovery, five sign-in redirects, private route denials and rejection of a mismatched certificate as the socket tests. The installed employee pilot continued to run separately.

The [optional remote access test](pilot/LOCAL-CONTROLLER.md#optional-remote-access) passed first from the Mac's own Tailscale address, then from the Alienware workstation over the VPN. Each path returned 204 for TLS, 200 for discovery and 403 for the private clinic check. Both tests verified the listener address and closure. No DNS, public port, OS trust, Google registration or employee site changed. The candidate was stopped after verifying an empty Docker inventory and removal of test files.

During preparation, a new SSH connection to the installed remote controller requested additional Tailscale verification. The employee dashboard reported one failed check, proxy identity. The next successful refresh restored all 19 service checks. All five route checks also passed. [Remote SSH recovery](pilot/SETUP.md#recover-remote-controller-access) applies to the split pilot. Local HTTPS tests can run independently.

These separate checks preceded the [employee login on the Mac](#december-22-employee-workspace-on-one-mac). They covered only synthetic remote access.

## December 22 Mac gateway entry

Ran the [Mac HTTPS checks](pilot/LOCAL-CONTROLLER.md#check-both-browser-paths-from-the-mac) against real NetBird and Caddy containers on the empty operator VM. Both paths passed hostname and certificate verification for all four browser names, issuer discovery, five S256 sign-in redirects, denial of private routes and rejection of the other path's certificate. The SSH connection carried only public certificates for client trust. No Google session, employee credentials, browser exceptions or DNS changes were involved.

The first staging attempt found a collision between the controller and workspace Caddyfiles. They now have distinct archive names. After the first successful run an immediate replay reported a busy port. Linux showed only closed connections in `TIME_WAIT`. The preflight now uses `SO_REUSEADDR` and checks that it can listen. A real listener still prevents startup. The immediate replay passed. The separate controller check also passed and the candidate was parked with no containers, volumes or test directories left.

Repeated the certificate replacement and rollback on the original lab. Both paths rejected stale trust even when TLS probes and redirects still succeeded. Discovery recovered with the correct trust. All four peer identities, groups, addresses and proxy policies survived the changes. The lab had no peers, setup keys, proxy tokens, clusters or services after cleanup. The installed split pilot passed all 19 service checks and five route checks with the assigned desktop stopped.

## December 22 Mac controller operator

Built [a separate controller candidate](pilot/LOCAL-CONTROLLER.md#prepare-a-separate-controller-operator) from the cached Arm64 Debian image. The verified sparse disk used about 3 GiB on the external volume after loading the images. The stock lab still signs in as UID 501 and uses a separate locked Docker owner. The new VM's SSH account, home directory and proxy file owner matched UID 1000. One already-open Lima shell lacked the new group until reconnect. A fresh pinned SSH connection and a subsequent Linux boot both confirmed Docker access.

On the empty candidate, ran a fresh NetBird controller with a dedicated Compose volume. Four peers connected. The two permitted routes passed, both attempts on the blocked port failed and all five workspace requests required sign-in with S256. Repeating with a separate test volume present stopped before bootstrap and preserved the volume. The operator removed only that empty fixture. Tested both Caddy paths with the reviewed Cloudflare binary, then replayed the same image by full ID. Both TLS hops, all five names, forged header handling, restricted routes, private callback mapping, viewer WebSockets, certificate rejection, platform reload and rollback passed.

| Synthetic clinical assignments | Both Flutter identities visible including probes | Both searches with separate audit receipts |
| --- | ---: | ---: |
| First order | 11.70 s | 6.20 s |
| Reversed order | 10.17 s | 5.08 s |

The paired exercise used two isolated Proxmox guests, the existing Customizer builds, the workspace SSO module, an empty clinic and Caddy on the candidate. Each run rejected the wrong route owner and disabled client. Logout revoked one grant while the second user searched again. Both browser profiles, guest overlays and test sockets were cleared, and both guests stopped. The timings cover separate phases of this test. It supplied the external identities and Directory replies, so it does not time employee Google sign-in. NetBird and the clinic were exercised separately.

Updated the installed Mac supervisor with a private backup. Started the candidate from stopped with that installed code, checked a changed Linux boot ID, pinned SSH and empty container and volume lists. The employee site still used its original remote controller. The installed dashboard returned to 19 of 19 and passed all five Chrome widths. No employee identity, bookmark, DNS record or controller trust changed. The Mac reboot remains deferred.

## December 22 controller startup order

The first restart from the installed Mac supervisor reached the isolated Linux VM over pinned SSH, but Docker tried to start NetBird management before Caddy. Management exited with code 128 and Docker named the stopped Caddy container in its network join error. Starting management by hand restored discovery. That run required intervention.

After installing [lab startup recovery](pilot/LOCAL-CONTROLLER.md#recover-from-docker-startup-order), stopped management and Caddy in the idle lab, attempted to start management first, confirmed the exact Docker failure, then started only Caddy. The installed service restored management and verified the issuer. All three container IDs were unchanged and the lab was empty. A deliberate Compose stop survived a separate Linux restart until an explicit wake.

Eight further Linux shutdown and startup cycles used the installed Mac supervisor code, checked distinct boot IDs and pinned SSH, and passed issuer, binding, restart policy and controller inventory checks. The journal showed normal Docker ordering on all eight. The forced failure above exercised the retry. Peer access, denied ports, device authorization and the five protected requests passed after restart. No macOS reboot or employee login was involved.

## December 22 installed employee services and advisory check

The installed comparison found older controller code even though the staged routes passed. Updated the reader, manager profile code, Mac agents and audit scripts using their installers with private backups. Rechecked installed files and the five signed-out routes. An initial check caught the clinic restarting. Subsequent samples passed 19 of 19. Chrome displayed the live health, advisory, booted kernel and Arm64 boot file checks, then passed the operator screen tests at five widths.

The assigned guest reached its private tunnel in 20.3 seconds from stopped. This measurement excludes Google sign-in and Flutter readiness. All four mounted trust files and three peer pins matched. The guest returned to stopped with no employee session. Both monitoring timers were active. The live inventory covered 531 packages, the selected kernel and both Arm64 EFI boot paths.

The scan reported 3,798 source matches with fixes, including 3,689 on the running kernel source. The one known exploited catalog match was on the OpenSSH source package. [Debian's tracker for CVE-2026-123158](https://security-tracker.debian.org/tracker/CVE-2026-123158) describes Debian-built binaries as unaffected. Kept the raw finding and review state visible. The guest has glibc and PAM. No update or automatic image promotion ran. The manager had 10,601 MiB free, above its 8,192 MiB operational reserve but below the independent build allowance.

## December 22 direct and platform Caddy during controller rotation

Ran [the combined rehearsal](pilot/LOCAL-CONTROLLER.md#test-both-caddy-paths-through-a-trust-change) in the retained Linux VM on the Mac. The first attempt found an older installed deployment reader without platform support. The test now stages the matching reader with the renderers. The controller's installed files stay in place.

Both Caddy paths reproduced a partial outage during cutover and again during rollback. With the gateway still trusting the previous controller leaf, the TLS probe returned 204 and the workspace returned a valid S256 redirect. Login discovery returned 502 through **both** listeners. The [candidate check](pilot/CADDY.md#verify-and-roll-back) correctly refused to proceed at discovery. After remounting the current certificate, both paths passed all host checks, four discovery fields, local password and private endpoint denials and five signed-out redirects. The outer Caddy stayed up. The original lab certificate, empty inventory and normal peer verification passed afterward.

The Mac also passed the new candidate check against the direct employee gateway using its VPN address and the public certificate names. The separate temporary platform check verified the chooser and Google-only authorization redirect. No employee DNS change, sign-in, consent or live certificate rotation occurred. Staged employee routes passed. The stricter installed comparison detected older controller modules. All 524 Python tests passed.

## December 22 proxy registration across controller rotation

Ran [the proxy and peer rehearsal](pilot/LOCAL-CONTROLLER.md#check-registered-proxy-and-peer-recovery) on the Mac's isolated Linux controller. The first attempt stopped before changing trust because an empty controller has no assigned desktop group. The harness now creates a temporary, empty group from the lab profile and verifies its removal.

The original, replacement and restored stages each passed two allowed TCP paths, two denied paths and five signed-out S256 redirects. Four isolated NetBird clients kept their identities, IPs and group assignments after both disconnects without new enrollment keys. The proxy launcher ran three times with the same registration. Both service IDs, targets, access groups, read-only trust bundle and TLS policy passed inspection. The bundle kept a separate synthetic broker CA. No authenticated broker request was made through that CA.

In a separate run, raised an exception just after the replacement proxy passed its five probes. The replacement controller still had four connected clients. Cleanup restored the served certificate and mounts, original owner and three containers. There were no test directories, peers, setup keys, unrevoked proxy tokens, clusters, service records or temporary group left. The interruption was an exception inside the process. Power loss requires the documented recovery checks.

These tests used the employee proxy launcher on loopback and a synthetic issuer, without Google sign-in or changes to the employee installation. The [private edge](pilot/SETUP.md#rehearse-the-edge-trust-change) and real Proxmox guest have separate rehearsals. All 519 Python tests passed.

## December 22 controller trust and guest reconnection

Ran the [certificate rehearsal](pilot/LOCAL-CONTROLLER.md#rehearse-controller-certificate-rotation-with-a-real-guest) in the synthetic controller VM on the Mac. The planning check initially rejected Docker Compose's normalization of `create_host_path: false` to an empty bind options object. After allowing that representation the complete project comparison accepted just the three intended mount replacements. With no peers present, deliberately raised an exception after the temporary controller passed TLS, issuer and owner API checks. The cleanup step recreated the original mounts and restored access. This exercised an exception inside the process. A power loss still requires inspection.

Repeated with unassigned Proxmox guest 115. The original setup key was deleted after one use. The same NetBird peer disconnected, accepted a replacement certificate, reconnected with its original address and group, disconnected again and reconnected to the restored controller. The guest verified the exact served certificate and rejected the retired certificate at each switch. The controller independently confirmed both transitions and the absence of additional keys. The dashboard stayed in place. The two controller services were recreated from the same images. The original leaf digest was unchanged and the temporary directory was removed.

Afterward guest 115 was stopped, its enabled lab relay and bridge were restored, and the employee roster was unchanged. Both approved TCP paths worked, both unapproved paths were denied and all five signed-out proxy requests required sign-in. No test peers, active registration tokens, setup keys, clusters or services remained. All 513 Python tests passed.

The employee controller inventory separately verified four Docker certificate mounts and the broker and frontend paths. The assigned guest was asleep and its copy was unchecked. Its controller leaf expires January 19, 2027 at 20:57 UTC. The private reverse proxy's listener expires December 21, 2027. The employee controller and peer trust were unchanged.

## December 22 dedicated platform listener

Checked the practice-stack master tree at `84508c1`. Its public Caddy mounts a snippets directory without importing it, and the standard public port bindings can occupy 443 on every address. The [dedicated private project](pilot/CADDY.md#run-beside-practice-stack) keeps employee configuration, TLS storage and reloads separate. No change was made in practice-stack.

Ran the guide's installation and validation commands as the unprivileged Linux lab account with the retained Arm64 image, a synthetic profile on 19876 and Docker networking disabled. The profile check rejected a first example that reused a service port. A script piped over SSH also exposed Compose consuming trailing shell input. Redirecting validation input from `/dev/null` allowed the file and permission checks after it to run.

Checked the real Compose service definition, then replaced host networking with an offline namespace and disabled restart for the disposable run. Used a temporary test certificate for a loopback-only 443 listener. The client verified the hostname, expected management denial and closed alternate HTTPS, HTTP and admin ports. Replacing the import and signaling the running service changed the test denial from 403 to 404, then back to 403. Both changes kept the same container with zero restarts. The disposable project was removed. Both Caddy startup commands rejected malformed synthetic DNS credentials without echoing them.

Repeated the [offline service check](pilot/CADDY.md#test-a-platform-release-image-offline) with the exact Linux amd64 image used by both running Alienware Caddy containers, `sha256:2112ff4e8f4f5b1fa6380bc4af5ce683dc48d557c25b107cc420421035e77a05`. The private service passed on that build and the retained Mac Arm64 build. Both original Alienware containers kept the same IDs and start times. The temporary project and staging directory were gone afterward. The final Mac run used the documented offline test block. All 507 Python tests, 19 live service checks and five signed-out employee routes passed. The single assignment was unchanged and its guest was stopped.

Production acceptance still requires the deployed private IP binding and firewall, ACME issuance and renewal, Google callbacks, the interactive user flow, and a rollback drill on the intended network. The distributed employee pilot still has its original DNS, issuer, assignments and direct HTTPS layout.

## December 22 platform reload and rollback

Replayed the [two-proxy test from the retained image](pilot/CADDY.md#repeat-with-the-saved-image) on the local controller with networking disabled. The cached image matched the recorded ID, expected base, binary digest and module versions. Both 443 and 19444 passed the documented import, five synthetic hostnames, two verified TLS connections, callback handling, header filtering and untrusted upstream rejection.

On each port the viewer exchanged data and ping/pong frames. A live reload of the outer Caddy to select Google closed the active WebSocket with a Close frame. A new connection succeeded. The exact login query arrived on the expected Google path and the private login and clinic token endpoints remained forbidden. Restoring the original import produced another clean close, a successful new connection, the original sign-in path and the same denials. Follow the [reload procedure](pilot/CADDY.md#plan-a-platform-reload) before sharing a platform process.

Separately, all 25 Chrome [launcher scenarios](tests/launcher-sessions.cjs) passed against local responses. In the new scenario the viewer stopped answering after a successful status response. The page hid the viewer, displayed the interruption screen and retried with no previous session identifier. When the broker required new approval, the page went to the synthetic authorization endpoint without a second bind or desktop launch. All 507 Python tests passed. These checks leave the employee site untouched. A real appointment or employee login across a deployed platform reload is still untested.

## December 22 local controller credential and enrollment

The [isolated controller](pilot/LOCAL-CONTROLLER.md#maintain-the-lab-token) replaced its one-day bootstrap credential before expiry. The first replacement worked, but the revocation check expected HTTP 401. This NetBird release returned 404 with a structured missing-token error. A second deliberate rotation verified access with the replacement, confirmed exactly one remaining entry and checked rejection of the previous credential. The helper rejects unrelated 404s. Repeating renewal outside the 48-hour window made no change.

All 506 Python tests passed. The local network test allowed two paths and denied two, and verified five login redirects. Unassigned Proxmox VM 115 enrolled, removed the one-time key, reconnected as the same peer, cleared its volatile identity and stopped. The original test bridge and relay were restored. The lab again reported no peers, setup keys, active proxy credentials, clusters or services. The employee roster stayed unchanged. This exercise did not renew or change the employee controller.

## December 22 platform sign-in through the live gateway

Ran [the platform sign-in rehearsal](pilot/CADDY.md#rehearse-employee-sign-in-before-switching-dns) from the Mac against the installed direct gateway on Alienware. The temporary outer Caddy used a private Unix socket and the installed image. Both hops verified the existing trusted certificates for all four names. The first container could not launch the deployed Caddy executable with all capabilities dropped. Matching the gateway image's `NET_BIND_SERVICE` file capability fixed startup. The rehearsal published no port.

The real NetBird method screen offered local email and Google Workspace. The employee gateway refused local email. Both the ordinary button and the optional Google shortcut produced the expected Google authorization URL, client, callback and three OpenID scopes. With `--google`, a single signed-out GET returned Google's sign-in redirect. No account credentials, cookies or MFA were supplied. The verified connector ID also rendered into a separate candidate configuration. Nothing was deployed to employee traffic.

The lab's two-Caddy fixture on ports 443 and 19444 verified exact query preservation, including encoded state, and unchanged handling of other clients, callbacks and approval. All 497 Python tests passed. After the live rehearsal the temporary containers and staging directories were gone, one existing assignment remained, the employee guest was stopped, all service checks and five signed-out routes passed. The direct pilot is still active. A browser sign-in and actual Google callbacks through a deployed platform listener remain open.

## December 22 platform Caddy and one-Mac Flutter

**Controller and retained state.** The [one-Mac lab](pilot/LOCAL-CONTROLLER.md) now exercises the supervisor's local SSH path. After stopping only the lab controller VM, `supervise-check` started it again and verified the pinned host key and hostname. Its boot ID changed. The controller certificate, three service restart policies, loopback binding, disabled bootstrap and policy readback survived. Guest 115 enrolled and reconnected with the same identity through that path. Its temporary key, peer and network links were removed. Readback showed no peers, setup keys, active proxy tokens, clusters or services. The lab has no Google connector.

**Caddy.** [Build and replay instructions](pilot/CADDY.md#rebuild-and-test-on-apple-silicon) cover the Linux Arm64 binary built on the M4 with Go 1.27.5, Caddy 2.11.9 and the Cloudflare DNS module 0.2.4. A second offline build from the same verified module cache produced identical bytes. The lab retained Docker image `sha256:278be8d20ef17f4793f5cea32e2f0dc4805890f6abe801462d43af3e02c2502f`. The image ID is local evidence. Select the ID printed by the test on the target machine.

- The [offline integration test](tests/check_platform_caddy.py) ran two Caddy processes for the platform and workspace on both 443 and 19444. These were isolated loopback listeners with no published ports. The test validated the example extracted from the guide with the exact generated import and a synthetic DNS token. Runtime requests used temporary certificates, the real workspace matchers and employee renderer, and synthetic TLS and Unix-socket backends.
- All five names passed. Methods, paths, query strings, origin, cookies and the workspace session header survived. A WebSocket upgraded and delivered a frame. Forged identity headers were removed. A Host and TLS name mismatch returned 421. A separate listener without trust in the inner certificate returned 502. Browser requests to token, user information, FHIR and management routes failed. A simulated controller source could reach the private exchange.
- Compose rendered the login override. Two offline containers sharing a network confirmed the effective hosts file and detected a stale address. A malformed dummy token surfaced in a plugin validation error during development. The inner service now checks credential format before validation and startup. Tests covered legacy and prefixed forms, excessive length and embedded newlines. Only dummy values were used. The 490-test Python suite passed.

**Two real Flutter kiosks.** [Replay with a local controller](sso/module-tests/README.md#test-the-private-proxy-with-two-clinicians) exercises a different path from the two-Caddy test. It uses the pinned standard Caddy image in the lab VM, two Proxmox guests, real Chromium and Flutter, the OpenEMR SSO module and an empty clinic. Google, Directory and the employee identity header are synthetic. No employee assignment or system trust store changed.

The first attempt saw both expected identities but lacked a unique search receipt on VM 113. The cause remains unconfirmed. The test now waits for the known dashboard and field to appear twice in the synthetic kiosk, focuses the input and checks for exactly one new receipt. It never retries a missing receipt. The next two runs passed in opposite orders.

| VM order | Both identities observed, including guest probes | Initial field waits | Both searches through independent receipts |
| --- | ---: | ---: | ---: |
| 113, 114 | 12.50 s | 439 and 337 ms | 5.24 s |
| 114, 113 | 10.08 s | 434 and 448 ms | 7.19 s |

The two searches include UI automation and receipt checks. Each used its own staff identity and audit record. The surviving browser searched again after the other logged out. Both runs cleared the temporary profiles, tokens, guest overlays, forwards and proxy processes. A separate Chrome admin replay refused the suspended employee's next request and observed cleanup after 1.48 s while the other employee continued. Both employees' access and refresh records were revoked at teardown.

**Remaining acceptance.** Live health, employee inventory and all five signed-out routes passed on the unchanged split installation with one approved employee and its guest stopped. The last advisory snapshot still requires review. No platform DNS or ACME changes, real Google login behind two proxies, complete local employee migration, two-person MFA trial or Mac reboot were performed. These times exclude Google authentication and remote viewer interaction.

## December 22 local NetBird controller

**Scope.** The [one-Mac rehearsal](pilot/LOCAL-CONTROLLER.md) ran on the M4 Mac alongside the existing employee pilot. A second Debian 13 Arm64 Lima VM used two vCPUs, 2 GiB RAM and a 12 GiB sparse disk on the external volume. Disk use was about 3 GiB. The VM has no host mounts or automatic port forwarding. Its Docker 26.1.5 and Compose 2.26.1 installation used the Debian packages. All seven pinned lab images resolved to Linux Arm64, including NetBird 0.85.2 and dashboard v2.103.1. We ran the creation, copy, comparison, link, first boot and bootstrap steps individually. The combined `create` wrapper has disk placement and refusal tests. It still needs a clean second installation.

**Recovery.** Two controller-only VM stops and starts produced new boot IDs and retained the certificate. The first used Lima directly and all three services returned automatically. The second used the Mac `wake` command. Checks confirmed the TLS issuer, loopback binding, restart policies and disabled bootstrap token issuance. No Mac reboot or employee supervisor switch was performed.

**Proxy startup.** A proxy could register while TCP 443 still refused connections, even after adding a bounded wait. During a failure the proxy was running, its network namespace had no HTTPS listener and its log stopped at the geolocation database download. The [pinned NetBird implementation](https://github.com/netbirdio/netbird/blob/v0.85.2/proxy/internal/geolocation/geolocation.go) supports opting out. The disposable proxy now omits the download for these routes, which have no country restrictions. The startup probe retries only TCP refusal on the first connection for up to 20 seconds. It sends each request once and never retries a TLS failure or a bad response. The retained proxy is unchanged.

Three consecutive full runs then passed. In every run the device authorization request remained pending, the four temporary clients connected, mobile could reach frontend TCP 443 and guest could reach broker TCP 8445. TCP 8444 failed on both paths. The workspace and all four desktop requests, including the wake POST, produced the expected sign-in redirect with S256. There were no remaining peers, setup keys, active proxy tokens, clusters or services. This was a signed-out proxy test with synthetic clients.

**Real guest.** Four successful enrollment and reconnect exercises used the existing unassigned application lab VM 115 and the local controller, including runs after each controller restart. The client transfer handled missing truncation flags on empty QEMU agent replies and split the compressed binary into chunks of at most 1 MiB. The non-executable `/run` tmpfs held temporary identity files. The checked client binary was installed in `/usr/local/bin` and reused. The controller confirmed the guest IP and group, the setup key was removed and the same peer reconnected without a new one. After each successful exercise the VM stopped, its original relay and bridge returned and employee bindings were unchanged. The normal `--enroll` review refused the already pinned lab guest without issuing a digest.

**Separate acceptance work.** The [new-clone procedure](pilot/EMPLOYEES.md#automated-enrollment-for-new-clones) still needs a real full clone with permanent state, a current administrator credential, a separate registration where applicable and a coordinated release. The employee controller returned HTTP 401 to its saved admin credential. Its signed-out routes still passed five of five checks, the supervisor reported all 19 service checks healthy and one employee remained eligible with the assigned VM stopped. The cached image advisory report still required review. No Google sign-in, browser-facing DNS change, trusted gateway migration or new employee approval occurred. The complete local Python suite passed 480 tests.

## December 22 temporary enrollment network

The [first-start procedure](pilot/EMPLOYEES.md#prepare-unassigned-desktops) lets the operator prepare a VM before it has a permanent network. The clinical or application assignment remains inactive until a separate release.

**Retained Proxmox manager.** The normal candidate review refused the pinned application lab VM, including through the Mac SSH command. It issued no review digest. The separate lab harness matched the receipt, clone UUID, bridge and site, temporarily stopped the lab network and started VM 115. The guest reached the controller with verified TLS at the gateway and over localhost. It had no default route, clinic or management listener on the tested ports, or assignment. The guest shut down, the original enabled bridge and relay returned and the employee roster was unchanged. The manager job returned success. A separate network check passed. All 23 VMs were stopped. All 19 service checks and five signed-out routes passed. One employee was approved and assigned. No new live peer was enrolled.

**Automated coverage.** All 469 local Python tests passed. With simulated Proxmox, Directory and clinic inputs, a clinical VM and a named application produced a private inventory for the existing operator workflow. The non-MFA selection was rejected before client preparation. The eligible selection staged both additions without changing the active roster. Tests also exercised permissions, resource limits, duplicate peers, changed assignments, interrupted setup, failed probes, duplicate publication and refusal to shut down a changed VM.

**Open acceptance.** The real lab VM uses a linked disk and a separate identity check. A newly provisioned full clone still needs an end-to-end rehearsal with its own NetBird identity, controller policy, Google login and release. The live test did not exercise the admin browser, assign a second employee or establish two concurrent Google sessions.

## December 22 independent Debian template

**Correction to the earlier [Debian fallback exercise](#december-22-debian-fallback-and-monitoring).** The GRUB packages and kernel changed on clone 117, but the EFI partition retained the previous loader. A read of the first 128 MiB of the powered-off clone and source 110 found identical bytes. Both copies of GRUB still had SHA-256 `3db6ed77b8de1677708189f8bac0fffdf0abb3b7886039231aa8a4acac8e0c22`. The Debian cloud hook skipped installation without its enable flag. A test of package versions and successful boots alone would have missed this.

**New build.** Followed the [independent template procedure](proxmox/IMAGE-UPDATE.md#build-and-verify-an-independent-debian-template) with the same reviewed 39 packages. The signed indexes verified with the Debian release keys, with warnings about additional signatures. The prior seven-file review had digest `8d4e49f94e5be362bc1c9af9b13fb58997005ca4108bef7dfbc1d766fba168be`. The read-only ISO had digest `183a5e203c4eb3634c5f5bd4124ed51c9423be9020488aa174fc5440bbf93418`. The manager reported 12,513 MiB free against an 8,192 MiB reserve and 4,251 MiB build allowance. The independent compressed root disk used 1,251 MiB before updates and about 1,564 MiB after. A logical disk comparison passed before attachment to helper 119.

The first installation stopped after the package and EFI steps. The Debian kernel hook skipped menu regeneration inside the chroot. The new kernel and initramfs existed but the original menu still listed only the previous kernel. The recovery checked the full installed set, the two installed EFI copies, the old menu and the proposed menu. It regenerated the menu on the same disk without replaying APT. Normal installs now regenerate the menu explicitly. The [later uninterrupted build](#december-22-uninterrupted-debian-build) verified this change on a separate disk.

The original disk SHA-256 remained `a29c688ce1c60e4eed6030b3f2b6c511a2d275844e761bbed2e10861e5e7461a`. Unassigned template 118 had disk digest `600399bffef094ba8a9699243190613e8488e655af59fade98a12053b751cfe5` and candidate receipt `d362409c6b21bfc5033d5b0ae7d8d24caca3175d420a96edad9b1e51f93b5ac7`. The new disk contained two copies of the GRUB program from the separately checked signed archive, SHA-256 `17d0c5c79f3f941eabee2d577171021b5ec37dc44b68e3a0a8dd148e43d1146f`. The lab uses firmware without pre-enrolled keys. This test does not demonstrate Secure Boot enforcement.

**Fresh clone 120.** The exercise used a networkless linked clone with the same verified Customizer release. Frame and test staff storage times start at navigation. The service probe includes browser startup. These measures exclude VM boot and Google authentication.

| Boot | Linux source | Flutter frame | Staff saved | Service to probe |
| --- | --- | ---: | ---: | ---: |
| Updated | 6.12.122-1 | 10.801 s | 11.785 s | 19.707 s |
| Previous kernel once | 6.12.111-1 | 2.609 s | 2.883 s | 5.450 s |
| Automatic return | 6.12.122-1 | 6.121 s | 7.318 s | 9.725 s |

Both signed GRUB copies, the installed module, shim, Chromium and the 531-package inventory passed on all three boots. The one-time selection was consumed. The separate [monitor probe](maintenance/README.md#verify-arm64-boot-files) ran over the guest agent on each boot and reported a match even while the previous kernel was running. This is why both the boot files and the running kernel need separate checks. Each Flutter provider reached the staff probe with a fresh session. Browser profiles, grants, listeners and runtime files were cleared each time.

**Review remains open.** With Debian data from 10:44:55 UTC and CISA catalog 2026.12.18, both updated boots had zero running-kernel source matches with listed fixes. The older boot had 3,689. All three scans still had 3,693 installed source matches with listed fixes, including four [non-kernel matches](#december-22-debian-update-and-release-checks), and one known-exploited catalog match. A source match does not establish that a specific guest is vulnerable. The updated kernel still has findings without listed fixes. The fallback is for isolated recovery testing only. The image has no release label or enrollment.

The manager reported success and all 23 VMs stopped. A private copy of the logs, receipts, before and after inventories and both sets of boot evidence was checked again on the Mac. The SHA-256 of its checksum manifest was `c9be1aedcca16e2736c134130a52b26da583c42a884ccac7605b3ff73e000eee`. Both templates and test guests are retained. After the scan, 10,694 MiB was free on the manager. This is above the reserve but below the 12,443 MiB required to repeat the full copy with the same inputs.

**Pilot scope.** All 460 local Python tests passed. The new dashboard passed the Chrome check at five widths, including missing and mismatched EFI evidence. The new monitor and release check were tested from the checkout. The installed pilot still runs its earlier monitor and the original employee image. The 19 health checks and five signed-out routes passed. The assignment was temporarily deferred for capacity during the work. After shutdown and scan completion, one employee was approved, eligible and able to start. No Mac restart, Google sign-in, employee replacement or access changes were part of this exercise.

## December 22 Debian fallback and monitoring

The [full Debian fallback exercise](proxmox/IMAGE-UPDATE.md#verify-a-fallback-after-the-full-debian-update) passed on the existing disconnected clone after the [39-package transaction](#december-22-debian-update-and-release-checks), including the GRUB package updates. The later [offline disk inspection](#december-22-independent-debian-template) found that the EFI programs on this clone had stayed at the old revision. The runner rechecked the original review, both signed indexes, exact plan, all archives, guest configuration and source digest. The four-file Debian report digest was `6bb2a3b66fae30ce62b494d191332ca63c1f168c0f6a39d0992acfeb0bff6ce8`. The release-specific signing keys verified the indexes. The verifier again reported missing keys for additional signatures.

| Boot | Linux source revision | Expected version running | Running matches with fixes | Flutter frame | Staff saved | Service to probe |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Updated | 6.12.122-1 | Yes | 0 | 19.597 s | 21.684 s | 31.509 s |
| Previous kernel once | 6.12.111-1 | No | 3,689 | 3.641 s | 3.805 s | 7.512 s |
| Automatic return | 6.12.122-1 | Yes | 0 | 3.025 s | 3.155 s | 6.461 s |

All three boots had different boot IDs and identical installed packages (531), menu, kernel and initramfs digests. Each had the same guest identities, a fresh browser session, working CanvasKit Flutter provider and verified profile, grant and listener cleanup. Frame and synthetic staff storage times start at navigation. Timing excludes boot and real Google interaction. These three observations cannot isolate a kernel performance effect. The guest shut down cleanly on each pass. No source template changed.

**Replacement check.** All three inventories reported no reboot pending. Each included the running Linux source, even during fallback. Replaying the new selection check over the saved inventories flagged only the middle boot. A separate controller test refused an otherwise reviewed fallback before contacting the guest. Both updated boots passed the version check alone. All three full scans still had 3,693 source matches with fixes and one known-exploited catalog match. The Debian tracker timestamp was December 22 at 10:32:34 UTC and the CISA catalog version was 2026.12.18. The image remains unlabelled and isolated. No enrolled replacement or whole-image rollback occurred.

**Retained pilot.** Backed up the previous reports, [refreshed the advisory monitor](pilot/SETUP.md#schedule-advisory-checks) and [updated the idle Mac agents](pilot/EMPLOYEES.md#refresh-the-retained-mac-agents) with private rollback copies. This included the clinic listener code. The single commissioned registration still uses the single-client path. Both advisory timers ran. The monitor reported one matching kernel from the sleeping desktop's cached inventory, with 3,798 source matches with fixes and one catalog match requiring review. No automatic switch was enabled. The employee VM stayed off. All 20 retained guests finished stopped.

The installed dashboard passed the Chrome test at five widths, including incomplete and mismatched kernel selections, expired data and refresh. All 447 local Python tests, 19 service checks and five signed-out route checks passed. One employee was approved, eligible and able to start. No new Google session, employee assignment, certificate or Mac reboot was part of this run.

## December 22 parallel clinician sign-in

A focused regression held one token exchange open. On the original multi-desktop listener, the second client timed out waiting for a reply during the hold. The updated listener let the second client finish before the first was released. It bounds the number of accepted sign-in requests by the number of clinical registrations. A single lock per client still covers changes to that desktop's sign-in, API and revocation state. The one-desktop listener, broker deadline and MFA rules are unchanged.

Repeated the [two-browser drill](sso/module-tests/README.md#exercise-both-flutter-desktops-against-the-empty-clinic) with both broker exchanges started together. Both VM orders passed with real OpenEMR token issuance and live guest leases.

| VM assignment | First client, service start to staff probe | Second client, service start to staff probe | Both identities checked | Both search receipts |
| --- | ---: | ---: | ---: | ---: |
| Original | 7.240 s | 6.970 s | 11.10 s | 5.529 s |
| Reversed | 6.911 s | 7.591 s | 12.30 s | 5.950 s |

The [sequential baseline](#december-22-two-flutter-desktops-on-one-clinic) measured 17.21 and 18.04 seconds to check both identities. The two later runs used the same builds, two warm VMs and the same guest-agent checks. They ran after the baseline, so cache and host load may also affect the difference. Each session used CanvasKit. Navigation to first frame ranged from 1.404 to 1.854 seconds and kiosk memory at the staff probe ranged from 305 to 314 MiB.

All six additional searches had the expected OpenEMR audit user. In both orders the first logout revoked only that client's grant and the other browser searched again. Both clients ended with their original tokens rejected. Both browser profiles and test routes were removed. The local Python suite passed 442 tests including the new blocked-exchange and listener-capacity checks. The separate `--pair-vms` regression passed again after the listener change, including refusal of the first response during withdrawal, denial of the old bearer after reapproval, offboarding and revocation after staff disablement. These observations exclude Google interaction and VM boot. They do not establish a service target or explain every earlier denial.

## December 22 two Flutter desktops on one clinic

The [two-browser drill](sso/module-tests/README.md#exercise-both-flutter-desktops-against-the-empty-clinic) passed twice with the two disposable Proxmox guests in opposite orders. Each run used one new, empty OpenEMR database, the installed workspace SSO module, two synthetic clinicians, two OAuth clients and two Chromium profiles. Both VMs were already running. The clinic received six successful searches across the two runs, each attributed to the expected staff ID for that client.

| VM assignment | First client, service start to staff probe | Second client, service start to staff probe | Both identities checked | Both search receipts |
| --- | ---: | ---: | ---: | ---: |
| Original | 6.670 s | 13.174 s | 17.21 s | 8.673 s |
| Reversed | 10.446 s | 13.210 s | 18.04 s | 5.742 s |

All four Chromium sessions used CanvasKit. Navigation to first frame ranged from 1.589 to 5.506 seconds. Each kiosk used 298–309 MiB at the probe. The identity interval starts at the two launcher calls after simulated external sign-in and consent. It includes sequential broker exchanges through one sign-in socket and guest-agent checks. The search interval starts with synchronized X11 input and ends after the slower receipt and audit check. Neither interval measures the full employee experience. These two runs provide observations only.

- **Isolation.** Each browser stored its own clinician's UUID. Its controller digest matched the correct systemd invocation. Each Flutter patient search produced a separate receipt after the clinic verified a successful empty response. Ending the first desktop cleared its profile, invalidated its OpenEMR token and left the other browser able to search again. Ending the second cleared its profile and revoked its token too. Both runs closed the test overlays, forwards and private controller process.
- **Build correction.** In a preliminary isolated run the launcher rejected a browser whose edited asset settings differed from its compiled identity. Chrome with outbound requests blocked confirmed that Flutter used the compiled server and client ID. Two dedicated builds from Flutter app revision `5ef22a9464183d2ab95120189b97b98c3eab35f7` and SDK 3.50.3 fixed this using the saved search-only Customizer profile. The ordinary deployment verifier refused the test release. Neither the retained provider nor an employee account was changed.
- **Transport limits.** The first concurrent token exchange attempt returned a denial. For this baseline the harness checked the same VM fields from the local Proxmox configuration during lease checks and submitted the two exchanges sequentially. See the [parallel replay](#december-22-parallel-clinician-sign-in) for the subsequent change. The guest agent replaces the private management connection. Google and NetBird identities are test inputs. The next live exercise still needs two separately commissioned accounts with enforced Google two-step verification.

The separate `--pair-vms` regression passed crossed-token and lease denial, withdrawal during a search, suspension, offboarding and local staff disablement. The two measured HTTPS search requests took 402.5 and 404.1 ms inside the guests. This mode uses simulated leases and excludes Flutter. All 440 local Python tests passed.

## December 22 Debian update and release checks

The [Debian update rehearsal](proxmox/IMAGE-UPDATE.md#rehearse-a-debian-point-and-security-update) passed using unassigned template 110 and a separate networkless Arm64 clone, 117. These VM numbers describe this run only. The stable and security indexes verified with their respective trixie keys. The verifier also reported missing keys for additional signatures. The reviewed plan digest was `8c1ec7f82358ef98eb1b6d912b4330cbcb52c050adaee14b56815e43338da9e5`.

- **Update.** The guest verified the 39 archives, simulated the transaction and updated 38 installed packages. The only new binary was `linux-image-6.12.122+deb13-cloud-arm64`. A second boot showed the exact planned inventory, both kernel entries, no pending reboot and Chromium `156.0.8078.159-1~deb13u1`. The [one-boot rollback](#december-22-kernel-rollback-and-return) was a separate test on the kernel-only clone.
- **Flutter.** The verified Customizer archive mounted at `/staff/`. One CanvasKit run took 5.987 seconds from navigation to first frame and 6.882 seconds to save synthetic staff. Kiosk service start to probe was 9.415 seconds with 573 MiB charged to the kiosk. These measurements exclude VM boot and real Google authentication. The browser profile, grant, listeners and test overrides were cleared. The inventory stayed fixed through the browser exercise. The clone stopped and its overlay occupied about 503 MiB. The source disk digest matched after shutdown.
- **Comparison.** The two snapshots used the same Debian tracker update at 10:32:34 UTC on December 22 and CISA catalog 2026.12.18. Applied the new `fixable_by_role` calculation to the retained private scans and checked it against both independent running-kernel scans. The original files are preserved.

| Observation | Before | After |
| --- | ---: | ---: |
| Installed packages | 530 | 531 |
| Running Linux source | 6.12.111-1 | 6.12.122-1 |
| Running kernel matches with fixes | 3,689 | 0 |
| Retained previous kernel matches with fixes | 0 | 3,689 |
| Other source matches with fixes | 109 | 4 |
| All installed matches with fixes | 3,798 | 3,693 |
| All source matches, including those without fixes | 4,957 | 5,255 |
| Source names without tracker entries | 139 | 139 |
| Known-exploited catalog matches | 1 | 1 |

The two kernel versions contribute separate source matches. The new running version still had 403 matches without listed fixes. The remaining four non-kernel matches with fixes refer to `rustc` source revision `1.85.0+dfsg3-1` in the Debian `Built-Using` field for installed `sqv 1.3.0-3+b2`. No standalone `rustc` package was installed. Review the affected binaries and rebuilt packages. The [OpenSSH source match](https://security-tracker.debian.org/tracker/CVE-2026-123158) remains visible. Source matches alone cannot establish exposure. The unlabelled image remains isolated and ineligible for release.

**Replacement and live checks.** The [optional controller](maintenance/README.md#replace-one-workspace) now requires a current receipt covering the exact candidate fingerprint and a live scan covering Linux and Chromium. Tests simulated a changed guest, scan receipt and assignment during the broker restart. Each prevented release. A retry after correcting a changed guest admitted only the new assignment. The full local suite passed 436 tests. The separate retained pilot passed all 19 service checks and five route checks, with one approved and eligible employee and no running desktop. No image, route or employee change was applied to the pilot. Automatic replacement remains disabled.

## December 22 kernel rollback and return

The [three-boot drill](proxmox/IMAGE-UPDATE.md#verify-a-one-boot-fallback-with-the-flutter-provider) passed on the retained networkless Arm64 guest. The source was unassigned template 110 and the clone was 116. IDs are observations for this run. No Mac, host or employee VM restart was required.

| Normal boot | Debian kernel source | Flutter frame | Synthetic staff saved | Service start to probe |
| --- | --- | ---: | ---: | ---: |
| Patched default | 6.12.122-1 | 6.473 s | 7.009 s | 16.580 s |
| Previous, once | 6.12.111-1 | 4.039 s | 4.735 s | 8.070 s |
| Automatic return | 6.12.122-1 | 3.209 s | 3.410 s | 5.723 s |

All three boots used the same 531 installed packages and the same Customizer archive at `/staff/`. GRUB consumed the temporary choice without a second command. The running ABI and source changed for one boot. The metapackage stayed upgraded. The manager verified three distinct boot IDs, identical menu, kernels and initramfs digests, stable machine, TLS, SSH and viewer identities, separate browser sessions, and cleanup of each profile, grant, listener and runtime override. The source template disk still matched its recorded digest. The clone was retained stopped.

The frame and staff times start at navigation. The service measurement starts at the kiosk invocation. These single starts exclude VM boot and real authentication. They establish that the synthetic Flutter flow works on both kernels. This test does not qualify the previous kernel for online use, test a broken bootloader or replace a running employee image.

## December 22 mixed provider eligibility

The [onboarding test](tests/test_onboarding.py) used three synthetic clinicians. One already had a desktop. Two more were selected for a clinical VM and an application VM, in reverse Directory order. Missing enrollment or enforcement on the second lookup identified the right person. Neither attempt saved a partial proposal. Removing enrollment after a valid save prevented staging, preparing an OpenEMR client and replaying the confirmation. A fresh selection excluding the sample user staged both new desktops for the eligible clinician. The installed assignment stayed unchanged and the local audit omitted the address.

This uses local fixtures for Google Directory, Proxmox, clinic records and client registration. See [testing without Google accounts](pilot/EMPLOYEES.md#test-staff-without-google-two-step-verification) and the [disposable clinic test](#december-22-staff-assignment-review) for the separate OpenEMR checks. Two simultaneous live Google sessions remain open.

## December 22 coordinated employee removal

[Operator procedure](pilot/EMPLOYEES.md#apply-a-secondary-employee-removal) · [Mac rehearsal](sso/module-tests/README.md#rehearse-the-retained-clinic-with-two-registrations)

- **Scope.** The operator can stage one suspended employee's complete set of secondary clinical and application assignments. A matching private review on the Mac and Proxmox manager is required. The primary clinic remains a separate migration. A pending change blocks sign-in and suspension restoration. An interrupted change can be rolled back and retried without granting VM power back or re-enabling the departed user's client.
- **Mac.** Both disposable clinic drills passed using stock OpenEMR, the installed workspace SSO module and MariaDB. Chrome verified refusal on missing Google enrollment and enforcement, confirmation, cancellation, address mismatch, the warning for the primary clinic and status after refresh. A second synthetic employee kept searching during the first withdrawal. The retiring client could not be disabled without manager confirmation or released while active. After staff deactivation the client was disabled twice, recovery ran under the private database lock and the survivor's enabled client was verified. The manager transport and Google decisions in these drills were test substitutes.
- **Proxmox.** Ran `clinic-activation` with inactive lab guests 113 and 114 in both orders. Each order used 17 isolated broker starts. The removal drill checked exact rollback, refusal to reopen the old roster, retry, denial of the retired identity at the launcher and both desktop hosts, and a redirect for the remaining employee. The named application rehearsal passed with eight private starts. No deployed roster change or live employee sign-in was needed.
- **Controller.** A read-only test of the candidate reader against the retained controller confirmed one commissioned route owner and an absent synthetic guest. A second Google account also had group access. Release compares fresh, subject-specific references so an unrelated account can remain. The departing account must be absent or blocked without group assignments. The reader returns no raw user identifiers. Tests also cover a remaining guest peer, stale group membership, missing surviving subjects, an active Google identity, a changed clone, power rights and running services.
- **Recovery.** The local suite passed 418 tests, including a retained third desktop through removal, rollback and addition. Only its network record's site fingerprint changes. A missing hold, foreign UUID, changed desktop or lab pin stops the write. The VM network path still needs a live multi-employee exercise.
- **Installation boundary.** The retained pilot passed all 19 health checks. The broker was active with one assignment, all 19 guests stopped and no pending change. The isolated Caddy check initially timed out under heavy controller disk pressure. Its delayed validator was removed without starting it. When the controller recovered, the [preflight and installation](pilot/EMPLOYEES.md#install-or-update) passed. Updated the reader, manager, both Mac admin launchers and the Mac agents with backups. The installed roster check passed again with one approved, eligible employee, zero running desktops and the separate application still marked lab only. The warm-up job reported a capacity deferral. Real two-employee MFA, concurrent browser sessions, external account changes and release with live retired VM permissions remain open. No real users, credentials or VM permissions were changed by the drill.

## December 22 clinical onboarding

The [operator screen](pilot/EMPLOYEES.md#connect-a-second-clinical-desktop) can prepare a separate disabled OpenEMR client for each new clinical VM. Staging checks the employee, OpenEMR group and both Google two-step fields. Enabling a client requires a separate manager confirmation while sign-ins are closed. Releasing sign-ins requires another check.

- All 414 Python tests passed. PHP syntax checks passed for the registration helper and secondary staff seed. The Chrome exercise used five viewport widths. Missing enrollment or enforcement stopped preparation before it wrote a registration. The browser replies, saved proposal and audit omitted the generated secret.
- In the [retained pair drill](sso/module-tests/README.md#rehearse-the-retained-clinic-with-two-registrations), the Mac used a disposable MariaDB database, stock OpenEMR and the workspace SSO module. The operator prepared the second client from a seeded staff record. A second database connection confirmed that a bad batch left zero new clients. A retry reused the credential. A changed secret, a mismatched manager reply and an attempt to stage an enabled client failed. Repeated enable and rollback operations left exactly the expected clients enabled.
- Both clinicians reached their own authorization requests with PKCE and one-use confirmation. Crossed registrations failed. Two clinic start and stop cycles verified that each private API served only the intended desktop and that the shared endpoint refused API access. The drill used synthetic Google and manager replies.
- On Proxmox, `clinic-activation` passed with guests 113 and 114 in both orders. Each order exercised eleven isolated broker starts, including recovery after a failed reload, changed registration and enrollment refusals, and rollback. Each assigned URL redirected and the other employee's URL returned 403. The one-employee application drill passed with eight broker starts. The installed broker stayed in place and all 19 entries were stopped afterward.
- Installed the manager tools and Mac admin launchers, checked the operator views and verified the retained preflight. The live clinic still had exactly one client, enabled, with one eligible employee and no maintenance hold. No live identity, credential or assignment was added.

The next live test needs a second linked clinician with Google two-step enrollment and enforcement, a commissioned VM and its own route. Use independent Google sessions to check concurrent Flutter access, then suspend one employee while the other continues. The synthetic exercise does not prove simultaneous live Google sign-ins.

### Controller load during verification

The controller was running Flutter builds. Linux reported 70–83% full I/O pressure over several ten-second samples. The isolated Caddy check and a route readback failed on separate attempts. One health sample missed both sign-in redirects and a later sample missed proxy identity. Both redirects recovered without a service restart. Direct requests returned 302 to the expected login endpoint in about 21 ms each. These observations show intermittent availability during heavy disk activity. They do not establish the cause.

The installed route check passed once during the slowdown, including all five signed-out requests. A later roster preflight stopped when the isolated Docker command exceeded 60 seconds. All 19 live health checks passed immediately afterward with the VM stopped. Health and release readiness are separate decisions. Repeat both checks under representative load before expanding the pilot.

The checker now allows 60 seconds for the Docker command and 150 seconds for the enclosing SSH call. Caddy validation still has 15 seconds. The preflight reports fixed diagnostic categories without printing remote output. The live proxy freshness and employee access checks are unchanged.

Three previous Docker attempts left unstarted validators behind after their temporary directories were gone. Verified the image command, creation time, network isolation and temporary mounts before removing them. New attempts use a random label per check. After a failed launch, cleanup only targets a single unstarted container with that exact label and never forces removal. A fourth validator only appeared in Docker after the immediate cleanup check. The next check now also looks for labeled validators left in the created state. It requires the installed image, user, exact command, isolation settings, read-only mounts and a missing private staging directory. Running that cleanup on the controller reduced the count from one to zero. Tests cover malformed or ambiguous IDs, altered settings and a concurrent check with a staging directory still present.

## December 22 retained clinic relays

The [Mac supervisor and clinic](pilot/EMPLOYEES.md#connect-a-second-clinical-desktop) can load a registration for each clinical VM. With multiple clinical desktops the shared sign-in endpoint cannot serve the guest API. The manager checks the saved employee and credential binding independently of the current Google decision for startup cleanup. A suspension still denies new sign-ins and active access. The operator command accepts clinical additions and named applications in the same reviewed change.

- All 407 Python tests passed, including a mixed roster plan, load and release, refusal on a changed clinician group and credential checks during suspension.
- The [retained service drill](sso/module-tests/README.md#rehearse-the-retained-clinic-with-two-registrations) passed twice. Each run used a disposable MariaDB database, stock OpenEMR and our SSO module, checked both staff registrations, one-use confirmation and crossed-registration refusal, then started and shut down the service twice. The paired test uses inert Google settings and substitutes manager identity replies.
- In the [two-guest exercise](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) the isolated HTTPS searches took 393.3 and 341.0 ms. Both receipts arrived in 2,283.8 ms including guest-agent work. The operator suspension reached the broker checks in 1,301.5 ms. The first API retry was refused and cleanup took 3.578 seconds. The other employee could still search. Crossed tokens and the old grant after reapproval failed. These are observations from one run with synthetic Google, membership and lease decisions. They do not measure Flutter login time.
- Verified the unprivileged namespace relays on Proxmox. A separate check of the manager helper accepted two owned listening sockets, refused an extra socket and refused the stale set after shutdown. Directory mode was `2710` and socket mode `0620`. All 19 Proxmox entries were stopped afterward. No temporary relay directory remained.
- Updated the idle manager tools and Mac agents with local rollback copies. Verified the installed controller routes, five signed-out checks, TLS pin and single-assignment preflight. The pinned Caddy image accepted the generated two-desktop configuration in isolation. The installed pilot retained one approved, eligible employee with no maintenance hold. No live controller route or roster was switched.

The open trial is a coordinated release with a second enrolled clinician. Check the running primary bridge and every private TLS upstream through the release command, then use two independent Google MFA sessions in Flutter. Exercise removal during use and verify the remaining employee. A Mac reboot is still deferred.

## December 22 roster activation and recovery

The [operator command](pilot/EMPLOYEES.md#load-verify-and-release-an-application-assignment) separates loading files from reopening access. The broker, clinic, direct manager start and scheduled warm-ups check a persistent maintenance marker. Recovery preserves previous file contents and existing account suspensions. The tests cover both clinical and application records in the transaction. At this earlier checkpoint the command permitted additions of named applications to the primary clinical assignment. The subsequent relay work above adds the second clinical path.

All 404 Python tests passed. Coverage includes a changed OpenEMR group, missing Google two-step enforcement, local suspension, missing VM power permission, a running or replaced clone, a changed credential, extra assignment files, warm priority, a failed reload and recovery from a partial write. The partial-write test reconstructs the transaction from the saved files. It does not simulate a power loss on the host.

Ran the [Linux drill](sso/module-tests/README.md#rehearse-a-roster-change-on-linux) on the Proxmox manager in both VM orders. Eight transient systemd invocations per run each loaded their own test credentials and wrote the expected broker receipt. The initial response redirected to one desktop. The maintenance check blocked access after a new broker loaded, including during an injected failure. Rollback matched the original files byte for byte. The original redirect returned after verification. A fresh review and release produced two application links. The retained broker kept its invocation ID during each drill. The final reversed run also used the updated temporary file location outside the assignment directory.

The [clinic pair](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) now loads separate broker and Directory files and requires the original and staged fingerprints to match the review. The first run stopped on the Mac system Python 3.9 import. Switched to the documented offline Python 3.13 environment. The next run caught macOS temporary directories inheriting the wheel group. The test now assigns its private data to the test user's group. Production ownership checks are unchanged. Chrome then completed staging, missing-user and mismatch checks, concurrent searches and suspension on the empty local clinic. Both local receipts arrived after 309.2 ms.

Repeated through the private HTTPS edge on stopped-then-started lab guests 113 and 114. Guest searches took 401.6 and 404.3 ms. Both receipts arrived after 2,073.5 ms including guest-agent overhead. A Chrome suspension through broker denial took 1,323.8 ms, with cleanup observed after 3.528 seconds. The remaining employee searched successfully during the withdrawal. A prior token remained invalid after reapproval. The final grant and refresh records were revoked, the lab proxy, relays and clinic closed, and both VMs were retained stopped. These are API measurements with synthetic Google, NetBird membership and lease responses. The desktop employee browser login and Flutter path were outside this test.

Updated the idle manager tools, Mac agents and operator launchers with backups. The installed readiness check passed against the one approved employee, actual controller owner report, Directory, proxy decision, TLS, signed-out routes, broker credentials and stopped clone with power permissions. Chrome exercised the status page and admin review at five widths. The paused message used a local page fixture. The live roster, Google settings and controller routes stayed unchanged. No real additional user was enrolled or released.

## December 22 staged onboarding and clinic routing

The [operator procedure](pilot/EMPLOYEES.md#stage-additions-from-the-operator-screen) now carries a saved plan into a private revision on the manager. The operator supplies only new enrollment records and picks staff and warm preferences. Existing records stay on the manager. Unit tests used a primary clinician and a second clinician with two applications. They checked exact existing assets, credential isolation, the proposed profile on a custom HTTPS port, unchanged warm priority and denial of the new records under the old profile. Stale or repeated reviews, crossed registrations, a changed VM or tunnel, missing Google two-step checks and suspension during the build all failed closed. All 395 Python tests passed.

The [clinic pair](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) started with one assignment, staged one more from the real synthetic OpenEMR registration and verified no change to the old roster. The disposable lab then used the staged roster for both providers. Directory and commissioning responses were fixtures. Chrome drove the selection and confirmation at five viewport widths. It also tested suspension and removal. This covers the operator flow and clinic API, excluding live employee Google sign-ins, VM enrollment, policy changes on the retained controller and production activation.

The first harness attempt omitted the SSH JSON round trip and passed a tuple where the profile parser requires an array. The harness now serializes both directions. The direct run passed. Chrome then caught a save confirmation rendering error. Moved the display values to the save handler and verified the corrected flow through an isolated Caddy instance on the private controller. Neither run used a real Google account.

The first two-VM acceptance run stopped on the clinic identity check before either guest received a bearer. The combined supervisor change had made every private listener return the same site fingerprint. The combined listener now returns the site fingerprint and private API listeners return their individual desktop fingerprints. The shared sign-in socket refuses this check. The unit test exercises all three paths. Every paired run now verifies distinct replies on both private sockets even when no VMs are present.

Repeated the [VM procedure](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) in both orders with the same two retained clinic guests. The independent guest-agent checks verified the selected machines and profiles before passing any synthetic bearer. Each VM used a separate namespace and verified HTTPS connection. The reversed run also exercised both operator messages for missing Google two-step enrollment and enforcement before the eligible fixture staged successfully.

| First and second VM | Guest HTTPS search times | Both search receipts | Operator start to broker denial | Cleanup observed |
| --- | --- | ---: | ---: | ---: |
| 113, 114 | 390.9 and 386.0 ms | 2,211.2 ms | 1,407.4 ms | 3.566 s |
| 114, 113 | 364.4 and 389.9 ms | 2,183.4 ms | 1,319.2 ms | 3.474 s |

The two-receipt interval includes SSH and guest-agent handling. Both suspension intervals start before Chrome opens the operator flow. Neither measures an employee's login time. Crossed credentials failed. The second provider finished a search while the first lost access. The first response was discarded and the original token remained invalid after reapproval. Chrome staged removal and the new disposable roster denied the removed provider even with a stale broker mapping. Disabling the other provider revoked the remaining tokens. No persistent consent remained. Both runs closed the relays, proxy, temporary clinic and guest networks and retained both VMs stopped.

Updated the idle retained manager, Mac clinic and operator launchers with backups. Checks passed for the five signed-out routes, TLS pins, installed peer, group membership and single-employee rehearsal. Chrome verified the installed review flow at five widths, including the saved proposal, reload privacy and redacted audit. The review launcher retained one assigned desktop and a lab-only VM. The pilot had one approved employee, one active route, no holds and all 19 Proxmox entries stopped. No live roster or Google policy changes were made.

## December 22 offline kernel rehearsal

The [Arm64 kernel drill](proxmox/IMAGE-UPDATE.md#rehearse-a-kernel-update) used the existing combined template 110, checked against its recorded SHA-256. The retained recovery guest 111 booted with no network, reported 530 packages, a clean package audit and the old cloud kernel, then shut down. Its inventory matched the new clone 116 before installation. These numbers refer to this run only.

Verified the Debian security release signatures, validity window and SHA-256 of the Arm64 index. Both reviewed archive digests matched the signed metadata. The first preflight on the clone stopped before boot when Proxmox represented the memory setting as a string. After accepting the same exact numerical value in either representation, revalidated the same clone and resumed the steps on the manager. No second clone was allocated.

The offline APT simulation selected only the new cloud kernel and its metapackage. Installation retained the old kernel and initramfs and both GRUB entries. After a clean shutdown and boot, the VM reported the expected new kernel source revision, no pending reboot, the same Chromium and no other binary package changes. The test VM shut down and the template checksum still matched. The physical Mac and manager stayed up.

Both scans used Debian tracker data dated December 22 at 07:10:26 UTC and CISA KEV catalog 2026.12.18.

| Observation | Before | After |
| --- | ---: | ---: |
| Booted kernel source revision | 6.12.111-1 | 6.12.122-1 |
| Source matches for the booted kernel | 4,092 | 403 |
| Booted kernel matches with a listed fix | 3,689 | 0 |
| Booted kernel KEV matches | 0 | 0 |
| Installed source matches with a listed fix | 3,798 | 3,798 |
| Installed KEV matches | 1 | 1 |

The installed total includes the original kernel retained for recovery. The running-kernel count identifies only the booted source version at collection time. These are source matches and require applicability review. The operator monitor now reports both views. The real Mac status page passed the five-width Chrome test, including the partial coverage display.

### Paired Flutter starts after updating the kernel

Ran the [networkless provider exercise](tests/OFFLINE-PAIR.md#run-the-current-provider) twice in parallel with an independent restart per VM between rounds. Verified both booted releases and inventories, identical Chromium 156.0.8078.159-1~deb13u1 and the same Build Customizer release at `/staff/`. Both guests had one virtual CPU. The updated guest had 1,280 MiB and the recovery guest had 1,152 MiB. This tests compatibility. The different memory allocations and small sample preclude attributing any timing difference to the kernel.

| Start | Guest | Flutter first frame | Synthetic staff saved | Service start to probe |
| --- | --- | ---: | ---: | ---: |
| First simultaneous | Updated | 62.068 s | 63.007 s | 69.423 s |
| First simultaneous | Recovery | 62.381 s | 62.893 s | 72.360 s |
| Independent restart | Updated | 8.866 s | 9.613 s | 19.588 s |
| Independent restart | Recovery | 8.401 s | 11.778 s | 14.891 s |
| Second simultaneous | Updated | 4.195 s | 6.730 s | 9.565 s |
| Second simultaneous | Recovery | 9.750 s | 10.142 s | 13.922 s |

All six starts showed clean browser state. Restarting either kiosk preserved the other session. The final checks found no remaining profile, grant, listener or runtime override. The slow first start remains unexplained. These measurements exclude VM boot and use synthetic local staff identities. Live Google sign-in, MFA and time to a usable clinic require a separate test.

Both test VMs shut down and were retained. The updated clone occupied 260 MiB of its own image directory, excluding the shared base and ISO. Rechecked the source checksum and exact package changes. All 19 Proxmox entries were stopped. The pilot passed its health, signed-out route and TLS checks with one eligible employee, no maintenance holds and a current cached inventory. The full Python suite passed 387 tests.

Only the isolated clone received an update. The enrolled image and source template remain at the previous kernel. No GRUB fallback boot, promotion or automated rollout was performed.

## December 22 desktop package monitoring

The [pilot monitor](pilot/SETUP.md#schedule-advisory-checks) now checks every configured assignment. It records the reviewed inventory fingerprint per asset and marks the run incomplete if a desktop lacks both an inventory and a validated cache. The operator page shows counts, age and live versus cached coverage. Use the [browser procedure](MAINTENANCE.md#rehearse-a-browser-update-on-the-retained-pilot) for a reviewed Chromium transaction.

The paired application exercise ran on retained lab VMs 102 and 115. The verified Flutter provider at the Customizer path `/staff/` produced a first frame in 1,808 ms and saved its synthetic staff session at 2,031 ms. The application dashboard rendered and passed viewer and capture checks in 6.43 seconds including probes. While it was active, a read-only query through the guest agent verified its narrow profile, UUID, host and assignment and returned 530 packages from 365 source/version pairs. Logout, a fresh grant, withdrawal and profile cleanup passed. The Flutter grant and invocation survived. Both lab VMs shut down. This used the isolated test tunnel and synthetic authorization.

On the commissioned single guest, the installed timers passed and the new live scan covered 531 packages and 365 source/version pairs. The targeted and aggregate reports agreed. An unconfigured desktop label was refused. A [reverse Chromium plan](#december-21-browser-update-and-rollback) verified the original reviewed manifest, version .159 and the .149 rollback set. It simulated the transaction and left .159 installed. The VM was stopped and all holds cleared. No desktop was enrolled or reassigned.

The source scan counted 3,798 matches with listed fixes, including 3,689 for Linux. The single known-exploited catalog match was [CVE-2026-123158](https://security-tracker.debian.org/tracker/CVE-2026-123158). Debian's notes exclude its own OpenSSH binaries. The guest inventory showed Debian OpenSSH server, libc6 and PAM. The source alert remains visible. The report still needs operator review, especially the kernel and base system. This image has no approved release label.

All 380 Python tests passed. The tests simulate two assignments with a shared owner, mixed live and cached inventories, incomplete and stale scan receipts, a changed assignment while on hold, a pre-existing hold and single-target transfers. The Mac snapshot passed the Chrome check at five widths including simulated mixed coverage. Verification with two commissioned machines remains outstanding.

## December 22 mixed application supervisor

The [retained Mac upgrade](pilot/EMPLOYEES.md#refresh-the-retained-mac-agents) refreshed the installed supervisor and clinic code on the existing single desktop. The older fixture stores its client ID in the saved desktop registration. The clinic verified the settings and callback and used the matching registered client without rewriting the fixture. The first sample caught the clinic starting. The next passed. The repeat preview reported no changes.

The secondary bridge and relay passed inspection. Installed route verification passed the five signed-out probes, TLS pin, peer membership and directory checks. The health report and all five launcher route checks passed. The live installation retained one approved assignment, zero running desktops and no outstanding access tokens, refresh tokens or saved approvals. The operator console showed the second VM as lab only.

All 372 Python tests passed, including mixed application checks, rejection of a health report for another deployment and a simulated failed verification that restored the previous files. No live rollback or reboot was performed. Multi-application checks used test assignments. Live multi-application commissioning still needs a separate image, peer and route.

The paired replay used an isolated OpenEMR clinic, two synthetic clinicians, simulated Directory and guest decisions and the real Chrome operator interface. Missing Google two-step eligibility was rejected. Both clinicians searched independently. The first API retry after suspension was denied, the second clinician continued working and final cleanup left no reusable grants. The 9.97 seconds observed from the start of the operator exercise through cleanup included browser confirmation and cancellation checks. It does not measure revocation delay alone. Two live Google MFA logins remain untested.

## December 22 persistent secondary network

Installed [the manager bridge and relay](pilot/EMPLOYEES.md#keep-a-secondary-network-across-boots) for the retained unassigned application guest. The pin was derived from the private receipt and the current deployment. Service verification, full network teardown and recreation, disabling and reinstallation all passed while the VM was stopped. After a controlled exit of the lab relay child, systemd restarted the service and restored the exact listener set without replacing the bridge. The manager and Mac have not been rebooted in this exercise.

The application ran alone, then beside the retained networkless Flutter VM. The guest verified the pinned controller certificate. There was no default route, and connections to the clinic, Proxmox API and broker ports on the gateway were refused. The test used temporary WireGuard peers and synthetic access decisions. Both launches refused the wrong account and duplicate starts. The real NetBird route and Google chooser remain unverified for two applications.

| Observation | Application alone | With Flutter running |
| --- | ---: | ---: |
| Application request to verified Chromium dashboard, including probes | 5.66 s | 5.60 s |
| Application withdrawal to observed profile cleanup | 3.65 s | 1.76 s |
| Flutter first frame from the web probe | — | 1,763 ms |
| Synthetic staff session saved | — | 2,001 ms |
| Flutter kiosk memory | — | 644 MiB |

The concurrent run reused the verified Build Customizer provider at `/staff/`. These observations exclude VM boot, the offline guest's network setup wait and external login. The provider grant and service invocation matched before and after the application session. The test removed the temporary interface and both VMs shut down. The manager retained the private bridge and its controller relay, with all 18 VMs stopped. The Python suite passed 367 tests. The operator's live assignment did not change.

## December 22 employee access controls

Ran the [disposable pair with Chrome](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) against two active provider registrations. Chrome exercised the local HTTP console, including cancellation, a mismatched address, a fresh confirmation, five viewport widths and readback. The test used synthetic Google decisions, a local copy of the manager records and the actual suspension and roster writers. OpenEMR and MariaDB processed the searches and token revocation.

The first provider lost guest, bookmark and handoff access with a valid lease. The first API retry failed, both token types were revoked and the previously issued token failed. The second provider's search succeeded. Cleanup was observed 1.49 seconds after starting the automated Chrome review, including browser launch and cancellation. This is a single lab observation. It does not measure the delay from a live operator click to revocation.

Staging left the active records unchanged. The harness then switched the disposable roster, verified all four record sets and checked the previous broker state still denied the removed employee. The separate three-grant test checked two desktops for one person, a second person, changed account references, and a failed Directory check for the remaining employee. All 364 Python tests passed.

Installed both [operator launchers](pilot/EMPLOYEES.md#suspend-access-and-stage-removal) and updated the manager's roster helper after an idle rehearsal. Installed route, TLS and Directory checks passed. The retained manager still had one approved and eligible employee, zero suspensions and no running desktops. The retained pilot was not used for a suspension or removal.

## December 22 staff assignment review

- **Retained pilot.** Installed [Workspace Administration.command](pilot/EMPLOYEES.md#review-assignments-on-the-mac) on the operator Mac. The SSO module found one eligible linked clinician. The manager returned one assigned desktop and one unassigned lab VM. Chrome exercised the private console at 320, 390, 768, 1024 and 1440 pixels. Selection, reset, save, refresh, revalidation against the real Google Directory, private file permissions, redacted audit events and loss of access on page reload passed. The test stored its proposal in a temporary directory. It did not activate the assignment.
- **Disposable clinic.** The [pair harness](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) used two synthetic providers with separate OpenEMR registrations. The directory read real ACL memberships. Administrator-only, mixed-group and inactive cases could not obtain a clinical assignment. The plan matched the two employees to their distinct machines and rejected wrong identities and warm choices. Both concurrent searches returned successfully. The slower took 295 ms in this run. This measures the synthetic search requests only. Revocation and cross-account denials passed.
- **Google checks.** The simulated Directory let us exercise missing enrollment, missing enforcement, account changes and suspension without creating Google users. These are independent of the real single-account check. A second interactive Google login and live multi-user enrollment remain open.
- **Regression checks.** All 361 Python tests passed. Checked PHP syntax and the Chrome driver. The installed reader check detected an older deployment parser. Confirmed only that file differed, rehearsed the update, then ran `pilot/install-employees` with all VMs stopped. The installed controller and manager passed `pilot/check-employee-routes --installed`, including all five signed-out endpoints, certificate pinning, Google group ownership and the isolated two-desktop Caddy check. Workspace health passed with one eligible employee and no running desktop. No live staff, group or route changes were made.

## December 22 secondary application VM

Kept the primary OpenEMR assignment unchanged. Used a read-only snapshot of aggregate workspace health as a representative second application. The [repeatable lab procedure](pilot/EMPLOYEES.md#test-the-secondary-vm) stores the selected label, address, group, VM identity and site fingerprint privately on the manager. The linked clone occupied about 24 MiB under its own image directory after testing, excluding the shared template. Both desktops were allocated two virtual CPUs and 1,152 MiB each.

The [chooser test](#december-22-application-chooser) passed again after sharing the guest network code. The two separate exercises below used the actual provider web build and the actual application launcher. They used synthetic identities and access decisions. The provider ran with no NIC. The other guest used its own bridge, a temporary WireGuard tunnel, TLS and a private test broker. These results do not establish single sign-on to both applications or simultaneous use through a live NetBird proxy.

| Observation | First concurrent run | Repeat |
| --- | ---: | ---: |
| Flutter CanvasKit first frame | 1,866 ms | 1,629 ms |
| Synthetic staff session saved | 1,988 ms | 1,854 ms |
| Flutter service start to probe | 3,954 ms | 3,857 ms |
| Provider kiosk memory | 645 MiB | 641 MiB |
| Application launch to verified dashboard | 6.41 s | 6.39 s |
| Application withdrawal to observed cleanup | 1.60 s | 2.80 s |

The application measurement starts at `/begin` on an already booted guest. It includes TLS viewer retrieval, a Chromium window check after the dashboard rendered, verification of Selkies settings and a query of the other VM. Withdrawal timing starts when the local test policy changes. Neither timing includes Google, Directory or NetBird propagation. These are observations on the Mac lab. They exclude boot, a remote viewer's first decoded frame and a real employee sign-in.

- The secondary guest verified the controller certificate, had no default route and could not connect to the clinic, Proxmox or broker ports on the private gateway. No clinical handoff was issued. The viewer had camera, microphone, clipboard, file transfers and sharing disabled in its process arguments. Interactive attempts at those actions remain separate tests.
- The wrong user and duplicate launch were refused. Logout invalidated the original session. Reopening issued a distinct grant. After withdrawal both status and launch returned 403. The browser processes, transient profile, viewer tokens and listeners were gone. Flutter retained the same service invocation and viewer token digest at both checks in each run. No individual Chromium PID comparison was made.
- Early trials exposed a non-executable temporary mount, configuration quoting and an archive owner inherited from the Mac. The runner now uses a dedicated executable tools mount in guest memory, verifies the exact cached archive against the selected release and keeps temporary service configuration separate. After restricting the test broker to an unprivileged process inside a directory of synthetic fixtures, the application-only test passed again in 4.64 s with cleanup observed in 1.70 s.
- The manager retained all 18 VMs stopped, with the test bridge, namespace and relays removed. The site reader and status page were updated with backups. The status page now counts assignments, since one person can have several. The Chrome checks covered five widths. The Python suite passed 355 tests. The secondary full-clone API path was tested against a mock. Actual provisioning here used a Proxmox linked clone.

The live broker retained one eligible assignment. The saved NetBird administrative credential returned HTTP 401 on the groups API. The installed reader uses a separate path. Follow the [local NetBird recovery procedure](netbird/README.md#bring-up-an-empty-lab) before commissioning a real second peer. Keep the application unpublished until its image, persistent network, access group, route, application authentication and Google session have been reviewed and tested.

## December 22 application chooser

Installed the updated NetBird reader and broker on the idle pilot with `python3 -B pilot/install-employees`. Left the one live assignment, guest image, network rules, OAuth clients and group memberships unchanged. The installed route check, fresh Directory rehearsal, 19 health checks and five signed-out routes passed. The broker had one eligible assignment and no maintenance holds. All 17 VMs were stopped after the exercise.

Used the installed broker with a temporary roster for one synthetic Google account. The Directory and NetBird membership results were fixtures. The two Proxmox clones, VM inventory, guest-agent identity and power operations were real. Both orders passed. Viewing the list started neither VM. Selecting a tile started only its assigned VM even when the request named a different VM number. Readiness reused that running guest. Each guest was shut down before the other started. Withdrawing one membership denied its route and left direct entry to the other. Local suspension blocked both. The application grant had no OpenEMR client or sign-in route.

To repeat, use the [retained pair and shell function](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) with the updated broker installed, both clones stopped, warm-up paused and the manager idle. Set `A` and `B` to the two recorded **isolated** VM numbers. Work from the kiosk checkout.

```sh
clinic_guests catalog "$A" "$B"
clinic_guests catalog "$B" "$A"
python3 -B pilot/check-employee-routes --installed
python3 -B pilot/workspace.py rehearse-employees
python3 -B pilot/workspace.py check
python3 -B pilot/workspace.py employees
python3 -B pilot/workspace.py routes
```

The Python suite passed 347 tests, including simultaneous requests with a test provider, changed membership during wake, mismatched profiles, refusal to install a named app over clinical files, and retirement of every grant for one account. To repeat with Python 3.13 and the kiosk dependencies (`cryptography`, `boto3`, `google-auth`, `requests`, `pyjwt`), set `PYTHON_BIN` to that interpreter. For the browser tests make `puppeteer-core` available to Node and set `CHROME_BIN` to Chrome. Set `LAUNCHER_SCREENSHOTS` to a private directory to retain chooser previews.

```sh
"$PYTHON_BIN" -B -m unittest discover -s tests
node tests/application-chooser.cjs
node tests/launcher-sessions.cjs
```

Chrome rendered the broker's responses at 320, 390 and 1024 pixels. Keyboard selection, the clinical page, the second application launch and the logout screen passed with local guest and viewer responses. The existing launcher scenarios also passed. This does not exercise phone hardware, the installation on a new guest, two simultaneous real sessions, an additional enrolled route or Google authentication for the second application. Follow the [commissioning checklist](pilot/EMPLOYEES.md#configure-a-second-application) before rollout.

## December 22 retained reader under load

After another missed observation while a database dump was running, enabled [the reusable NetBird reader](pilot/SETUP.md#reuse-a-private-reader-between-checks) on the controller. Both login timing and route checks worked as UID 65534. The single idle process used 788 KiB in one Docker sample. The retained reader avoids a new container and filesystem mount on each supervisor tick. It still checks the pinned container configuration, launches a new Python interpreter and reads current group and route records each time.

Compared four interleaved rounds of retained, temporary, retained queries on the controller while the dump was running. All 12 returned a distinct nonce and populated memberships. Median elapsed time was **0.234 s** for eight retained reads including Docker inspection and **1.376 s** for four temporary reads. These timings exclude SSH, the manager, login and desktop startup. The short sample does not establish a long-term failure rate.

Removed ten never-started temporary readers left by earlier Docker timeouts, matching the exact image, arguments and read-only mounts. No volumes were removed. At least five consecutive supervisor samples verified the route after activation. The installed reader and membership check, live employee rehearsal, all 19 health checks and five signed-out routes passed. The local suite passed 337 tests including refusal of a mismatched container and failed queries. Host reboot and a full employee session remain separate checks.

## December 22 NetBird desktop membership

Verified the pinned NetBird controller's Google connector and user mapping through its existing read-only SQLite helper. The bootstrap API credential returned HTTP 401. No credential renewal, new enrollment or change to group membership was needed. The staged reader and manager matched one assigned desktop against its peer, Google Directory account, clinic registration and loaded broker credentials. Clearing its membership in a private copy of the report denied the route. The live records stayed unchanged.

The 335-test suite includes a disposable controller with two routes, independent removal, one account in two groups, blocked and ambiguous membership, and invalid or swapped subjects. It also checks loss of membership during a handoff and during verification of an active guest lease. One user launching two applications through the bookmark remains untested and requires broker changes.

Ran [the coordinated update](pilot/EMPLOYEES.md#install-or-update) on the stopped pilot. Verified the installed reader, loaded broker receipt, five signed-out routes and isolated Caddy checks. The first supervisor refreshes coincided with a database dump on the controller. Three samples lost approval when Docker exceeded the existing 10-second helper timeout. A minimal Docker run printed its result after 2.31 seconds and finished removal after 8.10 seconds. The previous reader also left unstarted containers from earlier runs. No stale approval was extended. Automatic refresh recovered without intervention and passed at least five consecutive times. All 19 health checks passed, the live Directory rehearsal found one approved and eligible VM, and all 17 VMs remained stopped. No live Google sign-in or reboot was performed during this check.

## December 21 desktop assignment and clinic routing

The first [paired replay](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) failed before authorization. Its partial deployment fixture lacked the manager's new desktop lookup. Inspection also found that using an individual profile for the manager SSH call would send the wrong site fingerprint and look for the wrong pinned key on a second desktop. The paired clinic now uses the deployment reader's profile selection, validates the client and callback, and sends the desktop fingerprint separately. Unit tests check both SSH arguments and rejection of missing and crossed desktop identities. The single-desktop request format is unchanged.

With `DOD_PAIR_ROUNDS=2`, the private controller test passed in 334.5 and 328.6 ms for two searches through both response receipts. The [Proxmox exercise](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) reversed the clinic list relative to the VM inventory. Each guest independently matched the clinic fingerprint over TLS before sending a bearer. The two paired rounds took 2172.1 and 2011.5 ms including guest-agent control. The first guest measured 370.2 and 398.2 ms for HTTPS and the second measured 381.2 and 394.1 ms. These are empty search times on synthetic data. They exclude Flutter startup and employee authentication.

Crossed tokens failed. A completed result held during withdrawal was discarded while the second employee finished a search. Local suspension denied the broker checks in 5.9 ms. The first API retry failed and cleanup was observed after 2.028 s. Removal left the other account working. Access and refresh records were revoked on exit. Both isolated VMs stopped and were retained, with temporary links, namespaces, sockets and controller process removed. The staged manager rehearsal matched one live assignment. All 19 health and five signed-out route checks passed.

Repeated the test with the VM IDs swapped, which assigned each synthetic clinician to the other test machine. Both profile checks passed again. The paired rounds took 2221.1 and 2216.8 ms. Guest HTTPS times ranged from 380.0 to 426.9 ms. Local suspension denied broker access in 4.7 ms and cleanup was observed after 2.004 s. Search, withdrawal and removal again left the other employee working. The local socket replay and 330 unit tests passed.

The deployed pilot still serves one employee. Google responses, Directory changes, the manager clinic call and desktop lease events are supplied in the lab. Live Flutter sessions, enrolled NetBird paths and a second live Google account remain separate acceptance checks.

## December 21 NetBird route rehearsal

Ran the [read-only route rehearsal](pilot/EMPLOYEES.md#check-netbird-routes-before-a-cutover) against the retained pilot. The candidate service and target checks used the controller's existing NetBird database in a read-only, networkless reader container. The active guest's NetBird address matched the manager assignment. The generated employee routes and proxy pin matched the deployed files byte for byte. The five signed-out checks passed. The controller, DNS, live proxy and edge configuration were unchanged. The manager gained a read-only peer comparison command.

The installed Caddy image also validated a separate configuration for two synthetic desktops, using one temporary certificate and no network, DNS credential or published port. The first rehearsal exposed a source-file permission mismatch in the temporary reader, then a missing Caddy executable capability and a DNS plugin check for the placeholder length. The harness now exposes only the reader source file to that container, uses the same bind capability as the current edge and passes a dummy value for offline validation. An older controller profile reader also lacked the multi-desktop method. The certificate check works with that original single profile and reported 28 days remaining on the controller certificate, expiring January 19, 2027 UTC.

The 327 local tests included two distinct NetBird peers and user groups, nine signed-out probe destinations, missing routes, swapped targets and tunnel addresses, duplicate peers and blocked accounts. The two-desktop authorization and route tests used fixtures. The deployed controller still has one employee desktop. A live two-user test, DNS issuance for additional hosts and certificate rotation remain open.

## December 21 commissioned profile checks

Rehearsed the [manager update](pilot/EMPLOYEES.md#install-or-update) from a temporary directory against the one live assignment and fresh Google Directory data. Profile identity, broker receipt, assigned VM, clinic credentials, policy and reviewed list matched. The installed manager had an older single-entry clinician lookup. Installed the updated tools with the employee VM stopped. Matched all six installed module digests to the checkout and repeated the live roster rehearsal. No running service was restarted. A proxy observation was missing before installation and recovered before the update. The five signed-out routes continued to redirect during that interval. The cause is unresolved.

Ran the [one-slot check](pilot/SETUP.md#test-two-assignments-with-one-warm-slot) in reverse VM order with an actual two-desktop profile in the test process. It used the installed manager node and HTTPS port, placeholder domains and synthetic registration, Directory and proxy data. Both distinct client matches passed. The VMs booted in 23.50 and 23.49 seconds and the process reuse checks took 1.24 and 1.23 seconds. The first suspension deferred the second until shutdown. Both VMs were retained and stopped. Temporary networks and the test roster were gone. The live employee stayed eligible, with 19 green health checks and five successful route checks. Available memory changed from 3165 to 3266 MiB in four seconds, enough to change a deferral into an allowed start.

The 323 local tests included wrong VM, client, host and node rejection, guest profile isolation and compatibility with the original fingerprint. This test did not activate a second employee, NetBird peer, DNS record or live clinic client.

## December 21 two assignments and one warm slot

Ran the [one-slot drill](pilot/SETUP.md#test-two-assignments-with-one-warm-slot) on the two retained clinic clones. The installed roster builder matched synthetic staff registrations to a reversed inventory. The installed scheduling code used real Proxmox state, two vCPUs and 1152 MiB per guest, the manager's 1024 MiB reserve and a one-guest cap scoped to the test process. No employee VM, live broker configuration or network enrollment changed.

| Trial | Eligible selection | Guest boot (s) | Reuse check (s) |
| --- | --- | ---: | ---: |
| Original order | First in list | 24.48 | 1.33 |
| Original order after suspension and shutdown | Second in list | 23.71 | 1.33 |
| Reversed order | First in list | 23.76 | 1.21 |
| Reversed order after suspension and shutdown | Second in list | 23.66 | 1.27 |

Each boot interval starts after the initial capacity calculation. It includes a second capacity check, private bridge setup, cloud-init, guest agent and identity checks. The reuse check requires the same running QEMU process. These are guest checks only. They exclude live Google, the NetBird tunnel, the employee bookmark, Flutter and search.

While the suspended guest was still running, the scheduler reported one blocked, one deferred and zero ready. After shutdown it admitted the remaining employee's own guest. The test checks that the expected VM is the only one running and gracefully shuts it down on exit.

Reversing the arguments reversed the actual boot order. Both guests were retained and stopped. The temporary roster, test links and network namespaces were gone. All 19 health checks and five signed-out routes passed. The one live employee remained approved and the timer stayed inactive. Immediately after the second trial the live audit deferred the 2048 MiB guest at 3185 MiB available. Three seconds later it allowed a start at 3254 MiB. This manager is close to the 3200 MiB threshold even at idle. Allow extra headroom before scheduling unattended starts.

The installed worker now stops the batch on a changed selection file and checks for lost connectivity before reporting a multi-guest batch ready. The live dry run first deferred at 3197 MiB, then allowed one start at 3290 MiB. Neither plan started a guest. The local suite passed 320 tests, including a selection change mid-batch and a guest disconnect while another boots.

## December 21 warm-up capacity

Updated the installed [pre-shift job](pilot/SETUP.md#warm-up-capacity) and employee audit on the retained Proxmox manager. The single commissioned guest has two vCPUs and 2048 MiB of RAM. The four-CPU manager reported 5041144 KiB total memory, about 3.3 GiB available at idle and no swap. With the initial 1024 MiB manager reserve and 128 MiB allowance per guest, a new start requires 3200 MiB available. These are configurable planning assumptions. This pilot has room to pre-start one assigned desktop on the observed idle node.

| Live check | Available MiB | Outcome |
| --- | ---: | --- |
| Initial plan | 3351 | One planned, all guests off |
| Both isolated guests up | 2334 | One deferred in the plan |
| Actual warm-up with both test guests up | 2344 | One deferred, no employee start |
| Test guests shut down | 3267 | One planned |
| Actual warm-up after recovery | 3286 | Assigned tunnel ready after 18.81 s |
| Repeat with the desktop up | 2729 | Same QEMU process, tunnel ready after 0.12 s |

The operator page reported one deferral at 2400 MiB, then a running guest and a connected tunnel during recovery. The idle-checked shutdown returned the desktop to sleep. The audit again allowed one scheduled start. All 19 service checks and five signed-out routes passed during the warm-up. No recurring timer was enabled.

The first automated drill encountered a real deferral at 3185 MiB with all desktops stopped. The next attempt identified the failed systemd state left by that plan. Updated the dry-run harness to accept a prior exited plan, check only fresh journal results and report bounded retries of resource deferrals at idle. A subsequent drill observed 3273 MiB before starting the two isolated guests, 2385 MiB with both running and 3249 MiB after graceful shutdown. The assigned desktop remained off throughout that drill. The two test VMs still have their own private bridges during a run and are retained for reuse.

The local suite passed 317 tests, including pending starts, competing assignments, CPU and RAM limits, a late drop in available memory, denied policy, stale receipts and cleanup after drill failure. The operator page passed the Chrome checks at five widths. The live pilot still has one enrolled employee desktop. The multiple-assignment scheduling checks used fixtures. These measurements do not establish production density or application readiness.

## December 21 parallel clinic searches

The [paired replay](sso/module-tests/README.md#measure-concurrent-sign-in-and-searches) used the retained kit, one temporary empty OpenEMR database, PHP CGI, the workspace SSO module and two synthetic staff accounts. Each search used the fixed empty query. Both grants were active and the audit rows had to identify the correct OpenEMR user for **every** successful measured request.

| Measured interval | Rounds | Median ms | Range ms |
| --- | ---: | ---: | ---: |
| Both receipts, local sockets, original serial listener | 6 | 532.1 | 522.1–560.9 |
| Both receipts, local sockets, independent workers | 6 | 289.1 | 286.7–302.5 |
| Same local test repeated | 6 | 293.3 | 288.9–334.4 |
| Both receipts via the Proxmox test driver | 4 | 2081.8 | 2011.4–2211.7 |
| Same Proxmox test repeated | 4 | 2099.1 | 1990.0–2327.1 |

Local paired completion took about 45% less time across the two trials after giving each private desktop socket its own worker. The shared sign-in listener still handles one request at a time. The two retained guests measured **16 individual HTTPS searches** across eight paired rounds with a median of 373.8 ms and a range of 344.9–395.6 ms. The driver includes starting the remote probes and collecting results. The guest measurements start immediately before the HTTPS request. We did not collect a serial HTTPS baseline.

The local repeat recorded 1405 ms to reach consent, 604 ms to submit, 2 ms to bind the callback and 693 ms to exchange both grants. The repeat through the private edge recorded 1505, 646, 2 and 714 ms respectively. Each value includes both clinicians in that stage. The harness runs the sign-in requests on the Mac and the HTTPS searches in the two VMs. Google, Directory and desktop leases still use fixtures. This small test does not measure the Flutter UI, human prompts, real login time or production capacity.

While the first clinician's successful CGI result was held, the test withdrew that approval, verified immediate broker denial and completed the other clinician's search. Releasing the held result produced a 403 without a Bundle or a success receipt. Reapproval left the previous bearer unusable. The test also checked idle cleanup, suspension, stale broker access after offboarding, local account disablement and removal of both token types. The suite passed 305 tests, including a stalled search, continued checks on the other desktop, callback cookie replacement, worker failure and per-guest timing validation.

Both VM runs closed the temporary proxy, relays, sockets and clinic. The retained test VMs were shut down gracefully. The manager still listed all 17 entries, all stopped, and no leftover test networks. The commissioned pilot stayed on the installed single-desktop release and passed all 19 service checks and five signed-out routes after the tests.

At `5202d1e` the single-clinician `--search-only` replay passed all 13 checks on another temporary database. It exercised both MFA modes, one exchange with five scopes and no refresh token, empty search, refusal of administrative access and denial of the same token after desktop closure. All 24 [Chrome launcher scenarios](tests/launcher-sessions.cjs) passed with fixture responses, including logout, timeout, network loss and call revocation. These checks used neither live Google accounts nor physical media devices.

## December 21 retained disks on external storage

After the operator moved both Lima disk files, verified the links, restored both login agents and confirmed the virtualization process had the external manager disk open. The existing Proxmox inventory showed 17 entries, all stopped. The separate kiosk test instance remained off. The clinic and agent files stayed on the internal drive. The Mac reported 41 GiB free internally and 758 GiB on the external drive. The Proxmox image store had about 13.9 GiB available inside its sparse disk.

After the services converged, all 19 service checks, the five signed-out routes and one eligible assignment passed. The assigned guest's tunnel became ready in 20.1 seconds. The live audit showed one warm desktop. All five routes still required sign-in. Idle shutdown succeeded, the audit returned to zero running and all service checks passed again. This measured a guest wake without Google login or Flutter startup. The Mac reboot drill remains open.

Added a [pre-start disk check and maintenance procedure](pilot/SETUP.md#external-disk-maintenance). The local suite passed 301 tests, including a missing link target, empty file, denied access and subsequent successful retry using a fixture. Reloaded the installed supervisor with the real drive mounted. The service, route, employee and storage checks passed. The Chrome operator page passed at five widths. No live disk disconnection or drive security changes were performed.

## December 21 employee administration

The [Phase 5 tools](pilot/EMPLOYEES.md) built the paired clinic's assignment, Directory access, handoff and warm-up records from the two actual test registrations. The inventory was in reverse order. Both the local pair and the [two-VM HTTPS exercise](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) passed. After independent searches, local suspension blocked the first employee, the old bearer failed and the clinic revoked both token types. The test switched to a new one-person revision while the broker retained its original in-memory mapping. The old employee still failed at the bookmark, handoff, guest and API. The other employee searched again. After the remaining account was disabled both grants were clear. Synthetic Google responses and lease events were used. Neither the live account nor its enrollment was changed.

Installed the read-only employee audit and provisioning commands on the retained manager. Rehearsed rebuilding the existing assignment under `/run` with a new read-only Directory lookup. The generated VM, Google, OpenEMR client and warm-up records matched the installed records. Observed one approved employee, one desktop selected and eligible for warm-up, zero suspensions and no missing approvals. The temporary rehearsal directory was removed.

The first live warm-up took 18.33 s according to the systemd job. A direct check during boot showed one running and zero connected. The next direct check showed one connected. The initial dashboard retained the earlier boot state for over a minute. Changed it to start the employee check alongside every health cycle, preserve the observation time and withhold obsolete counts across VM power changes. No recurring timer was enabled.

The repeat returned from the warm-up command in 17.25 s including SSH. A fresh dashboard snapshot showed one connected 23.20 s after that command. The idle-checked shutdown returned the VM to sleep. The next confirmed page showed zero running and connected after another 18.13 s from shutdown completion. These are polling observations. No browser login or Flutter startup was timed. Chrome passed the operator page checks at five widths with no external requests. The deployed bookmark remained byte-identical. All 19 service checks and five signed-out routes passed. The Mac volume was below the configured 8 GiB reserve, so we reused the existing images.

The local suite passed 300 tests. The manager command tests use fixture VM and Directory responses to exercise staged addition and removal, rejection of a different tunnel, protection against removal or reassignment during onboarding, an invalid source revision and the single remaining employee. The live Google test was a rehearsal of the existing account. No external group, peer or staff registration was created or disabled.

## December 21 two Proxmox guests on one clinic

The [paired VM drill](sso/module-tests/README.md#search-from-two-isolated-proxmox-guests) used two dedicated linked clones, each with two virtual CPUs and 1152 MiB RAM. The two bridges have separate network namespaces and no default route. Each test client verified the HTTPS certificate and its own VM identity. Both rejected browser and token endpoints, unsigned requests and the other clinician's bearer. Two overlapping authorizations produced separate empty search receipts and distinct OpenEMR audit users.

The first setup waited for end-of-input before acknowledging the relay. Switched to one startup record and reserved EOF for shutdown. A later attempt timed out starting the test container. Extended the startup allowance. Checked the protected enrollment markers before dropping privileges, keeping the requests unprivileged. The first successful run observed three local broker denials in 5.4 ms and the refused VM retry and completed cleanup by 2.123 seconds. These times include test transport and observation overhead. The second clinician could still search. Disabling that clinician in the empty clinic revoked the remaining access and refresh credentials. No persistent consent remained.

Both relays, the isolated proxy and the temporary clinic were closed. Gracefully shut down both VMs, verified removal of their network namespaces, bridges and temporary sockets, and kept the clones. All 19 health and five signed-out route checks passed with the commissioned desktop still off. Google responses, Directory changes and guest lease events were fixtures. The Proxmox guests made the HTTPS API requests. The test did not run two live Google logins or two Flutter browsers.

Restarted the same two test guests with the new startup readiness checks. The full replay passed a second time. Local suspension checks again took 5.4 ms. The refused VM retry and cleanup were observed by 2.131 seconds. The local suite passed 289 tests, including rollback after a partial pair startup.

## December 21 paired clinic over HTTPS

Used the [private proxy drill](sso/module-tests/README.md#test-the-private-proxy-with-two-clinicians) on the Mac and Alienware with the running pilot's Caddy 2.11.9 image in a separate, networkless container. The first attempt established all four TLS connections but stopped before consent because the client compared a string with a path. Keeping paths typed until the Unix socket call fixed it. The next complete run passed separate browser and broker routing, two distinct API sockets, overlapping grants, crossed token denials, separate empty search receipts and two distinct OpenEMR audit users.

After local suspension, the harness observed the three broker denials in 1.3 ms and cleanup by 0.146 seconds, including a failed API retry. The other clinician completed another search. After account disablement both grant types were revoked and no persistent consent remained. The disposable module was deactivated. Verified that no test directory remained on the controller and the existing edge stayed running. Google responses and guest state were supplied by the harness. These figures exclude live Google and VM operations.

## December 21 cold Chrome login and live revocation

Started with the retained VM stopped and the search-only clinic empty. All 19 health checks and five signed-out routes passed. Used Chrome Guest and the [fresh login observer](pilot/SETUP.md#time-a-fresh-employee-login) with `--trial cold --watch 480 --search-watch 240 --cleanup-after 120`. The employee bookmark started the VM. Google requested the assigned password and second factor once. Chrome showed startup and connection progress, then one OpenEMR permission review. Remember Me stayed off. No certificate warning appeared. The provider dashboard opened, Patient List accepted keyboard input and showed **No patients found for "labtest"**. There was one new search and no additional privileged request.

| Event | UTC on December 22 |
| --- | --- |
| Assigned NetBird login | 01:25:46 |
| Guest launcher listening, guest clock | 01:26:07.237 |
| Authorization first observed | 01:26:27 |
| Clinic MFA acceptance first observed | 01:26:28 |
| Consent submission first observed | 01:26:35 |
| Grant first observed | 01:26:40 |
| Clinic finished writing the validated empty response | 01:26:56.529 |
| Kiosk still running with the one-time timer | 01:28:41.162 |
| Profile, capture and controller first seen clear | 01:28:42.313 |
| Both unrevoked counts first seen at zero | 01:28:43.178 |

One completed cold trial. The observer measured 54.7 seconds to observed issuance and 70.529 seconds to the response. These include VM startup, permission review and browser interaction. The guest measured 3.746 seconds from handoff availability to the first Flutter claim. The gap between the launcher listening and authorization needs separate instrumentation. Allow for polling and different clocks.

The one-time timer worked after the observer exited with the viewer still connected. Chrome showed **Your session has ended**. The regular session still had over 27 minutes left. Both token rows were still active at the first sample after guest cleanup. The next sample showed both revoked. The idle check passed.

### Reopening and revoking the assigned test desktop

Reopening in the same Chrome Guest window within the five-minute proof window reached a fresh permission review and grant at 01:29:22 without a new Google prompt. Patient List opened with a blank search field. The viewer menus exposed no clipboard, transfer, printing, sharing or command controls. This checks visibility only. Guest restriction checks passed with media inactive.

At 01:31:25 UTC, verified the single live assigned grant and delivered invocation, then used the session drill's guest-local revocation marker. The installed monitor cleared the kiosk, profile, capture and controller in 685 ms, before lease expiry. Both access and refresh rows were confirmed revoked within 2.587 seconds of starting the request. The old invocation was denied after the drill removed its marker and the assignment was available again. Chrome showed **Your session has ended**. This covers local revocation. Directory suspension and direct API use of a revoked token are separate checks.

After the proof window expired, **Open desktop** led to a plain-text request for a fresh Google two-step sign-in. One additional MFA denial was recorded with no new consent, grant or search. Closed the temporary browser window. The guest idle check, health and signed-out routes passed. No persistent approvals, unrevoked rows, logged bodies or credential parameter matches remained.

The [optional revocation drill](pilot/SETUP.md#time-a-fresh-employee-login) now automates the guest check, revocation, database verification and old-session denial after a fresh login and completed search. On the stopped retained VM with no new login it reported an incomplete trial. The VM stayed off, both token counts stayed at zero and health and signed-out routes passed. All 281 tests passed, including mismatched profile, changed grant and search counts, missing search completion and partial token cleanup. The earlier live drill above used the underlying commands separately. Repeat the combined command on the next dedicated login.

### Recovery instructions and follow-up health

After the stale sign-in test, installed a new recovery screen on the retained Mac clinic adapter. It displays the configured workspace bookmark and explains how to start with a fresh private session. The module and stock OpenEMR stayed unchanged. The adapter now also uses the previously tested shared listener code with a single commissioned assignment. The VM was stopped with no grants. Saved and verified the previous scripts and plist privately. Eight offline checks and eleven module rehearsal checks passed. The rehearsal added one authorization request and no grant. The loaded service passed all 19 health checks and all five signed-out routes. The 277-test suite covered the known refusal, cookie expiry, replay and generic errors. The new screen still needs visual confirmation on a fresh browser denial.

The supervisor recorded missing proxy decisions at 01:20:14, 01:32:42 and 01:33:15 UTC. The controller was reachable on a later check. A separate Directory refresh failed at 01:35:49. The gap between successful refreshes was 36.5 seconds. The maintenance preflight stopped while eligibility was unavailable. Both checks recovered without an operator override before installation. These observations do not establish the cause of either failure. Check both sources during further live tests.

Installed [fixed failure categories](pilot/SETUP.md#install-the-directory-reader) on the retained manager after verifying the existing reader code. Preserved the old file privately. Only `access/refresh.py` changed. The Directory check, timer, clinic binding, five signed-out routes and health checks passed with the VM off. All 283 tests passed, including cache withdrawal, error redaction and distinct checks for a stale or unwritable decision. No live fault was induced. The prior failure's cause remains unknown.

## December 21 Chrome on the search-only release

Chrome Guest opened the trusted employee bookmark against a running VM. Google accepted the assigned tester's password and second factor. The workspace opened without a certificate warning or a second password. Stock OpenEMR with the workspace SSO module accepted MFA. One permission page listed Patient Read and Search and the three API flags. Remember Me remained off. The Developmental On Demand provider dashboard appeared, Patient List accepted keyboard input and the screen showed **No patients found for "labtest"**. End session displayed **Your desktop is closed**. The temporary Chrome Guest window was closed.

| Event | UTC on December 22 |
| --- | --- |
| Assigned NetBird login | 01:03:26 |
| Clinic MFA acceptance first observed | 01:03:38 |
| Consent POST first observed | 01:03:57 |
| Grant first observed | 01:04:04 |
| Clinic wrote the validated empty response | 01:09:38 |
| Both token counts confirmed clear | 01:09:54 |

The single ten-minute observer window included the delay before MFA. The browser control connection stalled again before the first keystroke. The desktop remained connected and the search succeeded after control resumed. Keep the warm attempt **incomplete** in the timing series. The grant observation includes time spent reviewing permissions. The late search includes a browser control interruption. Neither is a measure of Flutter startup. The empty clinic recorded one additional assigned search and no additional privileged request. No persistent approvals, unrevoked access or refresh rows, API log bodies or credential parameter matches remained. The refresh row in the database is distinct from a refresh token returned to the app.

The guest also passed a separate idle check after logout. There was no active kiosk, Chromium runtime, capture directory or controller grant.

### Unattended test cleanup

After the Chrome test the [session drill](pilot/SETUP.md#check-session-cleanup) verified the live Selkies restrictions and denied a mismatched session. On a separate empty kiosk the guest scheduled a six-second one-time timer. Cleanup was confirmed 7.7 seconds after starting the timer request, before normal lease expiry. The ended session was denied. A second idle check passed. An [observer trial](pilot/SETUP.md#time-a-fresh-employee-login) with no fresh login and optional cleanup selected reported an incomplete attempt, scheduled no stop and left the guest idle. All five signed-out routes passed. Unit tests covered a delayed login, separate search observation window, stale and missing logins and a replacement kiosk invocation. The [cold Chrome trial](#december-21-cold-chrome-login-and-live-revocation) exercised the timer after Google sign-in.

## December 21 offline image replacement and recovery

Used the [replacement procedure](proxmox/IMAGE-UPDATE.md) and [two-guest harness](tests/OFFLINE-PAIR.md). The retained employee VM stayed off. No Mac restart, user sign-in, change to the provisioning default, NetBird route switch or promotion occurred. These template and guest numbers identify this lab run only. The three hashes below cover the unassigned template root disks in qcow2 format, not VMA archives.

| Template | What changed | SHA-256 |
| --- | --- | --- |
| 9200 | Original retained before and after both builds | `7bf7013df0887d54419cc7bbfff2b3bc15bf99cb8130a3f81f3a7a962c69f5b6` |
| 105 | Chromium 156.0.8078.149 to 156.0.8078.159 | `626d8edbdfd3b42a452ea199d56e48e1b96a1efa43a253f74753b2f8461e8c52` |
| 110 | Same browser update and libbrotli1 from 1.1.0-2+b7 to 1.1.0-2+deb13u1 | `a29c688ce1c60e4eed6030b3f2b6c511a2d275844e761bbed2e10861e5e7461a` |

The first build used the individual steps on helper 104. The automated command refused to boot helper 108 after Proxmox appended the update drive to the boot order. Splitting the boot-order change into a second request fixed that issue. The full command then ran on helper 109 with a new independent copy. Both builds passed read-only rehearsal, local installation, package audit, first-boot hook, disk and original digest checks. All helpers are isolated and stopped. Both templates remain unassigned.

### Inventory results

The first pair, 106 and 107, differed in exactly three Chromium binary packages. The second pair, 111 and 112, also differed in libbrotli1. Both pairs used 530 installed packages, 365 source/version pairs and running kernel source 6.12.111-1. The first manager comparison used Debian tracker data from December 21 at 22:45:11 UTC. The [repeatable scanner](tests/image_inventory.py) used the December 22 00:12:45 UTC refresh for the second pair. Both used CISA KEV catalog 2026.12.18.

| Image | Source/advisory matches | With a listed fix | Chromium matches | KEV sources |
| --- | ---: | ---: | ---: | --- |
| Recovery | 4,984 | 3,825 | 26 | Brotli and OpenSSH |
| Chromium update | 4,958 | 3,799 | 0 | Brotli and OpenSSH |
| Combined update | 4,957 | 3,798 | 0 | OpenSSH |

These are inventory matches. They do not establish applicability or a security clearance. The combined image still has 3,689 Linux matches with a listed fix, 139 unmatched source names and the previously recorded [OpenSSH review](#december-21-advisory-monitoring-and-package-correction). Keep all three images out of employee rollout. Repeat against fresh indexes after a kernel and base-system refresh.

### Recovery browser exercise

The new clone from 105 and recovery clone from 9200 each received a distinct machine ID, SSH host key, local TLS certificate and viewer password. With two virtual CPUs and 1152 MiB each, both failed the first concurrent provider trial. The previous boot's kiosk journal showed two Chromium network service crashes on the candidate, one on recovery and no claim. Both guest agents became unavailable. Their serial consoles still answered and both shut down gracefully. After restart the profiles and token files were gone but the extracted copies remained. The next attempt also lost agent contact during package verification before kiosk start. No launch timing is claimed for either attempt.

After another graceful shutdown, one virtual CPU per guest and unchanged memory, both passed. The harness removed the marked extraction leftovers on idle guests. The new service timer includes browser startup, unlike the earlier navigation-only series. Both browsers used CanvasKit with the same provider release and isolated synthetic identity service.

| Guest | Start | First frame from navigation | Staff ID from navigation | Service to probe |
| --- | --- | ---: | ---: | ---: |
| Chromium update | Concurrent | 3.497 s | 3.695 s | 6.834 s |
| Recovery | Concurrent | 3.297 s | 3.516 s | 6.559 s |
| Chromium update | Independent restart | 1.264 s | 1.563 s | 3.018 s |
| Recovery | Independent restart | 1.267 s | 1.569 s | 3.152 s |

Each neighbouring session kept its grant and systemd invocation through the other guest's restart. Both kiosks cleaned up and both VMs shut down. Boot history, cache warmth and QEMU huge-page coverage also changed. One virtual CPU has not been established as the cause of the difference. The exercise does not measure real Google authentication, remote input or search.

### Combined image browser exercise

Fresh clones 111 and 112 each used one virtual CPU and 1152 MiB. Both passed the inventory, host key, certificate, credential and machine identity checks. The first concurrent launch failed. Each guest's Chromium network service crashed after one HTTP request. Neither made a provider claim. Both guest agents stayed available for cleanup. A single CPU did not prevent the failure.

The next attempt on the same VM boot reached the probe on both desktops and passed both independent restarts. The following paired start failed on the candidate after a single HTTP 200 synthetic claim. Its old probe emitted a generic failure about 110 seconds after the first logged event. The recovery guest reached the probe with a 22.528 s frame and 46.214 s staff write. Neither guest recorded another network-service crash on that attempt. The remaining round did not run. Both cleared their overrides, grants, profiles and listeners.

| Guest | Start | First frame from navigation | Staff ID from navigation | Service to probe |
| --- | --- | ---: | ---: | ---: |
| Combined update | Concurrent retry | 24.917 s | 33.449 s | 37.940 s |
| Recovery | Concurrent retry | 15.184 s | 16.331 s | 19.568 s |
| Combined update | Independent restart | 16.667 s | 19.071 s | 24.640 s |
| Recovery | Independent restart | 5.207 s | 7.398 s | 9.747 s |

The [offline runner](tests/OFFLINE-PAIR.md#interpret-and-close-the-run) now reports browser storage, staff timeout, staff state and renderer errors separately and retains the other guest's timing after a failure. Five isolated Chrome fixtures exercised the success and failure labels. The original generic failure remains unclassified.

After a graceful restart of both test VMs with the same CPU count, memory and installed images, all eight launches passed. Service to probe took 9.088 s on the candidate and 7.923 s on recovery for the initial simultaneous start. The two independent restarts and four subsequent paired launches took 2.988–3.404 s. All used CanvasKit, fresh profiles and one synthetic grant each. Both guests verified the neighbour's session, cleared the profiles, grants, listeners and overrides, and powered down. All three template disks passed a final QCOW2 and SHA-256 check.

The [timing CSV](proxmox/recovery-5ef22a94.csv) includes only rounds that returned complete timing rows from both guests. Keep the failed trials above in the record. The median of the final eight service samples was 3.259 s. Do not combine the three series into a speedup or count these trials toward employee login acceptance.

One follow-up is to measure [QEMU memory mapping](proxmox/startup.md#why-the-host-matters) across multiple boots on an otherwise quiet manager. During the slower combined-image retry, a sample showed 876,544 / 1,241,136 KiB and 1,067,008 / 1,319,580 KiB for anonymous huge pages / resident memory. During the successful boot, the corresponding samples were 1,159,168 / 1,194,736 KiB and 1,157,120 / 1,206,732 KiB. These were neither peak readings nor synchronized with a specific Flutter event. The manager kept its existing page policy throughout. The browser archive cache, boot state and diagnostic code changed across attempts. The cause of the stalls remains open.

On the next boot, recovery started before the candidate. Both passed package, machine and credential checks. The new `--memory` option captured QEMU samples for both guests even though only recovery completed. The recovery browser reached its first frame at 28.285 s, saved its synthetic staff ID at 28.800 s and reached the probe at 44.401 s from service start. The candidate's Chromium network service crashed after one HTTP request. It made no claim and never reached the probe. Both cleared the profile, grant, listeners and override. The operator then used the harness shutdown procedure and verified both guests stopped.

| Guest | Resident KiB | Anonymous huge pages KiB | Swap KiB |
| --- | ---: | ---: | ---: |
| Combined update | 1,071,520 | 862,208 | 0 |
| Recovery | 1,190,208 | 931,840 | 0 |

The samples follow each guest's individual observation. They do not establish peak memory, Mac memory pressure or causality. Reversing the boot order did not reproduce the previous eight clean launches. Keep this image out of the employee pilot.

### Mac and manager storage

The [operator dashboard](pilot/README.md#operator-dashboard) sampled 6,923 MiB free on the Mac volume holding Lima's sparse disk and 14,894 MiB inside Proxmox after the two builds. The new configurable 8,192 MiB warning appeared independently of the 19 successful service checks. The Mac supervisor alone was restarted after confirming no outstanding clinic grants. The saved URL and agent arguments matched the pre-update copies. The installed page passed Chrome checks at five widths, including low and stale capacity, refresh and local-only requests. The five signed-out route checks passed with the assigned VM asleep.

## December 21 two offline Proxmox guests

The [offline pair procedure](tests/OFFLINE-PAIR.md) provisioned two new linked clones of the retained Arm64 template. Guest A was VM 102 and B was VM 103 on this manager. Each had two virtual CPUs, 1152 MiB, Debian 13, Chromium 156.0.8078.149, Selkies and only loopback networking. The employee VM remained stopped. The template stayed unchanged. The offline pair used the original browser version for both boots. The [separate browser update](#december-21-browser-update-and-rollback) remains on a different clone.

Both clones generated distinct machine identities, viewer credentials and local certificates. The original template app rendered on both. Independent kiosk restarts removed the runtime profile and controller grant and closed the listeners without replacing the neighbouring session. The next browser started with a clean cookie jar for the test cookie, no test key in local storage or IndexedDB and no stored provider ID. The probe checked fresh writes and reads on each launch.

The first attempt to stage the current release failed before either provider started because the guest mounts `/run` with `noexec`. Both overrides were removed. The harness now uses root-owned executable files mounted read-only in the test service. The next run passed with the current provider Customizer release at its configured path (`/staff/` here). The runtime page loaded an external same-origin probe with the original content security policy. The synthetic issuer used the real guest request validator. Flutter stored the assigned test UUID after one claim per session.

### Concurrent Flutter timing

The [24 browser launches](proxmox/paired-5ef22a94.csv) used release `5ef22a94` with a new browser profile each time. The two series had five paired starts each plus an independent restart of each kiosk. The table uses only the paired starts. Time begins at browser navigation on a running VM. The last event means that the expected synthetic staff UUID was present in local storage. All launches used CanvasKit. The two independent restarts per series tested profile destruction and grant isolation.

| VM boot order | Guest | First frame median | Staff ID median | Staff ID range |
| --- | --- | ---: | ---: | ---: |
| A then B | A | 11.622 s | 15.560 s | 10.745–20.808 s |
| A then B | B | 4.518 s | 6.325 s | 4.751–13.890 s |
| B then A | A | 0.876 s | 0.994 s | 0.873–2.792 s |
| B then A | B | 0.903 s | 1.080 s | 0.980–2.820 s |

The first series followed the original template test and a provider setup run. After a graceful shutdown of both test guests we started B then A, with five seconds between start commands, and repeated the same browser schedule. The previous difference between guests largely disappeared. Both the host memory state and the guests' previous workload could differ. This comparison cannot establish the effect of boot order. No CPU, memory or browser flags were changed between series. Across the samples, kiosk cgroup memory including charged file cache ranged from 308 to 641 MiB. A single sample per launch cannot establish peak usage. Repeat across more boots with the same prior workload and capture the [QEMU memory observations](proxmox/startup.md#why-the-host-matters) before sizing a warm pool.

An earlier setup run with the provider, before adding the renderer check, took 21.508 and 4.240 seconds to store the two identities. It is separate from the 24-launch series. The last run verified the profiles, grants, test overrides and listeners were gone before automatically shutting down both test VMs. Verified both retained, stopped, with autostart off and no NIC. The Mac stayed running.

The browser test and [broker replay](#december-21-two-employee-broker-and-revocation) exercise different parts of the flow. The browser run uses two real offline VMs with a synthetic identity service. The broker replay uses the real OpenEMR module and grants with synthetic guest state. Two live employee sign-ins, the full Google-to-search benchmark and device testing remain outstanding.

## December 21 two-employee broker and revocation

Extended the [paired clinic replay](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) to use the protected workspace WSGI app, Proxmox assignment records, Directory policy files, manager assignment checks and local suspension command. Browser, guest and entry requests used synthetic identities and addresses. The broker routed the shared bookmark to the matching host. Crossed hosts, accounts, guest source addresses, assets, sessions and callback data failed. Each clinician searched and had a separate audit identity.

| Action after local suspension | All three broker requests denied by | Clinic cleanup observed by |
| --- | ---: | ---: |
| Idle until the next background check | 2.7 ms | 3.759 s |
| Retry immediately with the existing token | 1.9 ms | 128 ms |
| Repeat the immediate retry | 2.0 ms | 133 ms |

Measured from just before writing the synthetic employee's suspension to denial of guest access, bookmark and handoff, then through cleanup. Both immediate API retries returned 403. After cleanup, stock OpenEMR rejected the original bearer and the access and refresh tables had zero unrevoked records for that client. These local observations exclude network travel, Google propagation and live desktop termination. Revocation at the clinic gateway and revocation of the underlying grant happen at different times.

On both extended runs the lab also withdrew approval after PHP had returned an empty search result. The desktop received a 403 with no Bundle and no additional completion record. Restoring approval left the previous token unusable. Fresh consent and a new session worked. The second employee retained access until disabled locally. A prior test attempt combined response and receipt assertions and failed without identifying which observation differed. The harness now waits for the preceding successful receipt and checks status, content and completion separately. All 252 Python tests passed.

## December 21 shared clinic sign-in

The [two-clinician replay](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) passed twice using the retained inputs and the five-scope provider profile. The old test chose a recipient in the test's token transport. In these runs both authorization flows and the broker's two exchanges reached one HTTP handler on one Unix socket. The handler consumed separate sign-in receipts, emitted each desktop's own consent form policy, and refused mixed callbacks, duplicate cookies and reuse of a completed sign-in cookie.

Each private desktop socket rejected the other grant. The shared socket refused patient searches. Each correct search returned zero records, produced its own completion time and appeared in the stock API audit under the expected staff ID. The idle sweep cleared the first clinician's access and refresh tokens after lease withdrawal while the second still searched. Disabling the second OpenEMR account cleared its tokens. Re-enabling it did not reactivate the previous bearer. No persistent consent remained.

The Python suite passed 251 tests, including rejection of duplicate identities, mixed clinic sites, ambiguous session cookies and reused timing or socket paths. The live pilot still serves one assigned desktop. This exercise used synthetic Google and guest responses and local HTTP over Unix sockets.

## December 21 manager suspension

Installed the [local suspension policy](pilot/SETUP.md#install-local-suspension) with the assigned VM stopped and no active clinical grants. Verified the previous policy digest, broker receipt and the registered Directory decision under the broker service account. The installed operator lookup returned approved and the private suspension directory was empty. Pre-shift planning succeeded without a start. The signed-out routes and all 19 service checks passed. The tester's assignment, Google account and NetBird permissions were unchanged.

Ran [the Linux TLS test](tests/check-access) on the manager under separate network and mount namespaces with only disposable assignments, certificates and authorization data. The unprivileged Gunicorn broker denied a suspended synthetic employee across a fresh Directory snapshot. The temporary fixture marker was removed after the check. No suspension was exercised against the retained employee.

The 247-test Python suite also checked that an unrelated employee retained access, a moved assignment for the blocked identity was denied, an already bound handoff could not exchange a code, a changed assignment could not restore, an old or denied approval could not restore and a new successful decision could. Tests simulated a different boot identifier and the 310-second wait. A live account suspension, external sign-out and concurrent employee desktops remain separate acceptance tests.

## December 21 retained session and route recheck

After updating the launcher, the broker declined a session drill for its 310-second sign-in window. Once clear, three new sessions verified the active Chromium profile, configured Selkies restrictions, clean media state, correct session binding and denial of a different session. Each ended with the old session denied, controller revoked, temporary capture directory removed and browser profile gone.

| Trigger | Observed time to cleanup | Starting point |
| --- | ---: | --- |
| No further renewals | 1349 ms | Original 30-second lease deadline on the guest |
| Local offboarding | 2122 ms | Creation of the guest revocation marker |
| Approval loss | 633 ms | Withdrawal of the one cached Directory approval |

The approval drill required a fresh Directory decision before returning success. The tests do not measure suspension propagation from Google. The live controller trust checks passed again on all three peer processes. No fresh Google login was attempted. The synthetic clinic had no unrevoked access or refresh token rows after the drills.

Both the checkout and the installed Mac operator command verified the [five signed-out routes](pilot/SETUP.md#employee-route-acceptance). The installed command passed with the assigned guest running and again after shutdown. The unauthenticated wake POST left the guest stopped and all 19 checks still passed. The [site plan](pilot/SETUP.md#configure-a-site) now includes the exact provisioning values and wake ACL path. The installed and source plan matched and the alternate-site regression passed. Local suite total was 242 passing tests.

## December 21 faster release while capturing

Retested the stopped, networkless media clone with the same temporary viewer, local Selkies service, synthetic camera and audio, WebRTC pair and Jitsi transforms. The guest monitor still samples every 750 ms and requires both inputs to be idle for 1.5 seconds. The launcher now requests an earlier status check after a verified active marker. Older guests, normal charting, missed responses and the screen-only viewer keep the four-second cadence. The existing Directory, session and stream checks still apply. During capture the viewer can make up to four times as many checks.

| [Offline run](tests/media/proxmox-20261221.csv) | Offset from a status request | Checks before hang-up after that request | Guest signal | Wait for status | Camera ended | Mic ended |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous, colors | 2502 ms | 0 | 1.89 s | 3600 ms | 2.91 s | 5.71 s |
| Updated, colors | 2502 ms | 2 | 1.92 s | 562 ms | 2.69 s | 2.69 s |
| Updated, motion and controls | 1001 ms | 1 | 2.11 s | 886 ms | 2.36 s | 3.14 s |
| Updated, colors | 2501 ms | 2 | 1.94 s | 550 ms | 2.70 s | 2.70 s |

The real page received synthetic status replies based on the guest monitor. All 96 incoming tone samples passed. All four runs decoded 14.91 to 14.99 fps, reported zero transform errors and denied renewed capture while allowing the desktop to continue. Clipboard, file drop and download checks passed in the motion run. The [runner](tests/media/README.md#offline-proxmox-lab) samples every quarter second during hang-up. These targeted timings exclude network transit, physical devices, a real appointment and capture starting and ending entirely between ordinary polls. No memory or CPU improvement is inferred from the first run after boot.

Verified cleanup, shut down the isolated VM and retained snapshot `isolatedrelease` alongside the two prior test states. The restriction checks and synthetic input setup remain confined to the harness. All 24 Chrome page cases passed, including a 1.4-second delayed stream reply, return to screen-only cadence and an access refusal during capture. Installed matching pages on the retained broker and guest with the updated guest launcher and capture monitor. Verified the three hashes and all 19 service checks.

## December 21 controller certificate inventory

Ran the [controller check](pilot/SETUP.md#check-the-controller-trust-copies) with the assigned VM asleep, then after a controlled 18.5-second cold start to the tunnel, then again after stopping it. Exit codes were 3, 0 and 3. All four running containers could see the exact expected contents of their read-only trust mounts. The manager's broker and frontend and the running guest's NetBird process used the expected public pin path. The separate peer certificate check verified the live broker and launcher, their address bindings and the proxy's CA. All 19 workspace checks passed with the VM running.

The private controller still needs a coordinated rotation before January 19, 2027 at 20:57:48 UTC. No certificates or enrollment records changed. Stale content, extra containers, a different profile, a different peer pin and incomplete guest-agent results were rejected in the local suite. All 239 tests passed.

Ran the [private edge rehearsal](pilot/SETUP.md#rehearse-the-edge-trust-change) with the installed Caddy 2.11.9 image in a separate networkless container. After four process starts, all five intended certificate and trust combinations returned the correct marker. The other seven requests produced HTTP 502 with a fresh unknown-authority error from upstream TLS. An unrelated server certificate with the same localhost name never succeeded. Only ephemeral test keys and local test ports were used. The live controller remained unchanged.

## December 21 Mac restart baseline

Verified the retained Lima disk, SSH configuration, agent Python interpreter, working directory, bookmark and both login plists on internal storage. Both agents had `RunAtLoad` and `KeepAlive` enabled. The manager's broker, Directory, peer certificate and advisory timers were enabled. The assigned guest and both offline test clones were stopped.

Reloaded only the workspace supervisor while idle. The new [startup observer](pilot/README.md#operator-dashboard) recorded **Initial baseline**, one attempt, one second from the supervisor start to the first healthy observation, and no new Mac boot. This used a running manager. The observer confirmed both agents and the configured bookmark. The health report, startup record and dashboard were mode 0600. The browser page contained neither the raw Mac boot ID nor its digest or the deployment fingerprint. The first page check expected the background reports too early. Added a bounded wait for those two reports. Chrome passed the five widths and the restart and stale sample display cases. The Python suite passed 234 tests.

A host reboot is still deferred. The next boot of the same deployment can be checked with the [restart drill](pilot/SETUP.md#recovery-and-restart-drill). This is separate from timing a fresh employee sign-in.

## December 21 search completion and audit checks

The original timing observer could count an audited request without knowing the response. The [revised trial](pilot/SETUP.md#time-a-fresh-employee-login) requires both a new audit entry and one completed reply from the clinic. Its private marker contains no search, subject, credential, URL or response data. A successful write to the local socket cannot verify the employee saw the result. Record the first usable UI action separately.

The [two-clinician replay](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) passed all ten checks after moving the parallel searches through two private HTTP handlers. Both returned the expected empty response, emitted separate timing receipts and remained isolated during the subsequent revocation drill. Unit cases cover a denied or missing response, changed clinic process, overlapping logins, clock reversal, log policy changes, storage failure and separate series. A storage failure leaves a successful response intact but cannot produce a new timing result.

After the idle clinic service restart, all 19 checks passed and the response counter was zero. The retained clinic had no patients and no unrevoked grants. The metadata setting was enabled and none of 13 API entries contained request or response bodies or matched the selected sensitive parameters. The API log still contains request URLs and addresses. Only fixed synthetic searches are permitted here.

The negative control series recorded one warm and one cold attempt without a login. Both remained incomplete. Neither counted the earlier Safari login or search. The assigned VM started at 22:22:49 UTC and stopped by 22:39:18 on its own, after the guest timer observed 15 minutes of idle time. Neither the cold observation nor the five signed-out route probes restarted it. All 19 checks passed in the stopped state. The local Python suite passed 232 tests. No new employee timing is claimed.

## December 21 private NetBird connection stability

During the pre-shift drill the manager briefly had no verified proxy identity. It recovered on a later refresh. The cause of that single missing observation is unresolved. Separately, the controller's Caddy 2.11.9 logs showed job requests failing at 60 seconds and idle reads timing out on two other streams. The broker reported recurring HTTP 502 and RST_STREAM events.

Applied the [three-route idle timeout](netbird/README.md#keep-private-controller-streams-connected) to the controller's loopback listener. The running Caddy process validated the configuration and logged a successful reload at 22:27:19 UTC. Browser routes, lease timers, Directory freshness and the public HTTPS configuration were unchanged.

| Controller timeout events | Five minutes before reload | First 61 s after reload | Next five minutes |
| --- | ---: | ---: | ---: |
| Signal ConnectStream | 19 | 4 | 0 |
| Management Job | 19 | 4 | 0 |
| Proxy SyncMappings | 5 | 1 | 0 |

Counted messages containing timeout in the error or message fields for the named paths. The first minute included connections established before reload. The final interval also had no matching 502 or RST_STREAM messages on the broker. Across 91 observations at two-second intervals the manager always had a valid proxy decision. Maximum observed age was 23.81 seconds. This excludes long idle periods and does not test the new 30-minute boundary.

Installed one hour of aggregate proxy history in the [private operator page](pilot/README.md#operator-dashboard). Reloaded only the Mac workspace supervisor while the guest was idle. Health returned in about four seconds, the bookmark was byte-identical and all five signed-out paths redirected with the expected callback and PKCE. The first status sample showed pending certificate and advisory probes. Chrome checks passed once the second sample arrived, including five viewport widths, historical failures independent of current status, refresh and no external requests.

**Follow-up at the new interval.** From 22:28:20 to 23:01:40 UTC the three routes logged one timeout each, clustered at 22:58:07–15. The Job duration was 1800 seconds with HTTP 502. The change reduced the frequency of quiet-stream reconnects. It did not eliminate them. The Mac sampled 78 valid proxy decisions through 23:01 UTC. The assigned VM woke and the service checks passed across the interval. No employee was in a call. The sampled decisions cannot rule out a brief interruption. Repeat with an active call across that boundary before changing the stream policy again.

## December 21 pre-shift wake

The [plan](pilot/SETUP.md#prepare-an-assigned-desktop-before-a-shift) matched one enrolled Proxmox guest. All four VM entries remained stopped. The first actual start observed the assigned NetBird tunnel in **18.51 seconds**. A repeat on the running VM took **0.04 seconds** with the same QEMU PID. Both isolated lab clones and the template stayed off. The launcher and idle timer were active, the kiosk was inactive, and there was no active controller grant, clinical token, profile or new login. All 19 health checks passed. No recurring timer was enabled.

A later repeat reported one blocked desktop. The proxy observation was missing while the Directory and guest checks passed. The supervisor restored the observation and a subsequent run accepted the same running VM in 0.07 seconds. Treat this as a failed readiness sample. The job did not try another guest. These times end at tunnel readiness. The employee's browser, prompts and first usable action were outside this test.

## December 21 clipboard, file transfer and release timing

Ran the [offline checks](tests/media/README.md#offline-proxmox-lab) on the same no-NIC clone after a clean boot. Three runs accepted an ordinary key through Selkies. Ctrl+V pasted only the guest marker. Ctrl+C changed only the guest clipboard. Each viewer frame received the generated filename in a drop event. The guest input and home stayed clear of the file. In the latter two runs a separate test download succeeded on each side and the viewer received only its own file. These checks exercise Chromium keyboard shortcuts, drag and drop and an ordinary in-app download on two X displays. They do not cover native pickers, mobile clients, uploads to other sites or other exfiltration paths.

| Run | Signal (s) | Signal to status (ms) | Camera ended (s) | Microphone ended (s) | Screen only (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Controls, no download | 2.19 | unmeasured | 2.45 | 6.00 | 6.00 |
| Controls with download, motion | 1.90 | unmeasured | 2.66 | 3.46 | 3.45 |
| Controls with download, colors | 2.17 | 1085 | 2.68 | 3.48 | 3.46 |
| Hang up 2502 ms after a poll | 2.15 | 3339 | 2.91 | 5.73 | 5.72 |
| Hang up 1002 ms after a poll | 1.86 | 1131 | 2.37 | 3.15 | 3.14 |

The last two runs varied hang-up timing without clipboard or file actions. Missing one four-second viewer check accounts for most of the difference. The actual capture monitor signaled in about two seconds. In all five samples the guest tracks ended at hang-up, the replacement viewer denied further capture, the kiosk stayed alive and the local media fixture reported zero transform errors. Browser track lifetime does not show what a physical mic records or sends after a real appointment. These runs use synthetic devices and an immediate local status reply. No live polling settings changed.

Verified source hashes, cleanup and loopback-only state. Stopped the offline VM and retained a second snapshot `isolatedcontrols` alongside `isolatedmedia`. Neither snapshot is a deployable image.

## December 21 managed viewer and offline media

Repaired a stale instrumentation rule that no longer matched the launcher's graphics options. The [offline test](tests/media/README.md#offline-proxmox-lab) ran on a new unassigned linked clone of the stopped template with no NIC, 2 vCPUs, 2 GiB RAM, Chromium 156.0.8078.159, Brotli 1.1.0-2+deb13u1 and Selkies 2.3.1. The employee desktop stayed off. Verified the pinned Flutter repository's browser harness and lib-jitsi-meet source. Used generated inputs, VP8 and Opus, the actual Jitsi transforms and a temporary shared key. The local page substitutes begin and status responses, while the launcher, capture monitor, Selkies transport and Chrome permissions are real. This excludes physical devices, network latency, acoustic echo, appointment signaling, key distribution and JVB.

**Setup failures.** Loopback alone timed out. Two local interface variants without a default route produced zero frames. An isolated pair with a temporary default route inside the guest yielded two offer candidates and one answer candidate. The first managed checks failed to distinguish a rejected capture attempt from a track. Inspection confirmed two ended tracks, one permission denial and both permissions false. Updated the assertion to reject any additional track and accept the observed denial. The first test override also left an empty bind-mount target. Moved the monitor into the temporary script and verified nothing remained at that path.

**[Six passing samples](tests/media/proxmox-20261221.csv).** Across approximately ten seconds each, decoded 14.78–15.02 fps with zero reported transform errors. Incoming tone passed 144/144 samples and return audio passed 577/583 windows. The standalone viewer kept the audio track live up to 11.16 seconds after hang-up. Stopping the whole kiosk ended both tracks within 0.48 seconds. In four managed hang-ups the camera track ended within 2.97–3.15 seconds and the microphone track within 3.90–4.04 seconds. Each screen-only replacement denied further capture and responded to another health check with the kiosk alive. These are observed upper bounds with roughly 250 ms sampling. A live viewer track alone does not establish audio delivery to a patient.

After the final run only loopback remained. The runtime overrides, debug listeners, capture files, profile and grant were absent. Compared installed page and harness hashes against the checkout, unmounted the test media and stopped the clone. The private manager retains VM 101 with the offline snapshot `isolatedmedia`. It depends on its template. Its **test-only** localhost certificate expires 2026-12-28 21:58:30 UTC. Check it before reusing that fixture. The assigned desktop and public browser trust are separate.

## December 21 employee startup and approval expiry

The Chrome 159 launcher fixture passed 21 cases. New paths cover a first visit requesting exactly one module authorization, service unavailability without a second sign-in, a stale callback rejected before wake, approval expiring during startup, a narrow-screen cold launch and leaving during wake. The latter showed no additional requests after the three-second poll delay. These use local responses, including a synthetic authorization page.

On the idle HTTPS deployment the manager and guest both verified launcher SHA-256 `b31bb99651290dcb1408384ec63de1f9f715442d6a5ba4b054924b14cec64978`. All 19 service checks passed. Five signed-out routes returned the expected NetBird redirect with S256 and the assigned callback. Confirm progress and retry in a fresh employee browser session before rollout.

## December 21 login agent recovery

The Mac's system Python selector resolved to Xcode on an external SSD. Both [login agents](pilot/SETUP.md#connect-the-retained-clinic) and the manual opener now use the internal Command Line Tools Python. Verified the live parent and clinic child executable paths. The bookmark remained byte-for-byte identical. No macOS reboot, logout or drive removal occurred.

A disposable MariaDB 11.4 process left a 0660 PID file and a stale socket after an abrupt stop. The clinic's owner-only file check refused the next launch. Ran `tests/clinic-restart.py` with explicit MariaDB creation modes. The new PID was 0600, the next instance opened and answered a SQL query, and a graceful stop cleared both files. The live clinic was never forcibly stopped.

With no active clinical grants, stopped the idle guest, unloaded the clinic and workspace agents, waited for normal database cleanup and reloaded both plists. A direct check passed all 19 tests nine seconds after unloading started. The first dashboard sample correctly showed the clinic still starting. The following sample was healthy, with both monitor results and the VM still asleep. All eight clinic preflight checks passed, including our SSO module, callback, client and scopes. Five signed-out routes redirected to the expected NetBird authorization endpoint with S256. No access or refresh token remained active. This covers the two jobs after Mac login, separately from a complete boot and employee sign-in.

## December 21 local operator page

Reloaded the Mac workspace supervisor with the original employee bookmark unchanged. The first snapshot showed pending background probes. The next had 19/19 checks, both live certificate expiry dates and the current Proxmox advisory summary. The HTML file was owner-only. Chrome opened it in an isolated profile and loaded no external resources. Tested widths of 1280, 900, 768, 390 and 320 pixels. In-memory changes covered sleep, service failure, expired certificate, inactive scheduler, stale results and refresh. The separate Chrome session fixture passed all 15 paths including timeout, interrupted video and successful logout. Neither test represents physical phone coverage.

With `puppeteer-core` available, `CHROME_BIN` set and the live [operator page](pilot/README.md#operator-dashboard) fully populated, run these commands from the kiosk directory.

```sh
node tests/status-view.cjs "$HOME/Library/Application Support/DesktopOnDemand/OpenEMR-Pilot/OpenEMR Status.html"
node tests/launcher-sessions.cjs
```

## December 21 advisory monitoring and package correction

The [scheduled checks](pilot/SETUP.md#schedule-advisory-checks) read 531 installed packages, 365 source/version pairs and the running Linux source revision 6.12.111-1 through the assigned VM's agent. The Debian feed timestamp was 2026-12-21 21:11:41 UTC and the CISA KEV catalog was 2026.12.18. Two KEV source matches triggered review. The upstream baseline held 223 OpenEMR and two NetBird notices. A repeat produced no new notices. These counts do not establish applicability.

With the desktop drained, updated only `libbrotli1:arm64` from `1.1.0-2+b7` to [Debian's fixed revision](https://security-tracker.debian.org/tracker/CVE-2026-111497) `1.1.0-2+deb13u1` on the assigned guest and its manager. Verified the archive against signed APT metadata and SHA-256 `a8caceeddd3a407888234ef488e0a773299e05fac703c8695166a0a9bc86587f`. Both package audits were clean. A guest launcher and cleanup trial passed with a first claim in 773 ms. Shut the idle guest down, restarted seven manager services using old mappings and found no stale library mapping. The local management listeners remained on loopback. The disconnected test clone and original template retain the earlier library.

With the guest off, a repeat check used the cached snapshot, kept its prior collection time and left the guest stopped. All 19 service checks passed. A separate start reached the guest tunnel in 18.7 seconds. Both persistent timers were enabled and both oneshot checks ran successfully. Reinstalling from the Mac repeated the live check. Of 4,957 source/advisory pairs, 3,798 had a fixed revision across 15 sources including 3,689 Linux matches. Another 139 source names lacked tracker entries. The remaining KEV match was [OpenSSH CVE-2026-123158](https://security-tracker.debian.org/tracker/CVE-2026-123158). Debian excludes its shipped binaries in the notes. The hosts use glibc and PAM. Retained the raw match. The Mac status command reported review required. Automatic replacement remains disabled.

## December 21 browser update and rollback

The retained guest had the earlier Debian 13 Arm64 Chromium build. The manager's signed security index and [Debian tracker](https://security-tracker.debian.org/tracker/source-package/chromium) listed `156.0.8078.159-1~deb13u1`. Verified the three candidate archives against that index and the rollback set against the guest's earlier unexpired index. The private manager review directory contains both sets. The manifest digest is `2f9c0c0ea4ba3135e69700badd3b33d90f7003334494c47e8554730f8586a5a7`.

The [offline rehearsal](MAINTENANCE.md#rehearse-a-browser-update-on-the-retained-pilot) used a new unassigned linked clone, VM 100, with no network adapter. Its first boot included a 120-second network wait. Rehearsed an upgrade from .149 to .159, shut down and rolled back the disk-only snapshot, confirmed .149 after boot and reapplied .159. Chromium rendered local JavaScript as the kiosk user on all three passes. The clone is stopped, with snapshots `prebrowser` and `updatedbrowser`. Its original ISO remains on manager storage for rollback. It has no employee enrollment and depends on the original template. The template itself is unchanged.

The assigned guest passed the forward check, installation and reverse check. No package downgrade was performed on the assigned guest. Five launches took **1703, 617, 648, 556 and 523 ms** from handoff availability to Flutter's first claim, median **617 ms**. Each trial rejected a wrong lease and cleared the profile and controller. All 19 health checks passed and no clinical grant remained. This small series cannot establish a speed improvement from the browser change or a complete employee login time.

## December 21 revocation on the retained VM

Both [guest drills](pilot/SETUP.md#check-session-cleanup) started an unoccupied kiosk with the installed launcher and Flutter build on the real nested guest. The manager accepted its lease and rejected a mismatched session. The local revocation marker immediately denied controller access and the independent monitor cleared the profile and controller within 1,471 ms. Removing the manager's current Directory decision produced a confirmed denial and teardown within 1,878 ms, including a guest SSH round trip. Both finished before ordinary lease expiry. A new Directory check succeeded, and the old session still failed. No clinical tokens or Google browser sessions were created.

These are single observations. They exclude Google Directory propagation and the remaining cached decision lifetime. Clipboard and transfer restrictions were checked on the running Selkies process. Actual employee browser transfers remain a separate test.

## December 21 local access and two-clinician replay

The [disposable pair](sso/module-tests/README.md#two-clinicians-on-a-disposable-clinic) initially exposed competing first-use initialization on a blank site. The new harness initializes the authentication helper and warms the real module once before simultaneous logins. The two new staff accounts belong only to Clinicians. The harness rejects additional administrator access, a disabled registration, an unauthorized clinician and an altered email mapping.

Before the fix, clearing the OpenEMR user's active flag with a valid synthetic lease left one access and one refresh record unrevoked after a sweep. This demonstrated missing cleanup. We did not establish that the disabled account could still read data. With the fix both counts dropped to zero on the next sweep. Restoring the account did not reactivate the original bearer. The other test ended the first employee's lease while the second could still search. Both calls had separate audit identities. The patient table was empty throughout.

All 9 pair checks, 13 search-only checks and 14 full-profile checks passed, including native rejection of reused tokens. The full-profile replay also restored the previous OAuth scope registration in the disposable database. The Google transport and remote leases were simulated. Separate live Google logins and two provisioned desktops with these controls remain to be tested.

Seven read-only checks of the retained registration took 23.2–25.5 ms per check (median 24.6 ms). Saved a private rollback copy before updating the idle clinic agent. All 19 service checks passed with the guest stopped and again after its tunnel returned in 19.0 seconds. No login was requested.

## December 21 retained health and login timing

The bootstrap admin token returned HTTP 401 after its one-day lifetime. Employee sign-in redirects and service checks still worked. On Alienware the updated read-only controller helper returned the same approved embedded proxy source as the installed reader. It reported 20:32:58 UTC for the assigned group and 20:30:59 UTC for the latest other login. No recovery login, new admin token or email lookup was needed. The retained clinic reported one audited search and zero outstanding access or refresh tokens.

After checking the desktop was empty, restarted just the Mac workspace supervisor. All 19 checks passed. The background certificate check verified both private listeners and trust copies. The controller expires January 19, 2027 at 20:57:48 UTC and triggered the 30-day warning. The proxy expires December 21, 2027 at 19:24:24 UTC. No certificates were changed. Recheck with the [operator commands](pilot/SETUP.md#renew-private-peer-certificates). A full Mac restart remains deferred.

## Retained search-only release

The December 21 Safari test below preceded this change. The manager reported the guest stopped after the idle period. The operator start command restored the assigned tunnel in 19.7 seconds. The [release preflight](pilot/SETUP.md#switch-a-commissioned-pilot-to-search-only) compared all 109 files and rejected a stopped guest. It passed on the running idle guest. The disposable full-profile replay tested stock scope reduction, a stale edit and registration rollback before the retained update.

The retained update then passed eight clinic checks before and after the change, including the original client secret and redirect. Verified the manager's loaded systemd credential matched the installed provider manifest. It yielded the same five entries as the active database registration. The only resource permission was `user/Patient.read`. All 19 health checks and five signed-out NetBird redirects passed. Access and refresh records from the earlier Safari run remained revoked. Chrome passed the 15 local launcher scenarios including goodbye, timeout, lost connection and denied access. The [subsequent Chrome test](#december-21-chrome-on-the-search-only-release) exercised Google login through this release.

The reverse deployment check staged the archived release on the guest and left the reduced release active. The initial credential check assumed the systemd copy had the same mode as the private input. The actual systemd mount is root-owned 0440, with the persistent source 0600. The corrected check verified both copies byte for byte. The 190 local Python tests, 14 full-profile and 13 limited-profile replay checks passed. The new [trial monitor](pilot/SETUP.md#time-a-fresh-employee-login) refused to report a result when only the earlier login was present.

Five fresh kiosk sessions on the warm guest took **3760, 1001, 967, 1283 and 605 ms** from handoff availability to Flutter's first claim. The median was 1001 ms. Keep the first trial after the release switch in the record. The earlier median was 771 ms under different conditions. Neither series times the employee login. All five checked live Selkies restrictions, a wrong session digest, teardown and profile removal. These drills do not grant access to the clinic.

A sixth session ran without renewals. The guest watchdog expired its controller lease. The old session failed validation, the profile was removed and the controller was empty. The observer reported zero unrevoked tokens of either kind and all 19 health checks passed. This exercises viewer loss separately from the browser's maximum-runtime screen.

Use live observation time for new runs. The clinic uses both DATETIME and TIMESTAMP audit columns. The MariaDB session on this Mac defaults to EST. Switching it to UTC shifted the displayed API times by five hours relative to the contemporaneous login and guest evidence. Never calculate employee latency by subtracting timestamps across those columns.

## Search-only provider candidate

On December 21, 2026 the full provider requested 133 entries after excluding offline access. These included 68 reads and 61 writes despite the synthetic clinic exposing only a limited search and a capability check. The [isolated candidate](pilot/SETUP.md#build-and-test-the-search-only-provider) used the same source and Customizer settings with one resource read and four protocol entries. The JS and Wasm artifacts each contained just the Patient read string from the 129 provider resource names. Of 109 web files, only the build identifier, bootstrap, JS and Wasm changed. The archive SHA-256 was `7f6205d8383c85c4431eebdfc41b10742ad1324b8c96082897919565e77a5482`.

Chrome accepted the synthetic five-entry grant on skwasm and CanvasKit and stopped after a denied launch. The disposable stock OpenEMR replay passed all 13 checks. A first attempt expected the role denial (403) for Practitioner. The stock route handler returns 401 before role checks when the resource scope is missing. Direct calls for Practitioner and LicenseVerification both returned 401. The same token then returned a 200 empty Patient bundle, and failed after desktop closure. The clinic adapter now denies the capability check locally when its scope is absent. The full-scope test still requires the clinician ACL to deny it. No OpenEMR core changes.

After the warm Safari trial, the broker received an updated wrong-account page while the guest was idle. Five signed-out routes redirected to the expected NetBird issuer with the configured callback and S256. All 19 health checks passed. The new page still needs a visual check in the real wrong-account flow.

## Safari through the retained HTTPS bookmark

On December 21, 2026 the tester reached the Flutter dashboard on a warm Debian VM through the trusted bookmark, NetBird, Google MFA and our `oe-module-workspace-sso` on stock OpenEMR. The first Google account had no desktop. NetBird recorded a different login and Safari showed a denial. There was no corresponding new clinic authorization or MFA acceptance. The assigned account then succeeded. The clinic contained zero patients.

| Time (UTC) | Observation |
| --- | --- |
| 20:32:58.630 | NetBird recorded the assigned login |
| 20:33:02–03 | Workspace authorization reached OpenEMR and the module accepted Google MFA |
| 20:33:09 | Consent posted with persistence off |
| 20:33:10.579 | Kiosk service started on the running VM |
| 20:33:12.864 | First claim, 707 ms after handoff became available |
| 20:33:13–14.012 | OpenEMR issued one access record and the running kiosk marked delivery |
| 20:33:41 | The assigned client and user made a Patient search. The tester confirmed using search |
| 20:35:14.301 | Kiosk stopped and tester reported the session ended |
| 20:35:16–28 | No unrevoked access records on the first poll. Follow-up checks confirmed both native token records revoked, no persistent consent, controller state cleared, runtime directory and browser profile gone and both guest listeners closed |

The interval between NetBird login and delivery was **about 15.4 seconds**, including consent. These are separate host clocks. The tester confirmed the dashboard before searching. The first usable keystroke was not timed. The 42-second interval to the audited request includes time the tester spent before searching. Repeat with a standardized first action to compare startup stages. Still open for this route are cold and post-reboot login, privileged-read denial, visual checks of session endings and live revocation mid-session.

The 13 clinic API log entries reviewed at this point contained no observed authorization-code, state, secret or bearer values in the inspected fields and no response bodies. Stock OpenEMR created a refresh **record** even with `offline_access` excluded. The broker rejects a returned refresh credential. The access and refresh records both showed revoked after disconnect. The disposable module replay also checks both tables after cleanup. Keep checking both on upgrades.

**2026-12-21 · [Provider startup](pilot/SETUP.md#measure-the-provider-startup).** The retained candidate used app revision `5ef22a94` and its generated Build Customizer profile. Verified the release checksums, matched 109 staged files to the sealed web archive and compared the guest's index, config, Flutter bootstrap, app JS and Wasm and skwasm binary with the candidate. The Mac and guest used different hardware and timing boundaries.

| Mac Chrome 159 renderer | Navigation to local claim response in ms | Median |
| --- | --- | --- |
| skwasm | 176, 170, 166, 169, 173 | 170 ms |
| CanvasKit fallback | 461, 460, 471, 465, 465 | 465 ms |

The test alternated renderer order in fresh profiles, blocked external traffic, and confirmed the synthetic identity after each response. One initial denied launch stopped without a fallback sign-in. These measurements exclude browser startup, Google authentication, remote VM rendering, the real OpenEMR exchange and dashboard usability.

Five consecutive fresh desktops on the running Debian arm64 guest used Chromium 156 and the JavaScript/CanvasKit fallback. Each drill confirmed the assigned controller and process restrictions, refused the wrong and ended sessions, and verified profile and controller removal. The 175 Python tests passed. No guest flags or renderer preferences changed.

| Guest event | Five trials in ms | Median |
| --- | --- | --- |
| Kiosk service started to request for the workspace page | 1588, 1542, 1593, 1565, 1573 | 1573 ms |
| Kiosk service started to request for the app configuration | 2296, 2152, 2215, 2214, 2215 | 2215 ms |
| Handoff available to the first local Flutter claim | 822, 696, 737, 771, 772 | 771 ms |

The first two rows use guest journal timestamps. The third uses the launcher's monotonic clock. They overlap. The guest had no employee login and the broker had no approved code. These tests do not establish the authentication-to-usable time or explain the earlier 35-second live exchange. Record the complete employee path before deciding whether to change renderers.

**2026-12-21 · [Session cleanup](#retained-https-session-cleanup) and [launcher retry](pilot/SETUP.md#update-the-launcher).** The retained VM passed explicit stop and unattended expiry. The disposable OpenEMR replay passed all 13 checks, including rejection of the old bearer after cleanup. The Python suite passed 174 tests. All 15 Chrome fixtures passed, including refused binding, interrupted shutdown after a failed sign-in, a narrow-screen retry and successful grant delivery. Both installed launcher copies matched the checkout and all 19 infrastructure checks passed after deployment. A fresh live Google-to-dashboard run remains outstanding.

**2026-12-21 · [Private TLS renewal and guest wake](pilot/SETUP.md#renew-private-peer-certificates).** The broker and guest certificates were originally due December 27 and the private CA December 28. With the guest idle the timer refused to issue a 90-day certificate under the seven-day CA. The operator then renewed the existing CA through December 20, 2028 and both peer certificates through March 21, 2027. Verified the actual TLS listeners on 8445 and 8444, the keys locally, the proxy's mounted trust, automatic return after its restart, all five signed-out routes, assigned guest access (204) and wrong server and asset (403). No SSH keys or peer identities changed.

The guest subsequently stopped on idle. An out-of-window renewal check left it stopped. A deliberate operator wake took 19.7 seconds to tunnel readiness. After wake both live certificate checks, the three guest policy checks and all 19 workspace health checks passed. The timer is enabled. The local suite passed 167 tests, including rejection of active desktops, wrong addresses and expired certificates, original file restoration after a failed listener check and the scheduled renewal threshold. This run did not exercise the future scheduled change on a sleeping guest. The separate NetBird controller certificate expires January 19, 2027. The Mac reboot test was deferred.

**2026-12-21 · [Broker and clinic regression](sso/module-tests/README.md#reuse-the-desk-02-lab).** The Google-only replay now goes through the same clinic adapter that refused the first live token request. With the sealed inputs and current code, all 12 checks passed on a disposable stock OpenEMR install. The broker exchanged its real 64-character verifier once, the clinician received the 133-scope grant without refresh access, the synthetic search was empty and the privileged read was denied. The replay uses a test Google transport, local CGI and a stand-in for the Directory check. It leaves the live clinic untouched.

On the retained guest after the failed sign-in, the kiosk was inactive, its systemd control group and profile directory were gone, the viewer token store was empty or absent and no pending handoff remained. This observation does not distinguish manual termination from a lease timeout. All 11 headless launcher cases passed with local HTTP fixtures including goodbye, timeout, lost access and lost viewer. The 161 Python tests include an alternate embedded proxy address and 17 invalid policy, identity or route cases. All 19 installed health checks passed. A fresh browser run still needs to prove delivery to Flutter.

**2026-12-21 · Fresh Google login.** The OpenEMR audit recorded accepted MFA at 14:43:20 EST, and consent created a trusted user record seven seconds later. The operator saw the desktop without an active OpenEMR sign-in. The clinic refused the broker exchange at 14:43:33. The adapter incorrectly required the 43-character S256 challenge length for the broker's 64-character verifier. The patch validates the verifier character set and length and checks the S256 result against the original challenge before calling OpenEMR. Regression coverage exercises the broker's format, a changed verifier and duplicate redemption. All 159 tests passed. A desktop by itself is insufficient evidence of app sign-in.

**2026-12-21 · [Retained HTTPS employee route](pilot/SETUP.md#switch-the-idle-pair-to-https).** Verified the site-specific provider archive and applied the coordinated migration to the existing manager, guest, Mac, controller and edge. Retained the original build, profiles and node backups. Guest tunnel readiness took 18.6 seconds on wake and 18.4 seconds on repeat. With the guest stopped, the Mac supervisor recovered the stopped Lima manager, renewed Directory approval and restored the broker and proxy checks in 47.9 seconds. The guest stayed off. This exercise did not restart macOS.

The [private reverse proxy](pilot/SETUP.md#install-the-private-netbird-reverse-proxy) required NetBird sign-in with PKCE on all five signed-out routes. The guest received 204 for the assigned broker check and 403 for wrong host and asset. Restarting the proxy changed its embedded peer IP. During recovery the source check denied access. Within 25 seconds the next successful observation approved the new peer and rejected the previous one without changing the assignment. The previous firewall entry alone did not confer access.

In Chrome, the trusted bookmark went through Google and NetBird. Opening the desktop woke the guest in about 21 seconds and reached the OpenEMR module's confirmation at about 25 seconds. The first form POST failed because Chrome suppressed the origin. The corrected form policy preserved the origin check. A retry reached Google consent and the real module callback. The OpenEMR audit recorded `no MFA confirmation` for the reused browser session. The module denied access. The clinic now explains that specific denial and clears the cookie. No other CGI error is relayed. All 158 local tests, the PHP callback check and all 19 live health checks passed. A fresh Google challenge, dashboard, logout, Mac restart and warm timings remain separate acceptance tests.

**2026-12-21 · [Retained clinic service](pilot/SETUP.md#connect-the-retained-clinic).** Reused the existing synthetic database, verified all eight preflight conditions and checked the assigned Directory identity. The installed OpenEMR module generated the expected HTTPS callback and Google client ID. A synthetic interaction-required response produced one account confirmation, a fresh nonce, state and S256 challenge. The module denied a second request for interaction. This stopped before Google authentication.

The Mac clinic LaunchAgent, SSH socket and dedicated Caddy edge passed the end-to-end private health check over normal TLS. Both the manager and the running guest received the expected profile fingerprint. A guest-origin API preflight returned 204 internally. The employee address denied the same probe, token requests, invalid sign-in and private health requests with 403, including when the caller supplied the internal routing headers. The manager still denied clinical access pending coordinated migration. The guest tunnel was ready in 18.6 seconds. The actual guest certificate contained the assigned IP and failed the former browser hostname check. The suite passed 154 tests, including altered, replayed, replaced and expired sign-in requests.

**2026-12-21 · [Two independent HTTPS provider builds](pilot/SETUP.md#build-a-separate-https-provider-release).** Used the same provider profile and app revision `5ef22a94` with Flutter 3.50.3. Build Customizer generated both release commands. Both archives passed the locked provider checks, included Wasm and JavaScript and contained no OAuth client secret. The original loopback release and the private HTTPS candidate differed in just `OPENEMR_URL` in their packaged app configuration. Changing to a second site altered only `OPENEMR_URL` and `OAUTH_CLIENT_ID`. The verifier rejected a cross-site archive.

The isolated second installation used a different domain, port, clinic, desktop and client with synthetic data. Its stock OpenEMR installation, module activation and eight registration checks passed. The first preflight exposed a macOS path alias between `/tmp` and `/private/tmp`. Resolving the physical lab path fixed it. Rechecked both clinics. No DNS record, Google registration, VM or external login was created for the alternate site. The original clinic, loopback kit, VM and credentials remain intact. The HTTPS candidate is staged separately. It has not yet served an employee session.

**2026-12-21 · [Deployment profile and retained clinic](pilot/SETUP.md#configure-a-site).** Verified another domain, VM, bridge, ports, groups, controller and client with offline tests. Installed the current profile on the Mac, Proxmox manager, guest, NetBird controller and HTTPS edge. Retained guest starts reached tunnel readiness in 18.4 and 19.7 seconds. An idle shutdown succeeded. Four trusted TLS probes returned 204, the NetBird issuer sent the configured Google callback and the fresh Directory check approved the assigned user. The guest received 403 without the clinic binding. No browser login was attempted in these measurements.

The independent synthetic clinic passed all eight offline registration checks, including the server-side secret, exact redirect, clinician and provider scopes. The 12 module checks passed on disposable stock OpenEMR. The archived Flutter provider release matches the loopback assignment and Customizer mount. Its clinic URL and the broker assignment still need coordinated migration to HTTPS. Preserve this build for comparison. The warm authentication-to-dashboard target remains unmeasured.

**2026-12-21 · [Module-owned Google confirmation](sso/oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction).** The current module installed on unpatched OpenEMR 8.6 with all 15 provider module inputs. All 12 checks from `sso/module-tests/replay-pilot --current` passed. The module handled a recoverable silent response, accepted a protected POST, renewed the Google state, nonce and PKCE challenge and reached native consent. The Google-only clinician test used that path through one broker exchange for the 133-scope fixture. It returned a 3,600-second OpenEMR token with no refresh access. The clinician could search an empty clinic and was denied an administrative read. Wrong state, mixed code and error, stale or repeated requests, a different Google account and missing MFA were refused. The separate silent path also passed. This was a CGI integration test with synthetic signed Google responses and local broker transport. Repeat through a real browser with Google before claiming the new confirmation screen is live.

**2026-12-21 · [Private NetBird issuer](pilot/SETUP.md#switch-the-browser-issuer).** The initial issuer-only change left Google pointing to localhost. The redirect check caught this and rolled back. Rehearsed a reversible single-field connector update on an offline copy. The first isolated container could not read the migration source. Restored management with the original callback unchanged and added a file mode and container check before stopping services. The next attempt preserved the connector and peer IDs. Verified the actual NetBird redirect to Google with the intended client, login hostname, callback and profile scopes. The check stopped before interactive login. The Mac saw trusted 200 responses for discovery and keys, four 204 probes, and 503 on the admin API, local password login, token and userinfo routes. Controller-only requests reached the token and userinfo handlers without credentials and were rejected with 400 and 401.

The first guest wake took 83.0 seconds while correcting the Signal address. A premature broker check timed out during reconnection. With the controller left on private loopback and only the browser issuer changed, a clean stop and start reached the assigned tunnel in 18.5 seconds. All three peers connected. Launcher restarts were zero and the guest received 403 without the clinic binding. All three controller containers now have restart policy `unless-stopped`. The Mac health report independently checks the issuer and the private certificate dates. The local suite passed 141 tests. Employee login, physical host restart and usable Flutter time remain open.

**2026-12-21 · [Renewable Directory check](pilot/SETUP.md#install-the-directory-reader).** Registered the private NetBird and OpenEMR redirects alongside the original loopback routes. Registered a separate loopback-only reader. The first enrollment reached Google but the Directory lookup failed. The project's Admin SDK API was disabled. After enabling it, the Mac verified the tester and the Linux manager independently renewed the grant and approved one of one assignments. The guest still received 403 with no clinic binding. The earlier one-hour clinic closed without a completed OpenEMR grant.

With VM 2102 stopped, the manager shutdown began at 12:39:54 Eastern. After launchd restarted it, systemd obtained a new Directory decision at 12:40:22 and subsequent reads passed. At 12:40:31 the pinned management link, template, broker, controller, frontend, Directory and four trusted HTTPS probes passed. The guest remained stopped and the clinic binding remained false. The elapsed 37 seconds includes shutdown. This measured neither Mac boot nor employee launch. The issuer and proxy still need a live sign-in test on the new URLs. The reader installer then passed an in-place update without re-enrollment. A repeat enrollment stopped before prompting Google. All 137 local tests and 11 current OpenEMR module checks passed. The module replay used a test Google transport. The Directory checks used live Google. Lima validated the empty manager template and the bridge unit matched the running copy byte for byte.

**2026-12-21 · [Retained pilot restart](pilot/README.md).** Reused manager `dod-desk02`, template 9200, assigned VM 2102 and all three registered peers. The guest shut down cleanly under the idle lock. The first manager restart revealed cloud-init replacing the host key. SSH refused it. After preserving the commissioned manager key, stopping the entire Linux manager again at 12:23:59 EST led to a stopped state at 12:24:11. The macOS LaunchAgent automatically started it, reconnected the secure forwards and recovered the broker and controller by 12:24:39. The pinned key was unchanged and the guest stayed off. Starting the guest through the restricted token took 20.9 seconds to reach the assigned tunnel. The launcher had zero restarts. The cloud controller confirmed three connected peers with their original identities. The guest returned HTTP 403 without a Directory decision.

Four DNS-only names under `dod.vr2fit.com` resolved to the private Alienware VPN address. Each passed the Mac's default HTTPS trust check on port 19443 and returned 204 for the dedicated TLS probe. The edge was deliberately offline for employee requests at this checkpoint. No full Mac reboot, Google login, Flutter timing or simultaneous employee test is included in this result. The local suite passed 130 tests.

**2026-12-21 · [Desk 02 guest and synthetic clinician](#desk-02-guest-and-synthetic-clinician).** The dedicated VM and broker verified the tester against Google Directory. The guest correctly lost access when checks stopped. The [Desk 01 dashboard and audited search](#assigned-desktop-with-a-recurring-directory-check) remain the evidence for the full browser workflow. Neither a second dashboard login nor cross-desktop isolation was demonstrated in the Desk 02 run.

**2026-12-21 · [Desk 02 approved in NetBird](netbird/README.md#check-a-second-tester).** After explicit approval, the pilot controller created an empty Desk 02 group and approved the existing pending tester. Live API readback confirmed the tester had the regular user role and exactly `DOD users` and `DOD desk 02`. The Desk 01 provider, blocked control account, recovery owner and network policies were unchanged. One pending user remained. The controller had no peers, setup keys, services, proxy clusters, active proxy tokens or routed networks at the time of approval.

**2026-12-21 · [Second tester enrollment](netbird/README.md#check-a-second-tester).** Google Admin showed the dedicated user active without admin privileges, with two-step verification on and enforced. Chrome reused a signed-in Google session. The pilot connector received basic profile consent for the tester. NetBird displayed **Waiting for Approval**. After NetBird logout, the live read-only check found one Desk 01 provider, two blocked regular users without groups and the recovery owner. No peers, setup keys, services, proxy clusters or active proxy tokens were present. The local suite passed 119 tests, including separate Desk 02 membership checks with test data. A fresh Google challenge, separate desktop and second clinical login were outside this check.

**2026-12-21 · [Saved baseline and next pilot](PILOT-PLAN.md).** Verified a private copy of the guest template, web release, stock clinic source, module inputs and test harness outside the build directory. The first replay omitted two empty template directories. On-demand care failed to register a scope and OpenEMR refused authorization. Restoring the hidden placeholders in on-demand care and provider sync fixed the replay. The empty clinic passed both 133-scope broker exchanges, clinician search, administrator denial, audit, observer and module deactivation using the local Google transport. No scope or access policy changed.

**Viewer checks.** All 118 kiosk tests and 11 headless Chrome cases passed locally. The browser loaded the current launcher with intercepted HTTP responses and a test frame. Checks covered the bookmark approval return, a 403 during renewal, a direct guest denial, confirmed and unconfirmed closure, 410, the runtime limit, a lost stream, service and network failures, a late denial after closing and a clean reopen. The 320-pixel viewport check used desktop Chrome. Live sign-in, a physical phone, the real Selkies stream and guest shutdown with this new page remain for the [next run](PILOT-PLAN.md#check-what-the-employee-sees).

**2026-12-21 · [Live employee bookmark](#assigned-desktop-with-a-recurring-directory-check).** NetBird accepted the Google login. The live Directory check authorized one assigned clone and the restricted Proxmox token started it. The launcher was ready after 21 seconds. After a timeout fix the warm VM completed Google MFA, native consent, one broker exchange and a confirmed Flutter provider dashboard login and one audited empty search. Expiring the approval closed the session. The successful dashboard and the cold boot were two separate runs.

**2026-12-21 · [Google Directory provider check](#google-directory-provider-check).** After the administrator's change, Google reported both enrollment and enforcement on. The NetBird Desk 01 assignment check also passed. These two initial checks ran separately. The later assigned run used both checks together.

**2026-12-21 · [Assigned VM cold boot and bookmark](#assigned-vm-cold-boot-and-bookmark).** The signed-out bookmark required NetBird sign-in. Two operator-started boots after the fix reached the assigned VPN address in 19.4 and 17.3 seconds with no launcher restarts. The broker denied the guest without a Directory decision.

**2026-12-21 · [Live Google sign-in to Flutter over NetBird](#live-google-sign-in-to-flutter-over-netbird).** The provider app completed an audited search in an empty clinic. That test used the isolated guest driver. The assigned desktop run below tracks the real broker and viewer separately.

**2026-12-20 · Synthetic desktop and media labs.** The [managed session checks](#managed-session-checks-on-2026-12-20) exercised an advertised VPN route, protected capture permissions, normal hang-up and forced disconnect. Three earlier [protected visits through Selkies and Tailscale](#vpn-workspace-calls-on-2026-12-20) used temporary guest routing. Separate tests covered assigned desktop launch, resume, profile cleanup and four concurrent guests. These desktop and media tests used synthetic identities. The [Google claim check](#alienware-google-claim-observation) used a real Workspace browser session without signing in to an OpenEMR staff account.

## Source revisions

| Project | Revision and purpose |
| --- | --- |
| RoyalVNC | The version of `examples/openemr-kiosk` containing this record. Run `git log -1 --format=%H -- examples/openemr-kiosk` at the repository root before retesting. |
| app-flutter-openemr | `codex/kiosk-wasm`, based on `a1817618`. Use `99f55616` for the login benchmark, `0f4ba649` for the two-role visits and `480846c4` (includes `f8fb51db`) for the provider web path check. |
| Telesalud | Early demo `a1997ca`. Policy `dd4158d` integrated at `96fc6fb`. Provider cleanup fix `b705e1f` with Practice Stack scheduler mount `abb7cc27f`. |
| Media fixtures | [prepare.mjs](tests/media/prepare.mjs) pins lib-jitsi-meet `9419dc17` and verifies the browser fixture. The offline practice-stack verdict test ran at `f9858ab0`. |

These commits live in separate repositories. Check each revision locally with `git show -s <revision>`. A RoyalVNC checkout alone does not supply the other code or a running environment. The saved VM template predates the dual Flutter build. Raw logs, VM backups, generated front ends, deployment settings and the optional Git bundle stay outside version control. See [rebuild the template](proxmox/README.md#rebuild-the-template-from-scratch) if the local archive is unavailable.

## What passed and where it stops

| Check | Observation | Reproduce |
| --- | --- | --- |
| WireGuard and TigerVNC | Keyboard and pointer worked over a same-VM tunnel. NetBird's dashboard viewer rejected the configured VNC security subtype. The browser path uses the NetBird proxy and Selkies. | [VNC](README.md#what-worked-in-the-lab) · [Browser](browser.md#repeat-in-an-isolated-lab) |
| Proxmox and NetBird | Two separate Arm64 clones and a restore worked. One local SSO identity woke an assigned VM. Three overlapping requests made one start task. An early blank page needed refresh. Two later cold launches showed login in about 68 and 61 seconds. | [Clone](proxmox/README.md#what-ran) · [Wake and reconnect](proxmox/workspace.md#test-and-operate) |
| Session isolation | Four separate viewer sessions retained distinct typed test names. Ending one left the others intact. Wrong identities returned 403 and stale requests 410. Profiles and grants cleared. This used fixture identities and stopped before login. | [Four desktops](tests/media/README.md#independent-flutter-login-check) · [Launcher checks](launcher/README.md#live-checks) |
| Google MFA on Alienware | The linked provider's first check and silent repeat both lacked MFA before two-step verification. After the change, both confirmed recent MFA. A silent check over five minutes later classified it as stale. The observer created no staff session or desktop grant. | [Live checks](#alienware-google-claim-observation) · [Repeat procedure](sso/oe-module-workspace-sso/README.md#check-claim-delivery-without-staff-access) |
| Live Google sign-in to disposable OpenEMR | A fresh Google MFA event passed the silent callback. After consent, the broker redeemed one code and the clinician searched an empty FHIR patient list. Anonymous access failed. | [Results and repeat procedure](#live-google-code-exchange) |
| Power and broker | A shortened 60-second idle test shut down an unused guest after the session and admin login ended. Launch was blocked during shutdown. Idle power-off defaults to disabled. EC2 checks used SDK stubs. | [Idle shutdown](launcher/README.md#optional-idle-shutdown) · [EC2](ec2/README.md#start-without-aws) |
| Flutter startup | [65 early](proxmox/flutter-a32344e7.csv) and [35 later](proxmox/flutter-99f55616.csv) completed launches, plus one nested-VM timeout. In a [12-launch repeat](proxmox/repeat-99f55616.csv) on M4 Chrome 159, median navigation to first frame was 197 ms on skwasm and 512.5 ms on JS. Direct Debian Xvfb selected JS and measured 1,035 ms in the earlier comparison. | [Build, timing and host effects](proxmox/startup.md#records-and-repeat-procedure) |
| Synthetic media | In [20 short windows](tests/media/arm64-20261220.csv) across two and four VMs, zero transform errors, 480/480 incoming tones and 1,920/1,940 playback windows. With four moving 720p sources the kiosk service averaged 0.358 cores per guest and peaked at 396 MiB sampled. These omit viewer CPU and use loopback traffic. | [Media setup](tests/media/README.md#reproduce-the-standalone-probe) · [Measurement scope](tests/media/README.md#concurrent-sessions-on-arm64) |

**Capture and trust boundary.** The viewer sends camera and microphone to the VM over Selkies. The VM runs the Jitsi endpoint and can see the chart and clear media. The fixture used two peers in one guest with a shared test key. It did not exercise conference signaling or key distribution. After guest hang-up the viewer microphone stayed open for up to 11.06 seconds. **End session** released both tracks within 0.51 seconds. The managed launcher now limits disconnected sessions as described below. Manual grants have no equivalent expiry.

## Repeat the local checks

From `examples/openemr-kiosk`, with Python 3.13, boto3, google-auth and requests, run the following without provisioning any machines.

```sh
python3 -B -m unittest discover -s tests -v
node --check tests/startup.cjs
node --check tests/media/prepare.mjs
```

- **Kiosk** passed 48 tests on macOS and Debian Arm64 including renewal, revocation, device monitoring, broker reassignment, EC2 stubs and idle shutdown. For the expanded suite including [account checks](#desktop-account-checks-on-2026-12-20), run `uv run --no-project --python 3.13 --with boto3 --with google-auth --with requests --with pyjwt --with cryptography python -B -m unittest discover -s tests`.
- **Flutter 3.50.3** passed 17 app tests, 6 browser tests each on JS and Wasm, and 65 Customizer tests. Both isolated web releases had the expected role, dummy OAuth client, dummy backend and both compilation targets. The nested Chrome fixture received audio and advancing video on each path. The unrelated child could capture without the visit policy and was denied both devices with it. Repeat the commands in the app repo's `tool/TELEHEALTH-MEDIA-PROBE.md` under **Browser visit frame**. Keep the login fixture and the two dummy releases out of demo deployments.
- **Telesalud** passed 7 PHP tests with 70 assertions and 5 Node tests. Chrome passed success, wrong identity, error, leave and timeout on a saved managed web bundle with conference join intercepted. Follow `jitsi-docker/managed/README.md` in that repo. Rebuild against the actual deployed Jitsi version before qualifying it.
- **Practice Stack** passed 17 verdict tests and 9 synthetic driver tests at `e722a96be` on Alienware. From its root run `python3 -B tests/test-jitsi-vc-verdict.py` and `python3 -B tests/test-jitsi-synthetic-visit.py`. The OpenEMR tunnel at `117a4d9` confirmed authenticated demo mode, verified TLS and the shared SimClinic clock. The full offline tunnel suite passed on retry after an interrupted run under high disk load.

## Direct encrypted call on 2026-12-20

Two wall-dated attempts reached patient check-in without registering the provider. The second observed the provider's managed encryption readiness followed by an error. The service was checking admission on the simulated date, 2028-04-11. SimClinic `76bcb4ef` supplies one clinic instant to the scenario. Its clock and visit tests passed on macOS and Linux.

The next attempt used the updated time helper and Practice Stack's synthetic visit driver with extra frame and network observations. Telesalud's service clock matched before and after the call. Chrome 159 loaded the protected API v1 and frame for both roles with verified TLS. The desktop host ran both browsers, using generated media in a disposable Telesalud room with no OpenEMR patient link. The Telesalud checkout was `a1997ca` and Jitsi Meet Web reported `1.0.9644-1`.

| Peer over 16 seconds | Audio bytes received | Video bytes received | Frames decoded | Frames encoded |
| --- | ---: | ---: | ---: | ---: |
| Provider, moderator | 67,348 | 539,209 | 322 | 321 |
| Patient, participant | 65,198 | 894,805 | 321 | 321 |

Both peers reported E2EE enabled, P2P inactive and advancing audio and video in both directions on stable streams. JVB reported one conference with two endpoints. Both selected UDP 10000 over the host's Docker meeting bridge. This path did not exercise WireGuard. Telesalud recorded check-in and start. Both browsers hung up, the bridge released the conference, and the temporary room was removed. The driver did not request recording. This check did not run the full appointment, consent, clinical completion, notification or server recording audit workflow. Flutter, Selkies and physical devices remain separate checks.

## VPN workspace calls on 2026-12-20

**What crossed the VPN.** A Chrome 159 Selkies viewer on Alienware supplied the provider's synthetic camera and microphone. Selkies 2.3.1 ran in a Debian 13 Arm64 VM on the Mac (2 vCPUs, 3 GiB). The viewer and HTTPS sites used loopback SSH forwards over Tailscale. The guest's Jitsi media used UDP through Lima NAT and the Mac's Tailscale connection to Alienware's published JVB port. The patient ran in a separate Chrome 159 profile on Alienware and reached JVB over Docker. Jitsi E2EE terminated in the guest and patient browser. The guest could access clear media.

The guest ran Chromium 156 and the Flutter 3.50.3 dual web build on its JS fallback. A temporary entry point opened the provider's `TelehealthWebViewScreen` from `0f4ba649` directly. Each visit used a fresh disposable Telesalud room, the same demo revisions and SimClinic clock as the direct call, verified HTTPS, browser test permissions and recording disabled. Both roles used the protected frame and reported E2EE enabled with P2P inactive. Browser automation drove the visit controls. There was no employee login, assigned launcher, schedule, clinical completion or NetBird proxy in these calls.

**Seven attempts.** Mapping several bridge candidates to one VPN destination carried media once, then stalled. Two attempts mapping only the isolated `meet-jitsi` address also stalled. In all three stalls the provider's ICE pair succeeded on the bridge's `web` interface and validated on a different address. JVB logged `No valid socket` during DTLS setup. Patient check-in alone did not resolve this. One earlier provider-first attempt also returned HTTP 409 on patient presence and had no recorded check-in. Retest that order separately. The first call ended before provider release was confirmed.

For attempts 5–7 the guest mapped only the bridge's `web` candidate, matching Docker's actual UDP forwarding destination. All three used confirmed patient check-in before provider entry. No bridge, application or shared network configuration changed. Each had one moderator, one participant, one two-endpoint conference and increasing audio and video counters on stable streams. Counts below are from the final stable samples and from a separate 88-second UDP observation on Alienware's `tailscale0`, filtered to the Mac and bridge port.

| Attempt | Provider decoded / encoded in ~16 s | Patient decoded / encoded in 24 s | VPN packets to / from JVB | Additional checks |
| --- | ---: | ---: | ---: | --- |
| 5 | 322 / 241 | 360 / 480 | 2,505 / 3,906 | Both tones arrived. A probe picked a receiver without frames, so the color check was inconclusive. |
| 6 | 241 / 240 | 360 / 361 | 5,406 / 5,158 | Patient displayed red 199 times and green 183 times. Viewer displayed blue 45 times and yellow 43 times. The steady 440 Hz tone met the patient threshold in only 27 of 400 samples. |
| 7 | 241 / 240 | 355 / 360 | 2,528 / 2,801 | With pulsed audio, the patient detected a source frequency in 199 of 200 samples across five intervals. Both video patterns reached their destinations. |

In attempt 7 the provider received 89,022 audio bytes and 181,879 video bytes. The patient received 133,321 and 423,048 respectively. The patient displayed 100 red and 100 green samples. The viewer displayed 22 blue and 22 yellow samples in 50 checks and detected 810 Hz in 264 of 436 playback windows including setup. These detectors confirm delivery. They cannot measure intelligibility or packet loss. The cause of the weak steady-tone result remains open.

**Cleanup and limits.** On attempts 5–7 the provider released presence and JVB released the conference. The viewer microphone was still live after the patient left. Stopping the kiosk ended both tracks and removed the profile. We removed the disposable rooms, grants, routes, certificates, test services and forwards, then stopped the VM. The final Telesalud page lacked its camera and microphone `Permissions-Policy` header. The Flutter test host set its own policy. The follow-up below exercised the deployed header and advertised VPN candidate.

## Managed session checks on 2026-12-20

**Route and browser policy.** The demo retained its desktop and emulator candidates and added the bridge host's VPN IPv4 address to the local deployment configuration. The provider used a nominated UDP 10000 pair to the VPN address with DTLS connected and no guest translation rule. The selected route briefly differed during setup on one call, then stayed on the VPN throughout the measured sample. This configuration advertises a candidate and does not enforce a VPN-only path. The protected visit returned the expected camera and microphone `Permissions-Policy` after proxying. Chromium allowed the configured meeting origin and denied an unrelated HTTPS origin.

**Setup.** We used the Flutter visit screen directly, SimClinic's canonical instant, a disposable Telesalud room, patient check-in first, the Debian VM, Selkies 2.3.1 and synthetic media. The managed viewer ran in a separate browser on the guest with a test proxy identity. Gunicorn, systemd, the actual viewer stream, two Jitsi endpoints and the remote demo bridge were live. Both roles reported E2EE enabled and P2P inactive. This isolated guest cleanup from Google, NetBird SSO and a physical viewer. An initial driver failure happened before provider entry. A later startup returned 503 when systemd reset the signal directory permissions. Moving the permission change into the monitor fixed the clean launch.

| Action | Result |
| --- | --- |
| Normal call on the updated launcher | Provider decoded 189 and encoded 187 frames over 12.63 s. Patient decoded 270 and encoded 271 over 18 s. Audio and video byte counters increased in both directions. |
| Hang up, keep charting | The last viewer track ended within 5.10 s of the provider end action in the clean run, compared with 11.11 s before the monitor. The replacement viewer denied both inputs and continued answering stream checks. End session returned 204. These individual observations are upper bounds. |
| Stop and resume inputs | Manual stop ended both tracks within 450 ms in the capture probe. Re-enabling allowed capture. Reopening the same guest within the grace period started with inputs blocked. |
| Drop the viewer | A launch without renewals stopped by 32 s. Navigating away after a successful renewal also stopped the kiosk, cleared its profile and emptied the guest grant table. |
| Revoke during an encrypted call | The guest stopped in 1.26 s on the diagnostic run and 0.21 s on the repeat. Both tracks ended. Status and relaunch were denied with HTTP 403. The diagnostic patient sample had no inbound frames after interruption and failed the continuous-media criterion. On the repeat both peers had media before revocation. |

**Provider presence.** The diagnostic run left attendance set after the scheduler removed the last lease. The scheduler had no SimClinic clock mount and its room check used the wall date. Two regression tests reproduced the missing transition and failure to preserve retryable work on invalid clock input. Telesalud now takes one service instant for room validity, while the 90-second lease still uses elapsed real time. The scheduler gets the same read-only clock mount as the app. The local PHP run passed 85 tests with 994 assertions and one PHPUnit deprecation. The Linux clock and presence suites passed 28 tests. Four Compose graph checks passed.

**Live retest.** Immediately after revocation, the synthetic room still had one lease and provider attendance. The lease deadline was 14:18:01 Eastern, one second after the scheduled sweep. The 14:19:01 sweep ran without manual intervention. By 14:19:05, about 149 s after revocation, both the lease and attendance were gone. The VM had already stopped the desktop and released the devices. This was a delay in the room's presence indicator. The harness then deleted the synthetic room. JVB reported zero conferences and HTTP 200 health. We removed the test grants, forwards and profiles and stopped the disposable VM.

[Repeat the checks](tests/media/README.md#repeat-the-vpn-workspace-check). The lab applied the PHP changes to the running app and scheduler as separate image layers. Include the Telesalud revisions and the Practice Stack scheduler change in a normal rebuild and repeat the checks before relying on a fresh deployment. Real sign-in, automatic account revocation, schedule entry, device indicators, mute behavior and sustained call quality still require testing.

## Fleet maintenance test on 2026-12-20

We ran the [controller](maintenance/README.md) in a disposable Debian 13 arm64 Lima VM with a synthetic assignment. A local WireGuard interface hosted the real Gunicorn broker. A restricted SSH command on a local test address read the package inventory. Neither cloud provider nor a live NetBird deployment was involved.

| Check | Result |
| --- | --- |
| Live Debian tracker and CISA KEV comparison | 463 packages before the Debian upgrade and 464 after. The kernel changed from `6.12.111+deb13-cloud-arm64` to `6.12.122+deb13-cloud-arm64` after reboot. Both scans included Chromium `156.0.8078.159-1~deb13u1`. |
| Coverage | KEV source matches fell from two to one. The remaining [OpenSSH advisory](https://security-tracker.debian.org/tracker/CVE-2026-123158) blocked qualification. The old kernel was still installed and accounted for 3,688 of 3,692 source-version matches with a listed fix. 124 source names had no tracker entry. These counts do not establish exploitability. |
| SSH and service behavior | A changed lab host key caused a cached result until the operator verified and re-enrolled it. A systemd test unit remained active through drain, reported idle after shutdown and logout, and could start again after release. This used a stand-in for a desktop process. The real broker acknowledged its loaded assignment after restart. |
| Upstream notices | The first 30-day import reported 225 updated notices across the watched projects. An immediate repeat returned zero new notices. Applicability requires manual review. |

Repeat with the controller's install and scan procedure. Compare a pre-update inventory with the same isolated guest after the distribution upgrade and reboot. Verify the actual running kernel separately from other installed versions. Run the offline tests before trying a second enrolled guest. The switch and rollback tests used temporary assignment files and mocked guest/provider outcomes. A complete replacement with two real peers, a NetBird route change, active media and operator alerts remains outstanding.

## Desktop account checks on 2026-12-20

The [mobile pilot](access/README.md#mobile-connectivity) uses NetBird throughout with Google Workspace as the identity provider. Keep the optional Defguard compatibility checks below separate from mobile acceptance.

| Check | Observed result and limits |
| --- | --- |
| Alienware practice-stack | The earlier verifier expected the old location MFA field. At `0b07c3da9` on `codex/dod-defguard-oidc`, 38 practice tests passed. Read-only verification of Core 2.2.1 found a Google provider, an external OIDC MFA flow, automatic account creation and sync off and the three expected relay access rules. The role check accepted the intended pilot account and rejected incorrect ID or email. The pilot's VPN endpoint is loopback only. |
| Workspace credentials | OpenEMR's demo had the provider sync module and a Google service account. Its delegated Workspace subject was empty. We did not use the OpenEMR or Defguard credentials for desktop authentication or change any accounts. |
| Mac | 63 offline tests passed. Synthetic Directory and role responses covered account suspension, changed identity, MFA settings, removed membership and failure of the optional reader during mixed use. Guest tests covered denial during startup, renewal and background monitoring. |
| Debian 13 Arm64 | 12 access tests passed. The optional Google library test skipped on this guest and passed on Mac. Both service and timer pairs passed systemd verification. Temporary network-isolated services with dummy credentials and distinct Linux users each saw only their own credentials. A third user could read both decisions and could not write them. A real Gunicorn HTTPS broker and guest client passed with Google-only and combined fixture decisions, including withdrawal, missing roles, expiry, reinstatement, wrong CA, removed assignment and stopped broker. |

Repeat the HTTPS test as a regular sudo-capable user on a disposable Linux guest with Python, Gunicorn, OpenSSL, iproute2 and util-linux. Run `./tests/check-access` from this folder. The harness uses a private network namespace and temporary certificates. It exercises the broker path without contacting any provider or using a VPN. Run `systemd-analyze verify access/dod-{access,defguard}.{service,timer}` in Bash to check the units.

No directory services were deployed. Live Google SSO, delegated Directory reads, offboarding during an active call and [physical iOS and Android tests using NetBird](access/README.md#mobile-connectivity) remain open. The separate Defguard experiment has not exercised dedicated token polling.

## Private NetBird pilot on 2026-12-20

On Linux amd64 we ran the [isolated pilot](netbird/README.md) with NetBird 0.85.2 and dashboard 2.103.1. Only the loopback HTTPS port was published. Four disposable Linux peers registered. The first TCP fixture needed stdin forwarded to the listener. After that fix, mobile to frontend on 443 and guest to broker on 8445 worked before and after denied connections to live listeners on 8444.

The first private proxy check returned 502. Management could not reach its localhost issuer from its own container. Sharing the edge network namespace fixed discovery. We repeated the TCP checks and verified TLS and HTTP 302 redirects to NetBird sign-in for all four protected paths. The final inventory contained no peers, setup keys, unrevoked proxy tokens, proxy clusters or services. Setup token issuance was off. The Mac suite passed 71 tests, including eight offline checks of account settings, policy drift, private files and Google registration.

We also requested a NetBird device code using the public CLI client and verified the local confirmation form. The code lifetime was 300 seconds. Before approval, the token endpoint returned HTTP 400 with `authorization_pending`, no tokens and no enrolled peer. The expanded Mac suite passed 73 tests.

The private server now has a dedicated Google OAuth web client in an existing internal Workspace project. We checked the registered client ID against the download, the login link, the redirect to Google, the exact localhost callback and the three identity scopes. No existing VPN client registration or public listener changed.

A proxy rerun after provider setup timed out during Docker startup. The original cleanup missed one created container because Docker had yet to return its ID. We removed the container, changed cleanup to use unique per-run labels and allowed more time for startup. All four routes passed on retry. No test containers, peers, setup keys, active proxy tokens, proxy clusters or services remained. The Mac suite passed 77 tests.

The Mac reached the issuer through a loopback SSH forward with TLS validated against the pilot certificate. Chrome used an approved exception for that self-signed localhost certificate. A Workspace user completed Google's callback and reached **Waiting for Approval**. The server recorded a regular user pending approval, with no automatic groups or enrolled peers. We signed out of NetBird and closed the tunnel. The account had two-step verification enabled. Google reused an existing session, so we saw no fresh MFA prompt.

These services used synthetic targets without a live desktop backend. The [later provider check](#linked-provider-and-desk-01) tested Google sign-in and account approval separately. Assignment enforcement through this proxy, mobile enrollment and an authenticated end-to-end visit remain unverified.

## Provider web path check on 2026-12-20

The Mac built **Developmental On Demand App Provider** with Flutter 3.50.3 using the Customizer release wrapper and an explicitly selected project. We copied only selected nonsecret identity, artwork and site settings into a disposable export. The project used site `default`, test client `demo-provider`, an intentionally unreachable OpenEMR URL `https://clinic.invalid/openemr` and a separate test web path `/staff/`. These paths exercise two different prefixes. They are not deployment settings. The local primary checkout has Google enabled, but the ignored deployment file was absent from the Wasm worktree.

1. The release manifest, package, public client ID and web configuration matched the selected build. Chrome on macOS loaded Wasm and skwasm. With outbound requests blocked we observed one availability request to `/openemr/oauth2/default/workspace-google/status` carrying the expected client ID and `/staff/oauth-callback.html` redirect. The Google plugin attempted its external script. We observed zero Firebase script requests.
2. We [staged the exact output](README.md#stage-a-provider-build-from-build-customizer) into a temporary directory in the local Debian arm64 Lima guest. Under Xvfb at 1280×720, Chromium 156 loaded `/staff/main.dart.js`, Chromium CanvasKit and the packaged configuration from the loopback server. The callback file returned 200 and matched the release byte for byte. There were no local 404s. The provider sign-in page showed ordinary OpenEMR login with no Google option while discovery was unavailable. No credentials were submitted. We removed the temporary files, verified the installed benchmark entry page hash was unchanged and stopped the VM. The saved image was not rebuilt.
3. Local suites passed 81 kiosk checks on Python 3.13, 384 Customizer checks (5 skipped), 49 Flutter checks, 27 Chrome checks across three client configurations and 151 OAuth session checks (1 skipped). The build wrapper passed five checks with PowerShell skipped. The experimental server patch applied and reversed cleanly against the relevant upstream files at `cd29625c2d7140a6c722d5f7e950b1b5c98db302`. PHP syntax checks and 67 offline policy and template checks passed. No server was patched.

**What remains.** Stock OpenEMR [rejects public dynamic registration for user scopes](https://github.com/openemr/openemr/blob/cd29625c2d7140a6c722d5f7e950b1b5c98db302/src/RestControllers/AuthorizationController.php#L350-L357). Confirm a supported staff web client and exact redirect before live testing. The earlier NetBird login ran outside the guest. Repeat in guest Chromium with a synthetic provider and a denied user, then check MFA, consent, callback handling, authorized API access, logout and revocation. This run provides no evidence of automatic sign-in from NetBird.

## Assigned desktop SSO

**2026-12-20, local component checks only.** Flutter `5ef22a94` on `codex/kiosk-wasm`, Customizer `ci/profiles/desktop_on_demand_provider_web.json`, Flutter 3.50.3, synthetic `demo-provider` client and `https://clinic.invalid/openemr`. The [setup and rollback guide](sso/README.md) describes the private settings and remaining live checks.

| Check | Observed result |
| --- | --- |
| Broker, launcher, staging and regression suite | 93 Python tests passed. Six simultaneous claims led to one exchange. Wrong proxy, Google ID, staff UUID, audience, grant, browser, session or scope failed. Revoking access or ending the lease during exchange withheld the response. A second viewer could not reopen an active SSO desktop. |
| OpenEMR | The experimental patch applied and reversed cleanly against the relevant unmodified files from `v8_6_0`. Four patched PHP files passed syntax checks. The 44 offline policy and Twig checks used the real Google client URL builder, synthetic claims and a real ClientEntity. They did not verify a live Google token or run the controller against a database. |
| Browser callback | The test authorization code with the provider manifest produced an 8,160-byte request line. Gunicorn 27.0.1 rejected a larger test line with 414. With a synthetic redirect, Chrome, the real broker WSGI code and normal Gunicorn limits, the callback instead posted 8,605 bytes to the same origin, then the test viewer bound the session. The proxy, identity service, VM readiness and screen stream were fixtures. |
| Flutter | 62 tests passed, one skipped. Analyzer reported an existing Material import deprecation. Fresh Chrome profiles exercised the staged release under `/staff/`. Denial made one request and stopped. The approved synthetic token reached the provider dashboard with the expected UUID on Wasm and also saved the UUID with the JavaScript fallback forced. The scoped page blocked Google scripts in the VM. The ordinary release retained the Google availability check. External network calls were blocked. |

Run the kiosk checks here, and follow the [OpenEMR test steps](sso/README.md#prepare-a-disposable-server). For Chrome use `puppeteer-core` on the Node search path and `CHROME_BIN` pointing to Chrome. The browser harness uses dedicated loopback ports 8765 and 8766 and requires the synthetic release staged with `--handoff` at `/tmp/dod-web/staff`.

```sh
uv run --no-project --python 3.13 --with cryptography --with boto3 --with google-auth --with requests --with pyjwt \
  python -B -m unittest discover -s tests
node tests/launcher-sessions.cjs
node tests/desktop-login.cjs /tmp/dod-web/staff "$project/assets/config/oauth-client-profiles.json"
```

**At the component test stage** the live demo, NetBird, Google Workspace and saved VM image were unchanged. The later [observation](#alienware-google-claim-observation) used the demo. The pilot Google primary email differs from the OpenEMR staff link. Verify that the identities belong to the same synthetic employee or provision a matching test pair. Confirm Google consent in the same browser, real OpenEMR MFA and consent, a provider API read, audit attribution, offboarding, token revocation, media and actual mobile connections.

## Stock OpenEMR module lab

**2026-12-20, synthetic local integration.** Both fresh installations of stock OpenEMR `v8_6_0` passed with PHP 8.5.11 and MariaDB 11.4.13 on macOS. The native module manager discovered, installed, enabled and disabled the [workspace module](sso/oe-module-workspace-sso/README.md). No core patch was applied.

| Setup | Result |
| --- | --- |
| OpenEMR at the web root | The existing broker accepted the three-scope grant. The callback fragment measured 1,057 bytes. |
| OpenEMR under `/openemr` with the Flutter provider manifest | OpenEMR granted all 133 requested scopes after excluding `offline_access`. The fragment measured 8,101 bytes. With the installer role, the guest token read the matching synthetic Practitioner. An anonymous read failed. OpenEMR logged the expected staff ID and OAuth client ID. |
| Same 133 scopes, Clinicians group only | After changing the fixture role and signing in again, the new token could search the empty patient database. The administrative Practitioner read returned 403. OpenEMR attributed the allowed read to the same staff ID and client. |
| Both | The configured MFA check and native consent screen preceded the code exchange. The guest received a 3,600-second access token without ID or refresh tokens. A second guest redemption and reuse of the code failed. Cancelling consent produced no grant. Neither the pending browser session nor the code cache retained a reusable module login. |
| Refusals and regression | Wrong signing key, subject, email, domain, audience, nonce, state, expiration, CSRF, missing or changed enrollment, wrong TOTP, locked or inactive staff, disabled client, altered scope or redirect, and premature consent failed. A normal client reached the password screen. With the pilot switch off the workspace route returned 404. All 93 kiosk tests and 44 separate fallback patch checks passed. |

### Conditional Google MFA

The [per-client MFA policy](sso/oe-module-workspace-sso/README.md#google-mfa-policy) passed on both fresh installs. In the three-scope run and the 133-scope Clinicians run, a signed synthetic Google token with `amr` containing `mfa` and a recent `auth_time` led directly to consent. The 133-scope administrator run omitted the two optional claims and completed the local OpenEMR TOTP challenge before exchange.

- The default mode did not request optional claims. Observation requested both, recorded the decision and still required TOTP. A configuration change during consent invalidated the attempt.
- An absent, malformed, future or stale MFA signal required TOTP. A wrong identity, invalid signature, wrong state, wrong nonce, replay or disabled staff account stopped the request. The accepted Google path left the existing local failure count intact.
- The harness advanced OpenEMR's clock in isolated CGI requests. Expiry at the five-minute cutoff, either before displaying consent or when approving, returned the user to the local challenge. An earlier ID token expiry had the same effect. The expired form could not issue a grant. Cancellation at the cutoff returned `access_denied`.

**2026-12-20, Google configuration.** The Alienware demo's full `google_signin_client_id` matched both Flutter Build Customizer defaults and the **Developmental On Demand Auth** web client in Google Cloud project `openemr-463113`. We enabled **Session age claims** and **Authentication strength claims** in that project. Google confirmed the save and a fresh console tab showed both switches on. The internal audience, NetBird project and OpenEMR authentication policy were unchanged.

### Alienware Google claim observation

**2026-12-20, real Google Workspace session.** Installed and enabled the module with OpenEMR's native module manager on the local Alienware demo (8.6.0, PHP 8.5.13). The eight runtime files matched the Mac source checksums. Discovery also registered two hidden staging directories as disabled entries. We removed those new registrations and matching ACL section rows in a transaction and kept the directories intact. The final count was 41 modules and 41 sections, up from 40 of each. The module lives in the demo's custom module volume. Verify it again after a stack rebuild.

The [CLI observation](sso/oe-module-workspace-sso/README.md#check-claim-delivery-without-staff-access) used a separate Google web client, **DesktopOnDemand OpenEMR observation**, in the confirmed project. Its sole redirect was `http://localhost:18446/workspace-return`. The shared web client's redirects and secrets were unchanged. The first callback exposed Chrome's opaque origin for the Google form POST. We bound the response to a unique start, state, browser cookie and nonce, requiring cross-site document navigation for an opaque origin.

| Check | Observed result |
| --- | --- |
| Silent before consent | Google required interaction. |
| Interactive sign-in | Approved email sharing for Developmental On Demand. OpenEMR's CLI verified the Google signature and received both `amr` and `auth_time`. The methods did not include `mfa`. |
| Silent repeat in the same profile | Google reused the session without another prompt. Both claims were present again. The policy returned `no MFA confirmation`. |
| Access boundary | The CLI issued no OpenEMR login or desktop grant. Web pilot mode was off, OAuth discovery returned 200 and the native login page returned 200 directly on the backend. The observer script was blocked over HTTP. The container remained healthy. |
| Regression | 96 kiosk tests passed. The three-scope and 133-scope labs passed, including signed synthetic observer tests for recent and stale MFA, wrong account, audience and nonce. |

**Fresh browser follow-up.** After a separate Google account sign-in in Incognito, the first silent request returned a Google error before token verification. The original receiver grouped interaction, consent, sign-in and denial errors, so the exact reason is unknown. The window closed before an interactive retry. A read-only check confirmed that the active demo provider's Google sign-in and email fields match one another. The NetBird pilot address did not match any staff username, email, direct email or Google sign-in field. Staff matching occurs outside the observer.

The receiver now distinguishes known Google errors and supports an automatic, browser-bound silent repeat after the first verified response. It waits for a click on the start page before it starts the verifier. All 99 kiosk tests passed, including the start page and rejection of a different browser, a replayed state and an old cookie.

**Linked provider, negative control.** The operator confirmed that Google two-step verification was off for the provider account. Starting at the observer URL in a new Incognito window, the provider completed the interactive Google sign-in. Alienware verified a signed ID token for the expected email. The automatic silent repeat succeeded in the same browser. Both tokens contained `amr` and `auth_time` and both checks reported `no MFA confirmation`. This confirms that the presence of both claims by itself does not qualify a session as MFA. The observer did not sign the provider into OpenEMR or issue desktop access.

**Linked provider, after enabling two-step verification.** One attempt timed out and the old tab showed a refused callback. It produced no MFA decision. We opened a new observer request in the same Incognito session. Alienware verified the Google signatures, expected provider address and both claims on the initial request and the automatic `prompt=none` repeat. Both returned `observed recent MFA`. The second request needed no further interaction. This demonstrates that the module can recognize recent Google MFA from a reused browser session. The observer did not measure the number or type of prompts during the original Google login.

**Live expiry check.** More than five minutes after the two positive results, a new `prompt=none` request in the same Incognito session returned a valid Google signature and both claims. The observer reported `stale evidence`. Silent reuse of the Google session did not restart the five-minute window. This checked the decision after expiry. The exact boundary and the local authenticator prompt were exercised separately in the synthetic module lab.

The observer alone checks Google claims. Use a verified synthetic pair and the [full observation procedure](sso/oe-module-workspace-sso/README.md#verify-with-a-live-google-client) to test staff access.

### Linked provider and desk 01

**2026-12-20, isolated pilot.** The Google address linked to the active demo provider signed in to NetBird in the same browser profile. After consent for name, profile picture and email, the user reached **Waiting for Approval**. We approved only this regular user, assigned exactly `DOD users` and `DOD desk 01` and saw device onboarding. The [read-only assignment check](netbird/README.md) passed. The other account remained blocked and pending with no groups. There were zero enrolled peers, setup keys, proxy services or proxy clusters.

| Component | What ran |
| --- | --- |
| OpenEMR 8.6.0 | Registered a **disabled** private authorization-code client using the native registration endpoint. Its only redirect is the lab address `https://desk.workspace-test.invalid/workspace/callback`. The installed validator accepted all 133 provider scopes after dropping `offline_access`. Discovery advertised `user/MedicationDispense.rs` for the requested `user/MedicationDispense.read`. The server retained the registration secret outside Git. |
| Build Customizer | Built Flutter revision `5ef22a94` with Flutter 3.50.3, the [saved desk profile](sso/README.md#broker-and-guest), strict TLS and the public client ID. Locked the server to `https://openemr.localhost`, enabled Google and disabled Firebase. Staged both renderers under `/staff/` with the handoff marker. |
| Debian 13 Arm64 test guest | Chromium loaded the Wasm release, skwasm and configuration at `http://127.0.0.1:8765/staff/?workspace=1`. With no active launch grant the launcher returned 204 for preflight and 403 for the single session POST. The request stopped before the broker. No staff session or clinical request was made. The installed guest and saved image were unchanged. |

**Guest API connectivity.** The shared frontend returned 404 to the guest origin's preflight and 204 to the existing portal origin. Its configuration stayed unchanged. We tested the [temporary guest Caddyfile](sso/module-tests/guest-api.Caddyfile) with Caddy 2.6.2 in a disposable guest. The path used a private SSH forward. It did not use NetBird.

To repeat, forward guest loopback port 18447 to the demo frontend's loopback port 443 over authenticated SSH. Supply the verified upstream CA as `practice-ca.crt` and an isolated `openemr.localhost` certificate and key as `local.crt` and `local.key`. Trust the guest CA only in a temporary Chromium profile. Run `caddy run --config guest-api.Caddyfile --adapter caddyfile` from that directory. Forward guest loopback 443 to 18448. From a temporary page on `http://127.0.0.1:8765`, run this check without credentials.

```js
for (const path of ['/apis/default/fhir/metadata', '/apis/default/api/version']) {
  const response = await fetch('https://openemr.localhost' + path, {
    credentials: 'omit', headers: {'Content-Type': 'application/json'}
  })
  console.log(response.status)
}
```

Chromium received 200 and 401 respectively. Missing or incorrect origins, POST preflight and requests for token and patient paths returned 403 at the guest proxy. The fixture strips authorization and cookies. Never deploy it for authenticated access. Stop the forwards and proxy and remove the temporary profile and certificates after the check.

### Google-only desktop policy

**2026-12-21, stock OpenEMR 8.6.0 lab.** Both the three-scope and 133-scope runs completed a Google-only exchange with zero enrolled local authenticators. The lab used locally signed Google fixtures, OpenEMR's own consent and token handling, and the broker's PKCE exchange. Each grant was redeemable once and returned a 3,600-second access token with no refresh token. The clinician's 133-scope token could search the empty patient database. OpenEMR denied the administrative read and recorded the expected API caller. All 100 kiosk unit tests passed.

- Missing, invalid or stale Google MFA, wrong identity, bad signature and lockout failed. Even an enrolled user had no local challenge available under `google_only`. The other policies continued to require enrollment.
- A valid Google session stopped working for this request when the policy or window changed. The test advanced the isolated clock to the MFA deadline and the earlier token expiry, both before and after displaying consent. Each approval attempt failed. Cancellation still returned `access_denied`.
- After a 403 invalidated the pending session, the original test incorrectly expected a second module rejection on a native endpoint. The revised test checks callback replay separately and confirms OpenEMR returns an empty 204 with no redirect for an expired consent resubmission.

**Alienware demo.** Updated the five changed module files after matching the previous deployment. All eight runtime files matched the tested version. A CLI check using the linked provider with no local authenticator passed the Google-only staff checks and failed the `accept_recent` enrollment check as expected. The CLI did not authenticate with Google or create a grant. The container was healthy, the web pilot remained off and the dedicated client remained disabled. The existing account and its MFA settings were unchanged.

**Remaining work for the assigned desktop.** Configure the Google callback for the actual demo hostname and a separate Directory reader. Deploy the broker, assigned guest and NetBird services, and establish an authenticated guest API route. Replace the reserved lab redirect with an approved registration for the actual desktop hostname and rebuild with its client ID. Enable the [Google-only policy](sso/README.md#module-pilot) for the mapped desk, then verify Flutter dashboard access, cross-user denial and revocation.

### Live Google code exchange

**2026-12-21, isolated callback.** Google rejected the local demo's `openemr.localhost` redirect. We registered a separate web client, **DesktopOnDemand OpenEMR pilot**, with only `https://localhost:18449/oauth2/default/workspace-return` in the same project as the ordinary login. The shared and observer registrations stayed unchanged. Both synthetic module profiles passed with the separate desktop audience. The request, token exchange and ID token verification used the dedicated ID. A token for the ordinary login and a client change during consent were refused.

In the first live run Google accepted the code exchange and verified the selected email. The browser session lacked an MFA confirmation. OpenEMR rejected the silent return and issued no grant. This is different from a confirmed MFA event older than five minutes.

**Fresh sign-in passed on 2026-12-21.** In a Chrome Guest session the operator signed in with the expected Workspace account. Google confirmed recent MFA. Stock OpenEMR 8.6.0 with the module accepted a second, silent Google request under the five-minute policy. The disposable clinician had zero local authenticators. The operator approved the native OpenEMR permission screen without entering an OpenEMR password or authenticator code.

- The live test requested only `openid`, `api:oemr`, `api:fhir` and `user/Patient.read`. The larger 133-scope exchange used synthetic Google credentials in the separate module lab.
- The broker redeemed the authorization code over loopback HTTPS with PKCE. OpenEMR issued no refresh token. A second guest handoff returned 425.
- The authenticated FHIR search returned 200 with zero patients. OpenEMR refused the anonymous request and recorded the expected synthetic clinician and OAuth client in the audit log.
- The test exited successfully. The temporary database, certificate and listener were removed. The dedicated Google credential remained private on the Mac. The Alienware module update passed all eight file checks and its web pilot remained off.

To repeat, use the [module lab prerequisites](#repeat-the-module-lab) and a private web client JSON file with mode 0600 outside Git. Only the explicit flag below sends requests to Google. Use a dedicated browser profile and an approved Workspace test account.

```sh
export DOD_LAB_GOOGLE_WEB="/private/path/to/google-web.json"
export DOD_LAB_EMAIL="provider@example.invalid"
sso/module-tests/run-lab --live-google "$archive"
```

Open the one-time URL locally. Verify the temporary localhost certificate against the printed fingerprint. Keep the URL, browser trace and credentials private. Complete a fresh Google sign-in with MFA. The first code exchange verifies the expected Google email and binds its signed subject and hosted domain to one disposable clinician. The module then starts its own silent Google exchange. Review the native OpenEMR permissions. Approval lets the broker redeem one code and try an empty FHIR search. Cancel to stop. The temporary lab exits after a decision or timeout.

The lab drives OpenEMR via local PHP CGI. It holds the OpenEMR session cookie and consumes the reserved desktop redirect in the harness. The browser sees a temporary loopback cookie. The demo account, directory, NetBird, real desktop redirect, Flutter guest and mobile cookie behavior are outside this test. Real deployments require a separately verified staff assignment. Never use the lab's dynamic identity binding in a deployment.

### Live Google sign-in to Flutter over NetBird

**2026-12-21, isolated clinic.** The operator signed in with Google MFA in a Chrome Guest window. Stock OpenEMR 8.6.0 with the staff SSO module accepted a second silent Google request. The native OpenEMR permission page still appeared. No second password or local authenticator was needed. A prior, stale Google session was refused. The test user mapped to a synthetic clinician in the disposable database.

| Check | Observed |
| --- | --- |
| Directory of NetBird users | The approved provider belonged to DOD users and DOD desk 01. The pending user remained blocked and unassigned. The pilot API timed out once under load and passed on retry. |
| Transport | Two temporary NetBird 0.85.2 peers ran in separate network namespaces in one Arm64 Debian 13 VM. The controller on Alienware enrolled them in DOD guests and DOD broker. Guest TCP 8445 succeeded before and after an attempted connection to a listening but blocked 8444. WireGuard counters advanced during the grant exchange. |
| Browser and broker | The full 133-scope provider grant used PKCE, with no offline access or refresh token. The second claim returned 425. The lab verified an anonymous denial separately. |
| Flutter | Chromium 156 loaded the Build Customizer Wasm release at `/staff/?workspace=1`. The [provider dashboard](sso/module-tests/provider-home.png) opened. The app received 403 on the administrative capability check and HTTP 200 for the [empty patient search](sso/module-tests/provider-search.png). The audit log recorded exactly one search for the test term by the expected clinician and client. |
| Cleanup | Removed both peers, both one-use setup keys, network namespaces, temporary listeners and clinic. Verified the assignment again with zero peers and keys, removed the guest files and stopped the VM. |

**Consent regression.** The live form sent 335 fields (17,629 bytes) because a scope can expand into multiple permission controls. The lab originally allowed only 256. The full-profile handler now caps this form at 1,000 fields and 64 KiB. The other endpoints retain their smaller limits. A duplicate POST on the successful run left the browser showing a network error even though the audit and guest checks passed. The revised handler redirects immediately to a cookie-bound progress page. A repeat using the locally signed identity exercised the HTTPS form, wrong origin, excessive field count, duplicate POST, missing cookie, one exchange, guest search and final result. The revised page still needs a fresh live browser check. All 102 kiosk tests passed.

**Scope of evidence.** The Google session began in the OpenEMR test flow. NetBird carried the HTTPS token handoff. A lab adapter connected the guest's real `AccessCheck.claim` to the broker's `Handoff` using a temporary session and asset. A separate private SSH forward carried only the lab API calls. The lab restricted guest API access to the exact origin, bearer, test search and capability read. No Google secret or browser cookie went to the VM. The clinic received no patient data or clinical writes.

The [assigned desktop test](#assigned-desktop-with-a-recurring-directory-check) later used the live Directory check, broker, proxy, desktop lease and VM wake. The shared demo API and mobile viewer remain unverified together. The isolated test uses no permanent desk entitlement. Keep the shared demo disabled until [acceptance and rollback](sso/README.md#acceptance-and-rollback) pass. See [how to repeat the handoff](sso/module-tests/README.md).

### Assigned VM cold boot and bookmark

**2026-12-21, isolated lab.** The Mac hosted Proxmox VE manager 9.3.1 in a disposable Debian 13 Arm64 Lima VM with nested KVM. We restored the saved image, made a full clone with two vCPUs and 2 GiB RAM, and installed the locked Build Customizer provider release at `/staff/`. The broker ran on the lab hypervisor. Use a separate management peer for a deployment. The guest, broker, frontend and test client enrolled with the Alienware pilot as four NetBird peers. The client ran in a Linux network namespace. There was no physical phone.

| Live check | Observed result |
| --- | --- |
| Private HTTPS bookmark, desktop `/workspace`, `/open`, screen root and `POST /workspace/wake` | All five returned 302 to the NetBird issuer with the reverse proxy callback, state and S256 PKCE. A client-supplied identity header did not authorize wake. The clone stayed stopped. |
| Select Google on the NetBird sign-in page for the bookmark and wake routes | Both returned a Google authorization redirect. We stopped before sending it to Google. |
| Operator start with an expiring Proxmox token scoped to VM 2101 | The read-only readiness poll left the clone off. The start call and subsequent guest agent polls verified the clone UUID and enrolled address. On the first boot the tunnel appeared after 19.3 s. The launcher had failed once while waiting for the device and systemd retried after 5 s. |
| After waiting for the interface and pinning the guest address | The same readiness check reported 19.4 s and 17.3 s on consecutive cold starts. The launcher restarted zero times on both boots. These timings end at tunnel detection, before sign-in or first frame. |
| Guest-to-broker HTTPS over NetBird with no current Directory approval | `POST /guest-access` returned 403 before and after reboot. With the final guest registration check deployed, the launcher read the staged provider settings, access stayed denied and neither the screen nor the Flutter server was listening. |

The broker ran in directory mode with handoff disabled. The guest required handoff. No Directory credential or approval was installed. These checks establish refusal without authorization and operator-started wake independently. The 111 local tests covered matching and changed subjects, permission withdrawal while queued, server and client drift, and one-use redemption with test inputs. The [earlier Google and Flutter check](#live-google-sign-in-to-flutter-over-netbird) used a separate, disposable clinic.

**Repeat safely**

1. Check the [pilot assignment](netbird/README.md) and use an isolated [assigned clone](proxmox/workspace.md). Verify the upstream certificates and the actual source address of the reverse proxy on both backends. In this lab that address differed from the frontend peer's own tunnel address. Keep management, launcher and guest ports private.
2. Install [directory mode](access/README.md) before routing traffic. With the clone stopped, check each signed-out route, including the wake POST, and confirm the VM stays off. For the empty-pilot fixture use `check_peers.py --proxy` only before adding users. Preserve the empty-pilot check.
3. Separately time an operator start of the assigned test clone with the restricted management token. Compare the guest agent's `wt0` address to the assignment. On the guest use `systemctl show dod-launch -p ActiveState -p NRestarts`, `journalctl -b -u dod-launch` and `ss -lnt`. With no current decision expect access denied and the kiosk inactive. Never create an approval file by hand.
4. For the outstanding positive test, use an approved Directory reader and a single [matching clinic, broker and guest configuration](sso/README.md#broker-and-guest). Start with the VM off. Complete fresh Google MFA through the employee bookmark, open the desktop, grant consent, verify the correct synthetic clinician and an audited empty search, then check revocation. Measure the click to the first usable frame separately.
5. Remove the run's temporary services, proxy registration, peers, setup keys, Proxmox token and test VM. Close the forwards. We verified zero remaining pilot peers, setup keys, services, proxy clusters and active proxy tokens, with the approved and pending user assignments unchanged.

### Desk 02 guest and synthetic clinician

**2026-12-21, isolated Mac pilot.** Reused the verified December 21 Arm64 guest image, locked provider web release, stock OpenEMR archive and 15 module inputs. The original Desk 01 runtime had already been removed. The new Proxmox manager has a full clone at VM 2102 and a power token scoped to that VM. The private Alienware controller reported the broker, guest and frontend connected in their respective groups. No reverse proxy service was registered in this run.

The temporary clinic had zero patients, one linked active clinician in the Clinicians group and the exact Desk 02 callback for `workspace-test`. The manager and guest verified its TLS leaf. The one-hour, online-only Directory grant selected the tester by primary address. The manager then read the numeric ID independently and checked both 2SV flags, the active account and the guest assignment. No administrator token went to the guest or clinic.

| Real request | Observed result |
| --- | --- |
| Guest using its staged provider registration before starting the reader | HTTP 403 even with the clinical binding loaded |
| Reader started and checked Google | One assignment approved, guest HTTP 204 with sign-in support |
| Reader stopped | Still allowed at 33 seconds since the last decision. HTTP 403 at 46 seconds |
| Reader restarted | Fresh Google read, HTTP 204. An incorrect client or clinic each returned HTTP 403 |
| Manager-side request using the installed broker handoff and current decision | The clinic returned HTTP 303 to Google with the expected callback. The check stopped before browser sign-in |
| End of check | Reader stopped, guest denied, kiosk inactive, temporary administrator client retired. Retained the manager, guest and template |

Lima initially forwarded the local Proxmox API on port 85 to the Mac on all interfaces. The guest agent was stopped and disabled, the host listeners were checked, and the next boot configuration was validated with `plain: true`. The proxy log showed only loopback callers. This does not rule out connections to the earlier forwarded socket. Recheck host listeners on restart before starting either API service.

The current module also passed the 11 isolated provider checks with the test Google transport. The Python suite passed 123 tests. Those checks are separate from the live Directory result. Next, verify the proxy source on each backend and test both directions of cross-desktop denial with the intended accounts.

### Google Directory provider check

**2026-12-21, two live checks.** Each check used a separate temporary OAuth web client in the OpenEMR pilot project, a single loopback callback, S256 PKCE and online access. Google returned exactly `admin.directory.user.readonly` and no refresh token. Each check called [users.get](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users/get) once for the same assigned provider. Both times the primary email matched, the account had a numeric ID, and both suspension and archival were false.

| [Directory field](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users) | Initial check, 08:05 EST | Recheck, 08:55 EST |
| --- | --- | --- |
| `isEnrolledIn2Sv` | `true` | `true` |
| `isEnforcedIn2Sv` | `false` | `true` |

The [earlier MFA test](#live-google-sign-in-to-flutter-over-netbird) measured a specific browser sign-in. The [broker policy](access/refresh.py) also requires ongoing enforcement. The administrator enabled enforcement between reads. The second response passed `google_permits` using the expected primary email and the ID in that response. This exercised the account fields only. The independent ID comparison against a provisioned assignment still needs a live test.

The [NetBird assignment check](netbird/README.md) separately confirmed the active provider's exact groups and that the other user remained blocked and pending. The pilot had zero peers and proxy services. Both temporary clients and their local credentials were removed. No approval was published and no shared clinic settings changed. The subsequent combined test uses a [recurring Directory reader](access/README.md#install-the-google-check), the verified provider binding, the assigned VM and private proxy routes, and a matching test clinic.

### Assigned desktop with a recurring Directory check

**2026-12-21, isolated pilot.** The [temporary reader](access/README.md#temporary-reader-for-the-assigned-vm-test) used a separate online OAuth grant with only Directory user read access. The administrator lookup selected one provider by primary email. Subsequent checks read by numeric ID. Both 2SV flags were true. The production timer and the isolated manager credential were used without domain-wide delegation. The manager hosted the broker and Proxmox in the same disposable VM.

| Check | Observed result |
| --- | --- |
| Provision the assigned clone | Restored the saved image, verified the clone and tunnel address, installed the Flutter 3.50.3 provider build on `/staff/` and installed the stock OpenEMR 8.6.0 module in an empty local clinic. |
| Read access from the guest | Denied before the first active policy, then allowed by the live broker with the expected clinic URL and provider client. No desktop process was active. |
| Sign in from Safari with the VM off | NetBird logged OIDC success for both services and a 200 for the desktop page. Safari reported a launch error. The proxy logged TLS certificate rejection at each click and recorded no wake POST. The Proxmox API saw no start request. |
| Interrupt connectivity | During a connectivity loss the Directory service timed out, then reported an unavailable policy. The next successful read restored approval. The private connection to the NetBird controller had to reconnect separately. This did not test revocation of a running desktop. |

**Repeat** with the [assigned browser procedure](sso/module-tests/README.md#assigned-vm-and-live-broker). Confirm that the browser accepts TLS for subrequests and both localhost services before testing a wake. A successful page load is insufficient. In the lab, compare the proxy event route and response, manager decision, Proxmox task and guest status in sequence. Never record query strings, codes, access headers, session cookies or identities. The two-step verification policy and a fresh signed MFA claim are separate requirements.

**Chrome cold start.** With a temporary profile limited to the three verified certificate keys, NetBird approved both routes. The restricted token scoped to the single clone submitted the real Proxmox start. Times below are from NetBird and the broker, in EST on December 21.

| Time | Event |
| --- | --- |
| 09:31:37 | The desk page returned 200 after Google and NetBird sign-in. |
| 09:31:40 | The authenticated wake POST returned 202 and Proxmox recorded a successful start. |
| 09:32:00 | The broker verified guest readiness and returned 204. |
| 09:32:01 | The guest confirmed access and handoff support. The broker issued the authorization request. The isolated clinic verified the incoming request, then received a silent Google error. No OpenEMR token was issued. |

The 21 seconds measure wake to launcher readiness. Do not report this as time to the Flutter dashboard. The first attempt discarded Google's error category. The next revision checks the returned state, records only an allowlisted category and allows a single explicit account confirmation for an interaction-required response. The test still requires the assigned Google ID, signed MFA evidence and native OpenEMR consent.

**Warm VM retry.** At 09:36:59 the clinic received a real broker request. Google returned `interaction_required`. The operator confirmed the assigned account. The lab compared the independently signed Google subject against the pinned Directory ID, then the module accepted recent MFA on its own silent exchange. Native consent returned to the broker at 09:37:17. The session was bound at 09:37:20. No local authenticator was enrolled in the empty clinic. This account confirmation path is in the lab adapter only.

The viewer connected and the operator reported a white screen. Chromium first requested the app 17 seconds after kiosk startup and fetched its configuration at 40 seconds. The guest marker had already expired at 25 seconds. The broker received no guest redemption request. The operator ended the session and the kiosk stopped. Two changes for the next run were disabling GPU startup on the assigned display without a graphics device and allowing 45 seconds for the guest request. The broker still enforces its original 50 seconds and the viewer must renew the 30-second lease. These changes are being tested together, so a faster run would not isolate the cause of the delay.

**Directory expiry test.** With the assigned VM running and kiosk inactive, we stopped the timer. At age 4 seconds the decision was accepted. At 46 seconds the broker denied the guest with HTTP 403. After restarting the timer and completing a new live Google read, the same guest received 204. We did not edit the approval file or change a Google account. This checks stale policy refusal and recovery on a real guest. The active session test below checks the viewer and guest after the same policy expiry.

**Local checks.** The 118 kiosk tests passed, including a late Flutter claim with a renewed lease, denial after the viewer disconnects, single delivery, and the viewer's waiting and timeout states. The unmodified OpenEMR archive also passed the small-scope module regression suite with its test Google transport. This is separate from live Google sign-in.

**Confirmed assigned Flutter login, 09:56 EST.** This time the assigned clone was running with the kiosk stopped and the previous disposable profile removed. All six checked app assets matched the locked Mac build. NetBird accepted the provider. The operator confirmed the same Google identity after the silent request returned `interaction_required`. The signed subject matched the Directory pin. Stock OpenEMR with the module accepted the recent Google MFA and the operator approved native consent.

| Time (EST) | Event |
| --- | --- |
| 09:56:30 | The warm VM passed the broker wake check. |
| 09:56:47 | The real broker completed the browser callback. |
| 09:56:49 | The viewer bound the new guest session. |
| 09:56:54 | Chromium requested the app from the guest web server. |
| 09:57:16 | Flutter requested the provider configuration. |
| 09:57:22 | The guest received the app's preflight. |
| 09:57:23 | The broker logged one successful guest redemption. The clinic issued no refresh token. |
| 09:57:24 | The local POST returned 200 to Flutter, 35 seconds after binding. |
| By 09:57:45 | The operator confirmed the dashboard and the clinic logged the expected 403 for the administrator-only capability. |

This run required more than the original 25 seconds. The new waiting banner distinguishes a connected viewer from an app still waiting for its grant. The guest reports delivery separately from the time the user sees the dashboard. Measure more cold and warm starts before changing production timeouts. Keep the explicit account confirmation in the isolated adapter until separately reviewed for the module. No shared OpenEMR installation or ordinary login was modified.

**Audited search and active disconnect.** Flutter requested `fhir/Patient` and OpenEMR returned an empty Bundle with HTTP 200. The database contained zero patients, one matching GET in the synthetic clinician's API audit, zero logged non-GET requests for that client and staff user, zero persistent consent rows and zero local authenticators. The broker recorded one successful guest redemption.

| Time (EST) | What happened with the dashboard open |
| --- | --- |
| 09:59:08 | Stopped the reader timer. The most recent decision was 0.7 seconds old. |
| 09:59:53 | The broker rejected the decision at age 45 seconds. |
| 09:59:54 | The viewer's access check returned 403. |
| 09:59:55 | The guest's independent access check returned 403. |
| 09:59:56 | The kiosk stopped. Its profile and listeners on 8443 and 8765 disappeared. |

The VM was still powered on until operator cleanup. The test proves that loss of fresh approval closes the managed desktop. It does not prove immediate revocation of an already-issued OpenEMR bearer token. The isolated database, VM, temporary Google Directory registration, its credential, private forwards, proxy and peers were removed. The NetBird pilot assignment check passed after cleanup with zero peers, setup keys, services, clusters or active proxy tokens. The shared clinic and existing Google clients stayed in place.

**Next run.** Use a trusted hostname and repeat the complete bookmark-to-search test from a stopped clone in one session. Record time to first usable dashboard separately from token delivery, test Safari and a physical phone, and verify the access token lifecycle on disconnect. The successful run used a test Chrome profile with certificate exceptions limited to the three lab public keys. The explicit account confirmation for Google's `interaction_required` is still part of the test adapter.

### Retained HTTPS session cleanup

December 21, 2026, on the pilot Mac. These runs use the [session checks](pilot/SETUP.md#check-session-cleanup) with separate sources of evidence.

| Exercise | Observed result |
| --- | --- |
| Stock OpenEMR 8.6 disposable clinic | The real broker and clinic adapter completed the Google-only path using a synthetic Google response. The empty search succeeded, an administrative read was refused, and replaying the same bearer directly against OpenEMR failed after simulated desktop loss. Both the native revocation and the repeated cleanup succeeded. No core patch. |
| Retained Proxmox guest, explicit stop | Chromium created its profile. The manager validated the current session in 0.38 seconds and refused a different invocation. After stop, the old session failed, the profile was gone and the controller table was empty. |
| Retained guest, no lease renewal | The next session validated in 0.30 seconds. At the 45-second check, the watchdog had stopped it, cleared the controller table and removed the profile. The manager denied the expired session. |
| Running Selkies process | Checked the installed executable and command line. Clipboard, binary clipboard, file transfers, file dialogs, commands, printing, collaboration, sharing and session switching were disabled. Exercise actual client behavior separately. |
| Chrome launcher fixtures | All eleven cases passed, including explicit close, user timeout, lost access, no stream, offline and delayed denial. Five live signed-out routes redirected to the assigned issuer with the expected PKCE method and callback. |

The two VM checks took 2.6 and 2.3 seconds to detect the profile and stream process, including management calls. These times exclude authentication, application readiness and visible content. Neither VM test supplied an OpenEMR identity. Repeat a complete HTTPS login, audited read, sign-out and access revocation with the assigned tester. Keep the Mac restart as a separate exercise.

### Repeat the module lab

From `examples/openemr-kiosk`, use a non-root account with PHP CLI and CGI and OpenEMR extensions, Composer, OpenSSL, Python 3, Bash and MariaDB server and client tools on PATH. Composer needs its dependency cache or network access. The harness checks the source archive digest, installs into a private temporary directory, starts a socket-only database and cleans up on exit. It expects a local MariaDB installation with its server tools under the same prefix.

```sh
archive="$(mktemp -d)/openemr-v8_6_0.tar.gz"
curl -fsSL https://codeload.github.com/openemr/openemr/tar.gz/refs/tags/v8_6_0 -o "$archive"
# On Apple Silicon with Homebrew MariaDB 11.4
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
sso/module-tests/run-lab "$archive"
```

For the full provider check, set `projects` to a directory holding the reviewed source trees. The run used Flutter app `5ef22a94` (the seven modules below), pnotes-fhir `b08d4ce`, outreach `3cbcd30`, doximity `ac707eb`, telehealth `bd589db` with its payroll and prepayment modules, [googlevoice](https://github.com/jmdurant/oe-module-googlevoice/tree/219379f53075c738e7323aab14a911e5da3c92c0) and [ops](https://github.com/jmdurant/oe-module-ops/tree/e7356abef58b51dc31c558c016e1d43a2240f918). Use trusted, clean source without credentials. The optional modules execute PHP in the lab.

```bash
app="${projects:?}/app-flutter-openemr-wasm"
sso/module-tests/run-lab "$archive" "$app/assets/config/oauth-client-profiles.json" \
  "$app"/oe-module-{ondemand-care,online-booking,patient-mfa,patient-registration} \
  "$app"/oe-module-{portal-messaging-v2,provider-scheduling-v2,provider-sync} \
  "$projects"/oe-module-{pnotes-fhir,outreach,doximity} \
  "$projects"/telehealth-module{,/oe-module-payroll,/oe-module-prepayment} \
  "$projects"/oe-module-{googlevoice,ops}
```

**Limits.** The lab uses one installer-created user with a dummy NPI and a synthetic staff link. It enrolls a temporary authenticator for local challenges and removes it before the Google-only broker exchange. The role change exercises authorization for that user. Testing separation between two real browser sessions remains open. Optional modules supply scope registration through their bootstraps, fixture metadata and the patient MFA schema. Their business functions and install procedures were outside this test. The lab injects a local Google HTTP transport into its private copy of the bootstrap. The Google library verifies locally signed test tokens. The broker's HTTPS transport forwards its actual token request to PHP CGI. CGI supplies simulated HTTPS request metadata. No live identity provider, proxy, physical viewer or VM participated.

**Next live check.** On a separate demo with two least-privileged synthetic staff accounts, repeat [acceptance and rollback](sso/README.md#acceptance-and-rollback). Verify the real Google account and alias mapping, browser session reuse after NetBird, required prompts, cookie and proxy limits, a permitted provider read, a denied request, audit attribution and revocation. The lab's Practitioner endpoint requires user administration access. Pick a read allowed by the pilot role and keep the role unchanged.

## Next tests for an employee pilot

Before admitting a desktop, follow the [maintenance checks](MAINTENANCE.md#first-check-on-debian-13). A saved test image can fall behind current security updates.

1. **Verify the demo route.** Use the Alienware local demo and synthetic accounts. No staging environment is required. Confirm access from the guest and patient browser to the app, API, visit site, protected Jitsi assets and bridge. An API status check alone cannot establish this. Do not use real patient data.
2. **Build both roles through the Customizer.** Follow [visit prerequisites](README.md#before-testing-a-visit). Inspect the generated deployment URL, role, public web client ID and exact approved HTTPS origins. For Docker, explicitly supply the origins build argument and verify the resulting site. Check the final visit response policy after the proxy. Stop on a certificate error, missing policy or unexpected stock client.
3. **Compare direct and remote calls.** Follow the [two-person demo procedure](tests/media/README.md#two-person-visit-on-the-local-demo) with fresh appointments. Require the correct roles, E2EE on both ends, an active Jitsi Videobridge connection with P2P off, increasing counters on the same streams and two-way audible and visible media. Repeat through Selkies using viewer inputs. Check mute, hang-up, **End session** and actual device indicators. A synthetic loopback pass cannot substitute for this visit.
4. **Test access and offboarding.** Exercise real Google Workspace MFA with designated allowed and denied test users, separate assignments and cross-user denial. Revoke access mid-call and confirm the stream, old grants and reconnect all stop. Repeat the [directory checks](access/README.md#failure-and-revocation-checks) through the real proxy and verify the emergency guest marker independently. Check downloads, clipboard, printing, navigation and session cleanup before introducing sensitive data. See [pilot considerations](browser.md#before-a-user-pilot).
5. **Test the intended host and network.** Repeat cold starts and resumes through a usable login and input, including blank-page recovery. Run sustained concurrent calls with physical cameras, microphones and speakers over a representative remote link. Record whole-host CPU and memory, latency, dropouts and device release. Try guest power-off and wake. Leave EC2 capacity and cost unestimated until a [separate cloud trial](ec2/README.md#next-measurements).

For each run record date, source and bundle revisions, host, browser, renderer, concurrent users, duration and whether devices and identities were synthetic. Report attempts, failures and timeouts as well as passes. Include aggregate timings, media counter deltas, role and encryption checks, cleanup and the next action. Keep room links, tokens, personal identifiers, clinical content and raw logs out of Git.
