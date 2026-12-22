"""Render isolated clinic listeners for a private edge serving multiple VMs.

Each listener has a single role and a fixed upstream socket. Only the host's
private forwarding service can open these listeners. No TCP guest fallback.
"""

import re
from dataclasses import dataclass

from maintenance.identity import asset

from . import clinic, deployment


@dataclass(frozen=True)
class Route:
    listener: str
    upstream: str
    role: str


def routes(assignments):
    """Use the same verified clinic and desk pairs that own the API sockets."""
    assignments = tuple(assignments)
    if len(assignments) < 2:
        raise ValueError("Use the commissioned listener for a single desktop")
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
        name = "vm-" + asset(desk)[:32]
        for key, value in (
            ("socket", name),
            ("machine", (desk.node, desk.vmid)),
            ("uuid", desk.uuid.lower()),
            ("peer", desk.peer),
        ):
            if not value or (key, value) in seen:
                raise ValueError("Duplicate desktop route")
            seen.add((key, value))
        plan.append(Route(name, name, "api"))
    return tuple(plan)


def render(authority, plan):
    """The caller supplies TLS and storage policy. Both directories are private."""
    if not isinstance(authority, str) or not re.fullmatch(
        rf"{deployment.DNS}(?::[1-9][0-9]{{0,4}})?", authority
    ):
        raise ValueError("Expected a validated clinic authority")
    if ":" in authority and int(authority.split(":")[1]) > 65535:
        raise ValueError("Invalid clinic port")
    plan = tuple(plan)
    if (
        len(plan) < 4
        or plan[:2]
        != (Route("browser", "signin", "browser"), Route("broker", "signin", "token"))
        or len({item.listener for item in plan}) != len(plan)
        or any(
            not re.fullmatch("vm-[0-9a-f]{32}", item.listener)
            or item != Route(item.listener, item.listener, "api")
            for item in plan[2:]
        )
    ):
        raise ValueError("Invalid private listener plan")
    matches = {
        "browser": [
            ("GET", (clinic.START, clinic.RETURN, clinic.CONSENT)),
            ("POST", (clinic.CONFIRM, clinic.SUBMIT)),
        ],
        "token": [("POST", (clinic.TOKEN,))],
        "api": [
            ("GET OPTIONS", (clinic.SEARCH, clinic.PRIVILEGED)),
            ("GET", ("/_pilot/clinic",)),
        ],
    }
    blocks = []
    for route in plan:
        rules = []
        for index, (methods, paths) in enumerate(matches[route.role]):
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
    import clinic_tls
    route {{
        request_header -X-DOD-Clinic
        request_header -X-DOD-Authority
{chr(10).join(rules)}
        respond 403
    }}
}}""")
    return "\n".join(blocks) + "\n"
