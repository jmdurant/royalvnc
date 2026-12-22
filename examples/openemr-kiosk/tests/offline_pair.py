#!/usr/bin/env python3
"""Exercise two dedicated offline Proxmox clones through their guest agents."""

import argparse
import concurrent.futures
import hashlib
import itertools
import json
import os
import re
import subprocess
import time
from pathlib import Path

# The original build is left intact. Only the runtime copy is instrumented.
PROBE = r"""<script>
(() => {
    const name = 'dod_pair_probe';
    const value = crypto.randomUUID();
    const report = result => fetch('/?pair=' + result, {cache:'no-store'});
    const frame = new Promise(resolve => addEventListener('flutter-first-frame',
        () => resolve(Math.round(performance.now())), {once:true}));
    async function storage() {
        if (localStorage.getItem(name) !== null || document.cookie.includes(name + '=') ||
            Object.keys(localStorage).some(key => key.includes('provider_id')))
            throw Error();
        localStorage.setItem(name, value);
        document.cookie = name + '=' + value + '; Path=/; SameSite=Strict; Max-Age=900';
        if (localStorage.getItem(name) !== value || !document.cookie.includes(name + '=' + value))
            throw Error();
        const db = await new Promise((resolve, reject) => {
            const req = indexedDB.open(name, 1);
            req.onupgradeneeded = () => req.result.createObjectStore('probe');
            req.onerror = () => reject();
            req.onsuccess = () => resolve(req.result);
        });
        await new Promise((resolve, reject) => {
            const tx = db.transaction('probe','readwrite');
            const store = tx.objectStore('probe');
            // add must fail on a previous session's key, including after a crash.
            store.add(value, name);
            const read = store.get(name);
            tx.oncomplete = () => read.result === value ? resolve() : reject();
            tx.onabort = tx.onerror = () => reject();
        });
        db.close();
    }
    async function checkStaff() {
        if (!window.pairStaff) return 0;
        for (let step = 0; step < 600; step++) {
            const keys = Object.keys(localStorage).filter(k => k.includes('provider_id'));
            if (keys.length) {
                if (keys.some(k => !localStorage.getItem(k).includes(window.pairStaff))) throw Error();
                return Math.round(performance.now());
            }
            await new Promise(resolve => setTimeout(resolve, 100));
        }
        throw Error('timeout');
    }
    // Send only fixed categories, never exception text, storage or staff data.
    const storageResult = storage().catch(() => {throw 'storage';});
    const staffResult = checkStaff().catch(error => {
        throw error?.message === 'timeout' ? 'staff-timeout' : 'staff-state';
    });
    Promise.all([storageResult, frame, staffResult]).then(([,ms,staff]) => {
        const resources = performance.getEntriesByType('resource');
        const wasm = resources.some(e => e.name.endsWith('/skwasm.wasm'));
        const js = resources.some(e => e.name.endsWith('/canvaskit.wasm'));
        if (wasm === js) throw 'renderer';
        report('clean-' + ms + '-' + staff + '-' + (wasm ? 'skwasm' : 'canvas'));
    })
        .catch(reason => report('failed-' +
            (['storage','staff-timeout','staff-state','renderer'].includes(reason) ? reason : 'other')));
})();
</script>"""

CHECK = r"""
set -euo pipefail
umask 077
cd /run
[[ $(hostname) == "dod-pair-$1" && $(ls /sys/class/net) == lo ]]
[[ $(findmnt -no FSTYPE /run) == tmpfs && -f /etc/dod-kiosk-ready ]]
[[ ! -e /etc/dod-kiosk/launcher && ! -e /etc/dod-kiosk/asset && ! -e /etc/netbird/config.json ]]
[[ ! -e /etc/systemd/system/dod-kiosk.service.d/managed.conf ]]
[[ $(systemctl is-enabled dod-kiosk || :) == disabled ]]
grep -qx DOD_INTERFACE=lo /etc/dod-kiosk/config
grep -qx DOD_URL=http://127.0.0.1:8765/ /etc/dod-kiosk/config
unit=/run/systemd/system/dod-kiosk.service.d
drop=$unit/91-pair.conf
work=/run/dod-offline-pair
tokens=/run/dod-kiosk-access/tokens.json
release=/var/tmp/dod-offline-provider
stopped() {
    ! systemctl is-active --quiet dod-kiosk || return 1
    [[ ! -e /run/dod-kiosk && ! -e /run/dod-capture && -z $(pgrep -u dod-kiosk || :) ]]
    [[ ! -e $tokens || $(cat "$tokens") == '{}' ]]
}
"""

