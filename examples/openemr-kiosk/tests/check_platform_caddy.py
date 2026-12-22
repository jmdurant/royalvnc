"""Two real Caddy processes, disposable HTTPS endpoints, no external network."""

import base64
import contextlib
import hashlib
import http.client
import json
import os
import re
import runpy
import signal
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import deployment
import platform_caddy


def run(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def check_credential_guard(image, site, *, platform=False):
    """Exercise the rendered service command in the real image, offline."""
    env = dict(
        os.environ,
        DOD_PLATFORM_IMAGE=image,
        DOD_PLATFORM_UID=str(os.getuid()),
        DOD_PLATFORM_GID=str(os.getgid()),
        DOD_PLATFORM_DNS_FILE="/tmp/synthetic",
        DOD_CADDY_IMAGE=image,
        DOD_UID=str(os.getuid()),
        DOD_GID=str(os.getgid()),
        DOD_DNS_FILE="/tmp/synthetic",
        DOD_CONTROLLER_PORT=str(site.controller_port),
        DOD_SITES=site.origin("workspace"),
        DOD_PRIVATE_IP="100.64.0.12",
        DOD_CONTROLLER_NET="172.19.0.0/16",
        DOD_LOGIN_HOST=site.host("login"),
        DOD_CLINIC_HOST=site.host("clinic"),
        DOD_CLINIC_AUTHORITY=site.authority("clinic"),
    )
    project = json.loads(
        subprocess.check_output(
            [
                "docker",
                "compose",
                "-f",
                "platform-compose.yaml" if platform else "edge-compose.yaml",
                "config",
                "--format",
                "json",
            ],
            env=env,
            text=True,
            timeout=15,
        )
    )
    service = project["services"]["workspace" if platform else "tls"]
    if platform:
        assert service["network_mode"] == "host" and "ports" not in service
        assert service["read_only"] and service["pull_policy"] == "never"
        assert (
            service["image"] == image
            and service["user"] == f"{os.getuid()}:{os.getgid()}"
        )
        assert project["name"] == "dod-platform-caddy"
        assert set(service["environment"]) == {"XDG_CONFIG_HOME", "XDG_DATA_HOME"}
        mounts = service["volumes"]
        assert len(mounts) == 3
        assert all(
            m["type"] == "bind" and not m.get("bind", {}).get("create_host_path", False)
            for m in mounts
        )
        assert {
            m["target"]: (m["source"], m.get("read_only", False)) for m in mounts
        } == {
            "/etc/caddy": (str(Path.cwd() / "sites"), True),
            "/data": (str(Path.cwd() / "private/data"), False),
            "/run/secrets/dns": (env["DOD_PLATFORM_DNS_FILE"], True),
        }
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
        key = Path(folder) / "dns"
        config = Path(folder) / "Caddyfile"
        if platform:
            config = Path(folder) / "sites"
            config.mkdir()
            (config / "platform.Caddyfile").write_bytes(
                Path("platform.Caddyfile").read_bytes()
            )
            (config / "workspace.caddy").write_text(
                platform_caddy.render(site, "100.64.0.12")
            )
            mount = f"{config}:/etc/caddy:ro"
        else:
            config.write_text(":8080 {\n    respond 204\n}\n")
            mount = f"{config}:/etc/caddy/Caddyfile:ro"
        for token, valid in (
            ("test" * 10, True),
            ("cfut_" + "a" * 75, True),
            ("cfat_" + "b" * 256, True),
            ("cfat_" + "b" * 257, False),
            ("t" * 51, False),
            ("dummy-no-secret", False),
            ("test" * 10 + "\nextra", False),
        ):
            key.write_text(token + "\n")
            check = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network=none",
                    "--read-only",
                    "--pull=never",
                    "--cap-drop=ALL",
                    "--cap-add=NET_BIND_SERVICE",
                    "--security-opt=no-new-privileges",
                    "--user",
                    service["user"],
                    "--tmpfs",
                    "/tmp:mode=1777",
                    "-e",
                    "XDG_DATA_HOME=/tmp",
                    "-e",
                    "XDG_CONFIG_HOME=/tmp",
                    "-e",
                    "DOD_VALIDATE_ONLY=yes",
                    "-v",
                    str(key) + ":/run/secrets/dns:ro",
                    "-v",
                    mount,
                    "--entrypoint",
                    "/usr/bin/timeout",
                    image,
                    "5",
                    *service["entrypoint"],
                    # Compose config escapes dollar signs for another Compose parse.
                    *(s.replace("$$", "$") for s in service["command"]),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=12,
            )
            result = check.stderr + check.stdout
            assert token not in result
            if valid:
                assert check.returncode == 0 and "Valid configuration" in result, result
            else:
                assert (
                    check.returncode == 1
                    and result.strip() == "Check DNS credential format"
                ), result
    print(
        "PASS",
        "platform" if platform else "gateway",
        "credential validation accepts supported forms and rejects malformed input without disclosure",
    )


