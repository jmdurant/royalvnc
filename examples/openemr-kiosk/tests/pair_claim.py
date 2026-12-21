"""Loopback-only synthetic claim issuer in an unassigned, networkless guest."""

import base64
import json
import sys
import time
from pathlib import Path
from wsgiref.simple_server import make_server

import desktop_request

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765"
SCOPE = "openid api:oemr api:port api:fhir user/Patient.read"


def serve():
    if not __debug__ or sorted(p.name for p in Path("/sys/class/net").iterdir()) != [
        "lo"
    ]:
        sys.exit("Expected an offline pair VM")
    settings = json.loads((ROOT / "fixture.json").read_text())
    client = settings["client"]
    server = settings["server"]
    app = URL + settings["mount"]
    used = False

    def issue(fields, reply):
        nonlocal used
        if used or fields != {"client_id": client, "server": server}:
            return reply("403 Forbidden")
        used = True
        payload = {
            "sub": settings["staff"],
            "aud": client,
            "exp": int(time.time()) + 3599,
            "scopes": SCOPE.split(),
        }
        encoded = (
            base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        )
        result = {
            **fields,
            "token_type": "Bearer",
            "access_token": "fixture." + encoded + ".fixture",
            "scope": SCOPE,
            "expires_in": 3599,
        }
        return reply("200 OK", json.dumps(result).encode())

    def claim(env, reply):
        return desktop_request.handle(env, reply, app, issue)

    with make_server("127.0.0.1", 8766, claim) as listener:
        listener.serve_forever()


if __name__ == "__main__":
    serve()
