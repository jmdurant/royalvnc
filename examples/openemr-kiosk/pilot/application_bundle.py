"""Files used by both the browser guest rehearsal and the retained VM."""

import base64
import hashlib
import html
import json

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


def sources(root):
    data = {}
    for name in STATUS_FILES:
        path = root / name
        check(
            path.is_file() and path.resolve() == path and not path.is_symlink(),
            "Expected regular source files",
        )
        data[name] = base64.b64encode(path.read_bytes()).decode("ascii")
    return data


def checked(data):
    check(data.keys() == set(STATUS_FILES), "Unexpected application sources")
    files = {key: base64.b64decode(item, validate=True) for key, item in data.items()}
    check(
        sum(map(len, files.values())) < 650_000 and all(files.values()),
        "Unexpected application size",
    )
    return files


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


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
