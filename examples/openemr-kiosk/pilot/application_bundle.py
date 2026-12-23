"""Files used by both the browser guest rehearsal and the retained VM."""

import base64
import hashlib
import html
import io
import json
import re
import tarfile
from pathlib import PurePosixPath

from pilot.guest_network import check

GUEST_FILES = [
    "start",
    "endpoint.py",
    "browser-access",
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

STATUS_FILES = (
    *GUEST_FILES,
    "pilot/install-network",
    "pilot/peer.service",
    "pilot/application_status.html",
    "pilot/install-status",
    "pilot/check-status-guest",
)


def sources(root, *, clinical=False):
    data = {}
    for name in source_files(clinical):
        path = root / name
        check(
            path.is_file() and path.resolve() == path and not path.is_symlink(),
            "Expected regular source files",
        )
        data[name] = base64.b64encode(path.read_bytes()).decode("ascii")
    return data


def source_files(clinical):
    if not clinical:
        return STATUS_FILES
    return (
        *[p for p in STATUS_FILES if p != "pilot/application_status.html"],
        "pilot/credentialing_guest.py",
    )


def checked(data, *, clinical=False):
    check(data.keys() == set(source_files(clinical)), "Unexpected application sources")
    files = {key: base64.b64decode(item, validate=True) for key, item in data.items()}
    check(
        sum(map(len, files.values())) < 650_000 and all(files.values()),
        "Unexpected application size",
    )
    return files


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def source_digest(files, release):
    return digest({"files": files, "release": release} if release else files)


def render(template, application):
    check(template.count(b"@APPLICATION@") == 2, "Check status template")
    return template.replace(b"@APPLICATION@", html.escape(application).encode())


def config(desk):
    return f"""DOD_APPLICATION={desk.application}
DOD_HOST={desk.peer}
DOD_HANDOFF=0
DOD_ACCESS=directory
DOD_EMBEDDED_PROXY=1
DOD_INTERFACE=wt0
DOD_MEDIA=browser
DOD_URL=http://127.0.0.1:8765/
""".encode()


def web_release(data, mount):
    """Bind the reviewed archive to every deployed byte, including the handoff marker."""
    check(
        0 < len(data) <= 64 * 2**20
        and re.fullmatch(r"/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)*", mount),
        "Check provider build size and mount",
    )
    prefix = mount[1:]
    seen, files = set(), {}
    size = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for item in archive:
            path = PurePosixPath(item.name)
            size += item.size
            check(
                not path.is_absolute()
                and ".." not in path.parts
                and path.as_posix() == item.name
                and item.name not in seen
                and len(seen) < 8192
                and 0 <= item.size
                and size <= 192 * 2**20
                and (item.isfile() or item.isdir())
                and (
                    item.name.startswith(prefix)
                    or (item.isdir() and prefix.startswith(item.name + "/"))
                ),
                "Unexpected provider archive member",
            )
            seen.add(item.name)
            if item.isfile():
                files[item.name] = hashlib.sha256(
                    archive.extractfile(item).read()
                ).hexdigest()
    check(
        all(
            prefix + name in files
            for name in (
                ".dod-handoff",
                "index.html",
                "main.dart.js",
                "main.dart.wasm",
                "assets/assets/config.json",
            )
        ),
        "Incomplete provider archive",
    )
    return {
        "size": len(data),
        "archive": hashlib.sha256(data).hexdigest(),
        "tree": digest(files),
        "mount": mount,
    }


def clinical_config(desk, mount):
    return f"""DOD_HOST={desk.peer}
DOD_HANDOFF=1
DOD_ACCESS=directory
DOD_EMBEDDED_PROXY=1
DOD_INTERFACE=wt0
DOD_MEDIA=browser
DOD_URL=http://127.0.0.1:8765{mount}
""".encode()