RECOVER = r"""
stopped
[[ ! -e $drop && ! -e $work && ! -e $tokens ]]
if [[ -e $release || -L $release ]]; then
    [[ -d $release && ! -L $release && $(stat -c %u:%a "$release") == 0:700 ]]
    [[ -f $release/owned && ! -L $release/owned && $(stat -c %u:%s "$release/owned") == 0:0 ]]
    for dir in "$release"/{current,bin}; do
        if [[ -e $dir || -L $dir ]]; then
            [[ -d $dir && ! -L $dir && $(stat -c %u "$dir") == 0 ]]
            ! mountpoint -q "$dir" || exit 1
        fi
    done
    # A reboot clears /run and the temporary unit. Only remove the two
    # extracted test directories inside this harness's root-owned cache.
    rm -r --one-file-system -f -- "$release/current" "$release/bin"
fi
"""

PREPARE = (
    RECOVER
    + r"""
cloud-init status | grep -qx 'status: done'
python3 - <<'PY'
from pathlib import Path
from urllib.parse import urlsplit
import json
root = Path('/srv/dod-web')
cfg=json.loads((root/'assets/assets/config.json').read_bytes())
assert urlsplit(cfg['OPENEMR_URL']).hostname == 'clinic.invalid'
assert not cfg.get('OAUTH_CLIENT_SECRET') and not (root/'.dod-handoff').exists()
assert (root/'index.html').read_text().count('<head>') == 1
PY
install -d -m755 "$unit"
mkdir -m755 "$work"
python3 - <<'PY'
from pathlib import Path
page = Path('/srv/dod-web/index.html').read_text()
Path('/run/dod-offline-pair/index.html').write_text(page.replace('<head>', '<head>' + PROBE_JS))
PY
chmod 644 "$work/index.html"
echo 'DOD_MEDIA=browser' >"$work/env"
cat > "$drop" <<'UNIT'
[Service]
EnvironmentFile=/run/dod-offline-pair/env
BindReadOnlyPaths=/run/dod-offline-pair/index.html:/srv/dod-web/index.html
Restart=no
RuntimeMaxSec=6min
ExecStartPre=+/usr/local/lib/dod-kiosk/browser-access prepare
ExecStopPost=+/usr/local/lib/dod-kiosk/browser-access revoke
UNIT
systemctl daemon-reload
touch "$work/armed"
sha256sum /etc/machine-id /etc/dod-kiosk/server.crt /etc/dod-kiosk/media.password | cut -d' ' -f1
""".replace("PROBE_JS", repr(PROBE))
)

START = r"""
[[ -f $work/armed ]]
stopped
systemctl start dod-kiosk
"""

