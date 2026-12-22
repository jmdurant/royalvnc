"""Use the existing recovery login for a single private enrollment command."""

import base64
import contextlib
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import ssl
import stat
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

if __package__:
    from netbird import pilot
else:
    import pilot

CALLBACK = "/nb-auth"
AUTH = "/oauth2/auth"
LOCAL = AUTH + "/local"
FORM = LOCAL + "/login"
DISCOVERY = "/oauth2/.well-known/openid-configuration"
TOKEN = "/oauth2/token"
KEYS = "/api/setup-keys"
SELF = "/api/users/current"
READ = {
    SELF,
    KEYS,
    pilot.PROVIDERS,
    "/api/accounts",
    "/api/routes",
    "/api/networks",
    "/api/groups",
    "/api/policies",
    "/api/users",
    "/api/peers",
    "/api/reverse-proxies/proxy-tokens",
    "/api/reverse-proxies/clusters",
    "/api/reverse-proxies/services",
}


def require(ok):
    if not ok:
        raise ValueError("Verify the private controller and its dashboard owner")


def query(url, path):
    require(isinstance(url, str) and re.fullmatch(r"[!-~]{1,8192}", url))
    parsed = urlsplit(url)
    require(parsed._replace(query="").geturl() == path and url.startswith(path + "?"))
    return parse_qs(
        parsed.query, strict_parsing=True, keep_blank_values=True, max_num_fields=12
    )


def secure_channel(root, pin):
    """Pin the HTTPS leaf before sending a request. Never follow redirects."""
    require(
        root == Path.cwd() == Path.home() / "dod-netbird-pilot" and os.getuid() != 0
    )
    folder = root / "private"
    require(folder == pilot.PRIVATE)
    for item in (folder, folder / "owner.json", folder / "tls.crt"):
        meta = item.lstat()
        require(meta.st_uid == os.getuid() and meta.st_mode & 0o077 == 0)
        require(
            stat.S_ISDIR(meta.st_mode)
            if item == folder
            else stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1
        )
    cert = (folder / "tls.crt").read_bytes()
    require(
        cert.count(b"BEGIN CERTIFICATE") == 1
        and hashlib.sha256(cert).hexdigest() == pin
    )
    pem = cert.decode("ascii")
    expected = ssl.PEM_cert_to_DER_cert(pem)
    tls = ssl.create_default_context(cadata=pem)
    port = pilot.profile().controller_port

    def request(path, method="GET", body=None, *, session=None):
        require(path.startswith("/") and not path.startswith("//"))
        headers = {}
        if session is not None:
            headers["Authorization"] = "Bearer " + session
            headers["Content-Type"] = "application/json"
            if body is not None:
                body = json.dumps(body)
        elif body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(body)
        with contextlib.closing(
            http.client.HTTPSConnection("localhost", port, timeout=10, context=tls)
        ) as conn:
            conn.connect()
            require(conn.sock.getpeercert(binary_form=True) == expected)
            conn.request(method, path, body, headers)
            with conn.getresponse() as result:
                data = result.read(2**20 + 1)
                require(len(data) <= 2**20)
                return result.status, result.getheader("Location", ""), data

    return request


def parse(raw):
    return json.loads(raw, object_pairs_hook=pilot.deployment.unique)


