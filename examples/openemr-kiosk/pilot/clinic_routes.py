"""Render isolated clinic listeners for a private edge serving multiple VMs.

Each listener has a single role and a fixed upstream socket. Only the host's
private forwarding service can open these listeners. No TCP guest fallback.
"""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import deployment, workspace
else:
    import deployment


@dataclass(frozen=True)
class Route:
    listener: str
    upstream: str
    role: str
    credentialing: bool = False


def routes(assignments, *, mixed=False):
    """Use the same verified clinic and desk pairs that own the API sockets."""
    assignments = tuple(assignments)
    if len(assignments) < (1 if mixed else 2):
        raise ValueError("Use the commissioned listener for a single desktop")
    from . import clinic

    site = clinic.SignIns(app for app, _ in assignments)
    seen = set()
    plan = [
        Route("browser", "signin", "browser"),
        Route("broker", "signin", "token"),
    ]
    for app, desk in assignments:
        cfg = app.cfg
        cfg.require_desk(desk)
        if (
            cfg.assignment != "https"
            or cfg.callback() != "https://" + desk.host + "/workspace/callback"
            or app.binding["staff_email"].casefold() != desk.email.casefold()
            or site.clients[cfg.provider_client] is not app
        ):
            raise ValueError("Desk and clinic binding differ")
        name = cfg.clinic_route()
        for key, value in (
            ("socket", name),
            ("machine", (desk.node, desk.vmid)),
            ("uuid", desk.uuid.lower()),
            ("peer", desk.peer),
        ):
            if not value or (key, value) in seen:
                raise ValueError("Duplicate desktop route")
            seen.add((key, value))
        plan.append(Route(name, name, "api", bool(cfg.clinic_access)))
    return tuple(plan)


def _socket(path, limit):
    # OpenSSH parses colons as separators and expands percent tokens.
    path = Path(path)
    if (
        not re.fullmatch(r"/[-a-zA-Z0-9_./ ]+", str(path))
        or ".." in path.parts
        or len(os.fsencode(path)) > limit
    ):
        raise ValueError("Invalid private socket path")
    return path


class ClinicLinks:
    """One plan for the clinic, controller and manager. Never match by position."""

    def __init__(self, site, root, assignments):
        # Each row carries its own verified application, desk and timing folder.
        from . import clinic

        root = Path(root)
        clinic.owned(root, stat.S_ISDIR)
        if root.resolve() != root:
            raise ValueError("Use a physical private socket directory")
        rows = tuple(assignments)
        # An application VM has no API listener or OAuth client. Include every
        # clinical assignment exactly once even when applications are interleaved.
        clinical = {m.vmid for m in site.profiles() if not m.application}
        members = {d.email: site.for_desk(d) for _, d, _ in rows}
        if (
            len(members) != len(rows)
            or len(rows) != len(clinical)
            or {d.vmid for _, d, _ in rows} != clinical
        ):
            raise ValueError("Expected the complete clinical roster")
        self.plan = routes(
            ((app, d) for app, d, _ in rows),
            mixed=any(m.application for m in site.profiles()),
        )
        self.site = site
        self.root = root
        self.sockets = {
            r.listener: _socket(root / (r.listener + ".sock"), 103)
            for r in self.plan[:2]
        }
        self.shared = _socket(root / "signin.sock", 103)
        self.upstreams = {"signin": self.shared}
        self.guests = {}
        self.machines = {}
        self.listeners = []
        for app, desk, folder in rows:
            if app.site != site or app.cfg != members[desk.email]:
                raise ValueError("Clinic and assigned desktop profiles differ")
            name = app.cfg.clinic_route()
            self.sockets[name] = _socket(root / app.cfg.clinic_socket("tls"), 103)
            api = _socket(root / app.cfg.clinic_socket("api"), 103)
            self.upstreams[name] = api
            self.guests[api] = name
            self.machines[desk.vmid] = self.sockets[name]
            self.listeners.append((app, api, folder))

    def api(self, desk):
        return self.upstreams[self.site.for_desk(desk).clinic_route()]

    def controller_forwards(self, remote):
        remote = Path(remote)
        flags = workspace.relay_flags(self.site, self.root, remote)
        for name in ("browser", "broker"):
            target = _socket(remote / "ingress" / (name + ".sock"), 107)
            flags.extend(["-L", f"{self.sockets[name]}:{target}"])
        upstream = _socket(remote / "links" / "signin.sock", 107)
        return [*flags, "-R", f"{upstream}:{self.shared}"]

    def manager_forwards(self, remote, vmids):
        vmids = tuple(vmids)
        if (
            len(vmids) != len(self.machines)
            or any(type(vmid) is not int for vmid in vmids)
            or set(vmids) != self.machines.keys()
        ):
            raise ValueError("Expected the complete commissioned VM inventory")
        return workspace.relay_flags(self.site, self.root, Path(remote), manager=True)


