"""Only the local identity is a fixture. Use the real module, broker, web build and guest."""

import http.client
import json
import runpy
import ssl
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from check import Fields, binding, desk_audience

lab = runpy.run_path(str(Path(__file__).with_name("live-google.py")))
assert Path("flutter-guest").exists() and Path("isolated-lab").exists()
session = lab["Session"](
    {"client_id": desk_audience, "client_secret": "demo-secret"}, binding["email"]
)
with patch.dict(
    session.authorize.__globals__,
    identify=lambda _: {
        "google_id": binding["google_id"],
        "hd": binding["hd"],
        "decision": "locally signed fixture",
    },
):
    url = session.authorize({"state": [session.initial["state"]], "code": ["local"]})
q = parse_qs(urlsplit(url).query)
now = int(time.time())
claims = {
    "iss": "https://accounts.google.com",
    "aud": desk_audience,
    "iat": now,
    "exp": now + 300,
    "auth_time": now,
    "amr": ["mfa"],
    "email": binding["email"],
    "email_verified": True,
    "hd": binding["hd"],
    "sub": binding["google_id"],
    "nonce": q["nonce"][0],
}
extra = {
    "HTTP_HOST": lab["HOST"],
    "SERVER_NAME": "localhost",
    "SERVER_PORT": "18449",
    "LAB_OIDC": json.dumps(
        {"challenge": q["code_challenge"][0], "claims": claims, "wrong_key": False}
    ),
}
status, location, _ = session.browser.send(
    "workspace-return",
    query={"state": q["state"][0], "code": "fixture-code"},
    extra=extra,
)
assert status == 303 and location.endswith(lab["CONSENT"])
status, _, page = session.request("scope-authorize-confirm")
assert status == 200
fields = Fields()
fields.feed(page.decode())
with lab["Server"](("127.0.0.1", 18449), lab["Handler"]) as server:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("loop.crt", "loop.key")
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.session = session
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        session.stage = "consent"
        session.initial.clear()
        tls = ssl.create_default_context(cafile="loop.crt")
        form = urlencode({**fields.data, "proceed": "1"}, doseq=True).encode()
        cookie = lab["COOKIE"] + "=" + session.cookie

        def call(body=None, origin=lab["ORIGIN"], auth=cookie):
            conn = http.client.HTTPSConnection(
                "localhost", 18449, context=tls, timeout=6
            )
            try:
                headers = {
                    "Cookie": auth,
                    "Sec-Fetch-Site": "same-origin",
                    "Origin": origin,
                    "Content-Type": "application/x-www-form-urlencoded",
                }
                if body is not None:
                    conn.request("POST", lab["POST"], body, headers)
                else:
                    conn.request("GET", "/result", headers=headers)
                response = conn.getresponse()
                return response.status, response.getheader("Location"), response.read()
            finally:
                conn.close()

        assert call(form, origin="https://other.invalid")[0] == 403
        assert call(b"a=1&" * 1001)[0] == 400
        assert call(form)[:2] == (303, "/result")
        worker = server.worker
        assert call(form)[:2] == (303, "/result") and server.worker is worker
        assert call(auth="")[0] == 403
        assert b"updates automatically" in call()[2]
        worker.join(55)
        assert not worker.is_alive() and server.success
        assert b"Test complete" in call()[2] and server.done.is_set()
        print("PASS full HTTPS consent, duplicate POST, progress page and bound result")
    finally:
        server.shutdown()