OBSERVE = r"""
[[ -f $work/armed ]]
id=$(systemctl show -p InvocationID --value dod-kiosk)
[[ $id =~ ^[0-9a-f]{32}$ ]]
for attempt in {1..190}; do
    systemctl is-active --quiet dod-kiosk
    events=$(journalctl --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$id")
    case "$events" in
        *'GET /?pair=failed-storage '*) exit 41 ;;
        *'GET /?pair=failed-staff-timeout '*) exit 42 ;;
        *'GET /?pair=failed-staff-state '*) exit 43 ;;
        *'GET /?pair=failed-renderer '*) exit 44 ;;
        *'GET /?pair=failed'*) exit 45 ;;
    esac
    ms=$(sed -nE 's@.*GET /\?pair=clean-([0-9]+-[0-9]+-(canvas|skwasm)) HTTP/.* 200 .*@\1@p' <<<"$events")
    if [[ $ms =~ ^[0-9]+-[0-9]+-(canvas|skwasm)$ ]]; then break; fi
    sleep 1
done
if [[ ! $ms =~ ^[0-9]+-[0-9]+-(canvas|skwasm)$ ]]; then
    if grep -q 'Network service crashed' <<<"$events"; then exit 46; fi
    exit 47
fi
if [[ -e $work/fixture.json ]]; then
    [[ ! $ms =~ -0- ]]
    [[ $(grep -cE 'POST /.*session HTTP/.* 200 ' <<<"$events") == 1 ]]
    [[ $(grep -cE 'POST /.*session HTTP/' <<<"$events") == 1 ]]
fi
[[ -d dod-kiosk/profile/Default && $(stat -c %a dod-kiosk) == 700 ]]
[[ $(stat -c %U dod-kiosk) == dod-kiosk ]]
[[ $(systemctl show -p InvocationID --value dod-kiosk) == "$id" ]]
curl -fsS --max-time 5 --noproxy '*' --cacert /etc/dod-kiosk/server.crt \
    --resolve localhost:8443:127.0.0.1 https://localhost:8443/ >/dev/null
python3 - "$tokens" <<'PY'
import json,sys,re,hashlib
data=json.load(open(sys.argv[1]))
(token,)=data
assert re.fullmatch('[a-f0-9]{64}',token) and data[token]['role']=='controller'
print(hashlib.sha256(token.encode()).hexdigest())
PY
echo "$id"
echo "$ms"
systemctl show -p MemoryCurrent --value dod-kiosk
python3 - "$id" <<'PY'
import json, subprocess, sys
args=['journalctl','--no-pager','-o','json','_SYSTEMD_INVOCATION_ID='+sys.argv[1]]
events=[json.loads(line) for line in subprocess.check_output(args).splitlines()]
start=int(subprocess.check_output(['systemctl','show','-p','ExecMainStartTimestampMonotonic','--value','dod-kiosk']))
end=next(int(event['__MONOTONIC_TIMESTAMP']) for event in events
         if 'GET /?pair=clean-' in str(event.get('MESSAGE','')))
assert end>start>0
print((end-start)//1000)
PY
"""
STOP = r"""
[[ -f $work/armed ]]
systemctl stop dod-kiosk
stopped
[[ ! -e $tokens || $(cat "$tokens") == '{}' ]]
[[ -z $(ss -Hlt 'sport = :8443 or sport = :8765 or sport = :8766') ]]
"""
CLEANUP = (
    STOP
    + r"""
rm "$drop" "$work/armed" "$work/index.html" "$work/env"
rm -f "$tokens"
rm -f "$work"/{fixture.json,pair_claim.py,desktop_request.py,wrapper,start,endpoint.py,browser-access,capture.py}
if [[ -f $work/extracted && -f $release/owned && -d $release/current && ! -L $release/current ]]; then
    rm -r -- "$release/current"
    rm "$work/extracted"
fi
if [[ -f $work/launcher && -f $release/owned && -d $release/bin && ! -L $release/bin ]]; then
    rm -r -- "$release/bin"
    rm "$work/launcher"
fi
rmdir "$work"
systemctl daemon-reload
stopped
"""
)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def verify(vm):
    require(bool(re.fullmatch("[1-9][0-9]{2,8}", vm)), "Expected VM ID")
    config = subprocess.check_output(["qm", "config", vm], text=True)
    require(
        f"name: dod-pair-{vm}" in config.splitlines()
        and "onboot: 0" in config.splitlines()
        and not re.search(
            r"^(?:template|net\d+|ipconfig\d+|args|hookscript|sshkeys|cipassword|cicustom|hostpci\d+|usb\d+|virtiofs\d+|parallel\d+|lock):|^serial\d+: /",
            config,
            re.MULTILINE,
        ),
        "Expected an unassigned offline pair clone",
    )


