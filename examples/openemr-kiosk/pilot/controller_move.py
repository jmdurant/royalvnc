"""Move the retained demo controller between two pinned SSH hosts while idle."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from pilot import deployment, workspace

ROOT = Path(__file__).resolve().parents[1]
CONTROL = "dod-netbird-pilot"
EDGE = "dod-private-edge"
DATA = CONTROL + "_data"
STATE = (
    "broker-ca.crt",
    "config.yaml",
    "google-web.json",
    "owner.json",
    "pat.json",
    "tls.crt",
    "tls.key",
    "retained-proxy/credential.json",
    "retained-proxy/roots.crt",
    "retained-proxy/tls/tls.crt",
    "retained-proxy/tls/tls.key",
)
ROUTES = ("routes/employees.caddy", "routes/proxy.crt", "controller.crt")
CODE = (
    "pilot.py",
    "demo.py",
    "connector_redirect.py",
    "proxy_check.py",
    "retained_proxy.py",
    "proxy_source.py",
    "compose.yaml",
    "Caddyfile.in",
    "resume.py",
    "mac_gateway.py",
)
SITE = (
    "Caddyfile",
    "edge-compose.yaml",
    "clinic_routes.py",
    "render-routes",
    "deployment.py",
)
BASE = deployment.BASE / "controller-local"


def require(ok, message="Controller copy failed validation"):
    if not ok:
        raise ValueError(message)


def private(folder):
    info = folder.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and folder.resolve() == folder
    )


def pair(*, allow_application=False):
    private(BASE)
    site = deployment.load()
    target = deployment.load(BASE / "destination.json")
    require(
        site.assignment == "https"
        and not site.platform_ip
        and (
            not site.additional_desktops
            or (
                allow_application
                and len(site.profiles()) == 2
                and not site.application
                and site.profiles()[-1].application
                and not site.profiles()[-1].provider_client
            )
        )
        and site.controller_transport == "tailscale"
        and site.https_port >= 1024
    )
    require(
        target.controller_transport == "lima"
        and target.controller not in (site.controller, site.manager)
        and {
            **target.settings(),
            "controller": site.controller,
            "controller_transport": "tailscale",
            "ssh_user": site.ssh_user,
        }
        == {**site.settings(), "controller_transport": "tailscale"}
    )
    path = (Path.home() / ".lima" / target.controller / "disk").resolve(strict=True)
    require(
        path == BASE / "disks" / target.controller / "disk"
        and path.stat().st_dev == Path.home().stat().st_dev
        and not path.stat().st_mode & 0o077
    )
    return site, target


def remote(ssh, script, *, data=None, timeout=90):
    args, host = ssh
    result = subprocess.run(
        [
            *args,
            host,
            shlex.join(["bash", "-ec", "set -euo pipefail\numask 077\n" + script]),
        ],
        input=data,
        check=False,
        timeout=timeout,
        capture_output=True,
    )
    if result.returncode:
        # Never pass through credentials, command strings, logs or authorization URLs.
        markers = [
            v
            for v in result.stderr.splitlines()
            if re.fullmatch(b"step=[a-z0-9_-]{1,35}", v)
        ]
        reason = markers[-1].decode() if markers else "check SSH and installation"
        raise ValueError("Controller operation stopped at " + reason)
    return result.stdout


def file_spec():
    return [
        CONTROL + "/deployment.json",
        CONTROL + "/.env",
        CONTROL + "/Caddyfile",
        EDGE + "/deployment.json",
        *[CONTROL + "/private/" + s for s in STATE],
        *[EDGE + "/private/" + s for s in ROUTES],
    ]


def validate(archive, site):
    required = set(file_spec())
    seen = set()
    for f in archive:
        name = f.name
        require(
            f.isfile()
            and name not in seen
            and 0 < f.size <= 524288
            and name == str(Path(name))
            and ".." not in Path(name).parts
        )
        if name not in required:
            require(
                name.startswith(EDGE + "/private/data/caddy/")
                and re.fullmatch(r"[a-zA-Z0-9._/@+-]+", name)
            )
        seen.add(name)
    require(required <= seen and len(seen) < 200)
    for service in (CONTROL, EDGE):
        require(
            deployment.parse(
                json.load(archive.extractfile(service + "/deployment.json"))
            )
            == site
        )
    reg = json.load(
        archive.extractfile(CONTROL + "/private/retained-proxy/credential.json")
    )
    require(
        reg["name"] == site.peer_prefix + "-proxy"
        and reg["profile"] == site.fingerprint()
    )
    cfg = json.load(archive.extractfile(CONTROL + "/private/config.yaml"))["server"]
    require(
        cfg["exposedAddress"] == site.controller_origin
        and cfg["auth"]["issuer"] == site.origin("login") + "/oauth2"
    )
    for host in site.plan()["dns"]:
        require(
            all(
                sum(n.endswith(f"/{host}/{host}.{suffix}") for n in seen) == 1
                for suffix in ("key", "crt", "json")
            )
        )


def snapshot(source, site):
    # Include only the mounted, dedicated pilot installation. Never traverse adjacent projects.
    program = r"""
