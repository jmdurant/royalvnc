"""Short-lived local and VPN listeners for the signed-out Mac gateway trial."""

import contextlib
import ipaddress
import json
import select
import shlex
import socket
import subprocess
import sys

from netbird import lab_gateway
from pilot import deployment, workspace

TAILSCALE = "/usr/local/bin/tailscale"


def require(condition):
    if not condition:
        raise ValueError("Expected an idle, private listener for the synthetic site")


def check_profile(cfg):
    require(
        cfg.controller_transport == "lima"
        and cfg.zone == "example.invalid"
        and cfg.assignment == "https"
        and not cfg.platform_ip
        and not cfg.additional_desktops
        and 1024 <= cfg.https_port <= 65535
    )


def address(cfg, status, serve):
    check_profile(cfg)
    return vpn_address(cfg.https_port, status, serve)


def vpn_address(port, status, serve):
    """Require an active, local IPv4 address with no conflicting Serve rules."""
    require(type(port) is int and 1024 <= port <= 65535)
    require(status["BackendState"] == "Running" and status["Self"]["Online"] is True)
    ips = [v for v in status["Self"]["TailscaleIPs"] if ":" not in v]
    require(len(ips) == 1)
    ip = str(deployment.gateway_address(ips[0]))
    port = str(port)
    require(isinstance(serve, dict))
    for key in ("TCP", "Web", "AllowFunnel"):
        entries = serve.get(key)
        if entries is None:
            continue
        require(
            isinstance(entries, dict)
            and all(
                isinstance(name, str) and name.rsplit(":", 1)[-1] != port
                for name in entries
            )
        )
    return ip


def preflight(cfg, *, local=False):
    check_profile(cfg)

    def read(*args):
        return json.loads(
            workspace.output([TAILSCALE, *args], timeout=5),
            object_pairs_hook=deployment.unique,
        )

    ip = (
        "127.0.0.1"
        if local
        else address(cfg, read("status", "--json"), read("serve", "status", "--json"))
    )
    # Validate local ownership and fail on a port collision. Never fall back to "*".
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((ip, cfg.https_port))
    return ip


def forwarding(cfg, ip, target, *, local=False):
    require(target in (lab_gateway.INNER, lab_gateway.OUTER))
    check_profile(cfg)
    if local:
        require(ip == "127.0.0.1")
        src = ip
    else:
        src = deployment.gateway_address(ip)
    return f"{src}:{cfg.https_port}:{target}:{cfg.https_port}"


def verify_listener(lines, process, ip, port):
    names = [line[1:] for line in lines if line.startswith("n")]
    require(lines and lines[0] == f"p{process}" and names == [f"{ip}:{port}"])


@contextlib.contextmanager
def forward(cfg, ssh, host, target, *, local=False):
    ip = preflight(cfg, local=local)
    port = cfg.https_port
    spec = forwarding(cfg, ip, target, local=local)
    with _connection(ssh, host, ip, port, spec):
        yield ip
    require(preflight(cfg, local=local) == ip)


@contextlib.contextmanager
def staged_browser(cfg, ssh, host):
    """Use only the public browser listener of a staged Mac controller."""
    require(
        cfg.controller_transport == "lima"
        and cfg.assignment == "https"
        and not cfg.platform_ip
        and not cfg.additional_desktops
        and 1024 <= cfg.https_port <= 65535
    )
    port = cfg.https_port
    ip = "127.0.0.1"
    spec = f"{ip}:{port}:{lab_gateway.INNER}:{port}"
    with _connection(ssh, host, ip, port, spec):
        yield ipaddress.IPv4Address(ip)


@contextlib.contextmanager
def _connection(ssh, host, ip, port, spec):
    # The VM command also bounds the lifetime if the parent is interrupted.
    cmd = [*ssh, "-4", "-L", spec, host, "printf 'ready\\n'; exec sleep 35"]
    with subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE
    ) as child:
        try:
            require(
                select.select([child.stdout], [], [], 10)[0]
                and child.stdout.readline(7) == b"ready\n"
            )
            rows = workspace.output(
                [
                    "/usr/sbin/lsof",
                    "-anP",
                    "-p",
                    str(child.pid),
                    "-iTCP",
                    "-sTCP:LISTEN",
                    "-Fn",
                ],
                timeout=4,
            )
            verify_listener(rows.splitlines(), child.pid, ip, port)
            yield ip
            require(child.poll() is None)
        finally:
            child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def loopback(cfg, ssh, host, certs, check):
    require(len(certs) == 2)
    for index, target in enumerate((lab_gateway.INNER, lab_gateway.OUTER)):
        with forward(cfg, ssh, host, target, local=True) as ip:
            check(cfg, ipaddress.IPv4Address(ip), certs, index, "loopback")
    print("PASS both Mac loopback listeners closed")


# This optional peer test uses only the synthetic public leaf, no personal
# information or bearer. Pass it in memory. Do not change the remote trust store.
PEER = r"""
import http.client,ipaddress,json,socket,ssl,sys
ip,port,login,clinic,certificate=json.load(sys.stdin)
if ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network("100.64.0.0/10") or not 1024<=port<=65535:
    sys.exit(1)
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.load_verify_locations(cadata=certificate)
for name,route,status in [(login,"/_pilot/tls",204),(login,"/oauth2/.well-known/openid-configuration",200),(clinic,"/_pilot/clinic",403)]:
    if not name.endswith(".example.invalid"):
        sys.exit(1)
    with socket.create_connection((ip,port),timeout=4) as raw,ctx.wrap_socket(raw,server_hostname=name) as stream:
        stream.sendall(f"GET {route} HTTP/1.1\r\nHost: {name}:{port}\r\nConnection: close\r\n\r\n".encode("ascii"))
        with http.client.HTTPResponse(stream) as r:
            r.begin()
            if r.status!=status:
                sys.exit(1)
print("verified")
"""


def probe(ip, cfg, cert, peer=None):
    data = json.dumps([ip, cfg.https_port, cfg.host("login"), cfg.host("clinic"), cert])
    if peer is None:
        command = [sys.executable, "-I", "-B", "-c", PEER]
    else:
        ssh, host = peer
        command = [*ssh, host, shlex.join(["python3", "-I", "-B", "-c", PEER])]
    out = subprocess.run(
        command, input=data, text=True, timeout=20, capture_output=True, check=True
    )
    require(out.stdout == "verified\n")


def run(cfg, ssh, host, certs, *, peer=None):
    require(len(certs) == 2)
    for name, target, cert in zip(
        ("direct", "platform"), (lab_gateway.INNER, lab_gateway.OUTER), certs
    ):
        with forward(cfg, ssh, host, target) as ip:
            probe(ip, cfg, cert, peer)
        print(
            "PASS",
            name,
            "from",
            "remote peer" if peer else "Mac VPN address",
            "verified TLS, discovery available, private clinic blocked, listener closed",
        )
