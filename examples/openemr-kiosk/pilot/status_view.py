"""Build an operator-only status page from a small allowlist of aggregate values."""

import json
import os
import tempfile
from pathlib import Path

GROUPS = {
    "Sign-in and access": {
        "workspace_signin": "Bookmark redirect",
        "desktop_signin": "Desktop redirect",
        "login_issuer": "Login issuer",
        "directory": "Directory approval",
        "callback_matches_assignment": "Assigned callback",
        "clinic_binding": "Clinician mapping",
    },
    "Private connections": {
        "tls_workspace": "Workspace HTTPS",
        "tls_desktop": "Desktop HTTPS",
        "tls_login": "Login HTTPS",
        "tls_clinic": "Clinic HTTPS",
        "private_tls": "Internal certificates",
        "proxy_source": "Proxy identity",
        "control": "Network controller",
    },
    "Desktop services": {
        "manager": "Proxmox manager",
        "template": "Stopped template",
        "broker": "Desktop broker",
        "frontend": "Private frontend",
        "clinic_service": "OpenEMR service",
        "guest": "Guest state",
    },
}
CHECKS = {key for group in GROUPS.values() for key in group}


def healthy(checks):
    return checks.get("vm") in ("running", "stopped") and all(
        checks.get(key) is True for key in CHECKS
    )


def count(value):
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError("Invalid count")
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError("Invalid flag")
    return value


def certificates(data):
    import calendar
    import time

    return {
        "checked": count(data["checked"]),
        **{
            role: count(
                calendar.timegm(
                    time.strptime(data[role]["expires_utc"], "%Y-%m-%dT%H:%M:%SZ")
                )
            )
            for role in ("controller", "proxy")
        },
    }


def advisories(data):
    return {
        **{
            key: count(data[key])
            for key in (
                "checked",
                "packages_checked",
                "upstream_checked",
                "inventory_collected",
                "kev_matches",
                "fixable_matches",
                "upstream_tracked",
                "upstream_changed",
            )
        },
        **{
            key: flag(data[key])
            for key in (
                "live",
                "reboot_pending",
                "release_labelled",
                "review",
                "overdue",
                "inventory_overdue",
            )
        },
        "scheduled": all(flag(data["timers"][key]) for key in ("watch", "refresh")),
    }


def payload(report):
    checks = report["checks"]
    data = {
        "checked": count(report["checked"]),
        "vm": checks.get("vm")
        if checks.get("vm") in ("running", "stopped")
        else "unknown",
        "groups": {
            group: {label: checks.get(key) is True for key, label in rows.items()}
            for group, rows in GROUPS.items()
        },
    }
    for key, extract in (("certificates", certificates), ("advisories", advisories)):
        try:
            data[key] = extract(report[key])
        except (KeyError, ValueError, TypeError, OverflowError):
            data[key] = None
    return data


def publish(folder, report):
    # Never serialize credentials, arbitrary messages, paths or identifiers from a probe.
    model = json.dumps(payload(report), ensure_ascii=True).replace("<", r"\u003c")
    template = Path(__file__).with_name("status.html").read_text()
    output = template.replace("/* STATUS */null", model)
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as tmp:
        path = Path(tmp.name)
        try:
            tmp.write(output)
            tmp.flush()
            os.replace(path, folder / "OpenEMR Status.html")
        finally:
            path.unlink(missing_ok=True)
