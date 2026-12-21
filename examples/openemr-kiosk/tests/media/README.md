# Check encrypted call media through Selkies

This local test puts a real Selkies connection in front of the OpenEMR browser interop fixture. The viewer supplies a generated red/green camera feed and 440 Hz audio. In the guest, Chromium reads the virtual camera and microphone and sends their tracks to a second WebRTC peer. Both peers run in the same guest page with the pinned Jitsi Context, a new shared test key, VP8 and Opus. The existing harness returns its own canvas and oscillator. The test checks decoded color changes, the incoming tone, advancing frame counts in both directions, audio at the viewer's virtual speaker and viewer track release.

The VM is a trusted media endpoint. The viewer-to-VM hop uses Selkies over HTTPS and WebSockets. Jitsi media encryption starts inside the VM. The probe uses synthetic inputs, browser-granted test permissions, two peer connections and a shared test key. It skips Flutter, Jitsi conference signaling, managed key distribution, the bridge, NetBird, physical peripherals and any external visit. It measures functional media delivery, not network quality or security assurance.

## Reproduce the standalone probe

On the build machine with Node 24, the OpenEMR checkout and the harness's lib-jitsi-meet history, run from `examples/openemr-kiosk`. The preparation script verifies the exact browser harness and Jitsi source hashes. It creates a new directory. Keep the generated assets out of the normal kiosk and Git.

```sh
node tests/media/prepare.mjs /path/to/app-flutter-openemr /path/to/lib-jitsi-meet /tmp/dod-web
```

