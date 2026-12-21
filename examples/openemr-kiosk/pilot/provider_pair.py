"""Run over pinned SSH on the commissioned manager and guest, only while idle."""

import base64
import hashlib
import json
import os
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path


def require(ok, reason="Provider release mismatch or busy desktop"):
    if not ok:
        raise ValueError(reason)


def receive():
    return json.loads(sys.stdin.buffer.readline())


def line(stream):
    value = stream.readline()
    if not value:
        raise EOFError("Update channel closed")
    return value.strip()


def verify_tree(root, expected):
    require(root.is_dir() and not root.is_symlink())
    actual = {}
    for path in root.rglob("*"):
        require(not path.is_symlink() and path.stat().st_uid == 0)
        if not path.is_dir():
            require(path.is_file())
            actual[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    require(actual == expected)


def guest(data):
    import shutil

    lib = Path("/usr/local/lib/dod-kiosk")
    sys.path.insert(0, str(lib))
    import deployment
    import idle
    from access_check import provider_identity

    cfg = deployment.load(lib / "deployment.json", owner=0)
    root = Path("/srv/dod-web")
    require(
        cfg.assignment == "https"
        and cfg.fingerprint() == data["profile"]
        and socket.gethostname() == cfg.guest
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == data["uuid"]
        and Path("/etc/dod-kiosk/asset").read_text().strip() == data["asset"]
    )
    (url,) = [
        s.split("=", 1)[1]
        for s in Path("/etc/dod-kiosk/config").read_text().splitlines()
        if s.startswith("DOD_URL=")
    ]
    identity = (cfg.origin("clinic"), cfg.provider_client)
    with guest_hold(idle, data["ticket"]):  # noqa: F821 - installed helper sent over SSH
        verify_tree(root, data["old"])
        require(provider_identity(url, root) == identity)
        with tempfile.TemporaryDirectory(dir=root.parent) as name:
            staged = Path(name) / "next"
            shutil.copytree(root, staged)
            for relative, encoded in data["changes"].items():
                require(relative in data["old"])
                (staged / relative).write_bytes(
                    base64.b64decode(encoded, validate=True)
                )
            verify_tree(staged, data["new"])
            require(provider_identity(url, staged) == identity)
            print("READY", flush=True)
            if line(sys.stdin.buffer) != b"APPLY":
                return
            saved = root.with_name("dod-previous-" + data["ticket"])
            require(not saved.exists())
            root.rename(saved)
            try:
                staged.rename(root)
                verify_tree(root, data["new"])
                print("INSTALLED", flush=True)
                require(line(sys.stdin.buffer) == b"COMMIT")
            except BaseException:
                if root.exists():
                    root.rename(staged)
                saved.rename(root)
                raise
            print("DONE", flush=True)


def manager(data):
    import inspect

    from access import policy
    from broker.handoff import Handoff
    from maintenance.identity import asset
    from pilot import deployment, peer_tls
    from pilot import manager as vm

    os.umask(0o077)
    cfg = deployment.load(deployment.MANAGER, owner=0)
    require(cfg.assignment == "https" and cfg.fingerprint() == data["profile"])
    provider, desk = vm.target(cfg)
    key = asset(desk)
    require(
        provider.ready(desk, False),
        "Start the assigned guest before checking the release",
    )
    require(policy.subject(key) and policy.proxy_source(key))
    manifest = vm.CONFIG / "oauth-client-profiles.json"
    loaded = Path("/run/credentials/dod-workspace.service") / manifest.name

    def loaded_manifest():
        # systemd mounts its root-owned copy 0440. It has distinct permissions
        # from the persistent private input. Neither may be group-writable.
        require(loaded.lstat().st_mode & 0o777 in (0o400, 0o440))
        return peer_tls.read(loaded)

    before = peer_tls.read(manifest, private=True)
    require(
        loaded_manifest() == before,
        "Restart the broker after client changes",
    )
    after = data.pop("next_profile").encode()
    require(json.loads(before) == data.pop("expected_profile"))
    handoff = Handoff(vm.handoff(cfg), json.loads(after))
    require(handoff.matches(key, policy.subject(key)))
    ticket = secrets.token_hex(16)
    data.update(uuid=desk.uuid, asset=key, ticket=ticket)
    code = data.pop("script")
    code += "\nimport re\nfrom contextlib import contextmanager\n"
    code += inspect.getsource(peer_tls.guest_hold)
    code += "\nguest(receive())"
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=6",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=3",
        cfg.desktop,
        "sudo -n python3 -B -c " + shlex.quote(code),
    ]

    def install(contents):
        peer_tls.replace(manifest, contents)
        peer_tls.restart("dod-workspace")
        subprocess.run(
            ["systemctl", "is-active", "--quiet", "dod-workspace"], check=True
        )
        require(peer_tls.read(manifest, private=True) == contents)
        require(loaded_manifest() == contents)

    with (
        peer_tls.hold(vm.CONFIG / "maintenance" / key, vm.RUNTIME, ticket),
        subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc,
    ):

        def send(value):
            proc.stdin.write(value + b"\n")
            proc.stdin.flush()

        send(json.dumps(data).encode())
        require(line(proc.stdout) == b"READY")
        print("READY", ticket, flush=True)
        action = line(sys.stdin.buffer)
        if action == b"CHECK":
            send(action)
            require(proc.wait(timeout=30) == 0)
            print("CHECKED", flush=True)
            return
        require(action == b"APPLY")
        peer_tls.save({manifest: before}, Path("/root") / ("dod-previous-" + ticket))
        try:
            send(action)
            require(line(proc.stdout) == b"INSTALLED")
            install(after)
            print("INSTALLED", flush=True)
            require(line(sys.stdin.buffer) == b"COMMIT")
        except BaseException:
            proc.stdin.close()
            install(before)
            raise
        send(b"COMMIT")
        require(line(proc.stdout) == b"DONE" and proc.wait(timeout=30) == 0)
    print("DONE", flush=True)
