"""One-time, drained migration of a retained loopback pair to its exact HTTPS profile."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

if __package__:
    from . import deployment
else:
    import deployment

HERE = Path(__file__).resolve().parent
MANAGER = Path("/etc/dod-workspace")
GUEST = Path("/etc/dod-kiosk")
LIB = Path("/usr/local/lib/dod-kiosk")
SERVICE = Path("/etc/systemd/system/dod-clinic-https.service")
BROKER = Path("/etc/systemd/system/dod-workspace.service.d/retained.conf")
PROG = Path("/opt/dod-workspace")
WEB = Path("/srv/dod-web")
BACKUP = Path("/root/dod-before-https")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run(*args, data=None, timeout=50):
    return subprocess.check_output(
        args, input=data, timeout=timeout, stderr=subprocess.DEVNULL
    )


def record(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def exact_line(data, key, old, new):
    previous = f"{key}={old}"
    require(
        [line for line in data.splitlines() if line.startswith(key + "=")]
        == [previous],
        "Unexpected " + key,
    )
    return (
        "\n".join(
            f"{key}={new}" if line == previous else line for line in data.splitlines()
        )
        + "\n"
    )


def migrate(cfg, new, desk):
    require(
        cfg.assignment == "loopback" and replace(cfg, assignment="https") == new,
        "Only change the assignment mode",
    )
    require(
        desk["provider"] == "proxmox"
        and desk["node"] == cfg.node
        and desk["vmid"] == cfg.vmid
        and desk["host"] == cfg.assigned("desktop"),
        "Wrong source assignment",
    )
    return {**desk, "host": new.assigned("desktop")}


def identity(desk):
    # Same canonical serialization as maintenance.identity.asset.
    return hashlib.sha256(json.dumps(desk, sort_keys=True).encode()).hexdigest()


def check_tls(cfg):
    result = run(
        "curl",
        "-q",
        "--noproxy",
        "*",
        "--max-time",
        "7",
        "-fsS",
        "--connect-to",
        f"{cfg.host('clinic')}:{cfg.https_port}:127.0.0.1:{cfg.clinic_port}",
        cfg.origin("clinic") + "/_pilot/clinic",
    )
    require(result.decode() == cfg.fingerprint(), "Private HTTPS clinic not ready")


def routes(cfg, guest):
    require(not SERVICE.exists(), "HTTPS relay already commissioned")
    contents = {}
    for path in [Path("/etc/hosts")] + (
        [Path("/etc/cloud/templates/hosts.debian.tmpl")] if guest else []
    ):
        hosts = path.read_text()
        require(cfg.host("clinic") not in hosts, "Existing hosts entry")
        contents[path] = (
            hosts.rstrip() + "\n127.0.0.1 " + cfg.host("clinic") + " # dod-clinic\n"
        ).encode()
    with socket.socket() as test:
        test.bind(("127.0.0.1", cfg.https_port))
    contents[SERVICE] = https_service(cfg)
    return contents


def https_service(cfg):
    return f"""[Unit]
