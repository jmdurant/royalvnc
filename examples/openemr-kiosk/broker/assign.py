"""Bind one commissioned desktop to one exact NetBird SSO identity."""

import argparse
import http.client
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from broker.assignment import read
from ec2 import desktop as ec2
from maintenance.identity import asset
from proxmox import desktop as proxmox


def write(file, desk):
    with file.open("x") as out:
        json.dump(dict(provider=desk.provider, **asdict(desk)), out, indent=2)
        out.write("\n")


def install_identity(config, desk):
    target = config / "launcher"
    identity = config / "asset"
    key = asset(desk)
    if identity.exists() and identity.read_text().strip() != key:
        raise ValueError("Existing guest identity differs")
    legacy = f"DOD_LAUNCH_HOST={desk.host}\nDOD_ASSIGNEE={desk.email}\nDOD_PROXY_IP={desk.proxy}\n"
    content = legacy + f"DOD_EXPECTED_PEER={desk.peer}\n"
    if target.exists():
        current = target.read_text()
        if current != content:
            # Only upgrade the old Proxmox format for this exact, verified asset.
            if desk.provider != "proxmox" or current != legacy or not identity.exists():
                raise ValueError("Refusing to replace a different launcher assignment")
            with tempfile.NamedTemporaryFile(dir=config, mode="w", delete=False) as f:
                try:
                    f.write(content)
                    f.flush()
                    os.replace(f.name, target)
                finally:
                    Path(f.name).unlink(missing_ok=True)
    else:
        with target.open("x") as out:
            out.write(content)
    if not identity.exists():
        with identity.open("x") as out:
            out.write(key + "\n")


def check_application(desk, settings, config, *, root=Path("/")):
    """Reject an unpinned or clinical guest before writing the new identity."""
    from broker.assignment import GUEST_PROFILE
    from endpoint import validate_url
    from pilot import deployment

    deployment.load(root / GUEST_PROFILE.relative_to("/"), owner=0).require_desk(desk)
    expected = {
        "DOD_APPLICATION": desk.application,
        "DOD_HOST": desk.peer,
        "DOD_ACCESS": "directory",
        "DOD_HANDOFF": "0",
        "DOD_EMBEDDED_PROXY": "1",
        "DOD_MEDIA": "browser",
        "DOD_INTERFACE": "wt0",
    }
    values = {}
    for line in settings:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, equals, value = line.partition("=")
        if not equals or key.strip() != key or key in values or line.endswith("\\"):
            raise ValueError("Expected one literal setting per line")
        values[key] = value
    if any(values.get(k) != v for k, v in expected.items()) or not values.get(
        "DOD_URL"
    ):
        raise ValueError("Expected a dedicated managed application desktop")
    validate_url(values["DOD_URL"])
    relay = root / "etc/systemd/system/dod-guest-clinic.service"
    if (
        relay.exists()
        or relay.is_symlink()
        or any((root / "srv/dod-web").rglob(".dod-handoff"))
    ):
        raise ValueError("Refusing to repurpose a clinic guest")
    for name in ("manager", "manager-ca.pem"):
        path = config / name
        info = path.lstat()
        if (
            path.is_symlink()
            or not path.is_file()
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or not info.st_size
        ):
            raise ValueError("Expected private manager settings for the guest")


def install_guest(args):
    desk = read(args.file)
    config = Path("/etc/dod-kiosk")
    if os.geteuid() or not Path("/etc/dod-kiosk-ready").is_file():
        raise ValueError("Run as root on the assigned guest after cloud-init")
    desk.verify_local()
    if (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", "dod-kiosk.service"], check=False
        ).returncode
        == 0
    ):
        raise ValueError("End the current desktop session before installation")
    settings = (config / "config").read_text().splitlines()
    if isinstance(desk, proxmox.ApplicationDesktop):
        check_application(desk, settings, config)
    elif any(line.startswith("DOD_APPLICATION=") for line in settings):
        raise ValueError("Named application requires its own assignment")
    if "DOD_INTERFACE=wt0" not in settings or "DOD_MEDIA=browser" not in settings:
        raise ValueError("Configure browser mode on wt0 first")
    links = json.loads(
        subprocess.check_output(["ip", "-j", "-4", "addr", "show", "dev", "wt0"])
    )
    if [a["local"] for a in links[0]["addr_info"]] != [desk.peer]:
        raise ValueError("Unexpected NetBird address")
    cert = str(config / "server.crt")
    subprocess.run(
        [
            "openssl",
            "verify",
            "-partial_chain",
            "-trusted",
            cert,
            "-verify_ip",
            desk.peer,
            cert,
        ],
        check=True,
    )
    install_identity(config, desk)
    subprocess.run(
        [Path(__file__).resolve().parents[1] / "launcher/install"], check=True
    )
    subprocess.run(["systemctl", "enable", "dod-launch.service"], check=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    management = commands.add_parser(
        "bind", help="Record a running guest on the management side"
    )
    management.set_defaults(run=proxmox.bind)
    management.add_argument("--host", required=True, help="Proxmox API host")
    management.add_argument("--ca", type=Path, required=True)
    management.add_argument("--token-file", type=Path, required=True)
    management.add_argument("--node", required=True)
    management.add_argument("--vmid", type=int, required=True)
    cloud = commands.add_parser("bind-ec2", help="Record a running EC2 desktop")
    cloud.set_defaults(run=ec2.bind)
    cloud.add_argument("--region", required=True)
    cloud.add_argument("--account", required=True)
    cloud.add_argument("--instance-id", required=True)
    cloud.add_argument("--peer", required=True, help="Enrolled guest wt0 IPv4 address")
    for command in (management, cloud):
        command.add_argument("--email", required=True)
        command.add_argument("--desktop-host", required=True)
        command.add_argument(
            "--proxy", required=True, help="Desktop proxy's NetBird source IP"
        )
    guest = commands.add_parser(
        "install-guest", help="Install the assignment on the matching guest"
    )
    guest.set_defaults(run=install_guest)
    for command in (management, cloud, guest):
        command.add_argument("file", type=Path, help="Private assignment JSON file")
    args = parser.parse_args()
    try:
        desk = args.run(args)
        if desk is not None:
            write(args.file, desk)
    except (
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        http.client.HTTPException,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(f"Assignment failed. {exc}")


if __name__ == "__main__":
    main()
