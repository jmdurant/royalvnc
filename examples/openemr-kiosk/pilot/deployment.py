"""Validated deployment data. No defaults for identities, DNS or VM selection."""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import socket
import stat
from dataclasses import dataclass
from pathlib import Path

BASE = Path.home() / "Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
MAC = BASE / "deployment.json"
MANAGER = Path("/etc/dod-workspace/deployment.json")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DNS = rf"{LABEL}(?:\.{LABEL})*\.[a-z]{{2,63}}"
ROLES = ("workspace", "desktop", "clinic", "login")


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate setting")
    return data


@dataclass(frozen=True)
class Deployment:
    zone: str
    domain: str
    https_port: int
    workspace: str
    login: str
    clinic: str
    desktop: str
    manager: str
    vmid: int
    template: int
    controller: str
    ssh_user: str
    peer_prefix: str
    provider_group: str
    tester_group: str
    assignment: str
    loopback_domain: str
    loopback_port: int
    controller_port: int
    clinic_port: int
    directory_port: int
    bridge: str
    gateway: str
    guest_ip: str
    frontend_ip: str
    provider_client: str

    def __post_init__(self):
        for name, value in vars(self).items():
            if type(value) is not self.__annotations__[name]:
                raise ValueError("Wrong type for " + name)
        for name in (self.zone, self.domain, self.loopback_domain):
            if not re.fullmatch(DNS, name) or len(name) > 253:
                raise ValueError("Expected lowercase DNS names")
        if (
            not (self.domain == self.zone or self.domain.endswith("." + self.zone))
            or self.zone.endswith(".localhost")
            or not self.loopback_domain.endswith(".localhost")
            or self.assignment not in ("loopback", "https")
            or len({getattr(self, role) for role in ROLES}) != len(ROLES)
        ):
            raise ValueError("Check zone, distinct service names and assignment mode")
        for label in (
            self.manager,
            self.node,
            self.controller,
            self.peer_prefix,
            self.peer_prefix + "-frontend",
            *(getattr(self, role) for role in ROLES),
        ):
            if not re.fullmatch(LABEL, label):
                raise ValueError("Expected DNS labels")
        if (
            not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", self.provider_client)
            or self.provider_client == "ordinary-test"
        ):
            raise ValueError("Expected a dedicated OpenEMR provider client")
        if not re.fullmatch("[a-z_][a-z0-9_-]{0,31}", self.ssh_user):
            raise ValueError("Invalid controller user")
        for role in ROLES:
            if max(len(self.host(role)), len(self.host(role, True))) > 253:
                raise ValueError("Service domain too long")
        if (
            not (self.https_port == 443 or 1024 <= self.https_port <= 65535)
            or not 1024 <= self.loopback_port <= 65535
        ):
            raise ValueError("Invalid HTTPS port")
        ports = (
            self.controller_port,
            self.clinic_port,
            self.directory_port,
            self.loopback_port,
            self.https_port,
        )
        if len(set(ports)) != len(ports) or any(
            not 1024 <= port <= 65535 for port in ports[:-1]
        ):
            raise ValueError("Expected distinct service ports")
        if not re.fullmatch(r"vmbr[0-9]{1,8}", self.bridge):
            raise ValueError("Invalid Proxmox bridge")
        network = self.subnet
        if not any(
            network.subnet_of(ipaddress.IPv4Network(n))
            for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ):
            raise ValueError("Expected an isolated RFC1918 bridge")
        addresses = {
            ipaddress.IPv4Address(ip)
            for ip in (self.gateway, self.guest_ip, self.frontend_ip)
        }
        if len(addresses) != 3 or not addresses.issubset(network.hosts()):
            raise ValueError("Expected three distinct addresses on the isolated /24")
        if self.vmid == self.template or not all(
            100 <= i <= 999999999 for i in (self.vmid, self.template)
        ):
            raise ValueError("Expected distinct VM and template IDs")
        groups = (self.provider_group, self.tester_group)
        if (
            any(
                not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_ -]{0,62}[a-zA-Z0-9]", g)
                for g in groups
            )
            or len({g.lower() for g in groups}) != 2
        ):
            raise ValueError("Expected distinct desktop groups")

    @property
    def subnet(self):
        return ipaddress.IPv4Network(self.gateway + "/24", strict=False)

    @property
    def controller_origin(self):
        return f"https://localhost:{self.controller_port}"

    @property
    def local_clinic(self):
        return f"https://localhost:{self.clinic_port}"

    @property
    def directory_return(self):
        return f"http://127.0.0.1:{self.directory_port}/directory-return"

    @property
    def node(self):
        return "lima-" + self.manager

    @property
    def guest(self):
        return f"dod-{self.vmid}"

    def host(self, role, loopback=False):
        if role not in ROLES:
            raise ValueError("Unknown endpoint")
        return (
            getattr(self, role)
            + "."
            + (self.loopback_domain if loopback else self.domain)
        )

    def authority(self, role, loopback=False):
        port = self.loopback_port if loopback else self.https_port
        return self.host(role, loopback) + ("" if port == 443 else f":{port}")

    def origin(self, role, loopback=False):
        return "https://" + self.authority(role, loopback)

    def assigned(self, role):
        return self.authority(role, self.assignment == "loopback")

    def require_desk(self, desk):
        if (
            desk.provider != "proxmox"
            or desk.vmid != self.vmid
            or desk.node != self.node
            or desk.host != self.assigned("desktop")
        ):
            raise ValueError("Assignment and deployment do not match")

    def callback(self, loopback=False):
        return self.origin("desktop", loopback) + "/workspace/callback"

    def fingerprint(self):
        return hashlib.sha256(
            json.dumps(vars(self), sort_keys=True).encode()
        ).hexdigest()

    def clinic_settings(self, loopback=False):
        return {
            "callback": self.callback(loopback),
            "clinic": self.local_clinic if loopback else self.origin("clinic"),
            "client": self.provider_client,
            "google_return": self.plan()["google"]["clinic"],
        }

    def plan(self):
        return {
            "bookmark": self.origin("workspace") + "/",
            "dns": [self.host(role) for role in ROLES],
            "google": {
                "netbird": self.origin("login") + "/oauth2/callback",
                "clinic": self.origin("clinic") + "/oauth2/default/workspace-return",
                "directory": self.directory_return,
            },
            "loopback_google": {
                "netbird": self.controller_origin + "/oauth2/callback",
                "clinic": self.local_clinic + "/oauth2/default/workspace-return",
            },
            "openemr": self.callback(),
            "provider_client": self.provider_client,
            "provider_url": self.local_clinic
            if self.assignment == "loopback"
            else self.origin("clinic"),
            "assignment": self.assigned("desktop"),
            "callback_matches_assignment": self.assigned("desktop")
            == self.authority("desktop"),
            "manager": self.node,
            "guest": self.guest,
            "provisioning": {
                "lima": self.manager,
                "node": self.node,
                "template": self.template,
                "vmid": self.vmid,
                "wake_acl": f"/vms/{self.vmid}",
                "guest_hostname": self.guest,
                "guest_ssh_alias": self.desktop,
                "manager_hosts": f"{self.desktop}/manager_hosts",
                "bridge": self.bridge,
                "subnet": str(self.subnet),
                "gateway": self.gateway,
                "guest_ip": self.guest_ip,
                "frontend_ip": self.frontend_ip,
                "controller_port": self.controller_port,
                "clinic_port": self.clinic_port,
                "peer_names": [
                    f"{self.peer_prefix}-{role}"
                    for role in ("broker", "frontend", "guests")
                ],
            },
        }