Description=Private HTTPS relay for the assigned synthetic clinic
After=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/socat TCP4-LISTEN:{cfg.https_port},bind=127.0.0.1,reuseaddr,fork TCP4:127.0.0.1:{cfg.clinic_port}
DynamicUser=yes
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
RestrictAddressFamilies=AF_INET
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
""".encode()


def stage(changes, guest=False):
    require(
        not BACKUP.exists(),
        "Keep the previous backup. Check the existing migration first.",
    )
    for path in changes:
        require(
            not path.is_symlink()
            and (not path.exists() or (path.is_file() and path.stat().st_uid == 0)),
            "Unexpected target",
        )
    BACKUP.mkdir(mode=0o700)
    for path in changes:
        if path.exists():
            dest = BACKUP / path.relative_to("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            run("cp", "-p", path, dest)
    (BACKUP / "manifest").write_bytes(record([str(p) for p in changes]))
    if guest:
        require(
            not (WEB.parent / "dod-before-https").exists(), "Web backup already present"
        )
    for path, data in changes.items():
        mode, gid = 0o644, 0
        if path.exists():
            mode, gid = stat.S_IMODE(path.stat().st_mode), path.stat().st_gid
        elif path == MANAGER / "clinic.json":
            mode = 0o600
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            try:
                tmp.write(data)
                tmp.flush()
                os.fchown(tmp.fileno(), 0, gid)
                os.fchmod(tmp.fileno(), mode)
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", SERVICE.name)


def guest(old, new, action):
    sys.path.insert(0, str(LIB))
    import idle
    from access_check import provider_identity

    require(
        socket.gethostname() == old.guest
        and deployment.load(LIB / "deployment.json", owner=0) == old,
        "Wrong guest",
    )
    desk = json.loads((HERE / "desk.json").read_bytes())
    target = migrate(old, new, desk)
    require(
        (GUEST / "asset").read_text().strip() == identity(desk)
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == desk["uuid"],
        "Guest ID mismatch",
    )
    current = (GUEST / "launcher").read_text()
    require(
        current
        == (
            f"DOD_LAUNCH_HOST={desk['host']}\nDOD_ASSIGNEE={desk['email']}\n"
            f"DOD_PROXY_IP={desk['proxy']}\nDOD_EXPECTED_PEER={desk['peer']}\n"
        ),
        "Unexpected launcher",
    )
    peer = desk["peer"]
    links = json.loads(run("ip", "-j", "-4", "addr", "show", "dev", "wt0"))
    require(
        [a["local"] for a in links[0]["addr_info"]] == [peer], "Different tunnel peer"
    )
    cert = GUEST / "server.crt"
    run(
        "openssl",
        "verify",
        "-partial_chain",
        "-trusted",
        cert,
        "-verify_ip",
        peer,
        cert,
    )
    config = (GUEST / "config").read_text()
    require(
        {
            "DOD_MEDIA=browser",
            "DOD_INTERFACE=wt0",
            "DOD_HANDOFF=1",
            "DOD_ACCESS=directory",
        }
        <= set(config.splitlines()),
        "Guest policy mismatch",
    )
    config = exact_line(config, "DOD_HOST", old.host("desktop", True), peer)
    (url,) = [
        line.split("=", 1)[1]
        for line in config.splitlines()
        if line.startswith("DOD_URL=")
    ]
    require(
        provider_identity(url) == (old.local_clinic, old.provider_client),
        "Unexpected live build",
    )
    require(
        not (WEB.parent / "dod-before-https").exists() and not WEB.is_symlink(),
        "Unexpected web root",
    )
    with tempfile.TemporaryDirectory(dir=WEB.parent) as folder:
        release = Path(folder) / "web"
        release.mkdir(mode=0o755)
        with tarfile.open(HERE / "web.tgz", "r:gz") as bundle:
            require(
                all(m.isfile() or m.isdir() for m in bundle.getmembers()),
                "Unexpected web archive",
            )
            bundle.extractall(release, filter="data")
        for path in [release, *release.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        require(
            provider_identity(url, release)
            == (new.origin("clinic"), new.provider_client),
            "Wrong provider candidate",
        )
        changes = routes(new, True)
        changes.update(
            {
                LIB / "deployment.json": (HERE / "new.json").read_bytes(),
                LIB / "deployment.py": (HERE / "deployment.py").read_bytes(),
                LIB / "start": (HERE / "start").read_bytes(),
                GUEST / "launcher": exact_line(
                    current, "DOD_LAUNCH_HOST", desk["host"], target["host"]
                ).encode(),
                GUEST / "asset": (identity(target) + "\n").encode(),
                GUEST / "config": config.encode(),
            }
        )
        own = re.search(
            r"/session-([0-9]+)\.scope", Path("/proc/self/cgroup").read_text()
        )
        with idle.launch_lock():
            require(
                own
                and idle.idle(own[1])
                and not idle.MAINTENANCE.exists()
                and not Path("/etc/dod-revoked").exists()
                and not (idle.STATE / "powering-off").exists()
                and not BACKUP.exists(),
                "Guest busy or already migrated",
            )
            check_tls(old)
            if action == "check":
                return
            idle.MAINTENANCE.touch(exist_ok=False)
        run("systemctl", "stop", "dod-launch")
        stage(changes, True)
        WEB.rename(WEB.parent / "dod-before-https")
        release.rename(WEB)
        run("systemctl", "start", "dod-launch")
        require(
            provider_identity(url) == (new.origin("clinic"), new.provider_client),
            "Release check failed",
        )
        require(
            socket.gethostbyname(new.host("clinic")) == "127.0.0.1",
            "Unexpected guest clinic address",
        )
        run(
            "curl",
            "-q",
            "--noproxy",
            "*",
            "--max-time",
            "7",
            "-fsS",
            new.origin("clinic") + "/_pilot/clinic",
        )
        idle.MAINTENANCE.unlink()


def package(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name, value in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(value)
            info.mode = 0o600
            archive.addfile(info, io.BytesIO(value))
    return stream.getvalue()


def install_command(role, action):
    require(
        role in ("guest", "manager") and action in ("check", "apply"), "Unexpected mode"
    )
    return f"""sudo -n /bin/bash -c 'set -euo pipefail
