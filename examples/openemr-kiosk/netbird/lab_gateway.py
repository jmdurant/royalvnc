"""Test direct and platform Caddy against the Mac lab's running NetBird services."""

import contextlib
import http.client
import os
import runpy
import socket
import ssl
import time
from dataclasses import replace
from pathlib import Path

if __package__:
    from pilot import platform_caddy

    from . import lab_proxy as trial

    ROOT = Path(__file__).resolve().parents[1] / "pilot"
else:
    import lab_proxy as trial
    import platform_caddy

    ROOT = Path(__file__).resolve().parent

require = trial.require
docker = trial.docker
INNER, OUTER = "127.0.0.3", "127.0.0.2"
DISCOVERY = "/oauth2/.well-known/openid-configuration"


def configs(cfg, *, filename="Caddyfile"):
    # Retain the private listeners, matchers and TLS transports. Use two test
    # loopback addresses and local certificates instead of publishing names.
    inner = (ROOT / filename).read_text()
    inner = (
        inner[: inner.index("    cert_issuer")] + inner[inner.index("    servers {") :]
    )
    inner = (
        inner.replace("auto_https disable_redirects", "auto_https off")
        .replace("import /run/clinical/*.caddy", "")
        .replace(
            "    bind {$DOD_PRIVATE_IP} 127.0.0.1",
            "    bind {$DOD_PRIVATE_IP}\n    tls /lab/server.crt /lab/server.key",
        )
    )
    outer = (ROOT / "platform.Caddyfile").read_text()
    outer = (
        outer[: outer.index("\tcert_issuer")] + outer[outer.index("\tlog default") :]
    )
    outer = outer.replace("auto_https disable_redirects", "auto_https off")
    site = replace(cfg, platform_ip="100.64.0.11")
    gateway = "100.64.0.12"
    rendered = (
        platform_caddy.render(site, gateway)
        .replace(site.platform_ip, OUTER)
        .replace(gateway, INNER)
    )
    rendered = rendered.replace(
        "    bind ", "    tls /lab/server.crt /lab/server.key\n    bind "
    )
    outer = outer.replace("import workspace.caddy", rendered)
    require(
        "bind {$DOD_PRIVATE_IP}\n" in inner
        and inner.count("    bind ") == 1
        and outer.count("    bind ")
        == outer.count("    bind " + OUTER + "\n")
        == len(cfg.plan()["dns"])
        and all(
            "auto_https off" in text
            and "cert_issuer" not in text
            and "admin off" in text
            and "strict_sni_host" in text
            and "tls /lab/server.crt /lab/server.key" in text
            for text in (inner, outer)
        )
    )
    return inner, outer


def check_listener(address, port):
    """Match Caddy's TCP bind across short replays, without sharing a live port."""
    require(address in (INNER, OUTER))
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((address, port))
        sock.listen(1)


def prepare(root, cfg, record, *, filename="Caddyfile"):
    names = cfg.plan()["dns"]
    for address, config in zip(
        (INNER, OUTER), configs(cfg, filename=filename), strict=True
    ):
        folder = root / address
        folder.mkdir()
        trial.create_cert(
            folder / "server", cfg.domain, "subjectAltName=DNS:" + ",DNS:".join(names)
        )
        (folder / "Caddyfile").write_text(config)
        check_listener(address, cfg.https_port)
    render = runpy.run_path(str(ROOT / "render-routes"))["render"]
    routes = render(cfg, root / "tls/tls.crt", record["port"])
    (root / "employees.caddy").write_text(routes)


@contextlib.contextmanager
def listener(root, cfg, label, image, address):
    env = {
        "XDG_CONFIG_HOME": "/tmp/config",
        "XDG_DATA_HOME": "/tmp/data",
    }
    files = {root / address: "/lab"}
    if address == INNER:
        env.update(
            DOD_CONTROLLER_NET="192.0.2.1/32",
            DOD_PRIVATE_IP=INNER,
            DOD_CONTROLLER_PORT=str(cfg.controller_port),
            DOD_SITES=", ".join(
                cfg.origin(role) for role in ("workspace", "desktop", "clinic", "login")
            ),
            DOD_CLINIC_HOST=cfg.host("clinic"),
            DOD_LOGIN_HOST=cfg.host("login"),
            DOD_CLINIC_AUTHORITY=cfg.authority("clinic"),
        )
        files.update(
            {
                root / "controller.crt": "/run/controller.crt",
                root / "tls/tls.crt": "/run/routes/proxy.crt",
                root / "employees.caddy": "/run/routes/employees.caddy",
            }
        )
    else:
        env["SSL_CERT_FILE"] = "/run/edge.crt"
        files[root / INNER / "server.crt"] = "/run/edge.crt"
    cid = docker(
        "create",
        "--pull=never",
        "--label",
        label,
        "--network=host",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--read-only",
        "--cap-drop=ALL",
        "--cap-add=NET_BIND_SERVICE",
        "--security-opt=no-new-privileges",
        "--memory=128m",
        "--pids-limit=64",
        "--tmpfs",
        "/tmp:mode=1777,nosuid,nodev,noexec",
        "--log-driver=none",
        *[arg for k, v in env.items() for arg in ("-e", f"{k}={v}")],
        *[arg for src, dest in files.items() for arg in ("-v", f"{src}:{dest}:ro")],
        image,
        "timeout",
        "240",
        "caddy",
        "run",
        "--config",
        "/lab/Caddyfile",
        "--adapter",
        "caddyfile",
    )
    try:
        docker("start", cid)
        for _ in range(50):
            try:
                with socket.create_connection((address, cfg.https_port), timeout=1):
                    break
            except ConnectionRefusedError:
                if docker("inspect", "-f", "{{.State.Running}}", cid) != "true":
                    raise RuntimeError(
                        "Lab Caddy exited before opening its listener"
                    ) from None
                time.sleep(0.1)
        else:
            raise TimeoutError("No Caddy listener")
        yield cid
    finally:
        docker("rm", "-f", cid)


