"""Bootstrap and verify the dedicated localhost-only NetBird pilot on Linux."""

import base64
import contextlib
import html
import http.client
import json
import os
import re
import secrets
import ssl
import stat
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

if __package__:
    from pilot import deployment
else:
    import deployment

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "private"

OWNER = "recovery@pilot.invalid"
PROVIDERS = "/api/identity-providers"


def profile():
    cfg = deployment.load(ROOT / "deployment.json")
    if {cfg.provider_group, *(m.tester_group for m in cfg.profiles())} & (
        BASE_GROUPS | {"All"}
    ):
        raise ValueError("Desktop group must be separate")
    return cfg


def local_origin():
    return profile().controller_origin


def local_issuer():
    return local_origin() + "/oauth2"


def demo_origin():
    return profile().origin("login")


def demo_callback():
    return profile().plan()["google"]["netbird"]


def platform_override(cfg, gateway):
    # The management process shares the edge container's network namespace
    # and hosts file. Its token requests must bypass the browser-only gateway.
    if not cfg.platform_ip:
        raise ValueError("Expected a platform listener")
    address = deployment.gateway_address(gateway, cfg.platform_ip)
    return (
        json.dumps(
            {"services": {"edge": {"extra_hosts": {cfg.host("login"): str(address)}}}},
            sort_keys=True,
        )
        + "\n"
    )


def check_login_mapping(cfg, gateway, edge, management):
    """Verify Docker's running hosts file without reading credentials or environment."""
    if (
        not cfg.platform_ip
        or edge == management
        or not all(re.fullmatch("[0-9a-f]{64}", cid) for cid in (edge, management))
    ):
        raise ValueError("Expected a platform site and two running containers")
    deployment.gateway_address(gateway, cfg.platform_ip)

    def read(*args):
        return subprocess.check_output(["docker", *args], timeout=10, text=True).strip()

    entries = read(
        "inspect", "--format", "{{.State.Running}} {{.HostsPath}}", edge, management
    ).splitlines()
    if (
        len(entries) != 2
        or entries[0] != entries[1]
        or not entries[0].startswith("true /")
    ):
        raise ValueError("Controller must share the edge hosts file")
    records = [
        line.partition("#")[0].lower().split()
        for line in read("exec", edge, "cat", "/etc/hosts").splitlines()
    ]
    if [row[0] for row in records if cfg.host("login") in row[1:]] != [gateway]:
        raise ValueError("Unexpected running controller login address")


def check_platform():
    cfg = profile()
    if not cfg.platform_ip:
        raise ValueError("Expected a platform deployment")
    args = ["docker", "compose", "ps", "-q"]
    edge, management = [
        subprocess.check_output([*args, name], timeout=10, text=True).strip()
        for name in ("edge", "management")
    ]
    gateway = subprocess.check_output(
        ["tailscale", "ip", "-4"], text=True, timeout=10
    ).strip()
    check_login_mapping(cfg, gateway, edge, management)
    print("PASS controller login reaches the workspace gateway directly")


def configure(*, retain=False):
    """Generate Compose inputs only for an empty or matching installation."""
    cfg = profile()
    port = cfg.controller_port
    path = ROOT / ".env"
    old = "DOD_RESTART=unless-stopped\n"
    port_setting = f"DOD_CONTROLLER_PORT={port}\n"
    override = ROOT / "compose.platform.yaml"
    if (
        path.is_symlink()
        or override.is_symlink()
        or (not cfg.platform_ip and override.exists())
    ):
        raise ValueError("Unexpected Compose environment")
    if cfg.platform_ip:
        port_setting += "COMPOSE_FILE=compose.yaml:compose.platform.yaml\n"
    current = path.read_text() if path.exists() else ""
    if current not in ("", old, port_setting, port_setting + old):
        raise ValueError("Unexpected Compose environment or different controller port")
    site = ROOT / "Caddyfile"
    contents = (
        (ROOT / "Caddyfile.in").read_text().replace("@CONTROLLER_PORT@", str(port))
    )
    if site.is_symlink() or site.exists() and site.read_text() != contents:
        raise ValueError("Refusing to replace an existing controller site")
    if cfg.platform_ip:
        gateway = subprocess.check_output(
            ["tailscale", "ip", "-4"], text=True, timeout=10
        ).strip()
        document = platform_override(cfg, gateway)
        if override.exists():
            if override.read_text() != document:
                raise ValueError("Unexpected platform login resolution")
        else:
            with override.open("x") as file:
                file.write(document)
    if not site.exists():
        with site.open("x") as f:
            f.write(contents)
    settings = port_setting + (old if retain or old in current else "")
    if settings != current:
        temp = ROOT / ".env.next"
        with temp.open("x") as f:
            f.write(settings)
        temp.replace(path)