import tarfile,os,sys,stat
from pathlib import Path
root=Path.home()
def file(t,p,n):
    i=p.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=os.getuid() or p.resolve()!=p or i.st_size>524288 or i.st_nlink!=1:
        sys.exit(1)
    t.add(p,n,recursive=False)
with tarfile.open(mode='w|',fileobj=sys.stdout.buffer,format=tarfile.PAX_FORMAT) as out:
    for n in sys.argv[1:]:
        file(out,root/n,n)
    for p in sorted((root/'dod-private-edge/private/data/caddy').rglob('*')):
        if not p.is_dir() and 'locks' not in p.parts:
            file(out,p,str(p.relative_to(root)))
"""
    data = remote(
        source,
        "echo step=static-copy >&2\n"
        + shlex.join(["python3", "-IB", "-c", program, *file_spec()]),
    )
    require(0 < len(data) < 4 * 1024**2)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        validate(archive, site)
    return data


def transfer(payload, name, ssh):
    require(name in ("credentials.tar", "database.tar", "code.tar"))
    digest = hashlib.sha256(payload).hexdigest()
    dest = BASE / name
    if dest.exists():
        require(
            dest.is_file() and not dest.is_symlink() and dest.read_bytes() == payload
        )
    else:
        with dest.open("xb") as fp:
            fp.write(payload)
            fp.flush()
            os.fsync(fp.fileno())
    remote(
        ssh,
        f"""echo step=copy >&2
cd "$HOME"; test "$(id -u)" = 1000
mkdir -p .dod-move
test -O .dod-move && test ! -L .dod-move && test "$(stat -c %a .dod-move)" = 700
cd .dod-move
set -C
if [[ ! -e {name} ]]; then
    cat >{name}.new
    echo "{digest}  {name}.new"|sha256sum --check --status
    mv {name}.new {name}
fi
echo "{digest}  {name}"|sha256sum --check --status""",
        data=payload,
        timeout=180,
    )
    print("Verified copy of", name, len(payload), "bytes", flush=True)


def code_tar():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for dest, folder, names in (
            (CONTROL, "netbird", CODE),
            (CONTROL, "pilot", ("deployment.py",)),
            (EDGE, "pilot", SITE),
        ):
            for name in names:
                path = ROOT / folder / name
                require(path.resolve() == path and path.is_file())
                archive.add(path, dest + "/" + name, recursive=False)
    return out.getvalue()


def prepare(source, dest, site):
    remote(
        dest,
        """echo step=check-empty >&2
test "$(id -u)" = 1000 && test "$(uname -m)" = aarch64
test ! -e "$HOME/dod-netbird-pilot"
test ! -e "$HOME/dod-private-edge"
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
test -z "$(findmnt -t virtiofs,9p -n || :)"
test -z "$(swapon --show=NAME --noheadings)"
""",
    )
    data = snapshot(source, site)
    transfer(data, "credentials.tar", dest)


VALIDATE = r"""
test "$(id -u)" = 1000
cd "$HOME/dod-netbird-pilot"
test -z "$(docker ps -aq)"
echo step=render >&2
python3 -B mac_gateway.py "$IMAGE"
docker compose -f compose.local.yaml config --quiet
echo step=caddy >&2
cd "$HOME/dod-private-edge"
cmp deployment.json ../dod-netbird-pilot/deployment.json
cmp private/controller.crt ../dod-netbird-pilot/private/tls.crt
cmp private/routes/proxy.crt ../dod-netbird-pilot/private/retained-proxy/tls/tls.crt
docker compose --env-file private/edge.env -f local.yaml config --quiet
docker compose --env-file private/edge.env -f local.yaml run --rm --no-deps tls validate --adapter caddyfile --config /etc/caddy/Caddyfile >/dev/null
test -z "$(docker ps -aq)"
"""


def gateway_image():
    (image,) = re.findall(
        r"^DOD_CADDY_IMAGE=(sha256:[a-f0-9]{64})$",
        (BASE / "edge.log").read_text(),
        re.MULTILINE,
    )
    return image


def install_files(dest):
    transfer(code_tar(), "code.tar", dest)
    remote(
        dest,
        r"""
