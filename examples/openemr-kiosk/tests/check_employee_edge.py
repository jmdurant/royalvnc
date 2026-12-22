"""Validate the generated two-desktop edge with the controller's local Caddy image."""

import json
import os
import re
import runpy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import deployment
from clinic_routes import clinical_routes


def output(*args):
    return subprocess.check_output(args, timeout=15, text=True).strip()


def check():
    (edge,) = output(
        "docker",
        "ps",
        "-q",
        "--filter",
        "label=com.docker.compose.project=dod-private-edge",
        "--filter",
        "label=com.docker.compose.service=tls",
    ).split()
    image = output("docker", "inspect", "-f", "{{.Image}}", edge)
    if not re.fullmatch("sha256:[a-f0-9]{64}", image):
        raise ValueError("Missing pinned edge image")
    # Operate only inside the new temporary check directory. No live TLS
    # material, DNS credentials or network access for the validation container.
    folder = Path.cwd() / "pair"
    folder.mkdir(mode=0o700)
    cfg = deployment.load(Path("deployment.json"))
    second_id = next(i for i in range(100, 103) if i not in (cfg.vmid, cfg.template))
    second_ip = next(
        str(ip)
        for ip in cfg.subnet.hosts()
        if str(ip) not in (cfg.gateway, cfg.guest_ip, cfg.frontend_ip)
    )
    pair = replace(
        cfg,
        zone="example.invalid",
        domain="pair.example.invalid",
        workspace="portal",
        desktop="primary",
        login="login",
        clinic="clinic",
        provider_group="Test providers",
        tester_group="Primary staff",
        provider_client="primary-user",
        additional_desktops=(
            deployment.Desktop(
                "secondary", second_id, second_ip, "secondary-user", "Other staff"
            ),
        ),
    )
    (folder / "site.json").write_text(json.dumps(pair.settings()))
    sites = dict(
        line.split("=", 1)
        for line in output(
            sys.executable, "-B", "deployment.py", "edge", str(folder / "site.json")
        ).splitlines()
    )
    if set(sites["DOD_SITES"].split(", ")) != {
        "https://" + name + ("" if pair.https_port == 443 else f":{pair.https_port}")
        for name in pair.plan()["dns"]
    }:
        raise ValueError("Missing desktop authority")
    cert = folder / "proxy.crt"
    names = [pair.host("workspace"), *(m.host("desktop") for m in pair.profiles())]
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=" + pair.domain,
            "-addext",
            "subjectAltName=DNS:" + ",DNS:".join(names),
            "-keyout",
            "/dev/null",
            "-out",
            cert,
        ],
        check=True,
        timeout=10,
        stderr=subprocess.DEVNULL,
    )
    routes = runpy.run_path("render-routes")["render"](pair, cert, 28443)
    for name in names:
        if (
            routes.count("host " + name + "\n") != 1
            or routes.count("tls_server_name " + name + "\n") != 1
        ):
            raise ValueError("Incorrect virtual host or upstream TLS name")
    (folder / "employees.caddy").write_text(routes)
    clinical = folder / "clinical"
    clinical.mkdir(mode=0o700)
    (clinical / "clinic.caddy").write_text(clinical_routes(pair))
    root = Path.cwd()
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
            "--cap-add=NET_BIND_SERVICE",
            "--security-opt=no-new-privileges",
            "--memory=128m",
            "--pids-limit=64",
            "--tmpfs",
            "/tmp:mode=1777,nosuid,nodev,noexec",
            "-v",
            str(folder) + ":/run/routes:ro",
            "-v",
            str(clinical) + ":/run/clinical:ro",
            "-v",
            str(cert) + ":/run/controller.crt:ro",
            "-v",
            str(root / "Caddyfile") + ":/etc/caddy/Caddyfile:ro",
            "-e",
            "XDG_CONFIG_HOME=/tmp/config",
            "-e",
            "XDG_DATA_HOME=/tmp/data",
            "-e",
            "DOD_PRIVATE_IP=100.64.0.10",
            "-e",
            "DOD_CONTROLLER_NET=172.20.0.0/24",
            "-e",
            # The pinned DNS plugin validates the length before loading.
            "CLOUDFLARE_API_TOKEN=" + "test" * 10,
            *(arg for key, value in sites.items() for arg in ("-e", key + "=" + value)),
            "--entrypoint",
            "/usr/bin/timeout",
            image,
            "15",
            "caddy",
            "validate",
            "--config",
            "/etc/caddy/Caddyfile",
            "--adapter",
            "caddyfile",
        ],
        check=True,
        timeout=25,
    )


if __name__ == "__main__":
    check()
