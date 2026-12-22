"""An isolated WireGuard pair for the unregistered application VM only.

The broker, launcher, viewer, session policy and kiosk are real. Directory and
proxy approval are synthetic and only exist in a private relay namespace.
"""

import base64
import hashlib
import http.client
import io
import json
import os
import re
import ssl
import subprocess
import sys
import tarfile
import time
from dataclasses import asdict, replace
from pathlib import Path

from pilot.guest_network import check, output

GUEST_FILES = [
    "start",
    "endpoint.py",
    "browser-access",
    "tests/secondary_guest",
    "pilot/deployment.py",
    "pilot/install-profile",
    "broker/assign.py",
    "broker/assignment.py",
    "proxmox/desktop.py",
    "proxmox/provision.py",
    "maintenance/identity.py",
    "maintenance/guest.py",
    "ec2/desktop.py",
    "access/guest.conf",
    "access/mode",
    "access/install",
    "launcher/install",
    "launcher/launcher.py",
    "launcher/launch.html",
    "launcher/capture.py",
    "launcher/desktop_request.py",
    "launcher/idle.py",
    "launcher/access_check.py",
    "launcher/dod-launch.service",
    "launcher/dod-launch.rules",
    "launcher/managed.conf",
    "launcher/dod-idle.service",
    "launcher/dod-idle.timer",
    "launcher/serve-launcher",
]
# These host routes exist only inside the test namespace and disposable guest.
MANAGER, PROXY, GUEST = ("100.64.0." + str(i) for i in (21, 22, 23))
UID = "123456"
USER = "operator@example.invalid"
FIXTURES = Path("broker-fixtures")


def tools(root):
    version = (
        output("apt-cache", "policy", "wireguard-tools")
        .split("Candidate: ")[1]
        .splitlines()[0]
    )
    expected = (
        output("apt-cache", "show", "wireguard-tools=" + version)
        .split("SHA256: ")[1]
        .splitlines()[0]
    )
    deb = root / ("wireguard-tools_" + version + "_arm64.deb")
    if not deb.exists():
        subprocess.run(
            ["apt-get", "download", "wireguard-tools=" + version],
            cwd=root,
            check=True,
            timeout=60,
        )
    check(
        not deb.is_symlink()
        and hashlib.sha256(deb.read_bytes()).hexdigest() == expected,
        "Untrusted WireGuard package",
    )
    output("dpkg-deb", "-x", str(deb), str(root / "wg-tools"))
    return str(root / "wg-tools/usr/bin/wg")