umask 077
d=$(mktemp -d)
trap "rm -rf -- $d" EXIT
cd "$d"
tar --no-same-owner -xf -
python3 -B cutover.py {action} --role {role}'"""


def manager(old, new, action):
    sys.path.insert(0, str(PROG))
    from access import policy, refresh, renewable
    from broker.handoff import Handoff
    from maintenance.identity import asset
    from pilot import manager as vm

    require(
        socket.gethostname() == old.node
        and deployment.load(deployment.MANAGER, owner=0) == old,
        "Wrong manager",
    )
    _, desk = vm.target(old)
    key = asset(desk)
    (source,) = (MANAGER / "assignments").glob("*.json")
    current = json.loads(source.read_bytes())
    require(
        current == dict(provider=desk.provider, **asdict(desk))
        and identity(current) == key,
        "Wrong desktop",
    )
    target = migrate(old, new, current)
    new_key = identity(target)
    uid = policy.subject(key)
    require(
        uid
        and not any((MANAGER / "maintenance").iterdir())
        and not BACKUP.exists()
        and not (MANAGER / "clinic.json").exists(),
        "Manager not ready",
    )
    require(
        json.loads(Path("/run/dod-pilot/handoff.json").read_bytes())
        == {"server": old.local_clinic, "bindings": {}},
        "Existing broker grant",
    )
    clinic = json.loads((HERE / "clinic.json").read_bytes())
    require(
        clinic["email"] == desk.email
        and clinic["google_id"] == uid
        and clinic["callback"] == new.callback(),
        "Clinician mismatch",
    )
    profile = json.loads((MANAGER / "oauth-client-profiles.json").read_bytes())
    binding = {
        "server": new.origin("clinic"),
        "bindings": {
            new_key: {
                "client_id": new.provider_client,
                "secret": clinic["secret"],
                "uuid": clinic["uuid"],
                "google_id": uid,
            }
        },
    }
    handoff = Handoff(binding, profile)
    require(" ".join(handoff.scopes) == clinic["scope"], "Unapproved scope change")
    access = Path("/etc/dod-access/access.json")
    row = {"google_id": uid, "policy": "google"}
    require(
        json.loads(access.read_bytes()) == {"bindings": {key: row}},
        "Access policy changed",
    )
    web = json.loads(Path("/etc/dod-access/google.json").read_bytes())
    fresh = renewable.renew(web)
    require(
        refresh.google_permits(
            refresh.directory_reader(fresh["token"])(uid), uid, desk.email
        ),
        "Directory denied recheck",
    )
    check_tls(old)
    contents = routes(new, False)
    broker = BROKER.read_text()
    source_credential = "LoadCredential=handoff.json:/run/dod-pilot/handoff.json"
    require(broker.count(source_credential) == 1, "Unknown broker credentials")
    broker = broker.replace(
        source_credential, "LoadCredential=handoff.json:/etc/dod-workspace/clinic.json"
    )
    if "Environment=DOD_CLINIC_RECEIPTS=1" not in broker.splitlines():
        broker += "Environment=DOD_CLINIC_RECEIPTS=1\n"
    contents.update(
        {
            MANAGER / "config": exact_line(
                (MANAGER / "config").read_text(),
                "DOD_ENTRY_HOST",
                old.assigned("workspace"),
                new.assigned("workspace"),
            ).encode(),
            MANAGER / "clinic.json": record(binding),
            deployment.MANAGER: (HERE / "new.json").read_bytes(),
            PROG / "pilot/manager.py": (HERE / "manager.py").read_bytes(),
            PROG / "pilot/deployment.py": (HERE / "deployment.py").read_bytes(),
            PROG / "broker/handoff.py": (HERE / "handoff.py").read_bytes(),
            source: record(target),
            access: record({"bindings": {new_key: row}}),
            BROKER: broker.encode(),
        }
    )
    guest_files = {
        k: (HERE / k).read_bytes()
        for k in (
            "cutover.py",
            "deployment.py",
            "new.json",
            "old.json",
            "web.tgz",
            "start",
        )
    }
    guest_files["desk.json"] = record(current)

    def remote(mode):
        run(
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            old.desktop,
            install_command("guest", mode),
            data=package(guest_files),
            timeout=95,
        )

    remote("check")
    print(
        "PASS exact guest, tunnel IP certificate, idle session, both builds, scopes and fresh Directory approval",
        flush=True,
    )
    if action == "check":
        return
    run("systemctl", "stop", "dod-workspace", "dod-access.timer", "dod-access.service")
    remote("apply")
    stage(contents)
    run("systemctl", "start", "dod-access.timer", "dod-access.service")
    require(
        policy.subject(new_key) == uid and not policy.subject(key),
        "New assignment not approved",
    )
    run("systemctl", "start", "dod-workspace")
    print("PASS retained HTTPS assignment installed", flush=True)