def run(vm, script, *, data=None, label=None, timeout=230):
    verify(vm)
    response = subprocess.run(
        [
            "qm",
            "guest",
            "exec",
            vm,
            "--timeout",
            str(timeout),
            *(["--pass-stdin", "1"] if data is not None else []),
            "--",
            "/bin/bash",
            "-ec",
            CHECK + script,
            "pair",
            vm,
        ],
        check=False,
        input=data,
        capture_output=True,
        timeout=timeout + 10,
    )
    require(response.returncode == 0, f"VM {vm} guest agent unavailable")
    result = json.loads(response.stdout)
    # Never log guest output, credentials or profile contents.
    if script == OBSERVE:
        category = {
            41: "browser storage",
            42: "staff timeout",
            43: "staff state",
            44: "renderer",
            45: "browser probe",
            46: "no probe after network service crash",
            47: "no browser probe",
        }.get(result.get("exitcode"))
        if category:
            raise RuntimeError(f"VM {vm} failed at observe ({category})")
    require(
        result.get("exitcode") == 0 and not result.get("out-truncated"),
        f"VM {vm} failed at {label or stage(script)}",
    )
    return result.get("out-data", "").splitlines()


def stage(script):
    return {
        PREPARE: "prepare",
        START: "start",
        OBSERVE: "observe",
        STOP: "stop",
        CLEANUP: "cleanup",
    }[script]


def both(vms, script):
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run, vm, script) for vm in vms]
        return [f.result() for f in futures]


def wait_for_pair(vms, timeout=240):
    """Boot can wait two minutes for networking on an intentionally offline VM."""
    for vm in vms:
        verify(vm)
        require(
            subprocess.check_output(["qm", "status", vm], text=True).strip()
            == "status: running",
            "Start the dedicated offline clones first",
        )
    end = time.monotonic() + timeout
    for vm in vms:
        while True:
            try:
                run(
                    vm,
                    "cloud-init status | grep -qx 'status: done'; stopped",
                    label="initial setup",
                    timeout=10,
                )
            except (RuntimeError, subprocess.TimeoutExpired):
                if time.monotonic() >= end:
                    raise RuntimeError(
                        f"VM {vm} did not finish offline setup"
                    ) from None
                time.sleep(4)
            else:
                print(f"VM {vm} isolated and ready", flush=True)
                break


def check_kernels(vms, releases):
    for vm, release in zip(vms, releases, strict=True):
        require(
            re.fullmatch(r"[0-9][a-zA-Z0-9.+~-]+", release), "Invalid kernel release"
        )
        rows = run(
            vm,
            r"""
stopped
[[ ! -e /run/reboot-required && -z $(dpkg --audit) ]]
kernel=$(uname -r)
[[ -s /boot/vmlinuz-$kernel && -s /boot/initrd.img-$kernel ]]
grep -Fq "vmlinuz-$kernel" /boot/grub/grub.cfg
echo "$kernel"
for pkg in "linux-image-$kernel" linux-image-cloud-arm64; do
    dpkg-query -W -f='${db:Status-Status} ${Version}\n' "$pkg"
done
""",
            label="boot verification",
        )
        require(
            len(rows) == 3
            and rows[0] == release
            and rows[1] == rows[2]
            and re.fullmatch(r"installed [0-9][a-zA-Z0-9.+~-]+", rows[1]),
            f"Unexpected VM {vm} booted kernel or metapackage",
        )
        print(f"PASS VM {vm} booted {release} with matching metapackage", flush=True)


def check_browsers(vms, versions):
    identities = [
        check_browser(vm, version) for vm, version in zip(vms, versions, strict=True)
    ]
    require(len(set(identities)) == 2, "Shared host key")
    print("PASS distinct SSH host keys", flush=True)


def check_browser(vm, version):
    require(re.fullmatch(r"[0-9][a-zA-Z0-9.+~-]+", version), "Invalid version")
    values = run(
        vm,
        r"""
stopped
[[ -z $(dpkg --audit) ]]
for pkg in chromium chromium-common chromium-sandbox; do
    dpkg-query -W -f='${db:Status-Status} ${Version}\n' "$pkg"
done
chromium --version
sha256sum /etc/ssh/ssh_host_ed25519_key.pub | cut -c1-64
""",
        label="image verification",
    )
    require(
        len(values) == 5
        and values[:3] == ["installed " + version] * 3
        and values[3].startswith("Chromium " + version.split("-")[0] + " ")
        and re.fullmatch("[a-f0-9]{64}", values[-1]),
        f"Unexpected VM {vm} browser or SSH host key",
    )
    print(f"PASS VM {vm} Chromium {version} and clean package state", flush=True)
    return values[-1]