def pack(files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as arc:
        for path, source in files.items():
            if isinstance(source, Path):
                arc.add(source, arcname=path, recursive=False)
            else:
                info = tarfile.TarInfo(path)
                info.size = len(source)
                info.mode = 0o600
                arc.addfile(info, io.BytesIO(source))
    return base64.b64encode(data.getvalue()).decode()


def renewal():
    # Serve only /guest-access on the test tunnel. No credentials or controller
    # configuration from the installed pilot are loaded into this broker.
    import pwd
    import wsgiref.simple_server as wsgi

    from access import policy
    from broker import assignment
    from broker.handoff import Handoff
    from broker.workspace import Workspace
    from pilot import deployment

    account = pwd.getpwnam("nobody")
    check(account.pw_uid and account.pw_gid, "Expected unprivileged broker")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("manager.crt", "manager.key")
    os.chdir(FIXTURES)
    assignment.PROFILE = Path("profile.json")
    assignment.GUEST_PROFILE = Path("uninstalled")
    policy.SNAPSHOT = Path("directory.json")
    policy.PROXY = Path("proxy.json")
    policy.SUSPENSIONS = Path("suspended")
    cfg = deployment.load(assignment.PROFILE, owner=0)
    entry = cfg.assigned("workspace")
    folder = Path("assignments")
    desks = assignment.directory(folder, entry)
    handoff = Handoff(
        {"server": "https://clinic.invalid", "bindings": {}},
        {
            "provider": {
                "role": "user",
                "scopes": ["openid", "api:oemr", "api:fhir", "user/Patient.read"],
            }
        },
    )
    broker = Workspace(
        entry,
        PROXY,
        desks,
        {},
        assignments=folder,
        protected=True,
        embedded=True,
        handoff=handoff,
    )

    def app(env, reply):
        if env["PATH_INFO"] == "/guest-access":
            return broker(env, reply)
        reply("403 Forbidden", [])
        return [b""]

    class Quiet(wsgi.WSGIRequestHandler):
        def log_message(self, *args):
            pass

    with wsgi.make_server(MANAGER, 8445, app, handler_class=Quiet) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        # Only synthetic authorization data is visible inside the jail. The parent
        # refreshes it from outside. Keep the tunnel keys and source tree private.
        os.chroot(".")
        os.chdir("/")
        os.setgroups([])
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
        server.serve_forever()


def launch(net, root, identity, guest, provider):
    import pwd

    from broker import assignment
    from maintenance.identity import asset
    from proxmox.desktop import ApplicationDesktop

    member = replace(net.member, zone="example.invalid", domain="desk.example.invalid")
    vm = str(member.vmid)
    FIXTURES.mkdir()
    os.chown(FIXTURES, 0, pwd.getpwnam("nobody").pw_gid)
    FIXTURES.chmod(0o2750)
    assignment.PROFILE = FIXTURES / "profile.json"
    assignment.PROFILE.write_text(json.dumps(member.settings()))
    assignment.PROFILE.chmod(0o640)
    assignment.GUEST_PROFILE = Path("uninstalled")
    host = member.assigned("desktop")
    desk = ApplicationDesktop(
        email=USER,
        host=host,
        peer=GUEST,
        proxy=PROXY,
        node=member.node,
        vmid=member.vmid,
        uuid=identity,
        application=member.application,
        owner=ApplicationDesktop.binding(host, UID),
    )
    folder = FIXTURES / "assignments"
    for directory in (folder, FIXTURES / "suspended"):
        directory.mkdir()
        directory.chmod(0o2750)
    record = folder / "guest.json"
    record.write_text(json.dumps({"provider": desk.provider, **asdict(desk)}))
    record.chmod(0o640)
    wg = tools(root)
    namespace = ["ip", "netns", "exec", net.ns]
    output(*namespace, "ip", "link", "add", "wt0", "type", "wireguard")
    try:
        key = output(wg, "genkey")
        Path("manager.wg").write_text(key + "\n")
        output(
            *namespace,
            wg,
            "set",
            "wt0",
            "private-key",
            "manager.wg",
            "listen-port",
            "0",
        )
        pub = output(*namespace, wg, "show", "wt0", "public-key")
        output(*namespace, "ip", "link", "set", "wt0", "up")
        port = output(*namespace, wg, "show", "wt0", "listen-port")
        for address in (MANAGER, PROXY):
            output(*namespace, "ip", "addr", "add", address + "/32", "dev", "wt0")
        output(
            *namespace,
            "ip",
            "route",
            "add",
            GUEST + "/32",
            "dev",
            "wt0",
            "src",
            MANAGER,
        )
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                "1",
                "-keyout",
                "manager.key",
                "-out",
                "manager.crt",
                "-subj",
                "/CN=manager.invalid",
                "-addext",
                "subjectAltName=IP:" + MANAGER,
            ],
            check=True,
            capture_output=True,
            timeout=5,
        )
        files = {name: Path(name) for name in GUEST_FILES}
        files.update(
            {
                "wg": Path(wg),
                "manager.crt": Path("manager.crt"),
                "status.html": Path("status.html"),
                "assignment.json": record,
                "pilot/deployment.json": assignment.PROFILE,
                "app.env": f"""DOD_APPLICATION={member.application}
DOD_HOST={GUEST}
DOD_HANDOFF=0
DOD_ACCESS=directory
DOD_EMBEDDED_PROXY=1
DOD_INTERFACE=wt0
DOD_MEDIA=browser
DOD_URL=http://127.0.0.1:8765/
""".encode(),
            }
        )
        import shlex

        args = shlex.join(
            [member.guest, identity, pub, MANAGER, PROXY, member.gateway, port, GUEST]
        )
        result = guest(
            vm,
            'umask 077; mkdir /run/dod-secondary; stage=/run/dod-secondary/tools; mkdir "$stage"; mount -t tmpfs -o mode=0700,size=16m,nodev,nosuid tmpfs "$stage"; cd "$stage"; base64 -d | tar xzf -; bash tests/secondary_guest '
            + args,
            pack(files),
        )
        peer, cert = result.split("\n", 1)
        check(
            re.fullmatch("[A-Za-z0-9+/]{43}=", peer)
            and cert.startswith("-----BEGIN CERTIFICATE-----"),
            "Guest identity missing",
        )
        output(*namespace, wg, "set", "wt0", "peer", peer, "allowed-ips", GUEST + "/32")
        print(
            "PASS configured application identity, guest launcher and independent WireGuard peer",
            flush=True,
        )
        with subprocess.Popen(
            [*namespace, sys.executable, "-Bu", __file__, "broker"]
        ) as broker:
            try:
                # Initiate the tunnel in the direction with the known endpoint.
                check(
                    guest(
                        vm,
                        "curl --cacert /etc/dod-kiosk/manager-ca.pem --retry-connrefused --retry 3 --retry-delay 1 --max-time 4 -s -o /dev/null -w '%{http_code}' https://"
                        + MANAGER
                        + ":8445/",
                    )
                    == "403",
                    "Manager TLS or route denial failed",
                )
                exercise(net, member, desk, asset(desk), guest, cert, broker, provider)
            finally:
                broker.terminate()
                broker.wait(timeout=10)
    finally:
        output(*namespace, "ip", "link", "del", "wt0")