def check_platform_service(image, helper, site):
    """Start the Compose service on loopback in a disposable network namespace."""
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
        stage = Path(folder)
        sites = stage / "sites"
        sites.mkdir()
        (stage / "private/data").mkdir(parents=True)
        key = stage / "dns"
        key.write_text("test" * 10)
        (stage / "platform-compose.yaml").write_bytes(
            Path("platform-compose.yaml").read_bytes()
        )
        (stage / "offline.yaml").write_text(
            'services:\n  workspace:\n    network_mode: none\n    restart: "no"\n'
        )
        (sites / "platform.Caddyfile").write_bytes(
            Path("platform.Caddyfile").read_bytes()
        )
        site = replace(site, https_port=443)
        with contextlib.chdir(sites):
            certificate(site)
        rendered = platform_caddy.render(site, "100.64.0.12")
        (sites / "workspace.caddy").write_text(
            rendered.replace(
                f"    bind {site.platform_ip}\n",
                "    bind 127.0.0.2\n    tls /etc/caddy/test.crt /etc/caddy/test.key\n",
            )
        )
        env = dict(
            os.environ,
            DOD_PLATFORM_IMAGE=image,
            DOD_PLATFORM_DNS_FILE=str(key),
            DOD_PLATFORM_UID=str(os.getuid()),
            DOD_PLATFORM_GID=str(os.getgid()),
        )
        project = "dod-caddy-test-" + os.urandom(8).hex()

        def compose(*args):
            return subprocess.check_output(
                [
                    "docker",
                    "compose",
                    "-p",
                    project,
                    "-f",
                    "platform-compose.yaml",
                    "-f",
                    "offline.yaml",
                    *args,
                ],
                cwd=stage,
                env=env,
                text=True,
                timeout=30,
            ).strip()

        fixture = json.loads(compose("config", "--format", "json"))
        service = fixture["services"]["workspace"]
        assert fixture["name"] == project and set(fixture["services"]) == {"workspace"}
        assert (
            service["network_mode"] == "none"
            and service["restart"] == "no"
            and not service.get("ports")
        )
        assert "Valid configuration" in compose(
            "run", "--rm", "-T", "--no-deps", "-e", "DOD_VALIDATE_ONLY=yes", "workspace"
        )
        try:
            compose("up", "-d", "--no-build", "--pull", "never")
            cid = compose("ps", "-q", "workspace")
            assert re.fullmatch("[0-9a-f]{12,64}", cid)
            (info,) = json.loads(run("docker", "inspect", cid))
            assert (
                info["Image"] == image and info["HostConfig"]["NetworkMode"] == "none"
            )
            assert (
                info["HostConfig"]["ReadonlyRootfs"]
                and not info["NetworkSettings"]["Ports"]
            )
            assert not any(
                s.startswith("CLOUDFLARE_API_TOKEN=") for s in info["Config"]["Env"]
            )

            def probe(expected):
                # Only mount the test certificate in the client. Verify the
                # expected private denial and check alternate listeners are shut.
                run(
                    "docker",
                    "run",
                    "--rm",
                    "--pull=never",
                    "--network=container:" + cid,
                    "--read-only",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--user",
                    service["user"],
                    "-v",
                    str(sites / "test.crt") + ":/tmp/test.crt:ro",
                    helper,
                    "timeout",
                    "10",
                    "python3",
                    "-Bc",
                    r"""
import http.client, socket, ssl, sys, time
ctx = ssl.create_default_context(cafile="/tmp/test.crt")
for _ in range(60):
    try:
        raw = socket.create_connection(("127.0.0.2",443),2)
    except ConnectionRefusedError:
        time.sleep(0.04)
        continue
    with ctx.wrap_socket(raw, server_hostname=sys.argv[1]) as client:
        client.sendall(("GET /api/users HTTP/1.1\r\nHost: "+sys.argv[1]+"\r\nConnection: close\r\n\r\n").encode())
        resp = http.client.HTTPResponse(client)
        resp.begin()
        status = resp.status
        resp.close()
    if status == int(sys.argv[2]):
        break
    if status not in (403, 404):
        raise SystemExit("Unexpected admin response")
    time.sleep(0.04)
else:
    raise SystemExit("Expected private denial was not loaded")
for addr in (("127.0.0.1",443),("127.0.0.1",2019),("127.0.0.2",80)):
    try:
        socket.create_connection(addr,1).close()
    except ConnectionRefusedError:
        continue
    raise SystemExit("Unexpected additional listener")
""",
                    site.host("login"),
                    str(expected),
                )

            probe(403)
            # Change only the denial status on the offline fixture. Confirm a
            # file reload on the same container and restore the original route.
            active = sites / "workspace.caddy"
            original = active.read_text()
            for code in (404, 403):
                update = sites / "next"
                update.write_text(original.replace("respond 403", f"respond {code}"))
                update.replace(active)
                compose("kill", "-s", "SIGUSR1", "workspace")
                probe(code)
                assert compose("ps", "-q", "workspace") == cid
                assert run("docker", "inspect", "-f", "{{.RestartCount}}", cid) == "0"
        finally:
            compose("down", "--timeout", "4")
        assert not compose("ps", "-aq")
    print(
        "PASS platform Compose start, private TLS bind, no HTTP or admin listener, signal reload, rollback and shutdown"
    )


