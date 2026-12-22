"""Commission just the private NetBird reverse proxy. Leave the two TCP policies untouched."""

import argparse
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

if __package__:
    from . import pilot, proxy_check
else:
    import proxy_check

    import pilot

ROOT = pilot.PRIVATE / "retained-proxy"
TOKEN = ROOT / "credential.json"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def cmd(*args, **kwargs):
    return subprocess.check_output(
        args, timeout=35, stderr=subprocess.DEVNULL, **kwargs
    )


def selected(cfg):
    pilot.check_assignment()
    require(
        cfg.assignment == "https" and pilot.configured_origin() == cfg.origin("login"),
        "Wrong issuer",
    )
    groups = {g["name"]: g["id"] for g in pilot.api("/api/groups")}
    peers = pilot.api("/api/peers")
    ids = {}
    expected = [
        (cfg, "frontend"),
        (cfg, "broker"),
        *((m, "guests") for m in cfg.profiles()),
    ]
    for member, role in expected:
        name = member.peer_prefix + "-" + role
        (peer,) = [p for p in peers if p["name"] == name]
        require(
            not peer["ephemeral"]
            and not peer["login_expired"]
            and sorted(g["name"] for g in peer["groups"]) == ["All", "DOD " + role]
            and (role == "guests" or peer["connected"]),
            "Unexpected tunnel identity",
        )
        require(
            peer["id"] and peer["id"] not in ids.values(), "Duplicate tunnel identity"
        )
        ids[name if role == "guests" else role] = peer["id"]
    return proxy_check.service_specs(ids, groups, deployment=cfg)


def validate_service(spec, actual):
    require(
        all(
            actual.get(k) == spec[k]
            for k in ("name", "domain", "mode", "enabled", "pass_host_header")
        ),
        "Different service or host policy",
    )
    auth = actual["auth"]
    require(
        auth["bearer_auth"] == spec["auth"]["bearer_auth"]
        and not any(
            isinstance(v, dict) and v.get("enabled")
            for k, v in auth.items()
            if k != "bearer_auth"
        ),
        "Expected only Google SSO for this group",
    )
    require(len(actual["targets"]) == len(spec["targets"]), "Extra route")
    for target in spec["targets"]:
        (item,) = [t for t in actual["targets"] if t["path"] == target["path"]]
        require(
            all(
                target[k] == item.get(k)
                for k in ("target_id", "target_type", "port", "protocol", "enabled")
            )
            and item.get("access_action", "inherit") == "inherit"
            and not (item.get("options") or {}).get("skip_tls_verify")
            and not (item.get("options") or {}).get("direct_upstream"),
            "Unexpected destination, access or TLS policy",
        )