def exercise(net, member, desk, key, guest, cert, broker, provider):
    from access import policy, refresh
    from pilot import package_check

    vm = str(desk.vmid)

    def approval(granted):
        refresh.publish(
            FIXTURES / "directory.json",
            policy.now(),
            {key: {"mode": "google", "google_id": UID}},
        )
        refresh.publish(
            FIXTURES / "proxy.json", policy.now(), {key: PROXY} if granted else {}
        )

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=cert)

    def request(path, expected, session=None, *, user=USER):
        check(broker.poll() is None, "Test broker failed")
        headers = {
            "Host": desk.host,
            "X-NetBird-User": user,
            "X-DOD-Request": "1",
            "Origin": "https://" + desk.host,
        }
        if session:
            headers["X-DOD-Session"] = session
        conn = http.client.HTTPSConnection(
            GUEST, 8444, timeout=22, context=ctx, source_address=(PROXY, 0)
        )
        try:
            conn.request("POST", path, b"", headers=headers)
            reply = conn.getresponse()
            body = reply.read(8192)
            check(
                reply.status == expected,
                f"Unexpected HTTP {reply.status} on {path}, expected {expected}",
            )
            check(not reply.getheader("X-DOD-Signin"), "Unexpected clinic handoff")
            if expected == 200:
                return json.loads(body)
        finally:
            conn.close()

    with (
        open("/proc/self/ns/net", "rb") as original,
        open("/run/netns/" + net.ns, "rb") as target,
    ):
        os.setns(target.fileno(), os.CLONE_NEWNET)
        try:
            approval(True)
            for i in range(35):
                try:
                    request("/ready", 204)
                    break
                except (ConnectionError, TimeoutError):
                    if i == 34:
                        raise
                    time.sleep(0.3)
            request("/begin", 403, user="other@example.invalid")
            start = time.monotonic()
            session = request("/begin", 200)
            check(
                not session["handoff"] and not session["resumed"],
                "Unexpected clinical or resumed session",
            )
            viewer = http.client.HTTPSConnection(
                GUEST, 8443, timeout=6, context=ctx, source_address=(PROXY, 0)
            )
            try:
                viewer.request("GET", "/")
                response = viewer.getresponse()
                check(
                    response.status == 200 and b"<html" in response.read(65536).lower(),
                    "Viewer unavailable",
                )
            finally:
                viewer.close()
            # Never run a host administration command inside the guest-facing network.
            os.setns(original.fileno(), os.CLONE_NEWNET)
            check(
                guest(vm, RENDER) == "rendered",
                "Desktop application verification failed",
            )
            if provider:
                provider(session)
            print(
                f"PASS Chromium rendered dashboard, viewer TLS, capture and transfer flags checked ({time.monotonic() - start:.2f}s from /begin including probes)",
                flush=True,
            )
            snapshot = package_check.guest_inventory(member, desk)
            check(
                snapshot["kernel_source"] and snapshot["asset"] == key,
                "Missing guest inventory",
            )
            print(
                "PASS read-only application inventory during active session",
                len(snapshot["packages"]),
                "packages",
                len(snapshot["sources"]),
                "sources",
                flush=True,
            )
            os.setns(target.fileno(), os.CLONE_NEWNET)
            request("/begin", 423)
            request("/status", 200, session["session"])
            print(
                "PASS first app launch, wrong user and duplicate launch denied",
                flush=True,
            )
            request("/end", 204, session["session"])
            request("/status", 410, session["session"])
            os.setns(original.fileno(), os.CLONE_NEWNET)
            check(guest(vm, CLEAN) == "clean", "Logout left a browser or grant")
            os.setns(target.fileno(), os.CLONE_NEWNET)
            approval(True)
            second = request("/begin", 200)
            check(
                second["token"] != session["token"]
                and second["session"] != session["session"],
                "Reused grant",
            )
            request("/status", 410, session["session"])
            request("/status", 200, second["session"])
            withdrew = time.monotonic()
            approval(False)
            request("/status", 403, second["session"])
            request("/begin", 403)
        finally:
            os.setns(original.fileno(), os.CLONE_NEWNET)
    check(guest(vm, CLEAN) == "clean", "Profile cleanup not observed")
    print(
        f"PASS logout, new grant, withdrawal and profile cleanup observed after {time.monotonic() - withdrew:.2f}s",
        flush=True,
    )
    if provider:
        provider(second)