def authorize(request, origin, issuer, *, offline_restore=False):
    """One local authorization-code flow using the registered dashboard client."""

    def fetch(path):
        status, location, body = request(path)
        require(status == 200 and not location)
        return body

    config = parse(fetch(DISCOVERY))
    require(
        config.get("issuer") == issuer
        and config.get("authorization_endpoint") == issuer + "/auth"
        and config.get("token_endpoint") == issuer + "/token"
        and "S256" in config["code_challenge_methods_supported"]
    )
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    params = {
        "client_id": "netbird-dashboard",
        "redirect_uri": origin + CALLBACK,
        "response_type": "code",
        "scope": "openid profile email groups",
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    options = fetch(AUTH + "?" + urlencode(params)).decode()
    (link,) = [
        html.unescape(href)
        for href in re.findall(r'href="([^"]+)"', options)
        if href.startswith(LOCAL + "?")
    ]
    values = {k: [v] for k, v in params.items()}
    require(query(link, LOCAL) == values)
    status, form, _ = request(link)
    require(status == 302)
    fields = query(form, FORM)
    require(
        set(fields) == {"back", "state"}
        and len(fields["state"]) == 1
        and fields["state"][0]
    )
    (back,) = fields["back"]
    # On a networkless cold boot Dex has only initialized its local connector.
    # Its optional link to switch providers is then empty (handlers.go).
    if not (offline_restore and back == ""):
        require(query(back, AUTH) == {**values, "prompt": ["select_account"]})
    page = fetch(form).decode()
    (tag,) = re.findall(r"<form\b[^>]*>", page)
    (action,) = re.findall(r'action="([^"]+)"', tag)
    require(
        html.unescape(action) == form
        and re.search(r'method="post"', tag, re.IGNORECASE)
        and sorted(re.findall(r'<input[^>]*name="([^"]+)"', page))
        == ["login", "password"]
    )
    account = pilot.check_private(pilot.PRIVATE / "owner.json")
    require(
        set(account) == {"email", "password"}
        and account["email"] == pilot.OWNER
        and account["password"]
    )
    status, callback, _ = request(
        form, "POST", {"login": account["email"], "password": account["password"]}
    )
    del account
    # Any MFA, consent or alternate login needs an operator at the dashboard.
    require(status == 303)
    response = query(callback, params["redirect_uri"])
    require(set(response) == {"code", "state"} and response["state"] == values["state"])
    (code,) = response["code"]
    require(code)
    status, location, raw = request(
        TOKEN,
        "POST",
        {
            "grant_type": "authorization_code",
            "client_id": params["client_id"],
            "redirect_uri": params["redirect_uri"],
            "code": code,
            "code_verifier": verifier,
        },
    )
    require(status == 200 and not location)
    result = parse(raw)
    require(
        result["token_type"].lower() == "bearer"
        and "refresh_token" not in result
        and 0 < result["expires_in"] <= 86400
        and re.fullmatch(r"[A-Za-z0-9._~-]{32,16384}", result["access_token"])
    )
    return result["access_token"]


@contextlib.contextmanager
def session(site, pin, *, review_only):
    """Scope the existing policy checks in this single-use process to this login."""
    require(
        site == pilot.profile()
        and site.assignment == "https"
        and site.zone != "example.invalid"
        and pilot.configured_origin() == pilot.demo_origin()
        and type(review_only) is bool
    )
    request = secure_channel(pilot.ROOT, pin)
    token = authorize(request, pilot.local_origin(), pilot.demo_origin() + "/oauth2")
    original = pilot.api
    issued = set()

    def api(path, method="GET", body=None, *, public=False):
        if public:
            require(path == DISCOVERY and method == "GET" and body is None)
            status, location, data = request(path)
            require(status == 200 and not location)
            return parse(data)
        require(
            (method == "GET" and body is None and (path in READ or path in issued))
            or (
                not review_only
                and (
                    (
                        method == "POST"
                        and path == KEYS
                        and body["type"] == "one-off"
                        and body["usage_limit"] == 1
                    )
                    or (method == "DELETE" and body is None and path in issued)
                )
            )
        )
        status, location, data = request(path, method, body, session=token)
        if status not in (200, 201, 204) or location:
            raise RuntimeError(f"Controller API returned HTTP {status}")
        result = parse(data) if data else None
        if method == "POST":
            require(re.fullmatch("[a-zA-Z0-9_-]{1,80}", result["id"]))
            issued.add(KEYS + "/" + result["id"])
        elif method == "DELETE":
            issued.remove(path)
        return result

    owner = api(SELF)
    require(
        owner["role"] == "owner"
        and owner["email"] == pilot.OWNER
        and owner["is_current"] is True
        and owner["is_service_user"] is False
        and owner["is_blocked"] is False
        and owner["pending_approval"] is False
    )
    try:
        pilot.api = api
        yield
        require(not issued)
    finally:
        pilot.api = original
        token = None
