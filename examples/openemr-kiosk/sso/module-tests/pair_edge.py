"""A disposable copy of the controller's edge, connected only by private sockets."""

import json
import os
import re
import select
import shlex
import socket
import ssl
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from pilot import clinic_routes, deployment, workspace

# Run alongside the controller as its ordinary user. The new process has no
# network, DNS credentials, deployed configuration, keys or published ports.
REMOTE = r"""
import json,os,re,select,subprocess,sys,tempfile,time
from pathlib import Path

os.umask(0o077)
def read(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()
request=json.loads(sys.stdin.readline())
engine=["docker"]
if "lab_image" in request:
    ref=request["lab_image"]
    if not re.fullmatch("caddy@sha256:[a-f0-9]{64}",ref):
        raise ValueError("Expected a pinned lab image")
    if os.getuid()!=1000:
        engine=["sudo","-n","docker"]
    image=read(*engine,"image","inspect","-f","{{.Id}}",ref)
else:
    (edge,) = read("docker","ps","-q","--filter","label=com.docker.compose.project=dod-private-edge",
                   "--filter","label=com.docker.compose.service=tls").split()
    image=read("docker","inspect","-f","{{.Image}}",edge)
if not re.fullmatch("sha256:[a-f0-9]{64}",image):
    raise ValueError("Missing local Caddy image")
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
    cmd=[*engine,"run","--rm","--network=none","--pull=never","--read-only",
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
    def __init__(self, links):
        self.links = links

    def connect(self, address, role, timeout):
        if address in self.links.guests:
            name = self.links.guests[address]
        elif address == self.links.shared:
            name = "broker" if role == "token" else "browser"
        else:
            raise ValueError("Unregistered clinic socket")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(timeout)
            sock.connect(str(self.links.sockets[name]))
            return self.context.wrap_socket(sock, server_hostname="clinic.invalid")


@contextmanager
def isolated_edge(root, links):
    if not (root / "pair-lab").is_file() or (root / "retained-clinic").exists():
        raise ValueError("Use the disposable clinic only")
    edge = Edge(links)
    site = deployment.load()
    machine = os.environ.get("DOD_PAIR_CONTROLLER")
    operator = workspace.Workspace(site)
    if machine is not None:
        operator = workspace.local_operator(site, machine)
        operator.ensure_controller()
    ssh, host = operator.controller_ssh()
    config = clinic_routes.render("clinic.invalid", links.plan)
    if os.environ.get("DOD_PAIR_FLUTTER") == "1":
        # The disposable stock site includes /openemr. Strip only this
        # prefix on the two private API sockets, before the allowlist.
        for route in links.plan:
            if route.role == "api":
                mark = f"bind unix//run/ingress/{route.listener}.sock"
                assert config.count(mark) == 1
                config = config.replace(
                    mark, mark + "\n    uri /openemr/* strip_prefix /openemr"
                )
    request = {
        "config": CONFIG + config,
        "sockets": [r.listener + ".sock" for r in links.plan],
    }
    if machine is not None:
        compose = Path(__file__).resolve().parents[2] / "netbird/compose.yaml"
        (request["lab_image"],) = re.findall(
            r"^    image: (caddy@sha256:[a-f0-9]{64})$",
            compose.read_text(),
            re.MULTILINE,
        )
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
            forwards = links.controller_forwards(remote)
            with subprocess.Popen(
                [*ssh, "-N", *forwards, host], stdin=subprocess.DEVNULL
            ) as link:
                try:
                    until = time.monotonic() + 12
                    while not all(p.is_socket() for p in links.sockets.values()):
                        if link.poll() is not None or time.monotonic() > until:
                            raise RuntimeError("Missing private clinic forwards")
                        time.sleep(0.05)
                    # Every listener must terminate TLS for this exact host.
                    for route in links.plan:
                        addr = links.upstreams[route.upstream]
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