def shutdown(vms):
    for vm in vms:
        run(
            vm,
            """
stopped
[[ ! -e $tokens && ! -e $drop && ! -e $work ]]
[[ -z $(ss -Hlt 'sport = :8443 or sport = :8765 or sport = :8766') ]]
""",
            label="final isolation check",
        )
    for vm in vms:
        verify(vm)
        subprocess.run(
            ["qm", "shutdown", vm, "--timeout", "90"], timeout=100, check=True
        )
        require(
            subprocess.check_output(["qm", "status", vm], text=True).strip()
            == "status: stopped",
            "Check offline VM power state",
        )
        print(f"VM {vm} stopped and retained", flush=True)


def memory_sample(vm):
    """Sample the Proxmox QEMU process, independently of the guest agent."""
    pidfile = Path("/run/qemu-server") / (vm + ".pid")
    pid = pidfile.read_text().strip()
    require(re.fullmatch("[1-9][0-9]{0,8}", pid), "Missing QEMU PID")
    proc = Path("/proc") / pid
    args = (proc / "cmdline").read_bytes().split(b"\0")
    require(
        any(k == b"-id" and v == vm.encode() for k, v in itertools.pairwise(args)),
        "Unexpected VM process",
    )
    values = {}
    for line in (proc / "smaps_rollup").read_text().splitlines():
        match = re.fullmatch(r"(Rss|AnonHugePages|Swap):\s+([0-9]+) kB", line)
        if match:
            values[match[1]] = int(match[2])
    require(
        len(values) == 3 and values["Rss"] > 0 and pidfile.read_text().strip() == pid,
        "Incomplete QEMU sample",
    )
    return values


def measure(vms, label, changed=None, *, memory=False):
    def observe(vm):
        try:
            row = run(vm, OBSERVE)
        finally:
            if memory and (changed is None or vm == changed):
                try:
                    sample = memory_sample(vm)
                    print(
                        f"VM {vm} {label} QEMU KiB resident {sample['Rss']}, "
                        f"anonymous huge pages {sample['AnonHugePages']}, swap {sample['Swap']}",
                        flush=True,
                    )
                except (OSError, RuntimeError, ValueError):
                    print(f"VM {vm} {label} QEMU sample unavailable", flush=True)
        require(
            len(row) == 5
            and re.fullmatch(r"[0-9]+-[0-9]+-(canvas|skwasm)", row[2])
            and all(re.fullmatch("[0-9]{1,15}", v) for v in row[3:]),
            f"VM {vm} invalid measurement",
        )
        token, session, timing, charged, elapsed = row
        if changed is None or vm == changed:
            ms, saved, renderer = timing.split("-")
            frame, staff = int(ms), int(saved)
            print(
                f"VM {vm} {label} {renderer} clean state, Flutter first frame {frame} ms, "
                + (f"synthetic staff saved {staff} ms, " if staff else "")
                + f"kiosk {int(charged) // 1048576} MiB, service to probe {int(elapsed)} ms",
                flush=True,
            )
        return token, session

    # Emit each observation as it arrives, and keep VM ordering for the
    # isolation checks. A failed neighbour still fails the overall round.
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(observe, vm) for vm in vms]
        errors = []
        rows = []
        for future in futures:
            try:
                rows.append(future.result())
            except RuntimeError as error:
                errors.append(str(error))
        if errors:
            raise RuntimeError(", ".join(errors))
        return rows