cd "$HOME"
echo step=inventory >&2
test "$(id -u)" = 1000
test ! -e dod-private-edge && test ! -e dod-netbird-pilot
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
echo step=extract >&2
tar --no-same-owner -xf .dod-move/code.tar
tar --no-same-owner -xf .dod-move/credentials.tar
chmod -R go-rwx dod-netbird-pilot dod-private-edge
chmod 700 dod-netbird-pilot dod-private-edge
""",
    )
    remote(dest, "IMAGE=" + gateway_image() + "\n" + VALIDATE)
    print("PASS copied registration, private trust, Google issuer and Caddy validation")


# Work from explicit container names. Read back every restart policy and state.
def inventory(site):
    return (
        EDGE + "-tls-1",
        site.peer_prefix + "-proxy",
        "dod-route-reader-" + site.fingerprint()[:16],
        CONTROL + "-management-1",
        CONTROL + "-edge-1",
        CONTROL + "-dashboard-1",
    )


def status(ssh, site):
    fmt = "{{.Name}} {{.State.Status}} {{.HostConfig.RestartPolicy.Name}}"
    names = inventory(site)
    args = shlex.join(["docker", "inspect", "-f", fmt, *names])
    rows = remote(ssh, args).decode().splitlines()
    require(
        len(rows) == 6
        and all(line.split()[0] == "/" + name for line, name in zip(rows, names))
    )
    return [line.split()[1:] for line in rows]


def stop_original(ssh, site):
    require(status(ssh, site) == [["running", "unless-stopped"]] * 6)
    names = shlex.join(inventory(site))
    remote(
        ssh,
        f"""
echo step=stop >&2
cd ~/dod-netbird-pilot
python3 -B proxy_source.py source >/dev/null
docker update --restart=no {names} >/dev/null
for name in {names}; do docker stop -t 25 "$name" >/dev/null; done
test -z "$(docker ps -q --filter volume={DATA})"
""",
        timeout=150,
    )
    require(status(ssh, site) == [["exited", "no"]] * 6)


def restore_original(ssh, site):
    names = shlex.join(list(reversed(inventory(site))))
    remote(
        ssh,
        f"""
echo step=resume >&2
docker update --restart=unless-stopped {names} >/dev/null
for name in {names}; do docker start "$name" >/dev/null; done
""",
        timeout=130,
    )
    require(status(ssh, site) == [["running", "unless-stopped"]] * 6)


def check_backup(raw):
    require(0 < len(raw) < 256 * 1024**2)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        names = set()
        for item in tar:
            if item.name == "." and item.isdir():
                continue
            require(
                item.isfile()
                and item.name not in names
                and 0 < item.size <= len(raw)
                and not item.issparse()
                and re.fullmatch(
                    r"\./(?:(?:access_logs|events|idp|store|geonames_[0-9]+)\.db|GeoLite2-City_[0-9]+\.mmdb)",
                    item.name,
                )
            )
            if item.name.endswith(".db"):
                require(tar.extractfile(item).read(16) == b"SQLite format 3\x00")
            names.add(item.name)
        require({"./store.db", "./idp.db", "./events.db", "./access_logs.db"} <= names)
        return {
            entry.name[2:]: hashlib.sha256(tar.extractfile(entry).read()).hexdigest()
            for entry in tar
            if entry.isfile()
        }


def check_databases(raw):
    """Check real database pages before accepting a cold transfer."""
    import sqlite3
    import tempfile
    from contextlib import closing

    hashes = check_backup(raw)
    try:
        with (
            tempfile.TemporaryDirectory(dir=BASE) as scratch,
            tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive,
        ):
            for name in hashes:
                if not name.endswith(".db"):
                    continue
                path = Path(scratch) / name
                with path.open("xb") as out:
                    out.write(archive.extractfile("./" + name).read())
                uri = path.as_uri() + "?mode=ro&immutable=1"
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("PRAGMA temp_store=MEMORY")
                    require(
                        db.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",)
                    )
                    require(
                        db.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
                        ).fetchone()
                        == (1,)
                    )
                path.unlink()
    except sqlite3.Error:
        raise ValueError("Cannot verify archived database") from None
    return hashes


def check_code(raw):
    # Check the expected transfer layout, independent of later source edits.
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        expected = {
            *(CONTROL + "/" + x for x in (*CODE, "deployment.py")),
            *(EDGE + "/" + x for x in SITE),
        }
        for entry in archive:
            require(
                entry.isfile() and entry.name in expected and 0 < entry.size <= len(raw)
            )
            expected.remove(entry.name)
        require(not expected)


def check_baseline(site, target):
    """Verify the original transfer artifacts without stopping or restoring services."""
    app = workspace.Workspace(site)
    require(app.local == target)
    dest = app.controller_ssh()
    for name in ("credentials.tar", "code.tar", "database.tar"):
        path = BASE / name
        meta = path.lstat()
        require(
            stat.S_ISREG(meta.st_mode)
            and meta.st_uid == os.getuid()
            and not meta.st_mode & 0o077
            and meta.st_nlink == 1
            and 0 < meta.st_size < (256 if name == "database.tar" else 4) * 1024**2
        )
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        remote(
            dest,
            f"""echo step=baseline >&2