def request(root, cfg, address, host, path, method="GET"):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(root / address / "server.crt"))
    with (
        socket.create_connection((address, cfg.https_port), timeout=6) as raw,
        ctx.wrap_socket(raw, server_hostname=host) as sock,
    ):
        name = host if cfg.https_port == 443 else f"{host}:{cfg.https_port}"
        sock.sendall(
            (
                f"{method} {path} HTTP/1.1\r\nHost: {name}\r\nOrigin: https://{name}\r\n"
                "X-NetBird-User: test@example.invalid\r\nX-DOD-Request: 1\r\nAccept: text/html\r\n"
                "Content-Length: 0\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
        )
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            body = response.read(65537)
            require(
                len(body) <= 65536
                and len(response.headers.get_all("Location", [])) <= 1
            )
            return response.status, response.getheader("Location", ""), body


def check(root, cfg, entry, authorize):
    for address, kind in ((INNER, "direct"), (OUTER, "platform")):

        def fetch(host, path, method="GET", *, address=address):
            return request(root, cfg, address, host, path, method)

        issuer = trial.LocalIssuer(cfg)
        entry(cfg, fetch, direct=address == INNER, issuer=issuer)
        status, target, _ = fetch(cfg.host("desktop"), "/workspace/wake", "POST")
        authorize(issuer, status, target)
        print(
            "PASS",
            kind,
            "Caddy issuer, blocked token routes and five signed-out redirects",
        )


def check_stale(root, cfg, checks):
    # A working reverse proxy can still issue redirects while its login link
    # is unusable. Prove that discovery detects this exact partial outage.
    for address in (INNER, OUTER):
        require(request(root, cfg, address, cfg.host("login"), "/_pilot/tls")[0] == 204)
        status, target, _ = request(root, cfg, address, cfg.host("workspace"), "/")
        checks["authorization"](trial.LocalIssuer(cfg), status, target)
        require(request(root, cfg, address, cfg.host("login"), DISCOVERY)[0] == 502)
        try:
            checks["entry"](
                cfg,
                lambda host, path, method="GET", address=address: request(
                    root, cfg, address, host, path, method
                ),
                direct=address == INNER,
                issuer=trial.LocalIssuer(cfg),
            )
        except checks["Refusal"] as exc:
            require(str(exc) == "login discovery")
        else:
            raise ValueError("Stale controller trust passed release checks")
    print("PASS both paths rejected stale trust despite working TLS and redirects")


@contextlib.contextmanager
def gateway(root, cfg, record, original, label):
    prepare(root, cfg, record)
    image = trial.tls.projection(False)["services"]["edge"]["image"]
    checks = runpy.run_path(str(ROOT / "check-platform-login"))
    trust = root / "controller.crt"
    trust.write_bytes(original)
    with listener(root, cfg, label, image, OUTER), contextlib.ExitStack() as inner:

        def activate(pin):
            cid = inner.enter_context(listener(root, cfg, label, image, INNER))
            require(
                docker("exec", cid, "sha256sum", "/run/controller.crt").split()
                == [trial.tls.digest(pin), "/run/controller.crt"]
            )

        activate(original)

        def verify(stage, pin):
            if stage != "original":
                require(trial.tls.restricted(trust) != pin)
                trial.tls.served(pin)
                check_stale(root, cfg, checks)
                inner.close()
                pending = root / "pending.crt"
                pending.write_bytes(pin)
                pending.replace(trust)
                activate(pin)
            check(root, cfg, checks["entry"], checks["authorization"])

        yield verify


if __name__ == "__main__":
    trial.main(gateway)