def stage_provider(vm):
    folder = Path(__file__).resolve().parent
    digest = hashlib.sha256((folder / "web.tgz").read_bytes()).hexdigest()
    mount = (folder / "mount").read_text()
    require(
        re.fullmatch(r"/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*", mount), "Invalid mount"
    )
    cached = run(
        vm,
        r"""
stopped
[[ -f $work/armed ]]
if [[ -e $release ]]; then
    [[ -d $release && ! -L $release && -f $release/owned && $(stat -c %u:%a "$release") == 0:700 ]]
    if [[ -f $release/web.tgz ]]; then sha256sum "$release/web.tgz" | cut -c1-64; fi
else
    mkdir -m700 "$release"
    touch "$release/owned"
fi
""",
        label="cache check",
    )
    if cached != [digest]:
        print(f"VM {vm} copying verified web archive via guest agent", flush=True)
        with (folder / "web.tgz").open("rb") as web:
            mode = ">"
            while chunk := web.read(768 * 1024):
                run(
                    vm,
                    "stopped; cat " + mode + ' "$release/web.next"',
                    data=chunk,
                    label="web archive",
                )
                mode = ">>"
        run(
            vm,
            'stopped; mv "$release/web.next" "$release/web.tgz"',
            label="save archive",
        )
    for name in (
        "start",
        "endpoint.py",
        "browser-access",
        "capture.py",
        "desktop_request.py",
        "pair_claim.py",
    ):
        run(
            vm,
            f'stopped; cat > "$work/{name}"',
            data=(folder / name).read_bytes(),
            label="copy launcher",
        )
    result = run(
        vm,
        "digest=" + digest + "\nmount=" + mount + "\n" + PROVIDER,
        label="provider setup",
    )
    print(f"VM {vm} provider ready at {mount}", flush=True)
    (identity,) = result
    return identity


PROVIDER = r"""
stopped
[[ -f $work/armed && $(sha256sum "$release/web.tgz" | cut -c1-64) == "$digest" ]]
mkdir -m755 "$release/current"
touch "$work/extracted"
tar xzf "$release/web.tgz" --no-same-owner -C "$release/current"
root="$release/current$mount"
[[ $(cat "${root}.dod-handoff") == provider-v1 ]]
[[ -z $(find "$release/current" -type l -print -quit) ]]
chmod -R a+rX "$release/current"
python3 - "$root" "$mount" <<'PY'
from pathlib import Path
from uuid import uuid4
import json,sys
root, mount = Path(sys.argv[1]), sys.argv[2]
staff = str(uuid4())
print(staff)
cfg = json.loads((root/"assets/assets/config.json").read_bytes())
assert cfg["WEB_BASE_PATH"] == mount and cfg["OAUTH_CLIENT_SECRET"] == ""
assert cfg["OPENEMR_URL"].startswith("https://") and not cfg["IS_PATIENT_APP"]
fixture = dict(mount=mount,staff=staff,client=cfg["OAUTH_CLIENT_ID"],server=cfg["OPENEMR_URL"])
Path("/run/dod-offline-pair/fixture.json").write_text(json.dumps(fixture))
page = (root/"index.html").read_text()
assert page.count("<head>") == 1 and "Content-Security-Policy" in page
assert "pair-probe.js" not in page and not (root/"pair-probe.js").exists()
(root/"pair-probe.js").write_text("window.pairStaff=" + json.dumps(staff) + ";\n" + PROBE_JS)
tag = '<script src="' + mount + 'pair-probe.js"></script>'
assert page.count("</head>") == 1
(root/"index.html").write_text(page.replace("</head>", tag + "</head>"))
PY
chmod 644 "${root}pair-probe.js" "$work"/*.py "$work/fixture.json"
cat > "$work/env" <<ENV
DOD_MEDIA=browser
DOD_URL=http://127.0.0.1:8765$mount
DOD_WATCH_CAPTURE=1
DOD_HANDOFF=1
ENV
cat > "$work/wrapper" <<'WRAPPER'
#!/bin/bash
set -eu
python3 -B /run/dod-offline-pair/pair_claim.py &
exec /usr/local/lib/dod-kiosk/start
WRAPPER
# /run is mounted noexec. Keep it that way. Bind only this clone's private,
# root-owned launcher copy into the service's mount namespace.
mkdir -m755 "$release/bin"
touch "$work/launcher"
install -m755 "$work"/{start,endpoint.py,wrapper} "$release/bin/"
install -m700 "$work"/browser-access "$release/bin/"
install -m644 "$work"/capture.py "$release/bin/"
sed -i '/^BindReadOnlyPaths=/d' "$drop"
cat >>"$drop" <<'UNIT'
BindReadOnlyPaths=/var/tmp/dod-offline-provider/current:/srv/dod-web
BindReadOnlyPaths=/var/tmp/dod-offline-provider/bin:/usr/local/lib/dod-kiosk
RuntimeDirectory=dod-capture
ExecStart=
ExecStart=/usr/bin/dbus-run-session -- /usr/local/lib/dod-kiosk/wrapper
UNIT
systemctl daemon-reload
""".replace("PROBE_JS", repr(PROBE.removeprefix("<script>").removesuffix("</script>")))


