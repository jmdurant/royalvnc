"""Only administrator-created assignments can select a provider or target."""

import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path

PROFILE = Path("/etc/dod-workspace/deployment.json")
GUEST_PROFILE = Path("/usr/local/lib/dod-kiosk/deployment.json")
VPN = ipaddress.IPv4Network("100.64.0.0/10")


def changing(holds):
    """Keep all grants closed across a broker restart or interrupted roster change."""
    if holds is None:
        return False
    try:
        (holds / "roster.pending").lstat()
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def hostname(value, role=None):
    # Only an installed, administrator-owned profile can allow a custom port.
    # The regular broker still accepts ordinary DNS names without any profile.
    for profile in (PROFILE, GUEST_PROFILE):
        try:
            profile.lstat()
        except FileNotFoundError:
            continue
        from pilot.deployment import load

        cfg = load(profile, owner=0)
        if profile == GUEST_PROFILE and cfg.additional_desktops:
            raise ValueError("Guest requires its own deployment profile")
        roles = ("desktop", "workspace") if role is None else (role,)
        if not isinstance(value, str) or value not in {
            member.assigned(r) for member in cfg.profiles() for r in roles
        }:
            raise ValueError("Origin differs from the installed deployment")
        return value
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (
        not isinstance(value, str)
        or len(value) > 253
        or not re.fullmatch(rf"{label}(?:\.{label})*\.[a-z]{{2,63}}", value)
    ):
        raise ValueError("Expected a lowercase DNS hostname without a port")
    return value


@dataclass(frozen=True)
class Assignment:
    email: str
    host: str
    peer: str
    proxy: str

    @property
    def grant(self):
        # Keep existing clinical lookups unambiguous. Named desktops have
        # independent grants and cannot occupy the clinical lookup slot.
        return (
            (self.email, self.host) if getattr(self, "application", "") else self.email
        )

    def check_host(self):
        hostname(self.host, "desktop")

    def __post_init__(self):
        self.check_host()
        if not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+", self.email):
            raise ValueError("Expected one exact SSO email")
        if self.peer == self.proxy or any(
            not isinstance(ip, str) or ipaddress.IPv4Address(ip) not in VPN
            for ip in (self.peer, self.proxy)
        ):
            raise ValueError(
                "Expected distinct desktop and proxy NetBird tunnel IPv4 addresses"
            )


def read(file):
    from ec2.desktop import EC2Desktop
    from proxmox.desktop import ApplicationDesktop, ProxmoxDesktop

    data = json.loads(file.read_bytes())
    if not isinstance(data, dict):
        raise TypeError("Expected a desktop assignment object")
    # Older files have no provider field and always describe Proxmox clones.
    provider = data.pop("provider", "proxmox")
    if provider == "proxmox":
        if "application" in data:
            return ApplicationDesktop(**data)
        return ProxmoxDesktop(**data)
    if provider == "ec2":
        return EC2Desktop(**data)
    raise ValueError("Unknown desktop provider")


def directory(folder, entry):
    grants = index((read(file) for file in sorted(folder.glob("*.json"))), entry)
    try:
        PROFILE.lstat()
    except FileNotFoundError:
        return grants
    from pilot import deployment

    cfg = deployment.load(PROFILE, owner=0)
    for desk in grants.values():
        cfg.for_desk(desk)
    return grants


def index(desks, entry):
    """Apply the same uniqueness rules to validated live or proposed records."""
    grants = {}
    used = set()
    exact = {}
    titles = set()
    for desk in desks:
        email = desk.email.casefold()
        title = getattr(desk, "application", "OpenEMR").casefold()
        keys = {desk.host, desk.peer, *desk.identifiers}
        if (
            entry == desk.host
            or used.intersection(keys)
            or exact.setdefault(email, desk.email) != desk.email
            or (email, title) in titles
            or desk.grant in grants
        ):
            raise ValueError("Duplicate or overlapping desktop assignment")
        titles.add((email, title))
        used.update(keys)
        grants[desk.grant] = desk
    if not grants:
        raise ValueError("No desktop assignments")
    return grants
