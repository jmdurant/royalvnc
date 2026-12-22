#!/usr/bin/env python3
"""Validate the kiosk configuration and print exactly one local IPv4 address."""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import time
from urllib.parse import urlsplit


def interface_address(name, *, wait=0):
    if name == "lo":
        return "127.0.0.1"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", name):
        raise SystemExit("Invalid VPN interface name")
    # At boot, netbird.service can be active before the tunnel has an address.
    deadline = time.monotonic() + wait
    while True:
        result = subprocess.run(
            ["ip", "-j", "-d", "-4", "addr", "show", "dev", name],
            capture_output=True, check=False,
        )
        links = [] if result.returncode else json.loads(result.stdout)
        if links:
            link, = links
            kind = link.get("linkinfo", {}).get("info_kind")
            if not (kind == "wireguard" or (name == "tailscale0" and kind == "tun")):
                raise SystemExit("Choose lo, tailscale0 or a kernel WireGuard interface")
            addresses = [ipaddress.IPv4Address(a["local"]) for a in link["addr_info"]
                         if a["family"] == "inet" and a["scope"] == "global"]
            if len(addresses) > 1 or (addresses and addresses[0].is_unspecified):
                raise SystemExit("Expected one IPv4 address on an active VPN interface")
            if "UP" in link["flags"] and addresses:
                return str(addresses[0])
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SystemExit("VPN interface has no active IPv4 address")
        time.sleep(min(0.5, remaining))


def validate_url(url):
    app = urlsplit(url)
    local = url.startswith("http://127.0.0.1:8765/")
    if (not app.hostname or (app.scheme != "https" and not local)
            or app.username is not None or app.query or app.fragment
            or "\\" in url or any(c.isspace() for c in url)):
        raise ValueError("Use an HTTPS app URL or a loopback lab URL with no credentials, query or fragment")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    try:
        validate_url(os.environ["DOD_URL"])
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    interface = os.environ["DOD_INTERFACE"]
    if interface != "lo" and os.environ["DOD_HOST"].lower().rstrip(".") == "localhost":
        raise SystemExit("Set the VPN DNS name and install its certificate first")
    print(interface_address(interface, wait=30 if args.wait else 0))
