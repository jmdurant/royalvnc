"""Check or stage private proxy TLS for one additional application or credentialing desktop. No activation."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from pilot import controller_move as move
from pilot import deployment, desktop_certificate, mac_roster, workspace
from pilot.controller_move import require


def supported(site, after):
    desktop_certificate.next_name(site, after)
    member = after.profiles()[-1]
    return len(site.clinicians()) == 1 and bool(
        member.application or member.clinic_access == deployment.CREDENTIALING
    )


def inspect(app, after, approval=None, *, gateway=False):
    """Call after mac_roster.review has verified the local binding and browser names."""
    site = app.cfg
    require(app.local is not None and site.controller_transport == "tailscale")
    require(supported(site, after))
    require(approval is None or re.fullmatch("[a-f0-9]{64}", approval))
    app.certificates()
    directory = Path(__file__).resolve().parent
    src = (directory / "proxy_preview.py").read_bytes()
    request = {
        "before": site.fingerprint(),
        "after": after.fingerprint(),
        "candidate": after.settings(),
        "approval": approval,
        "files": {
            name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            for name in ("render-routes", "deployment.py", "clinic_routes.py")
        },
    }
    if gateway:
        require(approval is None)
        request["gateway"] = {
            "image": move.gateway_image(),
            "probe": (move.ROOT / "tests/check_employee_edge.py").read_text(),
            "installer": (move.ROOT / "netbird/rollout_files.py").read_text(),
            "mac_gateway": hashlib.sha256(
                (move.ROOT / "netbird/mac_gateway.py").read_bytes()
            ).hexdigest(),
        }
        for name in ("Caddyfile", "edge-compose.yaml"):
            request["files"][name] = hashlib.sha256(
                (directory / name).read_bytes()
            ).hexdigest()
    # The renderer invokes OpenSSL. Reserve stdout for a small structured result.
    script = (
        src.decode()
        + """
out = os.dup(1)
os.dup2(2, 1)
sys.stdout = os.fdopen(out, "w")
controller(json.load(sys.stdin.buffer))
"""
    )
    result = move.remote(
        app.controller_ssh(),
        "cd ~/dod-netbird-pilot && " + shlex.join(["python3", "-B", "-c", script]),
        data=json.dumps(request).encode(),
        timeout=190 if gateway else 60,
    )
    report = json.loads(result, object_pairs_hook=deployment.unique)
    if gateway:
        require(
            report.pop("gateway", None)
            == [
                len(site.plan()["dns"]),
                len(after.plan()["dns"]),
                len(site.plan()["dns"]),
            ]
            and report["ready"] is True
        )
    require(
        set(report) == {"review", "ready"}
        and type(report["ready"]) is bool
        and re.fullmatch("[a-f0-9]{64}", report["review"])
        and (approval is None or (report["ready"] and report["review"] == approval))
    )
    require(
        deployment.load() == site
        and workspace.local_binding(site, move.BINDING) == app.local
    )
    app.certificates()
    return report


def run(app, after, approval, *, gateway=False):
    require(supported(app.cfg, after) and not mac_roster.review(app, after))
    report = inspect(app, after, approval, gateway=gateway)
    if gateway:
        print(
            "PASS isolated file installation, Caddy HTTPS and browser restrictions before, during and after rollback."
        )
    print(
        "Private proxy preview",
        "verified" if report["ready"] else "pending",
        "for",
        len(after.profiles()),
        "desktops. Live routes unchanged.",
    )
    print("Review digest", report["review"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--stage", metavar="REVIEW")
    choice.add_argument(
        "--check-gateway",
        action="store_true",
        help="Check all browser certificates and routes in the pinned Caddy image without publishing a port",
    )
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(
            workspace.Workspace(deployment.load()),
            deployment.load(args.candidate),
            args.stage,
            gateway=args.check_gateway,
        )


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        sys.exit(
            "Private proxy preview unavailable. Check the approved profile, certificates and installed routes."
        )