CLEAN = r"""
for _ in {1..20}; do
    if ! systemctl is-active --quiet dod-kiosk; then break; fi
    sleep 1
done
[[ $(systemctl show dod-kiosk -p ActiveState --value) == inactive ]]
[[ ! -e /run/dod-kiosk && -z $(pgrep -u dod-kiosk || :) ]]
[[ $(cat /run/dod-kiosk-access/tokens.json) == '{}' ]]
[[ -z $(ss -Hlt 'sport = :8443 or sport = :8765 or sport = :8766') ]]
echo clean
"""

RENDER = r"""
trap 'echo "Observation failed at line $LINENO" >&2' ERR
export DISPLAY=:90 XAUTHORITY=/run/dod-kiosk/.Xauthority
for i in {1..65}; do
    systemctl is-active --quiet dod-kiosk
    if runuser -u dod-kiosk --preserve-environment -- xwininfo -root -tree 2>/dev/null | grep -F 'Verified workspace dashboard' >/dev/null; then break; fi
    sleep .2
done
runuser -u dod-kiosk --preserve-environment -- xwininfo -root -tree | grep -F 'Verified workspace dashboard' >/dev/null
[[ -d /run/dod-kiosk/profile/Default && ! -e /run/dod-launch/handoff ]]
[[ -z $(ss -Hlt 'sport = :8766') ]]
python3 -IB - <<'GUEST'
from pathlib import Path
args = []
for p in Path('/proc').glob('[0-9]*/cmdline'):
    try:
        args.append(p.read_bytes().split(b'\0'))
    except (FileNotFoundError, ProcessLookupError):
        pass
options, = [a for a in args if b'--https-port=8443' in a]
for flag in ('--microphone-enabled=false','--webcam-enabled=false','--file-transfers=none',
             '--enable-clipboard=false','--enable-binary-clipboard=false','--enable-sharing=false'):
    assert flag.encode() in options
assert not any(b'/usr/local/lib/dod-kiosk/capture.py' in a for a in args)
GUEST
echo rendered
"""

if __name__ == "__main__" and sys.argv[1:] == ["broker"]:
    renewal()
