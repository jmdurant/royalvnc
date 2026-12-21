# OpenEMR workspace test record

**2026-12-20 · Synthetic lab only.** The [managed session checks](#managed-session-checks-on-2026-12-20) exercised an advertised VPN route, protected capture permissions, normal hang-up and forced disconnect. Three earlier [protected visits through Selkies and Tailscale](#vpn-workspace-calls-on-2026-12-20) used temporary guest routing. Separate tests covered assigned desktop launch, resume, profile cleanup and four concurrent guests. No employee or real patient signed in.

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

- **Kiosk** passed 48 tests on macOS and Debian Arm64 including renewal, revocation, device monitoring, broker reassignment, EC2 stubs and idle shutdown. For the expanded suite including [account checks](#desktop-account-checks-on-2026-12-20), run `uv run --no-project --python 3.13 --with boto3 --with google-auth --with requests python -B -m unittest discover -s tests`.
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

These services used synthetic targets without a live desktop backend. A fresh MFA challenge, post-approval access, assignment checks through this proxy, mobile enrollment and an authenticated end-to-end visit remain unverified.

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
uv run --no-project --python 3.13 --with boto3 --with google-auth --with requests \
  python -B -m unittest discover -s tests
node tests/desktop-login.cjs /tmp/dod-web/staff "$project/assets/config/oauth-client-profiles.json"
```

**Still open.** No changes were installed on the live demo, NetBird, Google Workspace or the saved VM image. The pilot Google primary email differs from the OpenEMR staff link. Verify that the identities belong to the same synthetic employee or provision a matching test pair. Confirm Google consent in the same browser, real OpenEMR MFA and consent, a provider API read, audit attribution, offboarding, token revocation, media and actual mobile connections.

## Next tests for an employee pilot

Before admitting a desktop, follow the [maintenance checks](MAINTENANCE.md#first-check-on-debian-13). A saved test image can fall behind current security updates.

1. **Verify the demo route.** Use the Alienware local demo and synthetic accounts. No staging environment is required. Confirm access from the guest and patient browser to the app, API, visit site, protected Jitsi assets and bridge. An API status check alone cannot establish this. Do not use real patient data.
2. **Build both roles through the Customizer.** Follow [visit prerequisites](README.md#before-testing-a-visit). Inspect the generated deployment URL, role, public web client ID and exact approved HTTPS origins. For Docker, explicitly supply the origins build argument and verify the resulting site. Check the final visit response policy after the proxy. Stop on a certificate error, missing policy or unexpected stock client.
3. **Compare direct and remote calls.** Follow the [two-person demo procedure](tests/media/README.md#two-person-visit-on-the-local-demo) with fresh appointments. Require the correct roles, E2EE on both ends, an active Jitsi Videobridge connection with P2P off, increasing counters on the same streams and two-way audible and visible media. Repeat through Selkies using viewer inputs. Check mute, hang-up, **End session** and actual device indicators. A synthetic loopback pass cannot substitute for this visit.
4. **Test access and offboarding.** Exercise real Google Workspace MFA with designated allowed and denied test users, separate assignments and cross-user denial. Revoke access mid-call and confirm the stream, old grants and reconnect all stop. Repeat the [directory checks](access/README.md#failure-and-revocation-checks) through the real proxy and verify the emergency guest marker independently. Check downloads, clipboard, printing, navigation and session cleanup before introducing sensitive data. See [pilot considerations](browser.md#before-a-user-pilot).
5. **Test the intended host and network.** Repeat cold starts and resumes through a usable login and input, including blank-page recovery. Run sustained concurrent calls with physical cameras, microphones and speakers over a representative remote link. Record whole-host CPU and memory, latency, dropouts and device release. Try guest power-off and wake. Leave EC2 capacity and cost unestimated until a [separate cloud trial](ec2/README.md#next-measurements).

For each run record date, source and bundle revisions, host, browser, renderer, concurrent users, duration and whether devices and identities were synthetic. Report attempts, failures and timeouts as well as passes. Include aggregate timings, media counter deltas, role and encryption checks, cleanup and the next action. Keep room links, tokens, personal identifiers, clinical content and raw logs out of Git.