def platform_image(image, helper):
    """Test an operator-selected release image without any deployed site files."""
    if not (
        re.fullmatch("sha256:[0-9a-f]{64}", image)
        and re.fullmatch("python@sha256:[0-9a-f]{64}", helper)
        and os.getuid() != 0
        and run("docker", "image", "inspect", "--format", "{{.Id}}", image) == image
    ):
        raise ValueError(
            "Select a local image ID and pinned Python helper as the service owner"
        )
    site = replace(
        deployment.load(Path("deployment.example.json")),
        assignment="https",
        zone="example.invalid",
        domain="platform.example.invalid",
        platform_ip="100.64.0.11",
    )
    check_credential_guard(image, site, platform=True)
    check_platform_service(image, helper, site)


def isolated(image, helper):
    assert re.fullmatch("sha256:[0-9a-f]{64}", image) and re.fullmatch(
        "python@sha256:[0-9a-f]{64}", helper
    )
    import pilot

    site = replace(deployment.load(Path("pair/site.json")), platform_ip="100.64.0.11")
    check_credential_guard(image, site)
    check_credential_guard(image, site, platform=True)
    check_platform_service(image, helper, site)
    Path("compose.platform.yaml").write_text(
        pilot.platform_override(site, "100.64.0.12")
    )
    project = json.loads(
        run(
            "env",
            "DOD_CONTROLLER_PORT=" + str(site.controller_port),
            "docker",
            "compose",
            "-f",
            "compose.yaml",
            "-f",
            "compose.platform.yaml",
            "config",
            "--format",
            "json",
        )
    )
    services = project["services"]
    hosts = services["edge"]["extra_hosts"]
    assert hosts in (
        [site.host("login") + "=100.64.0.12"],
        {site.host("login"): "100.64.0.12"},
    ), hosts
    assert services["management"]["network_mode"] == "service:edge"
    # Inspect the actual shared hosts file too. Both stand-ins are offline
    # and use the edge image so this cannot enroll a NetBird participant.
    with contextlib.ExitStack() as cleanup:

        def sleeper(*options):
            cid = run(
                "docker",
                "run",
                "-d",
                "--rm",
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                *options,
                "--entrypoint",
                "/bin/sleep",
                image,
                "90",
            )
            assert re.fullmatch("[0-9a-f]{64}", cid)
            cleanup.callback(run, "docker", "rm", "-f", cid)
            return cid

        edge = sleeper(
            "--network=none", "--add-host", site.host("login") + ":100.64.0.12"
        )
        management = sleeper("--network=container:" + edge)
        pilot.check_login_mapping(site, "100.64.0.12", edge, management)
        try:
            pilot.check_login_mapping(site, "100.64.0.13", edge, management)
        except ValueError:
            pass
        else:
            raise AssertionError("A stale controller gateway was accepted")
    print("PASS private login mapping for the shared controller network")
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
        source = Path(temp)
        cid = run("docker", "create", "--network=none", "--pull=never", image)
        try:
            assert re.fullmatch("[0-9a-f]{64}", cid)
            run("docker", "cp", cid + ":/usr/bin/caddy", str(source / "caddy"))
        finally:
            run("docker", "rm", cid)
        for name in (
            "deployment.py",
            "platform_caddy.py",
            "CADDY.md",
            "platform.Caddyfile",
            "check_platform_caddy.py",
            "Caddyfile",
            "render-routes",
            "clinic_routes.py",
        ):
            (source / name).write_bytes(Path(name).read_bytes())
        (source / "site.json").write_bytes(Path("pair/site.json").read_bytes())
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--network=none",
                "--read-only",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--memory=256m",
                "--pids-limit=80",
                "--tmpfs",
                "/tmp:mode=1777,nosuid,nodev,noexec",
                "-v",
                temp + ":/fixture:ro",
                "-w",
                "/tmp",
                "-e",
                "XDG_CONFIG_HOME=/tmp/config",
                "-e",
                "XDG_DATA_HOME=/tmp/data",
                helper,
                "timeout",
                "40",
                "python3",
                "-Bu",
                "/fixture/check_platform_caddy.py",
                "--inside",
            ],
            timeout=50,
            check=True,
        )


