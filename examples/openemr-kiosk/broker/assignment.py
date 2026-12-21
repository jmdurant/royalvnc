"""Only administrator-created assignments can select a provider or target."""

import ipaddress
import json
import re
from dataclasses import dataclass

VPN = ipaddress.IPv4Network("100.64.0.0/10")


def hostname(value):
    # Keep the port in the exact Host and Origin checks for the loopback lab.
    if value in (
        "workspace.dod.localhost:18443",
        "desk.dod.localhost:18443",
        "desk02.dod.localhost:18443",
    ):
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

    def __post_init__(self):
        hostname(self.host)
        if not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+", self.email):
            raise ValueError("Expected one exact SSO email")
        if self.peer == self.proxy or any(
            not isinstance(ip, str) or ipaddress.IPv4Address(ip) not in VPN
            for ip in (self.peer, self.proxy)
        ):
            raise ValueError("Expected distinct desktop and proxy NetBird tunnel IPv4 addresses")


def read(file):
    from ec2.desktop import EC2Desktop
    from proxmox.desktop import ProxmoxDesktop

    data = json.loads(file.read_bytes())
    if not isinstance(data, dict):
        raise TypeError("Expected a desktop assignment object")
    # Older files have no provider field and always describe Proxmox clones.
    provider = data.pop("provider", "proxmox")
    if provider == "proxmox":
        return ProxmoxDesktop(**data)
    if provider == "ec2":
        return EC2Desktop(**data)
    raise ValueError("Unknown desktop provider")


def directory(folder, entry):
    by_user = {}
    used = set()
    for file in sorted(folder.glob("*.json")):
        desk = read(file)
        keys = {desk.email.casefold(), desk.host, desk.peer, *desk.identifiers}
        if entry == desk.host or used.intersection(keys):
            raise ValueError("Duplicate or overlapping desktop assignment")
        used.update(keys)
        by_user[desk.email] = desk
    if not by_user:
        raise ValueError("No desktop assignments")
    return by_user