def init(cfg, port):
    require(
        not ROOT.exists()
        and not pilot.api(proxy_check.SERVICES)
        and not pilot.api(proxy_check.CLUSTERS)
        and not any(
            not token["revoked"] for token in pilot.api(proxy_check.TOKENS) or []
        ),
        "Existing proxy state",
    )
    require(
        os.getuid() == 1000
        and 1024 <= port <= 65535
        and port
        not in (
            cfg.controller_port,
            cfg.https_port,
            cfg.clinic_port,
            cfg.loopback_port,
            cfg.directory_port,
        ),
        "Invalid dedicated proxy port or container UID",
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    cmd("docker", "image", "inspect", proxy_check.PROXY, "--format", "{{.Id}}")
    require((pilot.PRIVATE / "broker-ca.crt").is_file(), "Missing manager CA")
    ROOT.mkdir(mode=0o700)
    tls = ROOT / "tls"
    tls.mkdir(mode=0o700)
    # This certificate is confined to the loopback hop and pinned by the edge.
    cmd(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-nodes",
        "-days",
        "365",
        "-subj",
        "/CN=" + cfg.domain,
        "-addext",
        "subjectAltName=DNS:"
        + ",DNS:".join(
            [cfg.host("workspace"), *(m.host("desktop") for m in cfg.profiles())]
        ),
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "extendedKeyUsage=serverAuth",
        "-keyout",
        tls / "tls.key",
        "-out",
        tls / "tls.crt",
    )
    (ROOT / "roots.crt").write_bytes(
        b"\n".join(
            cmd("openssl", "x509", "-in", pilot.PRIVATE / name, "-outform", "PEM")
            for name in ("tls.crt", "broker-ca.crt")
        )
    )
    name = cfg.peer_prefix + "-proxy"
    token = pilot.api(proxy_check.TOKENS, "POST", {"name": name, "expires_in": 0})
    with TOKEN.open("x") as out:
        json.dump(
            {
                "id": token["id"],
                "token": token["plain_token"],
                "name": name,
                "port": port,
                "profile": cfg.fingerprint(),
            },
            out,
        )
    print("Controller issued the dedicated proxy registration.")


def launch(cfg, record):
    name = record["name"]
    existing = (
        cmd(
            "docker",
            "ps",
            "-a",
            "--filter",
            "name=^/" + name + "$",
            "--format",
            "{{.Names}}",
        )
        .decode()
        .strip()
    )
    if existing:
        require(
            existing == name
            and cmd(
                "docker",
                "inspect",
                "--format",
                '{{.Config.Image}} {{.HostConfig.NetworkMode}} {{.State.Running}} {{index .Config.Labels "dod.profile"}}',
                name,
            )
            .decode()
            .strip()
            == f"{proxy_check.PROXY} host true {cfg.fingerprint()}",
            "Check the existing private proxy",
        )
        return
    env = {
        "SSL_CERT_FILE": "/trust.crt",
        "NB_PROXY_MANAGEMENT_ADDRESS": cfg.controller_origin,
        "NB_PROXY_DOMAIN": cfg.domain,
        "NB_PROXY_ADDRESS": f"127.0.0.1:{record['port']}",
        "NB_PROXY_CERTIFICATE_DIRECTORY": "/certs",
        "NB_PROXY_SUPPORTS_CUSTOM_PORTS": "false",
        "NB_PROXY_LOG_LEVEL": "warn",
        "NB_PROXY_HEALTH_ADDRESS": "127.0.0.1:0",
        "NB_PROXY_TOKEN": record["token"],
    }
    cmd(
        "docker",
        "run",
        "--detach",
        "--pull=never",
        "--name",
        name,
        "--network=host",
        *(
            ["--add-host", cfg.host("login") + ":127.0.0.3"]
            if (pilot.ROOT / "compose.local.yaml").is_file()
            else []
        ),
        "--restart=unless-stopped",
        "--label",
        "dod.profile=" + cfg.fingerprint(),
        "--security-opt=no-new-privileges",
        "--cap-drop=ALL",
        "--memory=384m",
        "--pids-limit=128",
        "--read-only",
        "--tmpfs",
        "/tmp:mode=1777,nosuid,nodev,noexec",
        "--log-driver=local",
        "--log-opt",
        "max-size=2m",
        "--log-opt",
        "max-file=2",
        "-v",
        str(ROOT / "tls") + ":/certs:ro",
        "-v",
        str(ROOT / "roots.crt") + ":/trust.crt:ro",
        *[item for key in env for item in ("-e", key)],
        proxy_check.PROXY,
        env={**os.environ, **env},
    )


def probe(cfg, port, role, path, method):
    ctx = ssl.create_default_context(cafile=str(ROOT / "tls/tls.crt"))
    host = cfg.authority(role)
    with (
        socket.create_connection(("127.0.0.1", port), timeout=8) as raw,
        ctx.wrap_socket(raw, server_hostname=cfg.host(role)) as conn,
    ):
        headers = [
            method + " " + path + " HTTP/1.1",
            "Host: " + host,
            "Connection: close",
            "Content-Length: 0",
            "X-NetBird-User: " + os.environ["DOD_PILOT_TESTER"],
        ]
        if method == "POST":
            headers.extend(["Origin: https://" + host, "X-DOD-Request: 1"])
        conn.sendall(("\r\n".join(headers) + "\r\n\r\n").encode())
        reply = http.client.HTTPResponse(conn)
        reply.begin()
        url = urlsplit(reply.getheader("Location", ""))
        params = parse_qs(url.query, strict_parsing=True, keep_blank_values=True)
        require(
            reply.status == 302
            and url.scheme == "https"
            and url.netloc == cfg.authority("login")
            and url.path == "/oauth2/auth"
            and params.get("redirect_uri")
            == [cfg.origin("login") + "/api/reverse-proxy/callback"]
            and params.get("client_id") == ["netbird-dashboard"]
            and params.get("scope") == ["openid profile email"]
            and params.get("response_type") == ["code"]
            and params.get("code_challenge_method") == ["S256"]
            and len(params.get("state", [])) == 1
            and params["state"][0]
            and len(params.get("code_challenge", [])) == 1
            and re.fullmatch("[A-Za-z0-9_-]{43}", params["code_challenge"][0]),
            f"Expected NetBird OIDC for {role}{path}, got HTTP {reply.status}",
        )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("init", "install", "check"))
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    cfg = pilot.profile()
    specs = selected(cfg)
    if args.action == "init":
        require(args.port is not None, "Specify a free controller loopback port")
        init(cfg, args.port)
    record = pilot.check_private(TOKEN)
    require(
        record["profile"] == cfg.fingerprint()
        and record["name"] == cfg.peer_prefix + "-proxy",
        "Different proxy profile",
    )
    (token,) = [t for t in pilot.api(proxy_check.TOKENS) if not t["revoked"]]
    require(
        token["id"] == record["id"]
        and token["name"] == record["name"]
        and not token.get("expires_at"),
        "Unexpected proxy token",
    )
    if args.action != "check":
        launch(cfg, record)
    for _ in range(30):
        clusters = pilot.api(proxy_check.CLUSTERS) or []
        if (
            len(clusters) == 1
            and clusters[0]["address"] == cfg.domain
            and clusters[0]["online"]
        ):
            break
        time.sleep(1)
    else:
        raise ValueError("Missing proxy heartbeat")
    print("Private proxy is registered.")
    services = pilot.api(proxy_check.SERVICES) or []
    require(
        len(services) == len({s["domain"] for s in services})
        and {s["domain"] for s in services} <= {s["domain"] for s in specs},
        "Unexpected service",
    )
    for spec in specs:
        found = [s for s in services if s["domain"] == spec["domain"]]
        if not found and args.action != "check":
            found = [pilot.api(proxy_check.SERVICES, "POST", spec)]
        (row,) = found
        validate_service(spec, pilot.api(proxy_check.SERVICES + "/" + row["id"]))
        print("Verified", spec["domain"], "routes and SSO group.")
    checks = [(cfg, "workspace", "/", "GET")]
    for member in cfg.profiles():
        checks.extend(
            (member, "desktop", path, method)
            for path, method in (
                ("/workspace", "GET"),
                ("/open", "GET"),
                ("/", "GET"),
                ("/workspace/wake", "POST"),
            )
        )
    for member, role, path, method in checks:
        for _ in range(12):
            try:
                probe(member, record["port"], role, path, method)
                break
            except (ValueError, OSError, http.client.HTTPException):
                if _ == 11:
                    raise
                time.sleep(1)
    print(f"PASS all {len(checks)} signed-out routes require NetBird OIDC with PKCE.")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as error:
        sys.exit(
            "Proxy configuration stopped: "
            + (
                str(error)
                if type(error) in (ValueError, RuntimeError)
                else type(error).__name__
            )
        )
