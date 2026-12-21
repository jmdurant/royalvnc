"""Read only assigned Workspace users with a separate renewable pilot credential."""

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from broker.assignment import directory
from maintenance.identity import asset

from . import pilot_login, policy, refresh

CONFIG = Path("/etc/dod-access")
ASSIGNMENTS = Path("/etc/dod-workspace/assignments")
CACHE = Path("/run/dod-access/google-token.json")


def require_web(web):
    if (
        web.keys() != {"client_id", "client_secret", "refresh_token"}
        or not re.fullmatch(
            r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", web["client_id"]
        )
        or not all(re.fullmatch(r"[!-~]{1,8192}", value) for value in web.values())
    ):
        raise ValueError("Invalid reader configuration")


def renew(web):
    require_web(web)
    response, started = pilot_login.token_request(dict(web, grant_type="refresh_token"))
    if (
        response["scope"] != refresh.USER_SCOPE
        or response["token_type"] != "Bearer"
        or "refresh_token" in response
        or type(response["expires_in"]) is not int
        or not 90 < response["expires_in"] <= 3600
        or not re.fullmatch(r"[!-~]{1,8192}", response["access_token"])
    ):
        raise ValueError("Expected only Directory user read access")
    return {
        "expires": started + response["expires_in"],
        "token": response["access_token"],
    }


def private_save(path, obj):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        try:
            json.dump(obj, out)
            out.flush()
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def check():
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    web = json.loads((credentials / "google.json").read_bytes())
    require_web(web)
    config = json.loads((credentials / "access.json").read_bytes())
    desks = directory(ASSIGNMENTS, None)
    reader = hashlib.sha256(web["refresh_token"].encode()).hexdigest()
    try:
        cached = json.loads(CACHE.read_bytes()) if CACHE.is_file() else {}
        if (
            cached.get("reader") != reader
            or not 90 < cached.get("expires", 0) - time.time() <= 3600
        ):
            cached = dict(renew(web), reader=reader)
            private_save(CACHE, cached)
        return refresh.decisions(
            desks, config["bindings"], refresh.directory_reader(cached["token"])
        ), len(desks)
    except Exception:
        CACHE.unlink(missing_ok=True)
        raise


def preflight():
    if (
        os.geteuid() != 0
        or CONFIG.is_symlink()
        or CONFIG.stat().st_uid != 0
        or CONFIG.stat().st_mode & 0o077
    ):
        raise ValueError("Expected a private manager directory")
    if any(CONFIG.iterdir()):
        raise ValueError("Refusing to replace existing credentials")
    desks = directory(ASSIGNMENTS, None)
    (desk,) = desks.values()
    if desk.provider != "proxmox" or desk.vmid != 2102:
        raise ValueError("Unexpected assignment")
    return desk


def enroll():
    # The initial pin comes from the administrator's online lookup. Independently
    # recheck it from this manager, using a new access token, before installing.
    desk = preflight()
    data = json.load(sys.stdin)
    if desk.email != data["email"] or asset(desk) != data["asset"]:
        raise ValueError("Unexpected assignment")
    access = {
        "bindings": {asset(desk): {"google_id": data["google_id"], "policy": "google"}}
    }
    token = renew(data["web"])
    approved = refresh.decisions(
        {desk.email: desk}, access["bindings"], refresh.directory_reader(token["token"])
    )
    if set(approved) != {asset(desk)}:
        raise ValueError("Directory declined the account")
    private_save(CONFIG / "access.json", access)
    try:
        private_save(CONFIG / "google.json", data["web"])
    except OSError:
        (CONFIG / "access.json").unlink(missing_ok=True)
        raise
    print("Renewal and independent Directory check passed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["preflight"]:
        try:
            desk = preflight()
            if desk.email != sys.stdin.read(320):
                sys.exit("Unexpected tester")
            print(asset(desk))
        except (OSError, ValueError, TypeError, KeyError):
            sys.exit("Check the assigned VM and the empty reader directory.")
    elif sys.argv[1:] == ["enroll"]:
        try:
            enroll()
        except Exception as exc:  # noqa: BLE001 - keep OAuth responses out of logs
            sys.exit("Reader enrollment stopped (" + type(exc).__name__ + ").")
    elif len(sys.argv) == 1:
        refresh.run(check, policy.SNAPSHOT)
    else:
        sys.exit("Expected no arguments, preflight or enroll.")