cd "$HOME"
test -O .dod-move && test ! -L .dod-move && test "$(stat -c %a .dod-move)" = 700
cd .dod-move
test -O {name} && test -f {name} && test ! -L {name}
test "$(stat -c %h:%a {name})" = 1:600
sha256sum --check --status -""",
            data=f"{digest}  {name}\n".encode(),
        )
        if name == "database.tar":
            files = check_databases(raw)
        elif name == "credentials.tar":
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
                validate(archive, site)
        else:
            check_code(raw)
    count = sum(name.endswith(".db") for name in files)
    print(f"PASS three matching transfer archives and {count} SQLite integrity checks.")
    print("Pre-login baseline only. Current assignments and revocations may differ.")


def copy_image():
    (caddy,) = re.findall(
        r"image: (caddy@sha256:[a-f0-9]{64})",
        (ROOT / "netbird/compose.yaml").read_text(),
    )
    return caddy


def volume_name(name):
    require(name == DATA or re.fullmatch(r"dod-copy-[0-9a-f]{16}-(source|dest)", name))
    return name


def export_database(source, name):
    caddy = copy_image()
    volume_name(name)
    return remote(
        source,
        f"""
echo step=backup >&2
test -z "$(docker ps -q --filter volume={name})"
docker volume inspect {name} >/dev/null
docker run --rm --pull=never --network=none --read-only --mount type=volume,src={name},dst=/data,volume-nocopy,readonly --entrypoint tar {caddy} -cf - -C /data .
""",
        timeout=120,
    )


def restore_database(dest, name, hashes):
    caddy = copy_image()
    volume_name(name)
    require(
        hashes
        and all(
            re.fullmatch(r"[a-zA-Z0-9._-]+", filename)
            and re.fullmatch(r"[a-f0-9]{64}", digest)
            for filename, digest in hashes.items()
        )
    )
    checks = "\n".join(f"{digest}  {filename}" for filename, digest in hashes.items())
    remote(
        dest,
        f"""
echo step=restore >&2
test -z "$(docker ps -q --filter volume={name})"
docker volume inspect {name} >/dev/null
docker run --rm --pull=never --network=none --read-only -i --mount type=volume,src={name},dst=/data,volume-nocopy --entrypoint sh {caddy} -ec 'cd /data; test -z "$(ls -A)"; tar -xf -' <"$HOME/.dod-move/database.tar"
echo step=verify-copy >&2
docker run --rm --pull=never --network=none --read-only -i --mount type=volume,src={name},dst=/data,volume-nocopy,readonly --entrypoint sh {caddy} -ec 'cd /data; sha256sum -c - >/dev/null' <<'SUMS'
{checks}
SUMS
""",
    )


def volume(source, dest, site):
    require(status(source, site) == [["exited", "no"]] * 6)
    raw = export_database(source, DATA)
    hashes = check_databases(raw)
    transfer(raw, "database.tar", dest)
    restore_database(dest, DATA, hashes)
    require(status(source, site) == [["exited", "no"]] * 6)
    print("PASS source stopped, all", len(hashes), "volume files matched", flush=True)


STAGE = r"""
echo step=preflight >&2
cd ~/dod-netbird-pilot
dc=(docker compose -f compose.local.yaml)
if [[ -z "$(docker ps -aq --filter label=com.docker.compose.project=dod-netbird-pilot)" ]]; then
    test -z "$(docker volume ls -q)"
    "${dc[@]}" create --pull never >/dev/null
fi
test "$(docker inspect dod-netbird-pilot-management-1 -f '{{.State.Status}}')" = created
docker update --restart=no dod-netbird-pilot-management-1 >/dev/null
"${dc[@]}" start dashboard edge >/dev/null
cd ~/dod-private-edge
echo step=private-login >&2
net=$(docker network inspect dod-netbird-pilot_default --format '{{(index .IPAM.Config 0).Subnet}}')
python3 -B - "$net" <<'PY'
import sys,ipaddress,re
from pathlib import Path
net=ipaddress.IPv4Network(sys.argv[1])
if not net.subnet_of(ipaddress.IPv4Network("172.16.0.0/12")) or net.prefixlen<16:
    sys.exit(1)
p=Path("private/edge.env")
text,n=re.subn(r'^DOD_CONTROLLER_NET=.*$',"DOD_CONTROLLER_NET="+str(net),p.read_text(),flags=re.M)
if n!=1:
    sys.exit(1)
p.write_text(text)
PY
docker compose --env-file private/edge.env -f local.yaml up --no-build --pull never -d >/dev/null
sleep 1
echo step=browser-certificates >&2
python3 -B - <<'PY'
from pathlib import Path
import deployment,ssl,socket,http.client,subprocess
cfg=deployment.load(Path("deployment.json"))
for name in cfg.plan()["dns"]:
    with socket.create_connection(("127.0.0.3", cfg.https_port),timeout=3) as raw,ssl.create_default_context().wrap_socket(raw,server_hostname=name) as s:
        s.sendall(f"GET /_pilot/tls HTTP/1.1\r\nHost: {name}:{cfg.https_port}\r\nConnection: close\r\n\r\n".encode())
        r=http.client.HTTPResponse(s)
        r.begin()
        if r.status!=204:raise ValueError("TLS")