class Echo(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            accept = base64.b64encode(
                hashlib.sha1(
                    (
                        self.headers["Sec-WebSocket-Key"]
                        + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                    ).encode(),
                    usedforsecurity=False,
                ).digest()
            ).decode()
            self.protocol_version = "HTTP/1.1"
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.connection.settimeout(6)
            # A real bidirectional stream. Keep the server open until either
            # the browser closes it or a proxy sends a Close control frame.
            self.wfile.write(b"\x81\x02ok")
            self.wfile.flush()
            self.close_connection = True
            try:
                while self.rfile.read(2) == b"\x89\x80":
                    if len(self.rfile.read(4)) != 4:
                        return
                    self.wfile.write(b"\x8a\x00")
                    self.wfile.flush()
            except OSError:
                return
            return
        values = {
            k.lower(): v
            for k, v in self.headers.items()
            if k.lower()
            in (
                "host",
                "x-dod-clinic",
                "x-dod-authority",
                "x-dod-request",
                "x-dod-session",
                "x-netbird-user",
                "x-netbird-groups",
                "x-dod-asset",
                "x-dod-proxy-check",
                "authorization",
                "origin",
                "cookie",
                "forwarded",
            )
        }
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps([self.command, self.path, values]).encode())

    do_POST = do_GET


