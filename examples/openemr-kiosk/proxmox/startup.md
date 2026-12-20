# OpenEMR startup in the Arm64 lab

The [lab build](../README.md#build-the-lab-app) uses Flutter 3.50.3 with two choices. On a compatible browser it loads `main.dart.wasm` and `canvaskit/skwasm.wasm`. In Debian Chromium 156 on Xvfb it loaded `main.dart.js` and `canvaskit/chromium/canvaskit.wasm`. Seeing a file ending in `.wasm` alone does not identify the renderer.

## Flutter timing

These measurements start at navigation to a loopback HTTP server and stop at the `flutter-first-frame` event. Each run uses a fresh profile, local Flutter renderer files, no cross-origin isolation and the provider sign-in screen. The event can precede the logo and input readiness. No test signed in. The times exclude OS boot, browser startup, Selkies and NetBird.

| Environment and build | Actual path | Runs | Median first frame |
| --- | --- | ---: | ---: |
| Mac M4, Chrome 159 headless, JS only | JS / CanvasKit | 6 | 542.5 ms |
| Same Mac, dual build | Wasm / skwasm | 6 | 212 ms |
| Debian 13 Arm64 directly under Apple virtualization, dual build | JS / CanvasKit | 5 | 1,035 ms |

The Mac ran alternating build orders. The JS bundle was identical in both outputs. The Debian browser, Xvfb and server shared one CPU by affinity. The six Firebase SDK scripts were absent from every new build. The Google Sign-In client was still requested. The Mac result measures the benefit of switching paths there. It cannot predict a speedup in the VM.

Chromium logged WebGL 1 and 2 as blocked in Xvfb. [Flutter's loader](https://github.com/flutter/flutter/blob/3.50.3/engine/src/flutter/lib/web_ui/flutter_js/src/loader.js#L82-L88) requires WebGL for skwasm. The Proxmox host had no DRM render node under `/dev/dri`, a prerequisite for its `virtio-gl` display option. The guest used a serial console and Xvfb. Test [accelerated virtio-gpu](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) on suitable hardware with a GPU-backed display and verify the browser requests. Keep the Chromium sandbox and default graphics protections enabled.

## Nested VM

The same Debian environment hosted Proxmox VE 9.3.1 in a five-vCPU, 6 GiB Lima VM. One KVM guest cloned from the saved image ran with one vCPU, 2 GiB and Chromium 156.0.8078.149. All completed runs below used JS and CanvasKit. The initial comparison included the archived JS-only page with six Firebase requests and a new dual build with none.

| Guest run in order | Browser launch to navigation | Navigation to Flutter first frame |
| --- | --- | --- |
| Original image, archived app | 33.25 / 17.04 s | 89.14 / 50.17 s |
| Same boot, new app | 32.64 / 22.76 s | 51.37 / 52.25 s |
| Reserved 2 MiB pages, NUMA enabled, balloon device off | 3.44 / 0.70 s | 2.55 / 3.32 s |
| Three more runs on that boot | 0.38 / 0.35 / 0.38 s | 1.47 / 1.49 / 1.55 s |
| Ordinary memory, NUMA enabled, balloon device off | 4.89 / 0.38 s | 2.89 / 1.64 s |
| Ordinary memory, NUMA removed, balloon device off | 3.13 / 0.37 s | 2.68 / 1.44 s |
| Original VM memory settings restored | 2.57 / 0.39 / 0.34 s | 2.14 / 1.36 / 1.31 s |
| Host transparent huge pages disabled | Browser connection timed out | Never navigated |
| Host transparent huge pages restored | 2.92 / 0.37 s | 2.24 / 1.44 s |

Browser launch includes connecting a local timing client to a blank tab. A Chromium network service restart occurred on the first run of each initial pair. The later runs followed a host memory compaction and guest power cycles. Restoring the [default balloon device](https://github.com/proxmox/pve-docs/blob/master/qm.adoc#L680-L686) retained the improvement. The reserved-page test initially failed with a KVM bad-address error with the balloon device present. Keep the template memory settings unchanged. These tests cannot isolate a single cause for the original slow boot.

### Why the host matters

With the original VM memory settings, three successive power cycles gave the following results. Only the disposable Proxmox host's transparent huge page policy changed. The first two columns come from the host and the last from `systemd-analyze time` inside the guest. Guest time excludes firmware, cloud orchestration and kiosk startup.

| Host policy | QEMU anonymous huge pages / resident memory, sampled KiB | Guest kernel + userspace |
| --- | ---: | ---: |
| Original (`always`) | 1,282,048 / 1,317,304 | 7.42 s |
| Disabled (`never`) | 0 / 984,908 | 51.42 s |
| Restored (`always`) | 1,169,408 / 1,208,504 | 7.78 s |

During the original slow runs the host already used `always`, but a sample showed only 563,200 KiB of anonymous huge pages in 1,258,996 KiB resident. A separate cached read of the Chromium executable took 15 s with zero input blocks charged to the process. These observations make host memory mapping a strong lead in this nested environment. Other factors, including cache state and startup contention, can change between boots. The sample ratios describe the QEMU process at different moments and do not measure the exact fraction of guest pages.

On the target server, first record the existing policy and the actual use of [Linux transparent huge pages](https://docs.kernel.org/admin-guide/mm/transhuge.html). Run the following read-only checks as a host administrator for a running lab clone. Compare fresh boots and repeat launches under realistic load before considering host-wide changes.

```sh
vmid=2101
cat /sys/kernel/mm/transparent_hugepage/enabled
pid=$(cat "/run/qemu-server/$vmid.pid")
grep -E '^(Rss|AnonHugePages|Private_Hugetlb|Shared_Hugetlb):' "/proc/$pid/smaps_rollup"
```

## Kiosk check

With the new build installed on the disposable clone and the normal kiosk service running in browser mode, the local server logged the logo request at 2.43 s with the balloon device off and 3.37 s with the original VM settings. Screenshots showed the same test username entered via X11 by 4.84 and 5.71 s respectively, including deliberate waits. Both began on already booted guests after earlier Chromium runs. Selkies listened only on loopback. This checks local input and rendering, excluding SSO, viewer connection, remote video delivery and actual visits. Leave the saved image intact until a fresh clone and a real client pass on the target host.

## Records and repeat procedure

The [35 completed launches](flutter-99f55616.csv) include the two archived `stock` controls. The additional run with host transparent huge pages disabled timed out before navigation. It has no first-frame value and is excluded from the CSV. Keep failures in the report alongside the timing distribution.

An [earlier set of 65 launches](flutter-a32344e7.csv) used provider revision `a32344e7` and five fresh profiles per setting. On direct Debian with default Xvfb, median JS time was 1,093 ms with Firebase scripts and 993 ms without. The dual build still loaded JS there. In a separate isolated software graphics experiment with external DNS blocked, the dual build loaded skwasm in 532 ms versus 1,444 ms for JS. That experiment changed the graphics setup. Do not apply the lab flags to employee sessions. Inspection of that older Wasm build also found native PDF and CAPTCHA imports. The later fixture checks the compiler dependencies for both targets.

To repeat the login comparison, run from `examples/openemr-kiosk` on a lab Mac with Node 24 and Flutter 3.50.3. Use fresh output paths and a browser without an existing desktop session. Use the [login fixture](../README.md#build-the-lab-app) only. No sign-in is performed.

```sh
lab=$(mktemp -d)
./build-lab-web /path/to/app-flutter-openemr "$lab/both"
./build-lab-web /path/to/app-flutter-openemr "$lab/js" --js-only
npm install --prefix "$lab" --ignore-scripts --no-audit --no-fund puppeteer-core@24.43.1
export NODE_PATH="$lab/node_modules"
export CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
node tests/startup.cjs 6 "$lab/both" "$lab/js" > "$lab/launches.csv"
```

The [repeat timer](../tests/startup.cjs) uses Puppeteer. The original runs used a Python DevTools client. Both instrument the first-frame event before navigation, use loopback and a new profile each time, and check which renderer loaded. Treat browser launch overhead as tool-dependent. The repeat timer alternates build order, writes completed trials to stdout and reports failures on stderr with a nonzero exit. On Debian copy the builds, install the same Node dependency there, set `CHROME_BIN` to the Chromium executable and run `xvfb-run -a -s '-screen 0 1280x720x24' node tests/startup.cjs 5 "$lab/both"`. Record host, browser, CPU allocation, memory, cold versus warm boot and the source commit with every run. Measure sign-in to usable desktop separately through the [workspace](workspace.md#test-and-operate).