subprocess.run(["docker","exec","dod-netbird-pilot-edge-1","wget","-qO","/dev/null",cfg.origin("login")+"/_pilot/tls"],check=True,timeout=10)
PY
"""


ACTIVATE = r"""
echo step=controller >&2
cd ~/dod-netbird-pilot
test "$(docker inspect -f '{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}' dod-netbird-pilot-management-1)" = 'created no'
docker compose -f compose.local.yaml start management >/dev/null
python3 -B -c 'import pilot;pilot.ready()'
echo step=proxy >&2
python3 -B - <<'PY'
import pilot,retained_proxy
cfg=pilot.profile()
record=pilot.check_private(retained_proxy.TOKEN)
if record["name"]!=cfg.peer_prefix+"-proxy" or record["profile"]!=cfg.fingerprint():
    raise ValueError()
retained_proxy.launch(cfg,record)
PY
echo step=reader >&2
for retry in {1..30}; do
    if python3 -B proxy_source.py source >/dev/null 2>&1; then
        python3 -B proxy_source.py install-reader
        python3 -B proxy_source.py source >/dev/null
        docker update --restart=unless-stopped dod-netbird-pilot-management-1 >/dev/null
        exit 0
    fi
    sleep 2
done
exit 1
"""


BINDING = deployment.BASE / "controller-local.json"


def binding(site, target):
    return {
        "profile": site.fingerprint(),
        "controller": target.controller,
        "ssh_user": target.ssh_user,
    }


def edit_hosts(text, site, enable):
    names = site.plan()["dns"]
    require(
        len(set(names))
        == len(names)
        == len(deployment.ROLES) + len(site.additional_desktops)
        and site.assignment == "https"
        and not site.platform_ip
    )
    marker = "DesktopOnDemand " + site.fingerprint()[:16]
    block = f"# Begin {marker}\n127.0.0.1 " + " ".join(names) + f"\n# End {marker}\n"
    count = text.count(block)
    require(count <= 1)
    original = text.replace(block, "")
    require(original.endswith("\n") and "DesktopOnDemand" not in original)
    for row in original.splitlines():
        other = {v.lower().rstrip(".") for v in row.partition("#")[0].split()[1:]}
        require(not set(names) & other, "Existing name in hosts file")
    return original + block if enable else original


def hosts(site, enable):
    path = Path("/private/etc/hosts")
    require(
        path.resolve() == path
        and path.stat().st_uid == 0
        and not path.stat().st_mode & 0o022
    )
    original = path.read_bytes()
    contents = edit_hosts(original.decode(), site, enable).encode()
    if original == contents:
        return
    if enable:
        backup = BASE / "hosts.before"
        if not backup.exists():
            with backup.open("xb") as f:
                f.write(original)
        require(backup.read_bytes() == original)
    write_hosts(original, contents, "install" if enable else "remove")


def write_hosts(original, contents, operation):
    path = Path("/private/etc/hosts")
    action = {
        "install": "Point the OpenEMR pilot names at this Mac",
        "remove": "Restore the OpenEMR pilot names",
        "append": "Point one additional workspace name at this Mac",
        "undo": "Undo the added workspace name on this Mac",
    }[operation]
    require(path.read_bytes() == original and original != contents)
    # Root executes a fixed, isolated program and receives data only. Refuse
    # concurrent edits, symlinks and unexpected owner or mode.
    script = r"""
import hashlib,sys,os,stat,tempfile,base64
from pathlib import Path
p=Path("/private/etc/hosts")
old=p.read_bytes()
i=p.lstat()
if not (i.st_uid==0 and i.st_nlink==1 and stat.S_ISREG(i.st_mode) and not i.st_mode&0o022 and hashlib.sha256(old).hexdigest()==sys.argv[1]):
    sys.exit(1)
with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
    tmp=Path(f.name)
    f.write(base64.b64decode(sys.argv[2],validate=True))
    f.flush()
    os.fchown(f.fileno(),i.st_uid,i.st_gid)
    os.fchmod(f.fileno(),stat.S_IMODE(i.st_mode))
    os.fsync(f.fileno())
if p.read_bytes()!=old:
    tmp.unlink()
    sys.exit(1)