def save(name, payload):
    with (PRIVATE / name).open("x") as file:
        json.dump(payload, file)


def check_private(file):
    info = file.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_mode & 0o077
        or info.st_uid != os.getuid()
    ):
        raise ValueError("Expected an owner-only regular file")
    return json.loads(file.read_bytes(), object_pairs_hook=deployment.unique)


def initialize():
    configure()
    # JSON is valid YAML. Random keys stay in this deployment, outside the repo.
    PRIVATE.mkdir(mode=0o700)

    def key():
        return base64.b64encode(secrets.token_bytes(32)).decode()

    save(
        "config.yaml",
        {
            "server": {
                "listenAddress": "127.0.0.1:8080",
                "exposedAddress": local_origin(),
                "logLevel": "warn",
                "logFile": "console",
                "dataDir": "/var/lib/netbird",
                "disableAnonymousMetrics": True,
                "disableGeoliteUpdate": True,
                "reverseProxy": {
                    "trustedHTTPProxies": ["127.0.0.1/32"],
                    "trustedPeers": ["127.0.0.1/32"],
                },
                "authSecret": key().rstrip("="),
                "auth": {
                    "issuer": local_issuer(),
                    "sessionCookieEncryptionKey": key(),
                    "dashboardRedirectURIs": [
                        local_origin() + "/nb-auth",
                        local_origin() + "/nb-silent-auth",
                    ],
                    "cliRedirectURIs": ["http://localhost:53000/"],
                },
                "store": {"engine": "sqlite", "encryptionKey": key()},
            }
        },
    )
    save("owner.json", {"email": OWNER, "password": secrets.token_urlsafe(32) + "!aA1"})
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-days",
            "30",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            "private/tls.key",
            "-out",
            "private/tls.crt",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )


def compose(*args, bootstrap=False):
    cfg = profile()
    extra = []
    if cfg.platform_ip:
        override = ROOT / "compose.platform.yaml"
        gateway = subprocess.check_output(
            ["tailscale", "ip", "-4"], text=True, timeout=10
        ).strip()
        if override.is_symlink() or override.read_text() != platform_override(
            cfg, gateway
        ):
            raise ValueError("Check the controller login mapping")
        extra = ["-f", "compose.platform.yaml"]
    subprocess.run(
        ["docker", "compose", "-f", "compose.yaml", *extra, *args],
        check=True,
        env=dict(
            os.environ,
            DOD_CONTROLLER_PORT=str(cfg.controller_port),
            DOD_BOOTSTRAP="true" if bootstrap else "false",
        ),
    )


def request_local(
    path, method="GET", body=None, *, public=False, form=False, redirect=False
):
    context = ssl.create_default_context(cafile=str(PRIVATE / "tls.crt"))
    headers = {
        "Content-Type": "application/json",
        "Host": urllib.parse.urlsplit(local_origin()).netloc,
    }
    if form:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if not public:
        headers["Authorization"] = (
            "Token " + check_private(PRIVATE / "pat.json")["token"]
        )
    with contextlib.closing(
        http.client.HTTPSConnection(
            "localhost", profile().controller_port, timeout=10, context=context
        )
    ) as connection:
        encode = urllib.parse.urlencode if form else json.dumps
        connection.request(
            method, path, None if body is None else encode(body), headers
        )
        result = connection.getresponse()
        if redirect:
            return result.status, result.getheader("Location", "")
        return result.status, result.read()


def api(path, method="GET", body=None, *, public=False):
    status, data = request_local(path, method, body, public=public)
    if status not in (200, 201, 204):
        raise RuntimeError(f"{method} {path.split('/')[2]} returned HTTP {status}")
    return json.loads(data) if data else None


