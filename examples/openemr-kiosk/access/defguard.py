"""Optional local pilot. Never takes a Google Directory credential."""

import importlib.util
import json
import os
import re
import ssl
from pathlib import Path

from broker.assignment import directory
from maintenance.identity import asset

from . import policy
from .refresh import get_json, run


def defguard_reader(root, token_file):
    # Reuse the practice's own policy evaluator without its recovery login.
    spec = importlib.util.spec_from_file_location(
        "pilot", root / "cli/data/defguard-local.py"
    )
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    config = pilot.validate(json.loads(pilot.CONFIG.read_bytes()))
    token = token_file.read_text().strip()
    if not token or any(c.isspace() for c in token):
        raise ValueError("Invalid API credential")
    context = ssl.create_default_context(cafile=str(pilot.GENERATED / "root.crt"))

    def api(path):
        return get_json("localhost", 18443, context, "/api/v1/" + path, token)

    return ehr_reader(pilot, api, config)


def ehr_reader(pilot, api, config):
    result = pilot.review(api, config)
    if (
        result["google_provider_configured"] is not True
        or result["role_access"]["passed"] is not True
    ):
        raise ValueError("Defguard policy not verified")
    groups = pilot.roles.groups_for("ehr")
    members = result["role_access"]["members"]

    def check(username, uid, email):
        if not any(username in members[g] for g in groups):
            return False
        data = api("user/" + username)
        user = data.get("user") if isinstance(data, dict) else None
        return (
            isinstance(user, dict)
            and type(user.get("id")) is int
            and user["id"] == uid
            and user.get("username") == username
            and isinstance(user.get("email"), str)
            and user["email"].casefold() == email.casefold()
            and user.get("is_active") is True
            and user.get("enrolled") is True
            and user.get("has_non_mfa_location_access") is False
            and isinstance(user.get("groups"), list)
            and any(g in user["groups"] and username in members[g] for g in groups)
        )

    return check


def decisions(desks, bindings, ehr):
    if not isinstance(bindings, dict):
        raise TypeError("Invalid user bindings")
    approved = {}
    for email, desk in desks.items():
        key = asset(desk)
        row = bindings.get(key)
        if not isinstance(row, dict):
            continue
        username = row.get("username")
        uid = row.get("defguard_id")
        if not (
            isinstance(username, str)
            and re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", username)
            and type(uid) is int
            and uid > 0
        ):
            continue
        if ehr(username, uid, email):
            approved[key] = True
    return approved


def refresh():
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    users = json.loads((credentials / "defguard.json").read_bytes())
    desks = directory(Path("/etc/dod-workspace/assignments"), None)
    ehr = defguard_reader(
        Path(os.environ["DOD_PRACTICE_ROOT"]), credentials / "defguard.token"
    )
    return decisions(desks, users["bindings"], ehr), len(desks)


def main():
    run(refresh, policy.DEFGUARD)


if __name__ == "__main__":
    main()