tmp.replace(p)
"""
    import base64

    cmd = (
        shlex.join(
            [
                workspace.CLT_PYTHON,
                "-I",
                "-B",
                "-c",
                script,
                hashlib.sha256(original).hexdigest(),
                base64.b64encode(contents).decode(),
            ]
        )
        + " && /usr/bin/dscacheutil -flushcache"
    )
    apple = (
        'on run argv\n do shell script (item 1 of argv) with prompt "'
        + action
        + '" with administrator privileges\nend run'
    )
    result = subprocess.run(
        ["/usr/bin/osascript", "-e", apple, cmd],
        check=False,
        capture_output=True,
        timeout=300,
    )
    require(
        result.returncode == 0 and path.read_bytes() == contents,
        "Administrator step incomplete",
    )
    print("Verified Mac hostname configuration", flush=True)


def copied_inputs(raw):
    # Ignore only Caddy's changing housekeeping and certificate metadata.
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        return {
            f.name: hashlib.sha256(archive.extractfile(f).read()).digest()
            for f in archive
            if "/private/data/caddy/" not in f.name or f.name.endswith((".crt", ".key"))
        }


def ready(site):
    from pilot import observe

    app = workspace.Workspace(site)
    observe.drained(site)
    require(app.employees()["running"] == 0 and app.manager("check"))
    check = app.health()
    require(
        workspace.status_view.healthy(check)
        and check["vm"] == "stopped"
        and all(app.routes().values()),
        "Expected idle healthy site",
    )
    require(
        (deployment.BASE / "workspace.py").read_bytes()
        == (ROOT / "pilot/workspace.py").read_bytes()
    )


def stop_new(dest, site):
    # Only the dedicated VM. Verify there are no unknown services first.
    names = inventory(site)
    require(
        set(remote(dest, "docker ps -a --format '{{.Names}}'").decode().split())
        <= set(names)
    )
    remote(
        dest,
        "for n in "
        + shlex.join(names)
        + """;do
   if docker inspect "$n" >/dev/null 2>&1;then
       docker update --restart=no "$n" >/dev/null
       docker stop -t 25 "$n" >/dev/null
   fi
done
test -z "$(docker ps -q)" """,
        timeout=155,
    )


def agent_tools():
    """Reuse the same sign-in guard and graceful database shutdown as an agent update."""
    import runpy

    sys.path.insert(0, str(ROOT / "pilot"))
    try:
        return runpy.run_path(str(ROOT / "pilot/update-agents"))
    finally:
        sys.path.pop(0)


def idle(site):
    # The standalone updater imports its sibling deployment module as a script.
    agent = agent_tools()
    cfg = agent["deployment"].parse(json.loads(json.dumps(site.settings())))
    agent["idle"](agent["workspace"].Workspace(cfg))


def restart_agents():
    agent = agent_tools()
    job = agent["JOB"] + "/" + workspace.CLINIC_PLIST.stem
    if (
        subprocess.run(
            ["launchctl", "print", job],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        ).returncode
        == 0
    ):
        agent["stop_clinic"]()
    agent["start"]()


def verify_files(site, source, dest):
    original = snapshot(source, site)
    require(
        copied_inputs(original)
        == copied_inputs((BASE / "credentials.tar").read_bytes())
    )
    hashes = copied_inputs(original)
    hashes.update(copied_inputs(code_tar()))
    manifest = "".join(
        f"{digest.hex()}  {name}\n" for name, digest in sorted(hashes.items())
    )
    remote(
        dest,
        """echo step=compare >&2