def check(vms, provider=False, rounds=1, *, memory=False):
    prepared = []
    try:
        for vm in vms:
            prepared.append(run(vm, PREPARE))
        require(
            all(len(row) == 3 for row in prepared)
            and all(x != y for x, y in zip(*prepared)),
            "Shared clone identity",
        )
        print(
            "PASS distinct machine IDs, TLS certificates and viewer credentials",
            flush=True,
        )
        if provider:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                identities = list(pool.map(stage_provider, vms))
                require(len(set(identities)) == 2, "Expected distinct synthetic staff")
        both(vms, START)
        first = measure(vms, "initial", memory=memory)
        require(all(x != y for x, y in zip(*first)), "Shared live sessions")
        prior = {item for row in first for item in row}
        for index, vm in enumerate(vms):
            run(vm, STOP)
            require(
                run(vms[1 - index], OBSERVE)[:2] == list(first[1 - index]),
                "Neighbour session changed",
            )
            run(vm, START)
            current = measure(vms, "restart", changed=vm, memory=memory)
            require(current[1 - index] == first[1 - index], "Neighbour session changed")
            require(
                prior.isdisjoint(current[index]),
                "Reused session",
            )
            prior.update(current[index])
            first = current
        print("PASS independent restarts and clean browser state", flush=True)
        for trial in range(2, rounds + 1):
            both(vms, STOP)
            both(vms, START)
            current = measure(vms, f"parallel {trial}", memory=memory)
            sessions = {item for row in current for item in row}
            require(len(sessions) == 4 and prior.isdisjoint(sessions), "Session reused")
            prior.update(sessions)
    finally:
        failures = []
        for vm in reversed(vms[: len(prepared)]):
            try:
                run(vm, CLEANUP)
            except (
                OSError,
                RuntimeError,
                ValueError,
                subprocess.SubprocessError,
            ) as exc:
                failures.append(exc)
                continue
            print(
                f"PASS VM {vm} profile, grant, listeners and runtime override cleared",
                flush=True,
            )
        if failures:
            raise RuntimeError("Check offline cleanup on both VMs") from failures[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", action="store_true")
    parser.add_argument(
        "--memory",
        action="store_true",
        help="Sample QEMU resident memory and huge pages after each observation",
    )
    parser.add_argument(
        "--expect-kernel",
        nargs=2,
        metavar=("FIRST", "SECOND"),
        help="Require the two expected cloud kernel releases and matching metapackages",
    )
    parser.add_argument(
        "--expect-browser",
        nargs=2,
        metavar=("FIRST", "SECOND"),
        help="Verify exact Debian Chromium versions and distinct SSH keys before launch",
    )
    parser.add_argument(
        "--shutdown",
        action="store_true",
        help="Shut down both lab VMs after a successful run",
    )
    parser.add_argument("--rounds", type=int, choices=range(1, 11), default=1)
    parser.add_argument("vms", nargs=2)
    args = parser.parse_args()
    require(
        os.geteuid() == 0
        and len(set(args.vms)) == 2
        and all(re.fullmatch("[1-9][0-9]{2,8}", vm) for vm in args.vms),
        "Expected two VM IDs",
    )
    wait_for_pair(args.vms)
    if args.expect_kernel:
        check_kernels(args.vms, args.expect_kernel)
    if args.expect_browser:
        check_browsers(args.vms, args.expect_browser)
    check(args.vms, args.provider, args.rounds, memory=args.memory)
    if args.shutdown:
        shutdown(args.vms)
