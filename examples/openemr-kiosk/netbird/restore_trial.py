"""In-memory restore in the dedicated rehearsal VM only."""

import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

from rotate_store import check, require, rotate


def call(*args, timeout=30):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=timeout)


def docker(*args):
    return call("docker", *args).strip()


def seed_pending(root, cfg):
    """Insert a synthetic pending user only into the offline temporary restore."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    require(
        root.resolve() == root
        and root.parent.parent == Path("/dev/shm")
        and root.name == "restore"
        and not docker("ps", "-aq")
    )
    with closing(
        sqlite3.connect((root / "idp.db").as_uri() + "?mode=ro", uri=True)
    ) as idp:
        ((connector,),) = idp.execute(
            "SELECT id FROM connector WHERE type='google'"
        ).fetchall()
    require(connector.startswith("google-") and len(connector) < 128)
    # Reserved fixture address and a fresh numeric test subject. No real employee
    # record or OAuth session is reused. The offline server stays networkless.
    uid = str(10**34 + secrets.randbelow(10**34)).encode()
    raw = bytes([10, len(uid)]) + uid + bytes([18, len(connector)]) + connector.encode()
    identifier = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    key = base64.b64decode(cfg["server"]["store"]["encryptionKey"], validate=True)

    def field(value):
        iv = secrets.token_bytes(12)
        return base64.b64encode(iv + AESGCM(key).encrypt(iv, value, None)).decode()

    with (
        closing(
            sqlite3.connect((root / "store.db").as_uri() + "?mode=rw", uri=True)
        ) as db,
        db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        ((account, approval),) = db.execute(
            "SELECT id,settings_extra_user_approval_required FROM accounts"
        ).fetchall()
        require(account and approval == 1)
        db.execute(
            """INSERT INTO users
            (id,account_id,role,is_service_user,non_deletable,service_user_name,auto_groups,
             blocked,pending_approval,created_at,issued,name,email)
            VALUES(?,?,'user',0,0,'','[]',1,1,CURRENT_TIMESTAMP,'api',?,?)""",
            (
                identifier,
                account,
                field(b"Offline Reviewer"),
                field(b"reviewer@example.invalid"),
            ),
        )
    return hashlib.sha256(uid).hexdigest(), hashlib.sha256(
        identifier.encode()
    ).hexdigest()


def clinician_pin(root, staged):
    """Pin the existing holder before the first boot, independently of the new grant."""
    with closing(
        sqlite3.connect((root / "store.db").as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        ((group,),) = db.execute(
            "SELECT id FROM groups WHERE name=?", (staged["primary_group"],)
        ).fetchall()
        (identifier,) = [
            identifier
            for identifier, raw in db.execute("SELECT id,auto_groups FROM users")
            if group in json.loads(raw)
        ]
        return hashlib.sha256(identifier.encode()).hexdigest()


def rehearse(cid, root, access, withdraw):
    """The operator and the login file are never mounted in the test container."""
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        folder = Path(tmp)
        for name, source in access["modules"].items():
            require(name.isidentifier())
            (folder / (name + ".py")).write_text(source)
        (folder / "deployment.json").write_text(json.dumps(access["site"]))
        (folder / "private").mkdir(mode=0o700)
        (folder / "private/owner.json").write_text(json.dumps(access["owner"]))
        sys.path.insert(0, tmp)
        try:
            import access_trial

            receipt = root.parent / "operator"
            if not withdraw:
                receipt.mkdir(mode=0o700)
            access_trial.exercise(
                cid,
                root,
                access["proposed"],
                receipt,
                withdraw=withdraw,
                subject=access.get("subject"),
            )
        finally:
            sys.path.remove(tmp)
            for name in access["modules"]:
                sys.modules.pop(name, None)


def boot(root, cfg, image, staged, access=None, *, withdraw=False):
    token = secrets.token_hex(12)
    name = "dod-offline-" + token
    path = root.parent / "config.yaml"
    path.write_bytes(json.dumps(cfg).encode())
    cid = docker(
        "create",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--user=1000:1000",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--restart=no",
        "--log-driver=none",
        "--read-only",
        "--memory=480m",
        "--pids-limit=100",
        "--tmpfs=/tmp:noexec,nosuid,nodev",
        "--mount",
        f"type=bind,source={root},destination=/var/lib/netbird",
        "--mount",
        f"type=bind,source={path},destination=/etc/netbird/config.yaml,readonly",
        "-e",
        "NB_SETUP_PAT_ENABLED=false",
        image,
    ).decode()
    require(len(cid) == 64 and all(ch in "0123456789abcdef" for ch in cid))
    try:
        print("step=container", file=sys.stderr)
        record = json.loads(docker("inspect", cid))[0]
        host = record["HostConfig"]
        require(
            record["Name"] == "/" + name
            and record["Config"]["Image"] == image
            and not host["Privileged"]
            and not host["PortBindings"]
            and host["NetworkMode"] == "none"
            and host["ReadonlyRootfs"]
            and host["LogConfig"]["Type"] == "none"
            and host["RestartPolicy"]["Name"] == "no"
            and len(record["Mounts"]) == 2
        )
        print("step=start", file=sys.stderr)
        docker("start", cid)
        print("step=discovery", file=sys.stderr)
        for _ in range(45):
            require(docker("inspect", "-f", "{{.State.Running}}", cid) == b"true")
            try:
                reply = docker(
                    "exec",
                    cid,
                    "timeout",
                    "4",
                    "bash",
                    "-ec",
                    'exec 3<>/dev/tcp/127.0.0.1/8080; printf "GET /oauth2/.well-known/openid-configuration HTTP/1.0\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n" >&3; cat <&3',
                )
                header, body = reply.split(b"\r\n\r\n", 1)
                require(b" 200 " in header.splitlines()[0])
                metadata = json.loads(body)
                issuer = cfg["server"]["auth"]["issuer"]
                require(
                    metadata["issuer"] == issuer
                    and metadata["authorization_endpoint"] == issuer + "/auth"
                )
                break
            except (subprocess.CalledProcessError, ValueError):
                time.sleep(0.5)
        else:
            raise ValueError()
        if access is not None:
            print("step=access", file=sys.stderr)
            rehearse(cid, root, access, withdraw)
        print("step=stop", file=sys.stderr)
        docker("stop", "--time=15", cid)
        require(docker("inspect", "-f", "{{.State.ExitCode}}", cid) in (b"0", b"143"))
    finally:
        docker("rm", "-f", cid)
    print("step=after-boot", file=sys.stderr)
    check(root, staged=staged)


def restore(raw, root):
    root.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tape:
        for e in tape:
            require(
                e.isfile()
                and not e.issparse()
                and e.name == "./" + Path(e.name).name
                and e.size <= len(raw)
            )
            dst = root / Path(e.name).name
            with dst.open("xb") as out:
                shutil.copyfileobj(tape.extractfile(e), out)
            require(
                hashlib.sha256(dst.read_bytes()).digest()
                == hashlib.sha256(tape.extractfile(e).read()).digest()
            )


def trial(image, cfg_size, expected):
    os.umask(0o077)
    require(
        os.getuid() == 1000
        and call("findmnt", "-n", "-o", "FSTYPE", "-T", "/dev/shm").strip() == b"tmpfs"
        and len(Path("/proc/swaps").read_text().splitlines()) == 1
        and not docker("ps", "-aq")
        and not docker("volume", "ls", "-q")
        and not (Path.home() / "dod-netbird-pilot").exists()
        and not (Path.home() / "dod-private-edge").exists()
    )
    require(
        docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image)
        == b"linux/arm64"
    )
    payload = sys.stdin.buffer.read(260 * 1024**2)
    require(
        hashlib.sha256(payload).hexdigest() == expected
        and shutil.disk_usage("/dev/shm").free > len(payload) * 3
    )
    cfg, staged, access = json.loads(payload[:cfg_size])
    require(access is None or staged is not None)
    require(
        cfg["server"]["listenAddress"] == "127.0.0.1:8080"
        and cfg["server"]["dataDir"] == "/var/lib/netbird"
    )
    raw = payload[cfg_size:]
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        base = Path(tmp)
        for step in ("restore", "replacement", "rollback"):
            print("step=" + step, file=sys.stderr, flush=True)
            root = base / step
            restore(raw, root)
            print("step=schema", file=sys.stderr)
            check(root, staged=staged)
            print("step=" + step + "-ready", file=sys.stderr)
            if step == "restore" and staged and "review_group" in staged:
                staged["owner_pins"] = {"clinician": clinician_pin(root, staged)}
            if step == "replacement":
                settings, n = rotate(root, cfg, staged=staged)
            else:
                settings = cfg
            if access is not None and step == "restore":
                published = access["published"]
                if "review_host" in published:
                    print("step=seed-pending", file=sys.stderr)
                    access["subject"], reviewer = seed_pending(root, cfg)
                    published["owner_pins"] = dict(
                        staged["owner_pins"], reviewer=reviewer
                    )
                    check(root, staged=staged)
                boot(root, settings, image, published, access)
                print("step=access-cold-copy", file=sys.stderr)
                copy_root = base / "granted"
                copy_root.mkdir(mode=0o700)
                for source in root.iterdir():
                    require(
                        source.is_file()
                        and source.resolve() == source
                        and source.stat().st_nlink == 1
                    )
                    target = copy_root / source.name
                    shutil.copyfile(source, target)
                    require(target.read_bytes() == source.read_bytes())
                check(copy_root, staged=published)
                print("step=access-replacement", file=sys.stderr)
                candidate, assigned_count = rotate(root, cfg, staged=published)
                boot(root, candidate, image, published)
                print("step=access-restart", file=sys.stderr)
                boot(copy_root, settings, image, staged, access, withdraw=True)
                shutil.rmtree(copy_root)
            else:
                boot(root, settings, image, staged)
            shutil.rmtree(root)
    require(not docker("ps", "-aq") and not docker("volume", "ls", "-q"))
    print(
        json.dumps(
            {
                "boots": 5 if access else 3,
                "fields": n,
                "access": access is not None,
                "published_fields": assigned_count if access else None,
            }
        )
    )