cd "$HOME"
sha256sum --check --status -
test ! -e .dod-move/database.tar
test "$(docker inspect -f '{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}' dod-netbird-pilot-management-1)" = 'created no'
test -z "$(docker ps -q --filter volume=dod-netbird-pilot_data)"
""",
        data=manifest.encode(),
    )
    print(
        "PASS active configuration, registration, certificate and code checksums",
        flush=True,
    )


def preflight(site, target, source, dest):
    require(not os.path.lexists(BINDING) and not os.path.lexists(BASE / "database.tar"))
    require(status(source, site) == [["running", "unless-stopped"]] * 6)
    verify_files(site, source, dest)
    ready(site)
    idle(site)
    staged_browser(site, target, dest)
    print(
        "PASS idle source and staged destination. No names or services changed.",
        flush=True,
    )


def private_move(site, target, source, dest):
    preflight(site, target, source, dest)
    hosts(site, True)
    from pilot import observe

    try:
        observe.drained(site)
        require(status(source, site) == [["running", "unless-stopped"]] * 6)
        verify_files(site, source, dest)
        idle(site)
    except BaseException:
        # A desktop may have opened while we waited for the Mac prompt.
        # No service has stopped. Restore the bookmark without touching Docker.
        hosts(site, False)
        raise
    print("Idle. Stopping the original pilot only.", flush=True)
    try:
        stop_original(source, site)
        volume(source, dest, site)
        remote(dest, ACTIVATE, timeout=150)
        require(status(dest, site) == [["running", "unless-stopped"]] * 6)
        with BINDING.open("x") as fp:
            json.dump(binding(site, target), fp)
        require(workspace.local_binding(site, BINDING) == target)
        restart_agents()
        print("Mac supervisor redirected to its local Linux controller", flush=True)
    except BaseException:
        # Never restart the source until the new VM is confirmed stopped.
        stop_new(dest, site)
        if os.path.lexists(BINDING):
            require(workspace.local_binding(site, BINDING) == target)
            BINDING.unlink()
        restore_original(source, site)
        # Health checks on the original pilot require its original DNS.
        try:
            hosts(site, False)
        finally:
            restart_agents()
        print("Stopped destination and restarted original deployment", flush=True)
        raise


def browser_checks():
    import runpy

    sys.path.insert(0, str(ROOT / "pilot"))
    try:
        return runpy.run_path(str(ROOT / "pilot/check-platform-login"))
    finally:
        sys.path.pop(0)


def staged_browser(site, target, dest):
    from pilot import operator_listener

    request = browser_checks()["request"]
    with operator_listener.staged_browser(target, *dest) as ip:
        for host in site.plan()["dns"]:
            require(request(ip, host, site, "/_pilot/tls")[0] == 204, "TLS")
        for path in ("/_pilot/site", "/_pilot/clinic", *deployment.CLINIC_READ_PATHS):
            require(
                request(ip, site.host("clinic"), site, path)[0] == 403, "Private route"
            )
        require(
            request(
                ip, site.host("clinic"), site, "/oauth2/default/token", method="POST"
            )[0]
            == 403,
            "Private token route",
        )
    print(
        "PASS Mac browser port, four trusted names and private clinic denials",
        flush=True,
    )


def verify_login(site, dest, *, google=False):
    """Check the actual request from the Mac up to Google's own sign-in page."""
    import ipaddress
    import socket

    from netbird import pilot

    require(workspace.Workspace(site).local is not None)
    for name in site.plan()["dns"]:
        require(set(socket.gethostbyname_ex(name)[2]) == {"127.0.0.1"})
    checks = browser_checks()
    client = (
        remote(
            dest,
            """cd ~/dod-netbird-pilot
python3 -B -c 'import pilot;print(pilot.check_private(pilot.PRIVATE/"google-web.json")["web"]["client_id"])'
""",
        )
        .decode()
        .strip()
    )
    require(
        re.fullmatch(r"[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", client)
    )

    def fetch(host, path, method="GET"):
        return checks["request"](
            ipaddress.IPv4Address("127.0.0.1"), host, site, path, method=method
        )

    start = checks["entry"](site, fetch, direct=True)
    login = site.host("login")
    status, _, body = fetch(login, start)
    require(status == 200, "No NetBird login choice")
    _, button = checks["choice"](start, body)
    status, redirect, _ = fetch(login, button)
    pilot.validate_google_redirect(status, redirect, client, site.origin("login"))
    if google:
        checks["google_entry"](redirect)
    print(
        "PASS Mac trusted TLS, private routes, discovery, S256, Google client, redirect and scopes"
    )
    if google:
        print("PASS signed-out Google response. No user authentication performed.")


def recovery(site, target, dest):
    template = (ROOT / "netbird/dod-controller-resume.service.in").read_text()
    unit = (
        template.replace("in the retained lab", "in the retained Mac pilot")
        .replace("dodcontrol", target.ssh_user)
        .replace("@LAB@", CONTROL)
        .replace("@PROFILE@", site.fingerprint() + " --moved")
    )
    require(
        target.controller_transport == "lima"
        and re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", target.ssh_user)
    )
    body = (ROOT / "netbird/resume.py").read_bytes()
    remote(
        dest,
        """echo step=recovery >&2
cd ~/dod-netbird-pilot
test "$(sha256sum resume.py|cut -d' ' -f1)" = """
        + hashlib.sha256(body).hexdigest()
        + """
python3 -IB resume.py """
        + site.fingerprint()
        + """ --moved
dir=$(mktemp -d)
trap 'rm -f "$dir/dod-controller-resume.service"; rmdir "$dir"' EXIT
printf %s """
        + shlex.quote(unit)
        + """ >"$dir/dod-controller-resume.service"
sudo -n install -m644 -o root -g root resume.py /usr/local/lib/dod-controller-resume.py
sudo -n systemd-analyze verify "$dir/dod-controller-resume.service"
sudo -n install -m644 -o root -g root "$dir/dod-controller-resume.service" /etc/systemd/system/dod-controller-resume.service
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now dod-controller-resume.service
test "$(systemctl show -p Result --value dod-controller-resume.service)" = success
""",
    )
    print("PASS local Docker startup order recovery service")


def verify(site, target, dest, *, google):
    app = workspace.Workspace(site)
    require(app.local == target and app.controller_ssh() == dest)
    require(status(dest, site) == [["running", "unless-stopped"]] * 6)
    ready(site)
    verify_login(site, dest, google=google)
    print("PASS private controller, Google memberships, service and sign-in checks")