def certificate(site):
    names = site.plan()["dns"]
    subprocess.run(
        [
            "openssl",
            "req",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-x509",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,DNS:" + ",DNS:".join(names),
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            "test.key",
            "-out",
            "test.crt",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )


def fixture(site, stack):
    certificate(site)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain("test.crt", "test.key")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    clinic = socketserver.UnixStreamServer("clinic.sock", Echo)
    for obj in (server, clinic):
        stack.callback(obj.server_close)
        stack.callback(obj.shutdown)
        threading.Thread(target=obj.serve_forever, daemon=True).start()
    return server.server_port


def start(name, config, addr, port, stack, env):
    Path(name).write_text(config)
    proc = subprocess.Popen(
        ["/fixture/caddy", "run", "--config", name, "--adapter", "caddyfile"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )

    def finish():
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=4)
        proc.stderr.close()

    stack.callback(finish)
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(proc.stderr.read()[-600:])
        try:
            with socket.create_connection((addr, port), 0.25):
                return proc
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(name)


def exercise(https_port):
    base = Path("/fixture")
    suffix = "" if https_port == 443 else f":{https_port}"
    print(f"Checking private HTTPS on port {https_port}")
    site = replace(
        deployment.load(base / "site.json"),
        https_port=https_port,
        platform_ip="100.64.0.11",
    )
    # Map private listener IPs onto the isolated container's loopback interface.
    browser, edge, controller = "127.0.0.2", "127.0.0.3", "127.0.0.4"
    with contextlib.ExitStack() as stack:
        port = fixture(site, stack)
        env = dict(
            os.environ,
            DOD_CONTROLLER_NET=controller + "/32",
            DOD_PRIVATE_IP=edge,
            DOD_CONTROLLER_PORT=str(port),
            DOD_SITES=", ".join("https://" + n + suffix for n in site.plan()["dns"]),
            DOD_CLINIC_HOST=site.host("clinic"),
            DOD_LOGIN_HOST=site.host("login"),
            DOD_CLINIC_AUTHORITY=site.authority("clinic"),
        )
        # Keep the real matchers and transports. Substitute only isolated paths and test certificates.
        raw = (base / "Caddyfile").read_text()
        raw = raw[: raw.index("    cert_issuer")] + raw[raw.index("    servers {") :]
        raw = raw.replace("import /run/clinical/*.caddy", "").replace(
            "/run/links/clinic.sock", "/tmp/clinic.sock"
        )
        raw = raw.replace("/run/controller.crt", "/tmp/test.crt").replace(
            "import /run/routes/*.caddy", "import /tmp/employees.caddy"
        )
        raw = raw.replace(
            "    bind {$DOD_PRIVATE_IP}",
            "    tls /tmp/test.crt /tmp/test.key\n    bind {$DOD_PRIVATE_IP}",
        )
        routes = runpy.run_path(str(base / "render-routes"))["render"](
            site, Path("test.crt"), port
        )
        Path("employees.caddy").write_text(
            routes.replace("/run/routes/proxy.crt", "/tmp/test.crt")
        )
        start("inner", raw, edge, site.https_port, stack, env)
        # Validate the operator example exactly as printed before substituting
        # temporary addresses and trust for the offline network test.
        (example,) = re.findall(
            r"(?ms)^```caddyfile\n(.*?)^```$", (base / "CADDY.md").read_text()
        )
        assert example == (base / "platform.Caddyfile").read_text()
        rendered = platform_caddy.render(site, "100.64.0.12")
        Path("workspace.caddy").write_text(rendered)
        Path("Caddyfile").write_text(example)
        subprocess.run(
            [
                "/fixture/caddy",
                "validate",
                "--config",
                "Caddyfile",
                "--adapter",
                "caddyfile",
            ],
            env=dict(env, CLOUDFLARE_API_TOKEN="test" * 10),
            timeout=10,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        print("PASS documented platform Caddyfile and generated import")
        platform = rendered.replace(site.platform_ip, browser).replace(
            "100.64.0.12", edge
        )
        platform = platform.replace(
            "    bind ", "    tls /tmp/test.crt /tmp/test.key\n    bind "
        )
        Path("platform.caddy").write_text(platform)
        config = (
            example[: example.index("\tcert_issuer")]
            + example[example.index("\tlog default") :]
        )
        config = config.replace(
            "auto_https disable_redirects", "auto_https off"
        ).replace("import workspace.caddy", "import /tmp/platform.caddy")
        outer = start(
            "outer",
            config,
            browser,
            site.https_port,
            stack,
            dict(env, SSL_CERT_FILE="/tmp/test.crt"),
        )
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.load_verify_locations("test.crt")

        def connect(host, dest=browser, source="127.0.0.1"):
            sock = socket.create_connection(
                (dest, site.https_port), timeout=4, source_address=(source, 0)
            )
            return client.wrap_socket(sock, server_hostname=host)

        def request(
            host,
            path,
            method="GET",
            *,
            expected=200,
            authority=None,
            dest=browser,
            source="127.0.0.1",
            upstream_path=None,
        ):
            name = authority or host + suffix
            with connect(host, dest, source) as sock:
                sock.sendall(
                    (
                        f"{method} {path} HTTP/1.1\r\nHost: {name}\r\nOrigin: https://{name}\r\n"
                        "Cookie: test=yes\r\nX-DOD-Request: 1\r\nX-DOD-Session: opaque\r\nX-DOD-Asset: fake\r\n"
                        "X-NetBird-User: fake\r\nX-NetBird-Groups: fake\r\nX-DOD-Proxy-Check: fake\r\n"
                        "X-DOD-Clinic: token\r\nX-DOD-Authority: fake\r\nAuthorization: Bearer fake\r\n"
                        "Forwarded: for=127.0.0.1\r\nX-Forwarded-For: 127.0.0.1\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
                    ).encode()
                )
                resp = http.client.HTTPResponse(sock)
                resp.begin()
                assert resp.status == expected, (method, path, expected, resp.status)
                if expected == 200:
                    verb, uri, headers = json.loads(resp.read())
                    assert (verb, uri) == (method, upstream_path or path), (verb, uri)
                    return headers

        for name in site.plan()["dns"]:
            request(name, "/_pilot/tls", expected=204)
        for name in [
            site.host("workspace"),
            *(m.host("desktop") for m in site.profiles()),
        ]:
            authority = name + suffix
            for method, path in (
                ("GET", "/open?return=1"),
                ("POST", "/workspace/wake"),
            ):
                h = request(name, path, method)
                assert h == {
                    "host": authority,
                    "origin": "https://" + authority,
                    "cookie": "test=yes",
                    "x-dod-request": "1",
                    "x-dod-session": "opaque",
                }, sorted(h)
        print(
            "PASS both TLS hops, all five hostnames, method, path, query, origin, cookies and removal of forged headers"
        )
        clinic, login = site.host("clinic"), site.host("login")
        for method, path in (
            ("GET", "/oauth2/default/workspace-return?code=fake"),
            ("POST", "/oauth2/default/workspace-confirm"),
        ):
            h = request(clinic, path, method)
            assert h["x-dod-clinic"] == "browser" and h[
                "x-dod-authority"
            ] == site.authority("clinic")
        request(login, "/oauth2/auth?state=fake")
        request(login, "/oauth2/approval", "POST")
        request(login, "/api/reverse-proxy/callback?code=fake")
        for path in (
            "/_pilot/clinic",
            "/_pilot/site",
            "/apis/default/fhir/Patient",
            "/apis/default/fhir/LicenseVerification/access",
        ):
            request(clinic, path, expected=403)
        request(clinic, "/oauth2/default/token", "POST", expected=403)
        request(login, "/api/users", expected=403)
        request(login, "/oauth2/userinfo", expected=403)
        request(login, "/oauth2/token", "POST", expected=403)
        request(login, "/oauth2/token", "POST", dest=edge, source=controller)
        request(login, "/oauth2/token", "POST", dest=edge, expected=503)
        request(clinic, "/_pilot/site", dest=edge, expected=403)
        request(login, "/oauth2/auth", expected=421, authority=site.authority("clinic"))
        print(
            "PASS callbacks, private controller exchange, clinic API and management denials, Host/SNI mismatch refused"
        )

        @contextlib.contextmanager
        def viewer():
            name = site.host("desktop")
            with connect(name) as sock:
                sock.sendall(
                    (
                        f"GET /viewer HTTP/1.1\r\nHost: {name}{suffix}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
                        "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n"
                    ).encode()
                )
                resp = http.client.HTTPResponse(sock)
                resp.begin()
                assert (
                    resp.status == 101
                    and resp.getheader("Sec-WebSocket-Accept")
                    == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
                )
                assert resp.fp.read(4) == b"\x81\x02ok"
                try:
                    # Masked client ping, then unmasked server pong.
                    sock.sendall(b"\x89\x80" + os.urandom(4))
                    assert resp.fp.read(2) == b"\x8a\x00"
                    yield resp.fp
                finally:
                    resp.close()

        with viewer():
            print(
                "PASS viewer WebSocket upgrade and bidirectional frames through both gateways"
            )
        # The browser still trusts the platform. Remove trust in the inner
        # certificate from a second platform listener and require a failure.
        other = "127.0.0.5"
        Path("untrusted.caddy").write_text(platform.replace(browser, other))
        start(
            "untrusted",
            config.replace("/tmp/platform.caddy", "/tmp/untrusted.caddy"),
            other,
            site.https_port,
            stack,
            env,
        )
        request(site.host("workspace"), "/open", dest=other, expected=502)
        print("PASS untrusted workspace certificate rejected")
        # Replay the same authorization request against both choices. The
        # optional shortcut must preserve every byte of the proxy query.
        choice = platform_caddy.render(
            site, "100.64.0.12", google_connector="google-lab"
        )
        choice = choice.replace(site.platform_ip, browser).replace("100.64.0.12", edge)
        choice = choice.replace(
            "    bind ", "    tls /tmp/test.crt /tmp/test.key\n    bind "
        )

        def reload_import(content):
            with viewer() as stream:
                candidate = Path("candidate.caddy")
                candidate.write_text(content)
                candidate.replace("platform.caddy")
                outer.send_signal(signal.SIGUSR1)
                # The default Caddy policy signals Close on a live stream.
                # EOF alone would also occur if the fixture or server crashed.
                header = stream.read(2)
                assert len(header) == 2, header
                assert header[0] == 0x88 and header[1] <= 125, header
                assert len(stream.read(header[1])) == header[1]
                assert outer.poll() is None
            with viewer():
                request(login, "/oauth2/token", "POST", expected=403)
                request(clinic, "/oauth2/default/token", "POST", expected=403)

        fields = {
            "client_id": "netbird-dashboard",
            "response_type": "code",
            "redirect_uri": site.origin("login") + "/api/reverse-proxy/callback",
            "scope": "openid profile email",
            "state": "test+abc/def=",
            "code_challenge": "t" * 43,
            "code_challenge_method": "S256",
        }
        query = urllib.parse.urlencode(fields)
        path = "/oauth2/auth?" + query
        request(login, path)
        reload_import(choice)
        request(login, path, upstream_path="/oauth2/auth/google-lab?" + query)
        for change in (
            {"client_id": "other"},
            {"redirect_uri": site.origin("login") + "/nb-auth"},
            {"code_challenge_method": "plain"},
            {"response_type": "other"},
        ):
            request(
                login,
                "/oauth2/auth?" + urllib.parse.urlencode(fields | change),
            )
        for key in ("code_challenge", "state"):
            request(
                login,
                "/oauth2/auth?"
                + urllib.parse.urlencode({k: v for k, v in fields.items() if k != key}),
            )
        request(login, "/oauth2/callback?state=test&code=test")
        request(login, "/oauth2/approval", "POST")
        request(login, "/oauth2/auth/local", expected=403)
        request(login, "/oauth2/token", "POST", expected=403)
        print(
            "PASS employee Google choice, intact PKCE query, unchanged callbacks and other clients"
        )
        reload_import(platform)
        request(login, path)
        print(
            "PASS live platform reload and rollback, clean stream closure, reconnect and private route denials"
        )


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Require checks enabled")
    if len(sys.argv) == 4 and sys.argv[1] == "--platform-image":
        os.umask(0o077)
        platform_image(*sys.argv[2:])
    elif sys.argv[1:] == ["--inside"]:
        for port in (19444, 443):
            exercise(port)
            Path("clinic.sock").unlink()
    else:
        isolated(*sys.argv[1:])
