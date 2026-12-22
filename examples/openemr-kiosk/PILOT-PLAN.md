# From the first OpenEMR desktop to a repeatable pilot

**Next milestone** — verify that two employees can work in separate desktops at once. The [paired broker and clinic](TESTING.md#december-21-two-employee-broker-and-revocation) and [two isolated guests](TESTING.md#december-21-two-offline-proxmox-guests) passed separately. Connect the pieces in a separate test deployment, keep the existing employee assignment available and verify that ending one session leaves the other usable. Investigate the [proxy and Directory interruptions](TESTING.md#recovery-instructions-and-follow-up-health) before relying on a shared service.

Repeat the [Chrome login, search and logout](TESTING.md#december-21-chrome-on-the-search-only-release) in Safari on the current [reduced provider](TESTING.md#retained-search-only-release). Use the [employee trial procedure](pilot/SETUP.md#time-a-fresh-employee-login) to collect warm and cold observations during functional checks. Keep the commissioned manager and clone. Test the [employee route](pilot/SETUP.md#employee-route-acceptance) after a Mac restart when the operator schedules one.

In the [earlier trials](TESTING.md#assigned-desktop-with-a-recurring-directory-check) the cold VM took 21 seconds to reach the launcher. On a running VM, Flutter received its grant 35 seconds after binding and the tester confirmed the dashboard later. The starting events differ between these trials. Keep the measurements separate.

## Five-phase status on December 21

| Phase | Evidence so far | Remaining acceptance work |
| --- | --- | --- |
| 1. Repeatable workspace | Retained Proxmox manager, unassigned template, enrolled VM, on-demand wake, idle shutdown, [trusted employee bookmark](pilot/SETUP.md#employee-route-acceptance), clinic and supervisor login agents. [Recovery drill](TESTING.md#december-21-login-agent-recovery) and [private controller update](TESTING.md#december-21-private-netbird-connection-stability). | Mac reboot deferred. Repeat once scheduled. Rehearse recovery from the saved inputs on a separate host. Use the [trust inventory and edge drill](TESTING.md#december-21-controller-certificate-inventory) to prepare a full private controller rotation before its January expiry. |
| 2. Employee experience | [Stock OpenEMR with our SSO module](sso/oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction), one Google confirmation when required, trusted Safari search and logout, [warm Chrome search and logout](TESTING.md#december-21-chrome-on-the-search-only-release), [cold Chrome through timed cleanup](TESTING.md#december-21-cold-chrome-login-and-live-revocation), [Chrome launcher checks](TESTING.md#december-21-employee-startup-and-approval-expiry). | Five warm and five cold runs per tested configuration on the current release. Compare prompt time, grant delivery, keyboard readiness and search response separately. Record interruptions and use observed timings without a fixed performance cutoff. Check real Safari and Chrome, physical iOS and Android, prompt counts and each session ending. |
| 3. Security validation | [Two-employee broker and revocation](TESTING.md#december-21-two-employee-broker-and-revocation), [browser profile destruction on two VMs](TESTING.md#december-21-two-offline-proxmox-guests), [live guest revocation and stale MFA denial](TESTING.md#reopening-and-revoking-the-assigned-test-desktop), retained [session and revocation drills](TESTING.md#december-21-retained-session-and-route-recheck), reduced scope, [clipboard and file tests](TESTING.md#december-21-clipboard-file-transfer-and-release-timing), isolated [browser rollback](TESTING.md#december-21-browser-update-and-rollback) and [fresh clones of the new and recovery templates](TESTING.md#december-21-offline-image-replacement-and-recovery). | Two separately authenticated desktops at once. Measure actual Directory suspension and verify API rejection of existing tokens. Exercise controls and profile cleanup across real browsers. Review all service logs and verify a commissioned replacement with routing and rollback. |
| 4. Telehealth | Earlier [VPN workspace calls](TESTING.md#vpn-workspace-calls-on-2026-12-20), [isolated managed viewer](TESTING.md#december-21-managed-viewer-and-offline-media) and [faster hang-up checks](TESTING.md#december-21-faster-release-while-capturing). | A real two-party encrypted appointment on the current deployment with physical devices, latency, acoustic echo, video, release, mute and recovery. The VM is a trusted endpoint. |
| 5. Operations | [Manager suspension](TESTING.md#december-21-manager-suspension), [operator dashboard](pilot/README.md#operator-dashboard) with storage warnings, [offline image build and inventory](proxmox/IMAGE-UPDATE.md), [advisory timers](pilot/SETUP.md#schedule-advisory-checks), [one preassigned warm-up](TESTING.md#december-21-pre-shift-wake), [24 offline provider launches](TESTING.md#concurrent-flutter-timing) and [earlier concurrent lab sessions](tests/media/README.md#concurrent-sessions-on-arm64). | Complete employee provisioning and offboarding across providers, automate isolated assignment, size a warm pool, validate concurrency on target hardware and rehearse staged replacement of an enrolled desktop. Address base OS updates before rollout. No recurring warm-up schedule is enabled. |

**Before the next image build**, check [free space on both volumes](pilot/README.md#operator-dashboard) and the [recovery trial failures](TESTING.md#combined-image-browser-exercise). Reuse the existing networkless guests for diagnostics. Keep the current deployment on its commissioned VM. The new templates remain offline pending kernel, package, startup and enrollment checks.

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
