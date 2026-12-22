"""A disposable copy of the controller's edge, connected only by private sockets."""

import json
import re
import select
import shlex
import socket
import ssl
import subprocess
import time
from contextlib import contextmanager

from pilot import clinic_routes, deployment, workspace

# Run alongside the controller as its ordinary user. The new process has no
# network, DNS credentials, deployed configuration, keys or published ports.
REMOTE = r"""
import json,os,re,select,subprocess,sys,tempfile,time
from pathlib import Path

os.umask(0o077)
def read(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()
(edge,) = read("docker","ps","-q","--filter","label=com.docker.compose.project=dod-private-edge",
               "--filter","label=com.docker.compose.service=tls").split()
image=read("docker","inspect","-f","{{.Image}}",edge)
if not re.fullmatch("sha256:[a-f0-9]{64}",image):
    raise ValueError("Missing local Caddy image")
request=json.loads(sys.stdin.readline())
with tempfile.TemporaryDirectory(prefix="dod-pair-", dir="/tmp") as tmp:
    folder=Path(tmp)
    for name in ("ingress","links","config"):
        (folder/name).mkdir()
    root=folder/"config"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
        "-subj","/CN=clinic.invalid","-addext","subjectAltName=DNS:clinic.invalid",
        "-addext","basicConstraints=critical,CA:FALSE","-addext","extendedKeyUsage=serverAuth",
        "-keyout",root/"test.key","-out",root/"test.crt"],check=True,timeout=10,
        stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    (root/"Caddyfile").write_text(request["config"])
    cmd=["docker","run","--rm","--network=none","--pull=never","--read-only",
         "--user",f"{os.getuid()}:{os.getgid()}","--cap-drop=ALL","--cap-add=NET_BIND_SERVICE",
         "--security-opt=no-new-privileges","--pids-limit=64","--memory=128m",
         "--tmpfs","/tmp:mode=1777,nosuid,nodev,noexec","-e","XDG_CONFIG_HOME=/tmp/config",
         "-e","XDG_DATA_HOME=/tmp/data","-v",tmp+"/config:/test:ro",
         "-v",tmp+"/links:/run/links:ro","-v",tmp+"/ingress:/run/ingress:rw",
         "--entrypoint","/usr/bin/timeout",image,"240","caddy","run","--config","/test/Caddyfile","--adapter","caddyfile"]
    with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL) as process:
        try:
            until=time.monotonic()+50
            while not all((folder/"ingress"/name).is_socket() for name in request["sockets"]):
                if process.poll() is not None or time.monotonic()>until:
                    raise ValueError(f"Isolated edge did not start (docker exit {process.poll()})")
                time.sleep(.1)
            print(json.dumps([tmp,(root/"test.crt").read_text()]),flush=True)
            if select.select([sys.stdin],[],[],210)[0]:
                sys.stdin.readline()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
print("cleared")
"""

CONFIG = """{
    admin off
    auto_https off
    persist_config off
    servers {
        protocols h1 h2
        strict_sni_host
    }
    log default {
        exclude http.log.error
        level WARN
    }
}
(clinic_tls) {
    tls /test/test.crt /test/test.key
}
"""


class Edge:
    def __init__(self, root, plan, shared, employees):
        self.plan = plan
        self.sockets = {r.listener: root / (r.listener + ".sock") for r in plan}
        self.upstreams = {"signin": shared}
        self.guests = {}
        for e, route in zip(employees, plan[2:]):
            self.upstreams[route.upstream] = e.address
            self.guests[e.address] = route.listener

    def connect(self, address, role, timeout):
        if address in self.guests:
            name = self.guests[address]
        elif address == self.upstreams["signin"]:
            name = "broker" if role == "token" else "browser"
        else:
            raise ValueError("Unregistered clinic socket")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(timeout)
            sock.connect(str(self.sockets[name]))
            return self.context.wrap_socket(sock, server_hostname="clinic.invalid")


@contextmanager
def isolated_edge(root, shared, employees):
    if not (root / "pair-lab").is_file() or (root / "retained-clinic").exists():
        raise ValueError("Use the disposable clinic only")
    plan = clinic_routes.routes((e.adapter, e.desk) for e in employees)
    edge = Edge(root, plan, shared, employees)
    ssh, host = workspace.Workspace(deployment.load()).controller_ssh()
    request = {
        "config": CONFIG + clinic_routes.render("clinic.invalid", plan),
        "sockets": [s.name for s in edge.sockets.values()],
    }
    with subprocess.Popen(
        [*ssh, "-T", host, "python3 -Bu -c " + shlex.quote(REMOTE)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 100)[0]:
                raise TimeoutError("Waiting for private edge")
            reply = proc.stdout.readline(8192)
            if not reply:
                raise RuntimeError("Check isolated Caddy startup")
            remote, cert = json.loads(reply)
            if not re.fullmatch(r"/tmp/dod-pair-[a-zA-Z0-9_]{8}", remote):
                raise ValueError("Untrusted private socket path")
            edge.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            edge.cert = cert
            edge.context.load_verify_locations(cadata=cert)
            forwards = []
            for path in edge.sockets.values():
                forwards.extend(["-L", f"{path}:{remote}/ingress/{path.name}"])
            for name, path in edge.upstreams.items():
                forwards.extend(["-R", f"{remote}/links/{name}.sock:{path}"])
            with subprocess.Popen(
                [*ssh, "-N", *forwards, host], stdin=subprocess.DEVNULL
            ) as link:
                try:
                    until = time.monotonic() + 12
                    while not all(p.is_socket() for p in edge.sockets.values()):
                        if link.poll() is not None or time.monotonic() > until:
                            raise RuntimeError("Missing private clinic forwards")
                        time.sleep(0.05)
                    # Every listener must terminate TLS for this exact host.
                    for route in plan:
                        addr = edge.upstreams[route.upstream]
                        with edge.connect(addr, route.role, 6) as sock:
                            assert sock.version() in ("TLSv1.2", "TLSv1.3")
                    print(
                        "PASS private SSH and verified HTTPS on browser, broker and both desktop listeners",
                        flush=True,
                    )
                    yield edge
                finally:
                    link.terminate()
                    link.wait(timeout=12)
        finally:
            proc.stdin.close()
            if proc.wait(timeout=25) or proc.stdout.read().strip() != "cleared":
                raise RuntimeError("Verify isolated edge cleanup")
    print(
        "PASS isolated Caddy process and temporary controller directory closed",
        flush=True,
    )