Use a fresh, single-user Debian 13 VM with no forwarded ports, shared home, actual inputs, clinical data, NetBird enrollment or existing launcher. Copy the fixture to `/tmp/dod-web` and the example to a separate directory. Follow [guest setup](../../README.md#start-in-the-guest) through `sudo ./install`, leaving the kiosk stopped. Install [Selkies 2.3.1 and PulseAudio](../../README.md#optional-camera-and-audio). Keep the default localhost certificate and loopback interface. As the ordinary lab user with sudo access run the following in the guest example directory.

```sh
sudo apt-get install --no-install-recommends python3-websocket libnss3-tools
sudo sed -i 's/^DOD_MEDIA=0$/DOD_MEDIA=browser/' /etc/dod-kiosk/config
pulseaudio --start --exit-idle-time=-1
pactl load-module module-null-sink sink_name=viewer
pactl set-default-sink viewer
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/check
```

The runner adds a runtime-only service override for local browser debugging and autoplay. It trusts the temporary certificate in a new browser profile and creates a local controller grant. The second case explicitly stops the kiosk while media is active. On exit it removes the override and grant and stops the unit. Keep the test VM offline and separate from employee images. Never expose its debugging ports. The script prints measurements and exits with an error on missing media, missing release, failed transforms or unexpected device state.

## Check hang-up with the managed viewer

Use the same isolated lab. Keep the current `launcher/launch.html` and `launcher/capture.py` beside the test tree. Run from the kiosk checkout in the guest. The runner requires a fresh unassigned machine and refuses the installed employee launcher. After setting up the viewer null sink, run the following.

```sh
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/check --managed
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/check --managed --motion
```

This mode uses the actual capture monitor and employee page. The test browser intercepts its own initial page navigation and serves the checkout locally. It supplies a synthetic begin response with the temporary local Selkies grant. The test status response carries the observed guest quiet signal to the page at its ordinary poll cadence. The guest Chromium, viewer iframe, Selkies WebSocket, audio sink, WebRTC peers, Jitsi transforms and media permissions run normally. No production service or login is redirected.

Require a healthy viewer check before hang-up and another from the replacement frame. Keep references to both tracks across the iframe change. Both must end, the kiosk must remain alive and the new frame must deny camera and microphone in its effective policy. A denied request counts separately from a live track. Any additional track fails the test even if subsequently closed. This exercises the release path independently of the broker, Directory and a visit. Use the [two-person demo](#two-person-visit-on-the-local-demo) for those.

### Offline Proxmox lab

Use a fresh unassigned clone of the stopped template. Remove the NIC before first boot and disable automatic startup. Verify only `lo` appears in the guest. The first boot can wait two minutes for networking. Transfer the signed package set and pinned fixture via read-only media using the guest agent. Compare checksums before installation. Keep the existing web root separately, install the fixture as the only web root and use the current guest scripts. Do not enroll this clone.

On the isolated Arm64 image, loopback alone stalled ICE gathering. A dummy interface and a virtual Ethernet pair without a default route each left the connection in the new state with zero frames. The offline wrapper creates two local Ethernet endpoints in this guest and a temporary default route to an unassigned address on the pair. There is no uplink. The wrapper removes the pair and route on exit. It refuses any guest that already has another interface. The runner reports offer and answer candidate counts and bounds the wait for gathering. It never prints candidate addresses or session descriptions.

```sh
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/offline
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/offline --managed --motion
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/offline --managed --controls --motion
for offset in 1000 2500; do
    xvfb-run -a -s '-screen 0 1280x720x24' tests/media/offline --managed --offset-ms "$offset" || break
done
```

**Input and file checks.** Only use `--controls` with the offline wrapper, two disposable Chromium profiles and two isolated X displays. It grants temporary browser clipboard permissions to the two local origins and overwrites both test clipboards. It requires ordinary typing to reach the guest before comparing distinct random markers after Ctrl+V and Ctrl+C. It sends a text file to the real viewer frame, verifies the filename in the drop event and checks both the kiosk input and private home after 1.5 seconds. The listener suppresses the browser's default file navigation after application handlers. For the reverse direction, a control download must succeed in the viewer and a separate guest download must exist in the kiosk home without creating a second viewer download within three seconds. Permissions and downloads live in the temporary test profiles. Never use a personal display or a real employee desktop.

**Hang-up timing.** `--offset-ms` schedules hang-up relative to the next viewer status request. A missed offset fails the run. The runner checks the real guest's active marker during capture. It supplies that flag in the local status reply so the viewer can use its one-second interval. `intervening_polls` counts additional checks between the reference request and hang-up. `signal_seconds` measures from hang-up to when the harness observes the guest signal. `release_poll_ms` measures the additional time until the launcher's next mock status request returns that signal. `screen_only_seconds` and both track times are relative to hang-up. Sampling and scheduling add uncertainty. The response is local and immediate, so this excludes proxy delay and missed health checks on a real connection.

After each run verify the kiosk is stopped and its permissions override, grant, temporary start script, capture helper, runtime profile and test sockets are gone. Keep the harness and aggregate results. Power off the isolated clone and retain it separately from any deployable image. Check the local certificate expiry before reusing it.

## Arm64 observations

A fresh 2-vCPU, 2 GiB Debian 13 lab ran both browsers on an M4 with Chromium 156 and Selkies 2.3.1. In each of the two probes the receiving fixture decoded 141 frames, observed each color 12 times, detected the incoming tone in 24 of 24 samples and detected the return tone in 95 of 96 measured 100 ms windows. Both reported zero transform errors. The short run does not establish a loss rate.

| Action | Viewer camera track ended by | Viewer microphone track ended by |
| --- | ---: | ---: |
| Stop guest tracks and close the two peers, leave desktop connected | 2.27 s | 10.32 s |
| Stop the whole kiosk during the call | 0.45 s | 0.45 s |

Timings are upper bounds sampled about every 250 ms. A live input track means the viewer still has capture open. It does not establish that audio reached a caller after hang-up. [Selkies 2.3.1 capture demand](https://github.com/selkies-project/selkies/blob/2.3.1/crates/selkies/src/webcam/demand.rs#L43-L55) includes a two-second webcam hold, a ten-second microphone hold and idle polling. Check device indicators on real clients before any pilot. Use **End session** to stop the desktop when finished.

## Concurrent sessions on Arm64

On 2026-12-20, we ran two and then four independent Debian 13 VMs on a 16 GB M4 Mac mini using Lima and Apple Virtualization. Each guest had 2 vCPUs, 2 GiB RAM, a 1280×720 desktop, Chromium 156, Selkies 2.3.1 and its own viewer. Each VM ran both stop cases. The 20 [measurement windows](arm64-20261220.csv) lasted 9.69–10.10 seconds apiece. The common interval across all VMs in each case was at least 8.70 seconds, using guest wall clocks.

| Concurrent VMs | Viewer camera input | Mean CPU cores per kiosk | Largest kiosk sample (MiB) | Lowest VM memory available (MiB) | Mean viewer receive / send (Mbit/s) | Decoded fps range |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 2 | 320×240 alternating colors | 0.274 | 371.1 | 1020.7 | 0.446 / 0.066 | 14.95–14.97 |
| 4 | 320×240 alternating colors | 0.301 | 372.8 | 1014.6 | 0.447 / 0.066 | 14.89–15.05 |
| 4 | 1280×720 moving texture | 0.358 | 396.0 | 924.1 | 1.217 / 1.275 | 14.92–15.05 |

Across the 20 windows, all 480 incoming tone samples passed, the viewer detected playback in 1,920 of 1,940 windows and neither peer reported a transform error. Viewer microphone release took up to 11.06 seconds after guest hang-up. Ending the whole desktop released both tracks within 0.51 seconds. The playback check counts windows above a tone threshold, including startup. It cannot measure packet loss.

To repeat, prepare a separate guest per session as above, synchronize clocks and start the same command on each guest together. Save stdout separately and check each exit status. Each successful run prints two JSON records, first closing the guest tracks and then stopping the desktop. Compare the earliest end with the latest start for each case before aggregating. For the moving 15 fps input use the following command.

```sh
xvfb-run -a -s '-screen 0 1280x720x24' tests/media/check --motion
```

CPU is the change in service cgroup CPU time divided by elapsed time. The kiosk cgroup includes the guest Chromium with both peers, display and media services. The viewer and test driver are outside it but count against guest memory. Memory is sampled approximately every 400 ms. Linux `ss` samples TCP counters on port 8443, including TLS framing. Connections that close between samples can be undercounted. These are loopback rates. Longer calls, real camera complexity, network conditions and cloud CPU capacity need separate measurement.

### Independent Flutter login check

We then replaced the fixture with the provider app (lab revision `99f55616`, JavaScript fallback) and ran the assigned launcher on each guest. Local WireGuard interfaces and fixture proxy identities exercised the launcher's checks without a live NetBird sign-in. We typed distinct synthetic usernames through four Selkies viewers without submitting them. After ending the first session, the other three retained their own input. Wrong identities received 403 and stale session requests received 410. All four ended with empty grant tables and removed profiles. Reopening showed identical blank login forms. This was separate from the media exercise.

## Two-person visit on the local demo

Use the Alienware OpenEMR demo, its Telesalud service and its self-hosted Jitsi site. No staging Docker context, staging secrets or hand-issued JWTs are required. The visit page obtains its own credentials. Keep recording, transcription and outbound notifications off. Use a fresh synthetic visit and two authorized demo accounts. Keep visit links, tokens, patient details and raw browser logs out of reports.

### Before joining

1. Check that the demo stack is running. The OpenEMR connector's connection status checks API access only. Verify the Flutter front end, visit site and meeting site from the actual guest and the patient browser. In the local deployment, `vc.localhost` and `meet.localhost` refer to the machine running the browser. A separate guest needs a private route to the demo, matching hostnames and trusted certificates. Verify the media route to the bridge as well as HTTPS. A working MCP tunnel alone does not connect browser media.
2. Use the [hosted demo app](../../README.md#start-in-the-guest). The benchmark export points to `clinic.invalid` and cannot sign in. Check the [visit screen prerequisites](../../README.md#before-testing-a-visit) and run the viewer input check first.
3. Use a synthetic appointment configured with `extra.require_e2ee=true`. Verify both roles load Telesalud's protected web client, including `/libs/oe-v1/external_api.min.js`, API version 1 and the protected iframe at `/libs/oe-v1/index.html`. Stop on a missing asset, preparation failure or unexpected stock client. Keep encryption required throughout.

### Run and evaluate

- **SimClinic baseline.** Use SimClinic `76bcb4ef` or later. In its root run `OPENEMR_MCP_SIMCLINIC_MODE=true bun run clinic-runtime/video-visit-scenario-runner.ts clinical/video-visit-e2ee-media --dry-run` to check the scenario definition. A dry run skips live admission. For the full scenario use an isolated synthetic clinic with delivery captured locally, then omit `--dry-run`. That scenario creates temporary appointment and encounter data. It also exercises web consent, completion and the recording audit.
- **Media-only check.** For a disposable room without an OpenEMR link, use the same runner's `videoVisitTimes` for the room window and verify the instant matches Telesalud's `SimClinicClock::serviceInstant()`. Pass its `clockHeaders` as `clinic_clock_headers` to Practice Stack's `cli/data/jitsi-synthetic-visit.py --stdin` together with the private provider and patient URLs, `require_e2ee=true`, `force_jvb=true`, `multitrack_record=false`, `hangup=true` and `hold_seconds=16`. Restrict browser names to `vc.localhost` and `meet.localhost` and trust the demo CA. The driver sends the clinic timestamp only to the local visit origin. Avoid wall-dated load fixtures when the simulated clock is active. Remove only the disposable room and its related leases and intents after the test.
- **Kiosk visit.** Use a fresh visit. From the Selkies viewer, open the provider app and join from the schedule. Join separately as the patient. Select the guest's virtual camera and microphone on the provider side. Vary the pattern or motion and audio at the viewer, confirm them at the patient, then verify remote video and sound at the viewer. Test mute and unmute. Capture generated inside the guest would skip the viewer input path.
- **Evidence.** Require one moderator and one participant, both joined with E2EE enabled. Verify JVB on the active Jitsi connection with P2P inactive at each endpoint. A TURN relay alone does not establish JVB. Take two samples on the same connections and streams, about ten seconds apart. Check increasing decoded video frames, audio and video bytes, and audible return media in both directions. Record only roles, booleans, counter deltas, timings and the build revision.
- **Cleanup.** Compare hang-up with **End session** while media is active on a separate run. Check viewer device indicators, profile removal and grant revocation. End the synthetic appointment using the demo workflow and close the temporary browsers.

Compare the [direct encrypted call](../../TESTING.md#direct-encrypted-call-on-2026-12-20), [guest fixture](#concurrent-sessions-on-arm64) and [VPN workspace calls](../../TESTING.md#vpn-workspace-calls-on-2026-12-20). Verify the selected media route separately on each peer.

### Repeat the VPN workspace check

Use a disposable, single-user guest with `DOD_MEDIA=browser` and a fresh grant. The following is a manual integration procedure. The input generator only creates test files. The December run used temporary browser automation with the Flutter visit screen opened directly, bypassing the schedule. For a pilot rehearsal use the deployed Customizer build and join from the schedule.

1. **Route the bridge.** For a private demo, preserve the desktop and emulator entries in Practice Stack's local `config/local.json` and append the bridge host's reachable VPN IPv4 address to `jvbAdvertiseIps`. Keep the actual address out of version control. In a maintenance window with no active conferences, render the deployment, verify `JVB_ADVERTISE_IPS` and recreate JVB. Check the running static mappings, published UDP 10000 interface, health and a selected ICE pair on the VPN. No guest address rewrite is needed. On this demo, `web` supplied the gateway and `meet-jitsi` carried internal signaling. The additional candidate leaves other routes available. A strict VPN-only deployment needs separate network enforcement.
   Verify the protected visit's HTTP response delegates camera and microphone only to self and the configured HTTPS meeting origin. Confirm the meeting frame allows both and an unrelated origin is denied. In SimClinic mode verify the app and scheduler both mount the same read-only clock directory at `/run/simclinic` and agree on `SimClinicClock::serviceInstant()`. Check after each rebuild.
2. **Prepare distinct inputs.** From `examples/openemr-kiosk` run the following on the machine hosting the viewer and the separate patient browser.

   ```sh
   work=$(mktemp -d)
   python3 -B tests/media/visit_inputs.py "$work/inputs"
   ```

   Start the viewer in a new Chrome profile with `--use-fake-device-for-media-stream`, `--use-file-for-fake-audio-capture="$work/inputs/viewer.wav"` and `--use-file-for-fake-video-capture="$work/inputs/viewer.y4m"`. Leave guest Chromium on the actual Selkies virtual devices. Assign separate playback sinks to the viewer and the patient. For the Practice Stack driver use the media-only settings above with `single_peer="patient"`, `hold_seconds=24`, `patient_audio_wav` and `patient_video_y4m` pointing to the patient files. Wait for patient check-in before joining as provider. Use the same clinic instant at both ends and limit clock headers to the demo visit origin.
3. **Check both displays and audio.** The viewer sends red/green video and a two-second loop of 440, 540, 620 and 510 Hz bursts. The patient sends blue/yellow video and 810 Hz audio. Check the patient's visible, playing video element backed by a remote receiver track. Spare receivers can be live without decoding frames. Check the returning colors on the Selkies display and the tone on its playback sink. In the synthetic lab we sampled video and receiver audio every 120 ms, checked for an input peak above −58 dB and 9 dB above the return frequency, and counted 100 ms return windows separately. Check throughout the call. Keep aggregate counts only.
4. **Distinguish signaling from delivery.** Check the protected frames and roles, selected candidate pair, completed DTLS, E2EE state, stable stream deltas and matching JVB endpoint count. Confirm both directions of the corresponding UDP traffic on the VPN interface. If ICE succeeds but DTLS stalls with `No valid socket`, compare the local addresses in JVB's `Pair succeeded` and `Pair validated` messages with the published interface before changing media settings.
5. **Verify release.** Hang up with the visit controls. In the [managed launcher](../../launcher/README.md#session-behavior), time both viewer tracks reaching `ended`, verify camera and mic are blocked in the replacement frame and confirm the desktop still accepts input. Test manual stop, explicit re-enable, a fast reconnect in screen-only mode and a disconnect past the grace period. End the session and check the profile and controller grant have gone.
6. **Interrupt a separate synthetic visit.** While both sides have media, set the guest revocation marker. Check the viewer tracks, guest service, profile, empty grant table, denied relaunch and eventual JVB conference count. Before deleting the room, check both the lease count and provider attendance through the normal scheduler cycle. A 90-second lease uses real time and the job runs every minute. The room window uses the clinic clock. An interrupted media interval can fail the continuous-media check. Preserve that result separately from the revocation outcome. Clean up the disposable room, related rows, input files, grants, trust roots, test profiles, temporary overrides and forwards. Verify that the original guest state is restored.