def controller_boot(dest):
    value = remote(
        dest,
        """systemctl is-enabled --quiet dod-controller-resume.service
test "$(systemctl show -p Result --value dod-controller-resume.service)" = success
cat /proc/sys/kernel/random/boot_id""",
        timeout=15,
    ).strip()
    require(re.fullmatch(rb"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value))
    return value


def fresh_health(site, after):
    """Only accept a current local sample from the installed supervisor."""
    try:
        report = json.loads((deployment.BASE / "health.json").read_bytes())
        checks = report["checks"]
        return (
            report["profile"] == site.fingerprint()
            and report["local_controller"] is True
            and type(report["checked"]) is int
            and after < report["checked"] <= time.time()
            and checks["vm"] == "stopped"
            and workspace.status_view.healthy(checks)
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def restart_check(site, target, *, stop):
    """Observe automatic recovery. Never start the VM from the test itself."""
    import plistlib

    app = workspace.Workspace(site)
    require(app.local == target and target.controller != site.manager)
    dest = app.controller_ssh()
    verify(site, target, dest, google=True)
    before = controller_boot(dest)
    job = plistlib.loads(workspace.PLIST.read_bytes())
    require(job["Label"] == workspace.LABEL and job["KeepAlive"] is True)
    state = workspace.output(
        ["/bin/launchctl", "print", f"gui/{os.getuid()}/{workspace.LABEL}"], timeout=5
    )
    require(re.search(r"^\s*state = running$", state, re.MULTILINE))
    require(fresh_health(site, time.time() - 90))
    require(workspace.local_binding(site, BINDING) == target)
    idle(site)
    if not stop:
        print("PASS idle restart preflight. No VM stopped.")
        return

    print(
        "Stopping only the dedicated controller VM. Waiting for the Mac supervisor.",
        flush=True,
    )
    start = time.monotonic()
    subprocess.run(
        [workspace.LIMA, "stop", target.controller],
        check=True,
        timeout=135,
        capture_output=True,
    )
    cut = time.time()
    print(f"Graceful stop after {time.monotonic() - start:.1f}s", flush=True)
    deadline = time.monotonic() + 210
    while not fresh_health(site, cut):
        if time.monotonic() >= deadline:
            print(
                "No fresh healthy result. Inspect the local supervisor and controller VM.",
                file=sys.stderr,
            )
            raise TimeoutError("Controller recovery")
        time.sleep(2)
    elapsed = time.monotonic() - start
    # Lima can choose a new SSH port after a reboot.
    dest = app.controller_ssh()
    require(controller_boot(dest) != before)
    verify(site, target, dest, google=True)
    print(
        f"PASS new Linux boot, fresh healthy sample observed by {elapsed:.1f}s, checks complete by {time.monotonic() - start:.1f}s"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "prepare",
            "stage",
            "preflight",
            "move",
            "verify",
            "google",
            "recovery",
            "restart-check",
            "baseline-check",
            "restore-hosts",
        ),
    )
    parser.add_argument(
        "--stop-controller",
        action="store_true",
        help="With restart-check, stop the idle local controller VM and observe automatic recovery.",
    )
    args = parser.parse_args()
    if args.stop_controller and args.action != "restart-check":
        parser.error("--stop-controller requires restart-check")
    os.umask(0o077)
    site, target = pair(
        allow_application=args.action
        in ("verify", "google", "recovery", "restart-check")
    )
    # Keep the open descriptor for the duration of the operation. A second
    # invocation must never roll back the first while it is starting services.
    with (BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "restart-check":
            restart_check(site, target, stop=args.stop_controller)
        else:
            run(args.action, site, target)


def run(action, site, target):
    if action == "baseline-check":
        check_baseline(site, target)
        return
    if action == "restore-hosts":
        require(not os.path.lexists(BINDING))
        hosts(site, False)
        return
    app = workspace.Workspace(target)
    app.ensure_controller()
    dest = app.controller_ssh()
    if action in ("verify", "google", "recovery"):
        require(workspace.local_binding(site, BINDING) == target)
        if action == "recovery":
            recovery(site, target, dest)
        else:
            verify(site, target, dest, google=action == "google")
        return
    require(not os.path.lexists(BINDING))
    source = workspace.Workspace(site).controller_ssh()
    if action == "prepare":
        prepare(source, dest, site)
        install_files(dest)
    elif action == "stage":
        remote(dest, STAGE)
        staged_browser(site, target, dest)
        print("PASS staged Mac gateway. No database started.")
    elif action == "preflight":
        preflight(site, target, source, dest)
    else:
        require(action == "move")
        private_move(site, target, source, dest)


if __name__ == "__main__":
    try:
        main()
    except (
        subprocess.SubprocessError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        tarfile.TarError,
    ) as exc:
        print(
            "Controller move stopped ("
            + type(exc).__name__
            + "). Check active services on both hosts before retrying.",
            file=sys.stderr,
        )
        sys.exit(1)