def clinical_routes(site):
    """The public site handles browser requests and loopback broker traffic."""
    members = site.clinicians()
    if len(members) == 1:
        return ""
    return render_api(
        site.authority("clinic"),
        [
            Route(m.clinic_route(), m.clinic_route(), "api", bool(m.clinic_access))
            for m in members
        ],
    )


def render(authority, plan):
    from . import clinic

    return render_api(authority, plan, clinic=clinic)


def render_api(authority, plan, *, clinic=None):
    """The caller supplies TLS and storage policy. Both directories are private."""
    if not isinstance(authority, str) or not re.fullmatch(
        rf"{deployment.DNS}(?::[1-9][0-9]{{0,4}})?", authority
    ):
        raise ValueError("Expected a validated clinic authority")
    if ":" in authority and int(authority.split(":")[1]) > 65535:
        raise ValueError("Invalid clinic port")
    plan = tuple(plan)
    start = 2 if clinic else 0
    if (
        len(plan) <= start
        or (
            clinic
            and plan[:2]
            != (
                Route("browser", "signin", "browser"),
                Route("broker", "signin", "token"),
            )
        )
        or len({item.listener for item in plan}) != len(plan)
        or any(
            not re.fullmatch("vm-[0-9a-f]{32}", item.listener)
            or type(item.credentialing) is not bool
            or item != Route(item.listener, item.listener, "api", item.credentialing)
            for item in plan[start:]
        )
    ):
        raise ValueError("Invalid private listener plan")
    matches = {
        "api": [
            ("GET OPTIONS", deployment.CLINIC_READ_PATHS),
            ("GET", ("/_pilot/clinic",)),
        ]
    }
    if clinic:
        matches.update(
            {
                "browser": [
                    ("GET", (clinic.START, clinic.RETURN, clinic.CONSENT)),
                    ("POST", (clinic.CONFIRM, clinic.SUBMIT)),
                ],
                "token": [("POST", (clinic.TOKEN,))],
            }
        )
    blocks = []
    for route in plan:
        rules = []
        for index, (methods, paths) in enumerate(matches[route.role]):
            if route.credentialing and paths == deployment.CLINIC_READ_PATHS:
                paths = (deployment.CLINIC_READ_PATHS[1], deployment.QUEUE)
            role = "check" if paths == ("/_pilot/clinic",) else route.role
            rules.append(f"""        @allowed{index} {{
            method {methods}
            path {" ".join(paths)}
        }}
        reverse_proxy @allowed{index} unix//run/links/{route.upstream}.sock {{
            header_up X-DOD-Clinic {role}
            header_up X-DOD-Authority {authority}
            transport http {{
                keepalive off
                response_header_timeout 30s
            }}
        }}""")
        blocks.append(f"""https://{authority} {{
    bind unix//run/ingress/{route.listener}.sock
    {"import clinic_tls" if clinic else ""}
    route {{
        request_header -X-DOD-Clinic
        request_header -X-DOD-Authority
{chr(10).join(rules)}
        respond 403
    }}
}}""")
    return "\n".join(blocks) + "\n"
