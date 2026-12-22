"""Render the private Linux gateway for an enrolled Mac workspace."""

import ipaddress
import os
import re
import ssl
import subprocess
import sys
from pathlib import Path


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


def private_file(path):
    info = path.lstat()
    require(
        path.is_file()
        and path.resolve() == path
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and 0 < info.st_size <= 131072
    )
    return path.read_bytes()


def stage_pairs(private, site):
    """Verify every hostname and key before adding any new browser files."""
    keys = private / "site"
    require(keys.resolve() == keys)
    if keys.exists():
        require(
            keys.is_dir()
            and keys.stat().st_uid == os.getuid()
            and not keys.stat().st_mode & 0o077
        )
    pending = {}
    for i, name in enumerate(site.plan()["dns"]):
        (folder,) = (private / "data/caddy/certificates").glob("*/" + name)
        cert, key = (folder / (name + "." + ext) for ext in ("crt", "key"))
        pair = (private_file(cert), private_file(key))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key, password=b"")
        reply = subprocess.check_output(
            [
                "openssl",
                "x509",
                "-in",
                cert,
                "-noout",
                "-checkhost",
                name,
            ],
            timeout=5,
        )
        require(b"does match" in reply)
        subprocess.check_output(
            ["openssl", "x509", "-in", cert, "-noout", "-checkend", "604800"], timeout=5
        )
        for ext, raw in zip(("crt", "key"), pair):
            dest = keys / f"{i}.{ext}"
            if os.path.lexists(dest):
                require(private_file(dest) == raw)
            else:
                pending[dest] = raw
    keys.mkdir(mode=0o700, exist_ok=True)
    for dest, raw in pending.items():
        with dest.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(raw)


def render(image):
    import deployment

    import pilot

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
        and re.fullmatch("sha256:[a-f0-9]{64}", image)
    )
    pilot.configure(retain=True)
    stage_pairs(edge / "private", site)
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
