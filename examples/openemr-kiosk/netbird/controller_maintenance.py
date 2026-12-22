"""Controller-side maintenance for the exact transferred NetBird 0.85.2 site."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from rotate_store import check, db_path, require, rotate

CONTROL = "dod-netbird-pilot"
DATA = CONTROL + "_data"
SERVER = CONTROL + "-management-1"
EDGE = CONTROL + "-edge-1"
GATEWAY = "dod-private-edge-tls-1"


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], timeout=45, stderr=subprocess.DEVNULL
    ).strip()


def marker(name):
    print("step=" + name, file=sys.stderr, flush=True)


def safe(path, uid):
    meta = path.lstat()
    require(
        stat.S_ISREG(meta.st_mode)
        and meta.st_uid == uid
        and meta.st_nlink == 1
        and path.resolve() == path
        and not meta.st_mode & 0o022
        and 0 < meta.st_size < 192 * 1024**2
    )
    return path.read_bytes()


def atomic(path, value, uid, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(value)
            tmp.flush()
            os.fchown(tmp.fileno(), uid, uid)
            os.fchmod(tmp.fileno(), mode)
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
            d = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(d)
            finally:
                os.close(d)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def local_site(params):
    home = Path.cwd().parent
    root = home / CONTROL
    conf = root / "private/config.yaml"
    require(
        os.getuid() == 0
        and home.parent == Path("/home")
        and home.stat().st_uid == 1000
        and root == Path.cwd()
        and root.resolve() == root
        and (root / "compose.local.yaml").is_file()
    )
    (volume,) = json.loads(docker("volume", "inspect", DATA))
    folder = Path(volume["Mountpoint"])
    require(
        volume["Name"] == DATA
        and volume["Driver"] == "local"
        and not volume["Options"]
        and folder == Path("/var/lib/docker/volumes") / DATA / "_data"
        and folder.resolve() == folder
    )
    cfg = json.loads(safe(conf, 1000))
    require(
        cfg["server"]["auth"]["issuer"] == params["issuer"]
        and cfg["server"]["dataDir"] == "/var/lib/netbird"
    )
    names = [GATEWAY, params["proxy"], params["reader"], SERVER, EDGE]
    records = json.loads(docker("inspect", *names))
    require(
        [r["Name"] for r in records] == ["/" + n for n in names]
        and all(
            r["State"]["Running"]
            and r["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
            for r in records
        )
    )
    gateway, proxy, reader, manager, edge = records
    require(
        manager["Config"]["Image"] == params["image"]
        and manager["HostConfig"]["NetworkMode"] == "container:" + edge["Id"]
        and proxy["Config"]["Labels"]["dod.profile"] == params["profile"]
        and reader["Config"]["Labels"]["dod.reader.profile"] == params["profile"]
        and gateway["Config"]["Labels"]["com.docker.compose.project"]
        == "dod-private-edge"
        and set(
            docker("ps", "-aq", "--no-trunc", "--filter", "volume=" + DATA)
            .decode()
            .split()
        )
        == {reader["Id"], manager["Id"]}
    )
    require(
        any(
            x["Destination"] == "/etc/netbird/config.yaml"
            and x["Source"] == str(conf)
            and not x["RW"]
            for x in manager["Mounts"]
        )
    )
    require(
        any(
            x["Destination"] == "/var/lib/netbird" and x["Name"] == DATA and x["RW"]
            for x in manager["Mounts"]
        )
    )
    require(
        docker("exec", SERVER, "sha256sum", "/etc/netbird/config.yaml")
        .split()[0]
        .decode()
        == hashlib.sha256(safe(conf, 1000)).hexdigest()
    )
    return root, folder, conf, cfg, names


def quiesce(names):
    for name in names:
        docker("stop", "--time=24", name)
    require(not docker("ps", "-q", "--filter", "volume=" + DATA))


def resume(names):
    for name in reversed(names):
        if docker("inspect", "-f", "{{.State.Running}}", name) == b"false":
            docker("start", name)


def control_ready(names, root):
    resume(names[1:])
    for _ in range(45):
        proc = subprocess.run(
            [
                "sudo",
                "-u",
                root.parent.name,
                "-H",
                "python3",
                "-B",
                "proxy_source.py",
                "source",
            ],
            check=False,
            cwd=root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=16,
        )
        if proc.returncode == 0:
            return
        time.sleep(1)
    raise TimeoutError()


def cold_copy(folder, backup):
    require(not docker("ps", "-q", "--filter", "volume=" + DATA))
    check(folder)
    backup.mkdir(mode=0o700)
    for path in folder.iterdir():
        require(
            re.fullmatch(
                r"(?:(?:store|idp|events|access_logs|geonames_[0-9]+)\.db|GeoLite2-City_[0-9]+\.mmdb)",
                path.name,
            )
        )
        copy = backup / path.name
        data = safe(path, 0)
        atomic(copy, data, 0, 0o600)
        require(safe(copy, 0) == data)
    check(backup)


def changes(folder, config, backup):
    # Never re-encrypt the active database in place.
    stage = backup / "staged"
    shutil.copytree(backup / "data", stage)
    new, count = rotate(stage, config)
    require(count >= 2)
    files = {folder / "store.db": (safe(stage / "store.db", 0), 0, 0o644)}
    shutil.rmtree(stage)
    return files, new, count


def publish(files):
    for path, (contents, uid, mode) in files.items():
        atomic(path, contents, uid, mode)
        require(safe(path, uid) == contents)


def verify_config(conf, expected):
    require(json.loads(safe(conf, 1000)) == expected)
    require(
        docker("exec", SERVER, "sha256sum", "/etc/netbird/config.yaml")
        .split()[0]
        .decode()
        == hashlib.sha256(safe(conf, 1000)).hexdigest()
    )


def key_change(params, apply):
    import fcntl
    import secrets

    os.umask(0o077)
    with Path("/run/dod-controller-maintenance.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker("identity")
        root, folder, conf, cfg, names = local_site(params)
        require(shutil.disk_usage(folder).free > 2 * 1024**3)
        check(folder)
        if not apply:
            print("PASS controller volume, registration, schema and mounts")
            return
        backup = Path("/root") / ("dod-before-keys-" + secrets.token_hex(8))
        backup.mkdir(mode=0o700)
        original = {}
        marker("drain")
        managed = names[:-1]
        try:
            quiesce(managed)
            marker("archive")
            cold_copy(folder, backup / "data")
            atomic(backup / "config.yaml", safe(conf, 1000), 0, 0o600)
            require(json.loads(safe(backup / "config.yaml", 0)) == cfg)
            marker("stage")
            files, new, count = changes(folder, cfg, backup)
            files[conf] = (json.dumps(new, indent=2).encode(), 1000, 0o600)
            require(not docker("ps", "-q", "--filter", "volume=" + DATA))
            original = {
                p: (safe(p, uid), uid, mode) for p, (_, uid, mode) in files.items()
            }
            marker("activate")
            publish(files)
            marker("recover-services")
            control_ready(managed, root)
            verify_config(conf, new)
            marker("verify-fields")
            verify_encryption(folder, new)
        except BaseException:
            if original:
                quiesce(managed)
                publish(original)
            resume(managed)
            raise
        resume([GATEWAY])
        print(
            "PASS new relay, cookie and store keys, verified",
            count,
            "fields. Cold backup",
            backup.name,
        )


def verify_encryption(folder, config):
    import base64

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    crypt = AESGCM(
        base64.b64decode(config["server"]["store"]["encryptionKey"], validate=True)
    )
    with closing(
        sqlite3.connect(db_path(folder, "store") + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for table, field in (
            ("users", "email"),
            ("users", "name"),
            ("services", "session_private_key"),
        ):
            for (value,) in db.execute(
                f"SELECT {field} FROM {table} WHERE {field}<>''"
            ):
                raw = base64.b64decode(value, validate=True)
                require(crypt.decrypt(raw[:12], raw[12:], None))


def cert_material(root):
    private = root / "private"
    return (
        private / "tls.crt",
        private / "tls.key",
        root.parent / "dod-private-edge/private/controller.crt",
        private / "retained-proxy/roots.crt",
    )


def stage_certificate(params, ticket, days):
    root, folder, _, _, _ = local_site(params)
    check(folder)
    require(re.fullmatch("[a-f0-9]{32}", ticket) and 90 <= days <= 365)
    cert, key, edge, bundle = cert_material(root)
    old = safe(cert, 1000)
    ca = safe(root / "private/broker-ca.crt", 1000)
    require(old == safe(edge, 1000) and safe(bundle, 1000) == old + b"\n" + ca)
    dest = Path("/root") / ("dod-trust-" + ticket)
    dest.mkdir(mode=0o700)
    for i, file in enumerate((cert, key, edge, bundle)):
        atomic(dest / f"old-{i}", safe(file, 1000), 0, 0o600)
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-days",
            str(days),
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            str(dest / "new-1"),
            "-out",
            str(dest / "new-0"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    new = safe(dest / "new-0", 0)
    require(old != new)
    for i, data in ((2, new), (3, new + b"\n" + ca)):
        atomic(dest / f"new-{i}", data, 0, 0o600)
    print(json.dumps({"old": old.decode(), "new": new.decode()}))


def activate_trust(params, ticket, forward):
    import fcntl

    require(re.fullmatch("[a-f0-9]{32}", ticket))
    os.umask(0o077)
    with Path("/run/dod-controller-maintenance.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        root, _, _, _, names = local_site(params)
        files = cert_material(root)
        dest = Path("/root") / ("dod-trust-" + ticket)

        def version(prefix):
            return {
                file: (safe(dest / f"{prefix}-{i}", 0), 1000, 0o600)
                for i, file in enumerate(files)
            }

        current, after = version("old"), version("new")
        if not forward:
            current, after = after, current
        if all(safe(file, 1000) == after[file][0] for file in files):
            return
        require(all(safe(file, 1000) == current[file][0] for file in files))
        marker("trust-switch")
        try:
            quiesce(names)
            publish(after)
            control_ready(names, root)
            resume([GATEWAY])
            marker("trust-mounts")
            for name, path, local in (
                (EDGE, "/tls.crt", files[0]),
                (SERVER, "/etc/netbird/tls.crt", files[0]),
                (GATEWAY, "/run/controller.crt", files[2]),
                (names[1], "/trust.crt", files[3]),
            ):
                require(
                    docker("exec", name, "sha256sum", path).split()[0].decode()
                    == hashlib.sha256(after[local][0]).hexdigest()
                )
        except BaseException:
            quiesce(names)
            publish(current)
            resume(names)
            raise