def check_device():
    """Issue a short-lived device code without ever approving or printing it."""
    verify()
    require_empty()
    doc = api("/oauth2/.well-known/openid-configuration", public=True)
    if (
        doc.get("device_authorization_endpoint") != local_issuer() + "/device/code"
        or doc.get("token_endpoint") != local_issuer() + "/token"
    ):
        raise ValueError("Unexpected device flow endpoints")
    status, data = request_local(
        "/oauth2/device/code",
        "POST",
        {"client_id": "netbird-cli", "scope": "openid profile email"},
        public=True,
        form=True,
    )
    if status != 200:
        raise RuntimeError(f"Device authorization returned HTTP {status}")
    device = json.loads(data)
    if (
        device.get("verification_uri") != local_issuer() + "/device"
        or not device.get("device_code")
        or not device.get("user_code")
        or not 0 < device["expires_in"] <= 300
    ):
        raise ValueError("Unexpected device authorization response")
    status, page = request_local("/oauth2/device", public=True)
    if status != 200 or b"<form" not in page or b"user_code" not in page:
        raise RuntimeError("Missing device confirmation form")
    status, data = request_local(
        "/oauth2/token",
        "POST",
        {
            "client_id": "netbird-cli",
            "device_code": device["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
        public=True,
        form=True,
    )
    if status != 400:
        raise RuntimeError("Expected pending device authorization")
    result = json.loads(data)
    if result.get("error") != "authorization_pending" or any(
        field in result for field in ("access_token", "refresh_token", "id_token")
    ):
        raise RuntimeError("Unexpected pre-approval token response")
    require_empty()
    print(
        "PASS device form available, token withheld pending sign-in, pilot still empty."
    )


def configured_origin():
    server = check_private(PRIVATE / "config.yaml")["server"]
    origin = server["auth"]["issuer"].removesuffix("/oauth2")
    if (
        server["exposedAddress"] != local_origin()
        or origin not in (local_origin(), demo_origin())
        or server["auth"]["issuer"] != origin + "/oauth2"
    ):
        raise ValueError("Unexpected controller origin")
    return origin


def ready():
    issuer = configured_origin() + "/oauth2"
    for _ in range(60):
        try:
            data = api("/oauth2/.well-known/openid-configuration", public=True)
            if data.get("issuer") != issuer:
                raise ValueError("Unexpected identity provider")
            return
        except (OSError, http.client.HTTPException, RuntimeError):
            time.sleep(1)
    raise RuntimeError("Local TLS or OIDC health check failed")


def bootstrap():
    if not PRIVATE.exists():
        initialize()
    elif (PRIVATE / "pat.json").exists():
        raise ValueError("Already initialized")
    check_private(PRIVATE / "owner.json")
    try:
        compose("up", "-d", "--pull", "never", bootstrap=True)
        ready()
        if api("/api/instance", public=True).get("setup_required") is not True:
            raise ValueError("Refusing to bootstrap an existing account")
        initial = api(
            "/api/setup",
            "POST",
            dict(
                check_private(PRIVATE / "owner.json"),
                name="Pilot recovery",
                create_pat=True,
                pat_expire_in=1,
            ),
            public=True,
        )
        save("pat.json", {"token": initial["personal_access_token"]})
    finally:
        # Never leave setup-time token issuance on, even on interrupt.
        compose("up", "-d", "--pull", "never", "management")
    ready()
    print(
        "Local owner created, one-day setup token saved privately, setup issuance disabled."
    )


# The frontend is the private HTTPS listener, not a guest or a management service.
RULES = {
    "DOD mobile to frontend": ("DOD mobile", "DOD frontend", "443"),
    "DOD guest renewal": ("DOD guests", "DOD broker", "8445"),
}
BASE_GROUPS = {
    "DOD users",
    *(g for src, dst, _ in RULES.values() for g in (src, dst)),
}


def required_groups():
    return BASE_GROUPS | {profile().provider_group}


def rule_spec(name, groups):
    src, dst, port = RULES[name]
    return {
        "name": name,
        "enabled": True,
        "rules": [
            {
                "name": name,
                "action": "accept",
                "enabled": True,
                "bidirectional": False,
                "protocol": "tcp",
                "sources": [groups[src]],
                "destinations": [groups[dst]],
                "ports": [port],
            }
        ],
    }


def inspect_rule(policy, groups):
    expected = rule_spec(policy["name"], groups)["rules"][0]
    rules = policy["rules"]
    if policy["enabled"] is not True or len(rules) != 1:
        raise ValueError("Missing or disabled pilot rule")
    rule = rules[0].copy()
    for key in ["sources", "destinations"]:
        rule[key] = [g["id"] for g in rule[key]]
    if any(rule.get(k) != v for k, v in expected.items()) or any(
        rule.get(k)
        for k in (
            "sourceResource",
            "destinationResource",
            "port_ranges",
            "authorized_groups",
        )
    ):
        raise ValueError("Unexpected pilot policy scope")


def settings():
    accounts = api("/api/accounts")
    if len(accounts) != 1:
        raise ValueError("Expected a single pilot account")
    data = accounts[0]["settings"]
    if (
        data.get("embedded_idp_enabled") is not True
        or data.get("extra", {}).get("user_approval_required") is not True
        or data.get("peer_expose_enabled") is not False
        or data.get("regular_users_view_blocked") is not True
        or data.get("peer_login_expiration_enabled") is not True
    ):
        raise ValueError(
            "Check user approval, peer exposure, visibility and login expiry"
        )


def require_empty():
    users = api("/api/users")
    if (
        len(users) != 1
        or users[0].get("email") != OWNER
        or api("/api/peers")
        or api("/api/setup-keys")
        or api("/api/reverse-proxies/services")
        or api("/api/reverse-proxies/clusters")
        or any(not t["revoked"] for t in api("/api/reverse-proxies/proxy-tokens") or [])
    ):
        raise ValueError("Expected an unused pilot with its original owner")


def check_networks():
    if api("/api/routes") or api("/api/networks"):
        raise ValueError("Unexpected routed network")


def baseline():
    # No account-wide changes on a populated network. Only a brand new pilot.
    settings()
    check_networks()
    require_empty()
    if api(PROVIDERS):
        raise ValueError("Baseline requires an unused pilot without external providers")
    inventory = api("/api/groups")
    groups = {g["name"]: g["id"] for g in inventory}
    if (
        len(inventory) != len(groups)
        or set(groups) - required_groups() - {"All"}
        or "All" not in groups
    ):
        raise ValueError("Unexpected group in pilot")
    policies = api("/api/policies")
    names = [p["name"] for p in policies]
    if len(names) != len(set(names)) or set(names) - RULES.keys() - {"Default"}:
        raise ValueError("Unexpected policy in pilot")
    factory = None
    for policy in policies:
        if policy["name"] != "Default":
            inspect_rule(policy, groups)
            continue
        (rule,) = policy["rules"]
        if (
            rule["protocol"] != "all"
            or rule["action"] != "accept"
            or rule["bidirectional"] is not True
            or any(
                [g["id"] for g in rule[k]] != [groups["All"]]
                for k in ("sources", "destinations")
            )
        ):
            raise ValueError("Unexpected factory policy")
        factory = policy["id"]
    if factory:
        api("/api/policies/" + factory, "DELETE")
    for name in sorted(required_groups() - groups.keys()):
        groups[name] = api("/api/groups", "POST", {"name": name, "peers": []})["id"]
    for name in RULES:
        if name not in names:
            api("/api/policies", "POST", rule_spec(name, groups))
    verify()


def inspect_pilot():
    ready()
    settings()
    check_networks()
    inventory = api("/api/groups")
    groups = {g["name"]: g["id"] for g in inventory}
    if (
        len(inventory) != len(groups)
        or len(set(groups.values())) != len(groups)
        or any(not isinstance(i, str) or not i for i in groups.values())
        or set(groups) - {m.tester_group for m in profile().profiles()}
        != required_groups() | {"All"}
    ):
        raise ValueError("Missing or ambiguous pilot group")
    policies = api("/api/policies")
    if len(policies) != len(RULES) or {p["name"] for p in policies} != RULES.keys():
        raise ValueError("Unexpected policy list")
    for policy in policies:
        inspect_rule(policy, groups)
    providers = api(PROVIDERS) or []
    if providers and (len(providers) != 1 or providers[0]["type"] != "google"):
        raise ValueError("Unexpected external provider")
    users = api("/api/users")
    print(
        json.dumps(
            {
                "policy_readback": "passed",
                "user_approval": True,
                "pending_users": sum(u.get("pending_approval") is True for u in users),
                "google_configured": bool(providers),
                "peers": len(api("/api/peers") or []),
                "setup_keys": len(api("/api/setup-keys") or []),
                "unrevoked_proxy_tokens": sum(
                    not t["revoked"]
                    for t in api("/api/reverse-proxies/proxy-tokens") or []
                ),
                "proxy_clusters": len(api("/api/reverse-proxies/clusters") or []),
                "services": len(api("/api/reverse-proxies/services") or []),
            }
        )
    )
    return providers, groups, users


def verify():
    return inspect_pilot()[0]


def check_assignment(*, pending_tester=False):
    """Check NetBird memberships without approving users or starting desktops."""
    cfg = profile()
    allowed = os.environ.get("DOD_PILOT_PROVIDER", "")
    denied = os.environ.get("DOD_PILOT_PENDING", "")
    tester = os.environ.get("DOD_PILOT_TESTER")
    expected = [(allowed, [cfg.provider_group]), (denied, [])]
    if tester is not None or pending_tester:
        expected.append((tester or "", [] if pending_tester else [cfg.tester_group]))
    members = cfg.profiles()[1:]
    if members:
        if pending_tester or not tester:
            raise ValueError("A multi-desktop audit requires the commissioned primary")
        staff = check_private(PRIVATE / "desktop-users.json")
        if not isinstance(staff, dict) or staff.keys() != {m.desktop for m in members}:
            raise ValueError("Expected one private identity per additional desktop")
        clinical = {tester}
        for m in members:
            email = staff[m.desktop]
            if not isinstance(email, str) or email in (allowed, denied, OWNER):
                raise ValueError("Invalid desktop account")
            if not m.application:
                if email in clinical:
                    raise ValueError("Duplicate clinical account")
                clinical.add(email)
            for existing, groups in expected:
                if email == existing:
                    groups.append(m.tester_group)
                    break
            else:
                expected.append((email, [m.tester_group]))
    addresses = [email for email, _ in expected]
    if (
        not all(
            isinstance(e, str) and re.fullmatch(r"[^@\s]+@[^@\s]+", e)
            for e in addresses
        )
        or len({e.casefold() for e in [*addresses, OWNER]}) != len(expected) + 1
    ):
        raise ValueError("Set distinct Google addresses for the pilot identities")
    providers, groups, users = inspect_pilot()
    if len(providers) != 1 or not providers[0].get("id"):
        raise ValueError("Expected a Google connector")
    if any(m.tester_group not in groups for m in members) or (
        cfg.tester_group in groups
    ) != (tester is not None and not pending_tester):
        raise ValueError("Tester group does not match the expected pilot stage")
    if tester is not None:
        owners = [u for u in users if u.get("email") == OWNER]
        if (
            len(users) != len(expected) + 1
            or len(owners) != 1
            or owners[0].get("role") != "owner"
            or owners[0].get("auto_groups") != []
            or any(not u.get("id") for u in users)
            or len({u["id"] for u in users}) != len(users)
        ):
            raise ValueError("Unexpected pilot roster or recovery owner")
    for email, grants in expected:
        waiting = not grants
        required = (
            [] if waiting else [groups["DOD users"], *(groups[name] for name in grants)]
        )
        matches = [
            u for u in users if u.get("email", "").casefold() == email.casefold()
        ]
        if len(matches) != 1 or matches[0]["email"] != email:
            raise ValueError("Expected one exact Google address per pilot identity")
        user = matches[0]
        assigned = user.get("auto_groups")
        if (
            user.get("idp_id") != providers[0]["id"]
            or user.get("role") != "user"
            or user.get("is_service_user") is not False
            or user.get("pending_approval") is not waiting
            or user.get("is_blocked") is not waiting
            or user.get("status") != ("blocked" if waiting else "active")
            or not isinstance(assigned, list)
            or sorted(assigned) != sorted(required)
        ):
            raise ValueError("Unexpected pilot user, approval status or groups")
    print(
        "PASS expected pilot assignments and blocked users. No desktop access attempted."
    )


def google_request(document):
    web = document.get("web")
    local = local_issuer() + "/callback"
    if (
        not isinstance(web, dict)
        or "installed" in document
        or web.get("redirect_uris")
        not in ([local], [local, demo_callback()], [demo_callback(), local])
        or web.get("javascript_origins")
        or web.get("auth_uri") != "https://accounts.google.com/o/oauth2/auth"
        or web.get("token_uri") != "https://oauth2.googleapis.com/token"
        or not isinstance(web.get("client_id"), str)
        or not re.fullmatch(
            r"[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", web["client_id"]
        )
        or not isinstance(web.get("client_secret"), str)
        or not web["client_secret"].strip()
    ):
        raise ValueError(
            "Expected the local NetBird callback and optionally its exact private demo callback"
        )
    return {
        "type": "google",
        "name": "Google Workspace",
        "issuer": "https://accounts.google.com",
        "client_id": web["client_id"],
        "client_secret": web["client_secret"],
    }


def google():
    request = google_request(check_private(PRIVATE / "google-web.json"))
    providers = verify()
    if not providers:
        require_empty()
        api(PROVIDERS, "POST", request)
        providers = verify()
    if len(providers) != 1 or providers[0].get("client_id") != request["client_id"]:
        raise ValueError(
            "Google client mismatch. No existing provider will be replaced."
        )
    print("Google client ID matched. Interactive login and MFA still require testing.")


def check_google():
    """Check the real login route without sending a request to Google."""
    providers = verify()
    if not providers:
        raise ValueError("No Google provider registered")
    provider = providers[0]
    check_connector(provider, local_origin(), request_local)


def check_connector(provider, origin, fetch):
    if origin not in (local_origin(), demo_origin()):
        raise ValueError("Unexpected origin")
    callback = "/nb-auth" if origin == local_origin() else "/api/reverse-proxy/callback"
    query = urllib.parse.urlencode(
        {
            "client_id": "netbird-dashboard",
            "redirect_uri": origin + callback,
            "scope": "openid profile email",
            "response_type": "code",
            "state": secrets.token_urlsafe(24),
            "nonce": secrets.token_urlsafe(24),
        }
    )
    status, page = fetch("/oauth2/auth?" + query, public=True)
    path = "/oauth2/auth/" + provider["id"]
    links = [
        html.unescape(link)
        for link in re.findall(r'href="([^"]+)"', page.decode())
        if link.startswith(path + "?")
    ]
    if status != 200 or len(links) != 1:
        raise ValueError("Missing or ambiguous Google login link")
    status, target = fetch(links[0], public=True, redirect=True)
    validate_google_redirect(status, target, provider["client_id"], origin)
    print("PASS Google sign-in URL, client, callback and scopes. Login not attempted.")


def validate_google_redirect(status, target, client_id, origin):
    if not isinstance(target, str) or not re.fullmatch(r"[!-~]{1,16384}", target):
        raise ValueError("Malformed Google redirect")
    url = urllib.parse.urlsplit(target)
    params = urllib.parse.parse_qs(
        url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=12
    )
    if (
        status != 302
        or url.scheme != "https"
        or url.netloc != "accounts.google.com"
        or url.path != "/o/oauth2/v2/auth"
        or url.fragment
        or params.get("client_id") != [client_id]
        or params.get("redirect_uri") != [origin + "/oauth2/callback"]
        or params.get("response_type") != ["code"]
        or len(params.get("scope", [])) != 1
        or sorted(params["scope"][0].split()) != ["email", "openid", "profile"]
        or len(params.get("state", [])) != 1
        or not params["state"][0]
        or set(params)
        != {"client_id", "redirect_uri", "response_type", "scope", "state"}
    ):
        raise ValueError("Unexpected Google authorization redirect")


if __name__ == "__main__":
    os.chdir(ROOT)
    os.umask(0o077)
    commands = {
        "configure": configure,
        "bootstrap": bootstrap,
        "baseline": baseline,
        "verify": verify,
        "check-platform": check_platform,
        "check-device": check_device,
        "check-google": check_google,
        "check-assignment": check_assignment,
        "check-pending-tester": lambda: check_assignment(pending_tester=True),
        "google": google,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit("Expected one of " + ", ".join(commands))
    commands[sys.argv[1]]()
