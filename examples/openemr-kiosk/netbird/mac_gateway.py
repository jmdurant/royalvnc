"""Render the private Linux gateway for an already enrolled, single-desktop Mac."""

import ipaddress
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot


def require(ok):
    if not ok:
        raise ValueError("Unexpected controller or gateway state")


def caddy(text, site):
    require(
        text.count("    cert_issuer acme {") == 1 and text.count("    servers {") == 1
    )
    text = (
        text[: text.index("    cert_issuer acme {")]
        + text[text.index("    servers {") :]
    )
    pre, block = text.split("{$DOD_SITES} {")
    bind = "    bind {$DOD_PRIVATE_IP} 127.0.0.1"
    require(
        block.count(bind) == 1 and block.count("remote_ip {$DOD_CONTROLLER_NET}") == 1
    )
    sites = []
    for i, host in enumerate(site.plan()["dns"]):
        private = " {$DOD_CONTROLLER_IP}" if host == site.host("login") else ""
        body = block.replace(
            bind, bind + private + f"\n    tls /run/site/{i}.crt /run/site/{i}.key"
        )
        sites.append(f"https://{host}:{site.https_port} " + "{" + body)
    return pre.replace("auto_https disable_redirects", "auto_https off") + "\n".join(
        sites
    )


def edge_compose(text):
    text = (
        text[: text.index("    entrypoint:")]
        + """      DOD_CONTROLLER_IP: $DOD_CONTROLLER_IP
    entrypoint: ["caddy"]
    command: ["run","--adapter","caddyfile","--config","/etc/caddy/Caddyfile"]
"""
        + text[text.index("    logging:") :]
    )
    text = (
        text.replace("./Caddyfile:", "./Caddyfile.local:")
        .replace("./private/data:/data", "./private/site:/run/site:ro")
        .replace("XDG_DATA_HOME: /data", "XDG_DATA_HOME: /tmp/data")
    )
    text = (
        "\n".join(line for line in text.splitlines() if "DOD_DNS_FILE" not in line)
        + "\n"
    )
    require("CLOUDFLARE" not in text and "/run/site:ro" in text)
    return text


def render(image):
    import deployment

    site = pilot.profile()
    root = Path.home()
    edge = root / "dod-private-edge"
    require(
        os.getuid() == 1000
        and Path.cwd() == root / "dod-netbird-pilot"
        and pilot.configured_origin() == site.origin("login")
        and site.assignment == "https"
        and deployment.load(edge / "deployment.json") == site
        and not site.platform_ip
        and not site.additional_desktops
        and re.fullmatch("sha256:[a-f0-9]{64}", image)
    )
    pilot.configure(retain=True)
    keys = edge / "private/site"
    keys.mkdir(mode=0o700, exist_ok=True)
    for i, name in enumerate(site.plan()["dns"]):
        (folder,) = (edge / "private/data/caddy/certificates").glob("*/" + name)
        for ext in ("crt", "key"):
            src = folder / (name + "." + ext)
            require(
                src.is_file() and src.resolve() == src and src.stat().st_uid == 1000
            )
            dst = keys / (str(i) + "." + ext)
            if not dst.exists():
                dst.write_bytes(src.read_bytes())
            require(dst.read_bytes() == src.read_bytes())
        reply = subprocess.check_output(
            [
                "openssl",
                "x509",
                "-in",
                keys / f"{i}.crt",
                "-noout",
                "-checkhost",
                name,
            ]
        )
        require(b"does match" in reply)
        subprocess.check_output(
            [
                "openssl",
                "x509",
                "-in",
                keys / f"{i}.crt",
                "-noout",
                "-checkend",
                "604800",
            ]
        )
    for d in ("links", "ingress", "clinical"):
        (edge / "private" / d).mkdir(mode=0o700, exist_ok=True)
    (edge / "Caddyfile.local").write_text(caddy((edge / "Caddyfile").read_text(), site))
    (edge / "local.yaml").write_text(
        edge_compose((edge / "edge-compose.yaml").read_text())
    )
    name = site.host("login")
    text = Path("compose.yaml").read_text()
    require(text.count("  edge:\n") == 1)
    # Management and the edge share a network namespace and a hosts file.
    # Keep the same project and volumes, with no DNS dependency on the old host.
    ip = subprocess.check_output(
        [
            "docker",
            "network",
            "inspect",
            "bridge",
            "--format",
            "{{range .IPAM.Config}}{{.Gateway}}{{end}}",
        ],
        text=True,
    ).strip()
    require(ipaddress.IPv4Address(ip) in ipaddress.IPv4Network("172.16.0.0/12"))
    Path("compose.local.yaml").write_text(
        text.replace("  edge:\n", f'  edge:\n    extra_hosts:\n      {name}: "{ip}"\n')
    )
    sites = subprocess.check_output(
        ["python3", "-B", "deployment.py", "edge", "deployment.json"], text=True
    )
    env = f"DOD_CADDY_IMAGE={image}\nDOD_PRIVATE_IP=127.0.0.3\nDOD_UID=1000\nDOD_GID=1000\nDOD_CONTROLLER_IP={ip}\n"
    env += "DOD_CONTROLLER_NET=192.0.2.1/32\n" + sites
    (edge / "private/edge.env").write_text(env)


if __name__ == "__main__":
    os.umask(0o077)
    render(sys.argv[1])
