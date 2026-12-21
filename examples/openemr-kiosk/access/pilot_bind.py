"""Bind one synthetic clinician on the disposable Proxmox manager only."""

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from broker.assignment import directory
from broker.handoff import Handoff
from maintenance.identity import asset

from . import pilot

CONFIG = Path("/etc/dod-workspace")
RUNTIME = Path("/run/dod-pilot")


def assignment(desks, request, guest_asset, cert):
    (desk,) = desks.values()
    key = asset(desk)
    if (
        desk.provider != "proxmox"
        or desk.email != request["email"]
        or Handoff.callback(desk) != request["callback"]
        or guest_asset != key
        or request["certificate"] != hashlib.sha256(cert).hexdigest()
    ):
        raise ValueError("Assignment mismatch")
    return key


def binding(desks, key, data, profile, cfg):
    grant = data["grant"]
    config = {
        "server": cfg.local_clinic,
        "bindings": {
            key: {
                "client_id": cfg.provider_client,
                "uuid": data["uuid"],
                "secret": data["secret"],
                "google_id": grant["google_id"],
            }
        },
    }
    Handoff(config, profile)
    approved, _ = pilot.check(desks, grant)
    if key not in approved:
        raise ValueError("Reader refused the assignment")
    return config


def save(name, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=RUNTIME, delete=False) as temp:
        try:
            json.dump(data, temp)
            temp.flush()
            os.replace(temp.name, RUNTIME / name)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def install(request):
    desks = directory(CONFIG / "assignments", None)
    from pilot import deployment

    cfg = deployment.load(deployment.MANAGER, owner=0)
    (desk,) = desks.values()
    cfg.require_desk(desk)
    if cfg.assignment != "loopback":
        raise ValueError("Only for an isolated loopback assignment")
    guest_asset = subprocess.check_output(
        [
            "ssh",
            "-n",
            "-o",
            "BatchMode=yes",
            cfg.desktop,
            "sudo -n cat /etc/dod-kiosk/asset",
        ],
        timeout=8,
        text=True,
    ).strip()
    key = assignment(
        desks, request, guest_asset, Path("/run/dod-clinic.crt").read_bytes()
    )
    if (RUNTIME / "pilot.json").exists() or json.loads(
        (RUNTIME / "handoff.json").read_bytes()
    ) != {
        "server": cfg.local_clinic,
        "bindings": {},
    }:
        raise ValueError("Refusing to replace a live grant")
    if request.keys() == {"email", "callback", "certificate"}:
        print(key)
        return
    if request.keys() != {
        "email",
        "callback",
        "certificate",
        "grant",
        "uuid",
        "secret",
    }:
        raise ValueError("Unexpected fields")
    config = binding(
        desks,
        key,
        request,
        json.loads((CONFIG / "oauth-client-profiles.json").read_bytes()),
        cfg,
    )
    save("pilot.json", request["grant"])
    try:
        save("handoff.json", config)
    except OSError:
        (RUNTIME / "pilot.json").unlink(missing_ok=True)
        raise


def main():
    if (
        os.getuid() != 0
        or RUNTIME.is_symlink()
        or RUNTIME.stat().st_uid != 0
        or RUNTIME.stat().st_mode & 0o077
    ):
        raise ValueError("Expected root-owned pilot runtime")
    with (RUNTIME / "bind.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(json.load(sys.stdin))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - omit credential-bearing exceptions
        sys.exit("Manager refused pilot setup")
