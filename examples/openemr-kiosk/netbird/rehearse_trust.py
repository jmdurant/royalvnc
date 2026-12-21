#!/usr/bin/env python3
"""Exercise private-edge pin overlap and rollback in an isolated Caddy process."""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Use the installed private HTTPS edge image, with no live mounts, credentials,
# network interface or published port. Every key belongs to this drill alone.
PEERS = ("old", "new", "other")
PHASES = {
    "initial": ("old",),
    "overlap": ("old", "new"),
    "cutover": ("new",),
    "rollback": ("old",),
}


def prepare(root):
    config = ["{\n admin off\n auto_https off\n}"]
    for port, name in enumerate(PEERS, 19401):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:3072",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
                "-addext",
                "basicConstraints=critical,CA:FALSE",
                "-addext",
                "extendedKeyUsage=serverAuth",
                "-keyout",
                root / (name + ".key"),
                "-out",
                root / (name + ".crt"),
            ],
            check=True,
            timeout=30,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        config.append(f"""https://localhost:{port} {{
 tls /test/{name}.crt /test/{name}.key
 respond "{name}"
}}""")
    config.append("http://127.0.0.1:18080 {\n respond /ready ok")
    for port, name in enumerate(PEERS, 19401):
        config.append(f""" reverse_proxy /{name} https://127.0.0.1:{port} {{
  header_up Host localhost:{port}
  transport http {{
   tls_server_name localhost
   tls_trust_pool file /tmp/controller.crt
  }}
 }}""")
    probes = []
    for phase, pins in PHASES.items():
        (root / (phase + ".pem")).write_bytes(
            b"\n".join((root / (pin + ".crt")).read_bytes() for pin in pins)
        )
        probes.append("start " + phase)
        for name in PEERS:
            probes.append(f"probe {name} " + (name if name in pins else "denied"))
        probes.append("stop")
    config.append("}")
    (root / "Caddyfile").write_text("\n".join(config) + "\n")
    (root / "run").write_text(RUN + "\n".join(probes) + "\n")


RUN = r"""
set -eu
cd /tmp
url=http://127.0.0.1:18080
start() {
    phase=$1
    cp "/test/$phase.pem" controller.next
    mv controller.next controller.crt
    caddy run --config /test/Caddyfile --adapter caddyfile >events 2>&1 &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true' EXIT
    for i in $(seq 1 40); do
        if [ "$(wget -qO- "$url/ready" 2>/dev/null)" = ok ]; then return 0; fi
        kill -0 "$pid"
        sleep 0.1
    done
    exit 1
}
stop() {
    kill "$pid"
    wait "$pid" || [ "$?" = 143 ]
    trap - EXIT
}
probe() {
    offset=$(wc -c <events)
    if wget -S -O reply "$url/$1" 2>status; then
        [ "$2" != denied ] && [ "$(cat reply)" = "$2" ] || exit 1
    else
        [ "$2" = denied ] && grep -q 'HTTP/1.1 502' status || exit 1
        tail -c "+$((offset+1))" events | grep -Fq 'x509: certificate signed by unknown authority'
    fi
    echo "$phase/$1 $2"
}
"""


def run():
    os.umask(0o077)
    (edge,) = subprocess.check_output(
        [
            "docker",
            "ps",
            "--no-trunc",
            "-q",
            "--filter",
            "label=com.docker.compose.project=dod-private-edge",
            "--filter",
            "label=com.docker.compose.service=tls",
        ],
        text=True,
        timeout=10,
    ).split()
    image = subprocess.check_output(
        ["docker", "inspect", "-f", "{{.Image}}", edge], text=True, timeout=10
    ).strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("Missing local edge image")
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        prepare(Path(directory))
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network=none",
                "--pull=never",
                "--read-only",
                "--user",
                str(os.getuid()) + ":" + str(os.getgid()),
                "--cap-drop=ALL",
                # The image binary has this file capability even on high ports.
                "--cap-add=NET_BIND_SERVICE",
                "--security-opt=no-new-privileges",
                "--pids-limit=64",
                "--memory=128m",
                "--cpus=1",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,nodev,size=16m",
                "--mount",
                f"type=bind,src={directory},dst=/test,readonly",
                "-e",
                "XDG_CONFIG_HOME=/tmp/config",
                "-e",
                "XDG_DATA_HOME=/tmp/data",
                "--entrypoint",
                "/usr/bin/timeout",
                image,
                "20",
                "/bin/sh",
                "/test/run",
            ],
            check=True,
            timeout=40,
            stdin=subprocess.DEVNULL,
        )


if __name__ == "__main__":
    try:
        run()
    except (ValueError, OSError, subprocess.SubprocessError):
        sys.exit("Edge trust rehearsal failed.")
