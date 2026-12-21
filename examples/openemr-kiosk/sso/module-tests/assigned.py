"""Use the deployed broker's real code challenge and callback in the empty clinic."""

import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from check import Browser, callback, db

AUTHORIZE = "/oauth2/default/workspace-authorize"


def start(session, query):
    # Provisioned from the single selected Directory user before opening
    # the bookmark. The module checks a separate signed Google ID token.
    uid = Path("provider-id").read_text().strip()
    assert re.fullmatch("[0-9]{1,40}", uid)
    session.browser = Browser(
        "google_only",
        email=session.email,
        google_id=uid,
        hd=session.email.split("@")[1],
    )
    params = parse_qs(
        query, keep_blank_values=True, max_num_fields=8, strict_parsing=True
    )
    expected = session.browser.args
    assert params.keys() == expected.keys()
    for key, value in expected.items():
        if key in ("state", "code_challenge"):
            assert len(params[key]) == 1 and re.fullmatch(
                "[a-zA-Z0-9_-]{43}", params[key][0]
            )
        else:
            assert params[key] == [value]
    session.state = params["state"][0]
    session.reads = {}
    session.initial.clear()
    session.deadline = time.monotonic() + 180
    return {k: v[0] for k, v in params.items()}


def consent(session, form):
    status, location, _ = session.request("device/code", data=form)
    assert status == 303 and location.startswith(callback + "#")
    args = parse_qs(urlsplit(location).fragment)
    assert args["state"] == [session.state]
    assert "error" not in args and len(args["code"]) == 1
    session.stage = "approved"
    session.deadline = time.monotonic() + 60
    return location


def audit(session):
    return (
        session.reads.get("fhir/LicenseVerification/access") == 403
        and session.reads.get("fhir/Patient") == 200
        and db(
            "SELECT COUNT(*) FROM api_log WHERE user_id=1 AND client_id='workspace-test' "
            "AND method='GET' AND request_url LIKE '%/fhir/Patient?%name=labtest%'"
        )
        == "1"
        and db(
            "SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test' "
            "AND persist_login=0"
        )
        == "1"
    )
