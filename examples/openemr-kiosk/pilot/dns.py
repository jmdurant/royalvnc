import ipaddress
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from deployment import ROLES, load

cfg = load(Path(__file__).with_name("deployment.json"))
ip = subprocess.check_output(["tailscale", "ip", "-4"], text=True).strip()
if ipaddress.ip_address(ip) not in ipaddress.ip_network("100.64.0.0/10"):
    raise SystemExit("Bad private IP")
key = Path(os.environ["DOD_DNS_FILE"])
if key.is_symlink() or key.stat().st_mode & 0o077 or key.stat().st_uid != os.getuid():
    raise SystemExit("Expected private DNS credential")


def cf(path, payload=None):
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/" + path,
        data=json.dumps(payload).encode() if payload else None,
        headers={
            "Authorization": "Bearer " + key.read_text().strip(),
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit("Cloudflare HTTP " + str(e.code))
    if not data.get("success"):
        raise SystemExit("Cloudflare request failed")
    return data["result"]


(zone,) = cf("zones?name=" + cfg.zone)
if zone["name"] != cfg.zone or zone["status"] != "active":
    raise SystemExit("Expected active zone")
path = "zones/" + zone["id"] + "/dns_records"
names = [cfg.host(role) for role in ROLES]


def check(name):
    rows = cf(path + "?" + urllib.parse.urlencode({"name": name}))
    if not rows:
        return False
    if len(rows) != 1 or any(
        rows[0].get(k) != v
        for k, v in {"name": name, "type": "A", "content": ip, "proxied": False}.items()
    ):
        raise SystemExit("Refusing to modify existing record: " + name)
    return True


missing = [n for n in names if not check(n)]
for n in missing:
    if os.environ.get("DOD_CREATE_DNS") == "yes" and not check(n):
        cf(
            path,
            {
                "name": n,
                "type": "A",
                "content": ip,
                "proxied": False,
                "ttl": 120,
                "comment": "Private DesktopOnDemand demo via VPN",
            },
        )
verified = {n: check(n) for n in names}
for n, present in verified.items():
    print(n, "verified" if present else "missing")
if not all(verified.values()):
    raise SystemExit(1)