def load(path=MAC, *, owner=None):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size > 8192
        or info.st_uid != (os.getuid() if owner is None else owner)
        or info.st_mode & 0o022
    ):
        raise ValueError("Expected an owner-controlled deployment file")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(data, dict) or data.keys() != Deployment.__annotations__.keys():
        raise ValueError("Missing or unknown deployment settings")
    return Deployment(**data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "plan",
            "role",
            "network",
            "bridge",
            "edge",
            "controller",
            "clinic",
            "loopback",
        ],
    )
    parser.add_argument("path", type=Path, nargs="?", default=MAC)
    args = parser.parse_args()
    cfg = load(args.path)
    if args.action == "plan":
        print(json.dumps(cfg.plan(), indent=2))
    elif args.action == "role":
        name = socket.gethostname()
        if name not in (cfg.node, cfg.guest):
            raise ValueError("Wrong machine for deployment")
        print("manager" if name == cfg.node else "guest")
    elif args.action == "network":
        print(
            cfg.bridge,
            cfg.gateway,
            cfg.guest_ip,
            cfg.frontend_ip,
            cfg.subnet,
            cfg.controller_port,
            cfg.clinic_port,
            cfg.peer_prefix,
        )
    elif args.action == "bridge":
        unit = Path(__file__).with_name("dod-lab-bridge.service.in").read_text()
        print(
            unit.replace("@BRIDGE@", cfg.bridge)
            .replace("@GATEWAY@", cfg.gateway)
            .replace("@GUEST@", cfg.guest_ip),
            end="",
        )
    elif args.action == "controller":
        print(cfg.controller_port)
    elif args.action == "edge":
        print("DOD_SITES=" + ", ".join(cfg.origin(role) for role in ROLES))
        print("DOD_LOGIN_HOST=" + cfg.host("login"))
        print("DOD_CLINIC_HOST=" + cfg.host("clinic"))
        print("DOD_CLINIC_AUTHORITY=" + cfg.authority("clinic"))
        print(f"DOD_CONTROLLER_PORT={cfg.controller_port}")
    else:
        print(json.dumps(cfg.clinic_settings(loopback=args.action == "loopback")))


if __name__ == "__main__":
    main()
