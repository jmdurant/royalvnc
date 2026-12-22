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


def proxy_history(previous, checked, checks):
    """Retain one hour of supervisor samples, with no request or identity data."""
    samples = []
    if isinstance(previous, list):
        for pair in previous[-200:]:
            if (
                isinstance(pair, list)
                and len(pair) == 2
                and type(pair[0]) is int
                and checked - 3600 < pair[0] < checked
                and (not samples or pair[0] > samples[-1][0])
                and pair[1] in ("verified", "missing", "unknown")
            ):
                samples.append(pair)
    outcome = "unknown"
    if type(checks.get("proxy_source")) is bool:
        outcome = "verified" if checks["proxy_source"] else "missing"
    return samples + [[checked, outcome]]


def proxy_summary(report):
    samples = proxy_history(
        report.get("proxy_history"), report["checked"], report["checks"]
    )
    missing = [t for t, status in samples if status == "missing"]
    return {
        "since": count(samples[0][0]),
        "samples": len(samples),
        "missing": len(missing),
        "last_missing": count(missing[-1]) if missing else None,
        "unknown": sum(status == "unknown" for _, status in samples),
    }


def certificates(data, *, local=False):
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
            for role in (
                ("controller", "proxy", "browser") if local else ("controller", "proxy")
            )
        },
    }


def advisories(data):
    if not isinstance(data, dict):
        raise TypeError("Missing advisory report")
    matched = data.get("kernel_selections_matched")
    arm64 = data.get("arm64_desktops")
    efi = data.get("efi_grub_matched")
    if not (
        1 <= count(data["desktops"]) <= 8
        and count(data["live_inventories"]) <= data["desktops"]
        and count(data["kernels_tracked"]) <= data["desktops"]
        and (matched is None or count(matched) <= data["desktops"])
        and (
            (arm64 is None and efi is None)
            or count(efi) <= count(arm64) <= data["desktops"]
        )
        and count(data["running_kernel_kev"]) <= count(data["kev_matches"])
        and count(data["running_kernel_fixable"]) <= count(data["fixable_matches"])
        and (data["live_inventories"] == data["desktops"]) == flag(data["live"])
    ):
        raise ValueError("Inconsistent desktop coverage")
    return {
        **{
            key: count(data[key])
            for key in (
                "checked",
                "packages_checked",
                "desktops",
                "live_inventories",
                "kernels_tracked",
                "running_kernel_kev",
                "running_kernel_fixable",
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
        "kernel_selections_matched": matched,
        "arm64_desktops": arm64,
        "efi_grub_matched": efi,
        "scheduled": all(flag(data["timers"][key]) for key in ("watch", "refresh")),
    }


def storage(record):
    data = {
        k: count(record[k])
        for k in ("checked", "mac_mib", "manager_mib", "reserve_mib")
    }
    if not 1 <= data["reserve_mib"] <= 999_999_999:
        raise ValueError("Invalid reserve")
    data["low"] = min(data["mac_mib"], data["manager_mib"]) < data["reserve_mib"]
    return data


def employees(record):
    data = {
        k: count(record[k])
        for k in (
            "checked",
            "assigned",
            "approved",
            "suspended",
            "unavailable",
            "running",
            "selected",
            "eligible",
            "warm",
        )
    }
    if not (
        data["assigned"] > 0
        and data["approved"] + data["suspended"] + data["unavailable"]
        == data["assigned"]
        and data["warm"] <= data["eligible"] <= data["selected"] <= data["assigned"]
        and data["eligible"] <= data["approved"]
        and data["warm"] <= data["running"] <= data["assigned"]
    ):
        raise ValueError("Inconsistent assignment counts")
    if "roster_pending" in record:
        data["roster_pending"] = flag(record["roster_pending"])
    if "maintenance" in record:
        data["maintenance"] = count(record["maintenance"])
        if data["maintenance"] > data["assigned"]:
            raise ValueError("Too many desktop holds")
    if "capacity" in record:
        budget = {
            k: count(record["capacity"][k])
            for k in (
                "available_mib",
                "reserve_mib",
                "max_running",
                "startable",
                "deferred",
            )
        }
        sleeping = budget["startable"] + budget["deferred"]
        if not (
            budget["reserve_mib"] > 0
            and 1 <= budget["max_running"] <= 8
            and budget["startable"] <= max(0, budget["max_running"] - data["running"])
            and data["eligible"] - data["running"]
            <= sleeping
            <= data["eligible"] - data["warm"]
            and sleeping <= data["assigned"] - data["running"]
            and (
                not budget["startable"]
                or budget["available_mib"] > budget["reserve_mib"]
            )
        ):
            raise ValueError("Inconsistent warm-up capacity")
        data["capacity"] = budget
    return data


def startup_summary(record):
    since = count(record["started"])
    healthy = record.get("healthy")
    return {
        "new_boot": flag(record["new_boot"]),
        "attempts": count(record["attempts"]),
        "started": since,
        "seconds": count(count(healthy) - since) if healthy is not None else None,
    }


def payload(report):
    checks = report["checks"]
    data = {
        "checked": count(report["checked"]),
        "local_controller": report.get("local_controller") is True,
        "proxy": proxy_summary(report),
        "vm": checks.get("vm")
        if checks.get("vm") in ("running", "stopped")
        else "unknown",
        "groups": {
            group: {label: checks.get(key) is True for key, label in rows.items()}
            for group, rows in GROUPS.items()
        },
    }
    for key, extract in (
        ("certificates", lambda row: certificates(row, local=data["local_controller"])),
        ("advisories", advisories),
        ("startup", startup_summary),
        ("storage", storage),
        ("employees", employees),
    ):
        try:
            data[key] = extract(report[key])
        except (KeyError, ValueError, TypeError, OverflowError):
            data[key] = None
    # The single-guest pilot can wake or go to sleep between background checks.
    # Do not show a contradictory count from the previous power state.
    row = data["employees"]
    if (
        row
        and row["assigned"] == 1
        and (data["vm"] == "unknown" or row["running"] != int(data["vm"] == "running"))
    ):
        data["employees"] = None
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
