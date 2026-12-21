"""Single-user live Directory test on a disposable manager, without delegation."""

import json
import os
import re
import time
from pathlib import Path

from broker.assignment import directory
from maintenance.identity import asset

from . import policy, refresh


def check(desks, grant):
    # A fresh online grant is intentionally separate from the service account
    # path. Do not let a decision outlive this credential, even if reads stop.
    (desk,) = desks.values()
    uid = grant["google_id"]
    token = grant["access_token"]
    if (
        grant.keys()
        != {"asset", "email", "google_id", "access_token", "expires", "scope"}
        or grant["scope"] != refresh.USER_SCOPE
        or grant["asset"] != asset(desk)
        or grant["email"] != desk.email
        or not re.fullmatch("[0-9]{1,40}", uid)
        or not re.fullmatch(r"[!-~]{1,8192}", token)
        or type(grant["expires"]) is not int
        or not policy.LIFETIME < grant["expires"] - time.time() <= 3600
    ):
        raise ValueError("Invalid pilot grant")
    bindings = {grant["asset"]: {"policy": "google", "google_id": uid}}
    return refresh.decisions(desks, bindings, refresh.directory_reader(token)), 1


def read():
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    return check(
        directory(Path("/etc/dod-workspace/assignments"), None),
        json.loads((credentials / "pilot.json").read_bytes()),
    )


if __name__ == "__main__":
    refresh.run(read, policy.SNAPSHOT)
