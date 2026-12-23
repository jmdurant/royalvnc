"""Validated deployment data. No defaults for identities, DNS or VM selection."""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import socket
import stat
from dataclasses import asdict, dataclass, replace
from pathlib import Path

BASE = Path.home() / "Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
MAC = BASE / "deployment.json"
MANAGER = Path("/etc/dod-workspace/deployment.json")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DNS = rf"{LABEL}(?:\.{LABEL})*\.[a-z]{{2,63}}"
ROLES = ("workspace", "desktop", "clinic", "login")
MAX_DESKTOPS = 8
PRIVATE_V4 = tuple(
    ipaddress.IPv4Network(subnet)
    for subnet in ("100.64.0.0/10", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def private_address(value):
    address = ipaddress.IPv4Address(value)
    if not any(
        net.network_address < address < net.broadcast_address for net in PRIVATE_V4
    ):
        raise ValueError("Use a private network or VPN address")
    return address


def gateway_address(value, platform=""):
    address = private_address(value)
    if (
        address not in ipaddress.IPv4Network("100.64.0.0/10")
        or str(address) == platform
    ):
        raise ValueError("Choose a separate workspace gateway VPN address")
    return address


CREDENTIALING = "credentialing"
CREDENTIAL_SCOPES = (
    "openid",
    "api:oemr",
    "api:port",
    "api:fhir",
    "user/LicenseVerification.read",
    "user/ProviderOnboarding.read",
)
QUEUE = "/apis/default/fhir/ProviderOnboarding"
CLINIC_READ_PATHS = (
    "/apis/default/fhir/Patient",
    "/apis/default/fhir/LicenseVerification/access",
)


@dataclass(frozen=True)
class Desktop:
    desktop: str
    vmid: int
    guest_ip: str
    provider_client: str
    tester_group: str


@dataclass(frozen=True)
class Credentialing(Desktop):
    """A dedicated read-only administrator client with its own callback."""

    clinic_access: str


@dataclass(frozen=True)
class Application:
    """A separate browser VM without an OpenEMR client or callback."""

    desktop: str
    vmid: int
    guest_ip: str
    application: str
    tester_group: str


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
    additional_desktops: tuple = ()
    application: str = ""
    controller_transport: str = "tailscale"
    platform_ip: str = ""
    clinic_access: str = ""

    def __post_init__(self):
        for name, value in vars(self).items():
            if type(value) is not type(self).__annotations__[name]:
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
        if self.platform_ip:
            private_address(self.platform_ip)
            if self.assignment != "https":
                raise ValueError("A platform gateway requires an HTTPS assignment")
        if self.controller_transport not in ("tailscale", "lima") or (
            self.controller_transport == "lima"
            and (self.controller == self.manager or len(self.controller) > 58)
        ):
            raise ValueError("Select a separate controller and a supported transport")
        if self.clinic_access and (
            self.clinic_access != CREDENTIALING
            or self.assignment != "https"
            or self.application
            or self.additional_desktops
        ):
            raise ValueError("Expected a dedicated HTTPS credentialing desktop")
        if self.application:
            if (
                self.assignment != "https"
                or self.additional_desktops
                or self.provider_client
                or not re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9 &._-]{0,47}", self.application
                )
                or self.application.strip() != self.application
                or self.application.casefold() in ("openemr", CREDENTIALING)
            ):
                raise ValueError(
                    "Expected a named application without clinical credentials"
                )
        elif (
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
            or {g.casefold() for g in groups}
            & {
                "all",
                "dod users",
                "dod guests",
                "dod broker",
                "dod frontend",
                "dod mobile",
            }
        ):
            raise ValueError("Expected distinct desktop groups")
        if self.additional_desktops:
            if (
                self.assignment != "https"
                or len(self.additional_desktops) >= MAX_DESKTOPS
                or not all(
                    type(d) in (Desktop, Application, Credentialing)
                    for d in self.additional_desktops
                )
                or any(
                    (type(d) is Application and not d.application)
                    or (type(d) is Credentialing and d.clinic_access != CREDENTIALING)
                    for d in self.additional_desktops
                )
            ):
                raise ValueError("Expected a bounded HTTPS desktop list")
            # Each derived profile passes all the single-desktop checks too.
            members = self.profiles()
            for field in Desktop.__annotations__:
                values = [getattr(m, field) for m in members]
                if field == "provider_client":
                    values = [v for v in values if v]
                if field == "tester_group":
                    values = [v.casefold() for v in values]
                if len(set(values)) != len(values):
                    raise ValueError("Duplicate desktop setting: " + field)
            if len({m.bridge for m in members}) != len(members):
                raise ValueError("Each secondary VM needs its own bridge")

    def profiles(self):
        """One narrow guest profile per pinned desktop, sharing the site settings."""
        if not self.additional_desktops:
            return (self,)
        base = replace(self, additional_desktops=())
        return (
            base,
            *(
                replace(
                    base,
                    bridge=f"vmbr{d.vmid}",
                    peer_prefix=f"{self.peer_prefix}-{d.vmid}",
                    **{"provider_client": "", **asdict(d)},
                )
                for d in self.additional_desktops
            ),
        )

    def without(self, vmids):
        """Remove only secondary desktops, preserving the primary and all site settings."""
        if (
            self.assignment != "https"
            or self.application
            or not vmids
            or any(type(vm) is not int for vm in vmids)
            or len(set(vmids)) != len(vmids)
            or not set(vmids) <= {m.vmid for m in self.additional_desktops}
        ):
            raise ValueError("Expected a selection of secondary desktops")
        return replace(
            self,
            additional_desktops=tuple(
                m for m in self.additional_desktops if m.vmid not in vmids
            ),
        )

    def removed(self, remaining):
        members = tuple(m for m in self.profiles() if m not in remaining.profiles())
        if self.without([m.vmid for m in members]) != remaining:
            raise ValueError("Unexpected change to the remaining desktops")
        return members

    def clinicians(self):
        if self.application:
            raise ValueError("Expected the manager profile for the clinic")
        return tuple(m for m in self.profiles() if not m.application)

    @property
    def title(self):
        return self.application or (
            "Credentialing" if self.clinic_access else "OpenEMR"
        )

    @property
    def staff_group(self):
        if self.application:
            raise ValueError("This application has no OpenEMR client")
        return "Administrators" if self.clinic_access else "Clinicians"

    def clinic_route(self):
        self.clinic_socket("api")
        return "vm-" + self.fingerprint()[:32]

    def clinic_socket(self, role):
        """Stable names short enough for the Mac's 103-byte Unix socket limit."""
        if self.application or self.additional_desktops or role not in ("api", "tls"):
            raise ValueError("Expected one clinical desktop")
        return f"{role}-{self.vmid}.sock"

    def for_desk(self, desk):
        if desk.provider != "proxmox":
            raise ValueError("Expected a commissioned Proxmox desktop")
        member = next((m for m in self.profiles() if m.vmid == desk.vmid), None)
        if member is None:
            raise ValueError("Unknown desktop")
        member.require_desk(desk)
        return member

    def require_assignments(self, desks):
        if (
            len(desks) != len(self.profiles())
            or any(
                grant != d.grant or d.provider != "proxmox"
                for grant, d in desks.items()
            )
            or len({d.vmid for d in desks.values()}) != len(desks)
        ):
            raise ValueError("Expected one assignment per commissioned desktop")
        return {email: self.for_desk(desk) for email, desk in desks.items()}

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
            or getattr(desk, "application", "") != self.application
        ):
            raise ValueError("Assignment and deployment do not match")

    def callback(self, loopback=False):
        if self.application:
            raise ValueError("Application desktops have no clinical callback")
        return self.origin("desktop", loopback) + "/workspace/callback"

    def settings(self):
        data = asdict(self)
        if not self.additional_desktops:
            del data["additional_desktops"]
        if not self.application:
            del data["application"]
        if not self.clinic_access:
            del data["clinic_access"]
        # Preserve installed assignment and route fingerprints on remote sites.
        if self.controller_transport == "tailscale":
            del data["controller_transport"]
        if not self.platform_ip:
            del data["platform_ip"]
        return data

    def fingerprint(self):
        return hashlib.sha256(
            json.dumps(self.settings(), sort_keys=True).encode()
        ).hexdigest()

    def clinic_settings(self, loopback=False):
        return {
            "callback": self.callback(loopback),
            "clinic": self.local_clinic if loopback else self.origin("clinic"),
            "client": self.provider_client,
            "google_return": self.plan()["google"]["clinic"],
            **({"clinic_access": self.clinic_access} if self.clinic_access else {}),
        }

    def plan(self):
        plan = {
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
            "openemr": None if self.application else self.callback(),
            "provider_client": self.provider_client or None,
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
        if self.controller_transport == "lima":
            plan["controller_lima"] = self.controller
        if self.platform_ip:
            plan["platform_ip"] = self.platform_ip
        if self.application:
            plan["application"] = self.application
            plan["provider_url"] = None
        if self.additional_desktops:
            members = self.profiles()
            plan["dns"].extend(m.host("desktop") for m in members[1:])
            plan["desktops"] = [
                {
                    "authority": m.assigned("desktop"),
                    "application": m.title,
                    "callback": None if m.application else m.callback(),
                    "provider_client": m.provider_client or None,
                    "vmid": m.vmid,
                    "bridge": m.bridge,
                    "guest_ip": m.guest_ip,
                    "ssh_alias": m.desktop,
                    "wake_acl": f"/vms/{m.vmid}",
                    "netbird_group": m.tester_group,
                    "netbird_peer": m.peer_prefix + "-guests",
                }
                for m in members
            ]
        return plan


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
    return parse(data)


def parse(data):
    """Validate an in-memory profile exactly like the private file."""
    if not isinstance(data, dict):
        raise TypeError("Invalid deployment settings")
    data = data.copy()
    additional = data.pop("additional_desktops", [])
    data.setdefault("application", "")
    data.setdefault("clinic_access", "")
    data.setdefault("controller_transport", "tailscale")
    data.setdefault("platform_ip", "")
    if data.keys() != Deployment.__annotations__.keys() - {"additional_desktops"}:
        raise ValueError("Missing or unknown deployment settings")
    if not isinstance(additional, list) or any(
        not isinstance(row, dict) for row in additional
    ):
        raise ValueError("Expected a list of desktop settings")
    rows = []
    for row in additional:
        cls = Application if "application" in row else Desktop
        if "clinic_access" in row:
            cls = Credentialing
        if row.keys() != cls.__dataclass_fields__.keys():
            raise ValueError("Expected desktop settings only")
        rows.append(cls(**row))
    return Deployment(**data, additional_desktops=tuple(rows))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "plan",
            "guest-profile",
            "role",
            "network",
            "primary-network",
            "bridge",
            "edge",
            "controller",
            "clinic",
            "loopback",
        ],
    )
    parser.add_argument("path", type=Path, nargs="?", default=MAC)
    parser.add_argument("--desktop")
    args = parser.parse_args()
    cfg = load(args.path)
    if (args.action == "guest-profile") != bool(args.desktop):
        parser.error("Use --desktop with guest-profile only")
    if args.action == "plan":
        print(json.dumps(cfg.plan(), indent=2))
    elif args.action == "guest-profile":
        member = next((m for m in cfg.profiles() if m.desktop == args.desktop), None)
        if member is None:
            parser.error("Unknown desktop label")
        print(json.dumps(member.settings(), indent=2))
    elif args.action == "role":
        name = socket.gethostname()
        if name != cfg.node and (cfg.additional_desktops or name != cfg.guest):
            raise ValueError("Wrong machine for deployment")
        print("manager" if name == cfg.node else "guest")
    elif args.action == "primary-network":
        primary, *others = cfg.clinicians()
        target = (
            f"UNIX-CONNECT:/run/dod-clinic-guests/{primary.vmid}.sock"
            if others
            else f"TCP4:127.0.0.1:{primary.clinic_port}"
        )
        print(
            primary.bridge,
            primary.gateway,
            primary.guest_ip,
            primary.frontend_ip,
            primary.subnet,
            primary.controller_port,
            primary.clinic_port,
            target,
        )
    elif args.action == "network":
        if cfg.additional_desktops:
            parser.error(
                "Provision an isolated network for each desktop before activation"
            )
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
        if cfg.additional_desktops:
            parser.error("The single-guest DHCP bridge cannot serve a desktop pool")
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
        origins = [cfg.origin(role) for role in ROLES]
        origins.extend(m.origin("desktop") for m in cfg.profiles()[1:])
        print("DOD_SITES=" + ", ".join(origins))
        print("DOD_LOGIN_HOST=" + cfg.host("login"))
        print("DOD_CLINIC_HOST=" + cfg.host("clinic"))
        print("DOD_CLINIC_AUTHORITY=" + cfg.authority("clinic"))
        print(f"DOD_CONTROLLER_PORT={cfg.controller_port}")
    else:
        print(json.dumps(cfg.clinic_settings(loopback=args.action == "loopback")))


if __name__ == "__main__":
    main()
