#!/usr/bin/env python3
"""Validate the kiosk configuration and print exactly one local IPv4 address."""
import ipaddress
import json
import os
import re
import subprocess
from urllib.parse import urlsplit


def interface_address(name):
    if name == "lo":
        return "127.0.0.1"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", name):
        raise SystemExit("Invalid VPN interface name")
    data = subprocess.check_output(
        ["ip", "-j", "-d", "-4", "addr", "show", "dev", name]
    )
    link, = json.loads(data)
    kind = link.get("linkinfo", {}).get("info_kind")
    if not (kind == "wireguard" or (name == "tailscale0" and kind == "tun")):
        raise SystemExit("Choose lo, tailscale0 or a kernel WireGuard interface")
    addresses = [ipaddress.IPv4Address(a["local"]) for a in link["addr_info"]
                 if a["family"] == "inet" and a["scope"] == "global"]
    if "UP" not in link["flags"] or len(addresses) != 1 or addresses[0].is_unspecified:
        raise SystemExit("Expected one IPv4 address on an active VPN interface")
    return str(addresses[0])


if __name__ == "__main__":
    url = os.environ["DOD_URL"]
    app = urlsplit(url)
    local = url.startswith("http://127.0.0.1:8765/")
    if (not app.hostname or (app.scheme != "https" and not local)
            or app.username is not None or app.query or app.fragment
            or "\\" in url or any(c.isspace() for c in url)):
        raise SystemExit("Use an HTTPS app URL or a loopback lab URL with no credentials, query or fragment")
    interface = os.environ["DOD_INTERFACE"]
    if interface != "lo" and os.environ["DOD_HOST"].lower().rstrip(".") == "localhost":
        raise SystemExit("Set the VPN DNS name and install its certificate first")
    print(interface_address(interface))