def verify_inventory(folder, registered_scopes):
    """Check the complete release, including the scope manifest on new builds."""
    inventory = folder / "SHA256SUMS"
    require(not inventory.is_symlink() and inventory.is_file(), "Invalid inventory")
    manifest = folder / "oauth-client-profiles.json"
    expected = {
        "web.tgz",
        "deployment.json",
        "desktop_on_demand_provider_web.json",
        "revision",
    }
    if manifest.exists() or manifest.is_symlink():
        expected.add(manifest.name)
    seen = set()
    for line in inventory.read_text().splitlines():
        digest, name = line.split("  ")
        require(
            name in expected
            and name not in seen
            and not (folder / name).is_symlink()
            and (folder / name).is_file()
            and hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest,
            "Invalid candidate",
        )
        seen.add(name)
    require(seen == expected, "Missing build checksums")
    if manifest.name in seen:
        data = json.loads(manifest.read_bytes())
        provider = data["provider"]
        scopes = provider["scopes"]
        require(
            data["version"] == 1
            and provider["role"] == "user"
            and provider["registration"] == "per_install_private"
            and isinstance(scopes, list)
            and all(isinstance(s, str) and s.split() == [s] for s in scopes)
            and len(set(scopes)) == len(scopes)
            and scopes.count("offline_access") == 1
            and " ".join(s for s in scopes if s != "offline_access")
            == registered_scopes,
            "Provider scopes do not match the registered clinic client",
        )


def mac(folder, action):
    import clinic
    from workspace import Workspace

    old = deployment.load()
    new = deployment.load(folder / "deployment.json")
    require(
        old.assignment == "loopback" and replace(old, assignment="https") == new,
        "Deployment mismatch",
    )
    registered_scopes = (clinic.LAB / "scopes").read_text().strip()
    verify_inventory(folder, registered_scopes)
    run(
        sys.executable,
        "-B",
        HERE / "check-provider",
        folder,
        "--profile",
        folder / "deployment.json",
    )
    app = Workspace(old)
    require(app.clinic_check(), "Clinic not ready")
    fixture = json.loads((clinic.LAB / "fixture.json").read_bytes())
    uid = clinic.subject(old, fixture, "preflight")
    private = {
        "email": fixture["staffEmail"],
        "callback": fixture["callback"],
        "uuid": fixture["uuid"],
        "secret": fixture["secret"],
        "scope": registered_scopes,
        "google_id": uid,
    }
    files = {
        k: (HERE / k).read_bytes()
        for k in ("cutover.py", "deployment.py", "manager.py")
    }
    files.update(
        {
            "start": (HERE.parent / "start").read_bytes(),
            "old.json": deployment.MAC.read_bytes(),
            "new.json": (folder / "deployment.json").read_bytes(),
            "clinic.json": record(private),
            "web.tgz": (folder / "web.tgz").read_bytes(),
            "handoff.py": (HERE.parent / "broker/handoff.py").read_bytes(),
        }
    )
    backup = app.desk / "pre-https.json"
    require(not backup.exists(), "Preserve the existing Mac backup")
    result = subprocess.run(
        [*app.manager_ssh(), old.node, install_command("manager", action)],
        input=package(files),
        timeout=240,
        check=False,
    )
    require(result.returncode == 0, "Remote installation refused")
    if action == "apply":
        shutil.copyfile(deployment.MAC, backup)
        staged = deployment.MAC.with_suffix(".next")
        staged.write_bytes(files["new.json"])
        staged.replace(deployment.MAC)
        for suffix in ("", ".clinic"):
            run(
                "launchctl",
                "kickstart",
                "-k",
                f"gui/{os.getuid()}/com.desktopondemand.openemr" + suffix,
            )
        print(
            "Mac profile activated. Update controller and edge copies and recheck health."
        )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "apply"))
    parser.add_argument("candidate", type=Path, nargs="?")
    parser.add_argument("--role", choices=("manager", "guest", "mac"), default="mac")
    args = parser.parse_args()
    if args.role == "mac":
        mac(args.candidate.resolve(strict=True), args.action)
    else:
        require(os.geteuid() == 0, "Expected root")
        old = deployment.load(HERE / "old.json", owner=0)
        new = deployment.load(HERE / "new.json", owner=0)
        (guest if args.role == "guest" else manager)(old, new, args.action)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - never expose credentials or OAuth responses.
        sys.exit(
            "Migration stopped ("
            + type(exc).__name__
            + ") "
            + (
                str(exc)
                if type(exc) is ValueError
                else "Check service and profile state."
            )
        )
