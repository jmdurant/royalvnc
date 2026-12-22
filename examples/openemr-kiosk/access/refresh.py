"""Local management peer only. No requests from browsers, no access to desktop credentials."""

import http.client
import json
import os
import re
import socket
import ssl
import sys
import tempfile
from pathlib import Path

from broker.assignment import directory
from maintenance.identity import asset

from . import policy

USER_SCOPE = "https://www.googleapis.com/auth/admin.directory.user.readonly"


class DirectoryError(ValueError):
    """Keep HTTP errors separate from an ineligible Directory identity."""

    def __init__(self, status):
        super().__init__("Directory request failed")
        self.status = status


def get_json(host, port, context, path, token):
    connection = http.client.HTTPSConnection(host, port, context=context, timeout=4)
    try:
        connection.request("GET", path, headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        if response.status == 404:
            return None
        if (
            response.status != 200
            or response.headers.get_content_type() != "application/json"
        ):
            raise DirectoryError(response.status)
        data = response.read(1_048_577)
        if len(data) > 1_048_576:
            raise ValueError("Directory response too large")
        return json.loads(data)
    finally:
        connection.close()


def google_reader(credentials, subject):
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    if not isinstance(subject, str) or not re.fullmatch(r"[^@\s]+@[^@\s]+", subject):
        raise ValueError("Expected a delegated Workspace subject")
    info = json.loads(credentials.read_bytes())
    if info.get("token_uri") != "https://oauth2.googleapis.com/token":
        raise ValueError("Unexpected token endpoint")
    delegated = service_account.Credentials.from_service_account_info(
        info, scopes=[USER_SCOPE], subject=subject
    )
    delegated.refresh(Request())
    return directory_reader(delegated.token)


def directory_reader(token):
    context = ssl.create_default_context()

    def read(uid):
        fields = "id,primaryEmail,suspended,archived,isEnrolledIn2Sv,isEnforcedIn2Sv"
        return get_json(
            "admin.googleapis.com",
            443,
            context,
            f"/admin/directory/v1/users/{uid}?viewType=admin_view&projection=full&fields={fields}",
            token,
        )

    return read


def google_permits(user, uid, email):
    # Mirror OpenEMR WorkspaceUserService's primary email + stable ID check.
    return (
        isinstance(user, dict)
        and user.get("id") == uid
        and isinstance(user.get("primaryEmail"), str)
        and user["primaryEmail"].casefold() == email.casefold()
        and user.get("suspended") is False
        and user.get("archived") is False
        and user.get("isEnrolledIn2Sv") is True
        and user.get("isEnforcedIn2Sv") is True
    )


def decisions(desks, bindings, google):
    if not isinstance(bindings, dict):
        raise TypeError("Invalid user bindings")
    approved = {}
    accounts = {}
    for grant, desk in desks.items():
        if grant != desk.grant:
            raise ValueError("Assignment key mismatch")
        key = asset(desk)
        row = bindings.get(key)
        if not isinstance(row, dict) or row.keys() != {"google_id", "policy"}:
            continue
        uid = row["google_id"]
        mode = row["policy"]
        if (
            mode in ("google", "google+defguard")
            and isinstance(uid, str)
            and re.fullmatch("[0-9]{1,40}", uid)
        ):
            if uid not in accounts:
                accounts[uid] = google(uid)
            if google_permits(accounts[uid], uid, desk.email):
                approved[key] = {"mode": mode, "google_id": uid}
    return approved


def publish(snapshot, checked, keys):
    with tempfile.NamedTemporaryFile(dir=snapshot.parent, mode="w", delete=False) as f:
        try:
            json.dump({"checked": checked, "assets": keys}, f, allow_nan=False)
            f.flush()
            os.fchmod(f.fileno(), 0o640)
            os.replace(f.name, snapshot)
        finally:
            Path(f.name).unlink(missing_ok=True)


def refresh():
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    users = json.loads((credentials / "access.json").read_bytes())
    desks = directory(Path("/etc/dod-workspace/assignments"), None)
    google = google_reader(credentials / "google.json", users["subject"])
    return decisions(desks, users["bindings"], google), len(desks)


def failure_category(error):
    """Only fixed labels can enter the journal. Never log the response or URL."""
    if isinstance(error, DirectoryError):
        if error.status in (401, 403):
            return "http-denied"
        if error.status == 429:
            return "http-rate-limit"
        if type(error.status) is int and 500 <= error.status < 600:
            return "http-server"
        return "unexpected-response"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, ssl.SSLError):
        return "tls"
    if isinstance(error, socket.gaierror):
        return "dns"
    if isinstance(error, (ConnectionError, http.client.HTTPException)):
        return "connection"
    if isinstance(error, OSError):
        return "io"
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return "invalid-data"
    return "unknown"


def run(check, snapshot):
    stage = "check"
    try:
        checked = policy.now()
        approved, total = check()
        stage = "freshness"
        if policy.now() - checked >= policy.LIFETIME:
            raise ValueError("Stale directory check")
        stage = "publish"
        publish(snapshot, checked, approved)
        print(f"Policy check passed for {len(approved)} of {total} assignments")
    except Exception as error:  # noqa: BLE001 - never expose credential or API exceptions
        snapshot.unlink(missing_ok=True)
        sys.exit(
            f"Policy unavailable. Dependent desktops denied. stage={stage} reason={failure_category(error)}"
        )


def main():
    run(refresh, policy.SNAPSHOT)


if __name__ == "__main__":
    main()
