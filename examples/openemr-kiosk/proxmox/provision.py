#!/usr/bin/env python3
"""Provision one new lab VM. Run on a trusted management machine, never in a guest."""
import argparse
import base64
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time
from urllib.parse import quote, urlencode
from uuid import UUID


class APIError(RuntimeError):
    def __init__(self, method, path, status):
        super().__init__(f"{method} {path} returned HTTP {status}. "
                         "Check Proxmox permissions, task history and VMID availability.")
        self.status = status


class PVE:
    @classmethod
    def from_file(cls, host, ca, token_file):
        info = token_file.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise ValueError("Use a private token file owned by the calling user (mode 0600)")
        return cls(host, ca, token_file.read_text())

    def __init__(self, host, ca, token):
        token = token.strip()
        if not re.fullmatch(r"[^\s!=]+@[^\s!=]+![\w.-]+=[\w-]+", token):
            raise ValueError("Expected USER@REALM!TOKENID=VALUE in the token file")
        self.host = host
        self.context = ssl.create_default_context(cafile=str(ca))
        self.headers = {"Authorization": "PVEAPIToken=" + token,
                        "Content-Type": "application/x-www-form-urlencoded"}

    def request(self, method, path, **values):
        client = http.client.HTTPSConnection(self.host, 8006, context=self.context, timeout=20)
        try:
            client.request(method, "/api2/json" + path, headers=self.headers,
                           body=urlencode(values) if values else None)
            response = client.getresponse()
            data = response.read()
            if response.status != 200:
                raise APIError(method, path, response.status)
            return json.loads(data)["data"]
        finally:
            client.close()

    def submit(self, node, path, **values):
        upid = self.request("POST", path, **values)
        if not isinstance(upid, str) or not upid.startswith(f"UPID:{node}:"):
            raise RuntimeError("Missing Proxmox task ID")
        return upid

    def finished(self, node, upid):
        status = self.request("GET", f"/nodes/{node}/tasks/{quote(upid, safe='')}/status")
        if status.get("status") == "running":
            return False
        if status.get("status") != "stopped" or status.get("exitstatus") != "OK":
            raise RuntimeError("Proxmox task failed. Inspect its log before continuing.")
        return True

    def task(self, node, path, **values):
        upid = self.submit(node, path, **values)
        print("Following", upid, flush=True)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            if self.finished(node, upid):
                return
            time.sleep(2)
        raise TimeoutError("Task may still be running. Inspect it before retrying.")


def validate_template(config):
    if (config.get("template") != 1 or config.get("lock") or config.get("onboot", 0) != 0
            or config.get("ciuser", "debian") != "debian" or config.get("ipconfig0") != "ip=dhcp"
            or "cloudinit" not in config.get("scsi2", "") or "net0" not in config
            or not re.search(r"^(enabled=)?1(,|$)", str(config.get("agent", "")))):
        raise ValueError("Expected an unlocked, agent-enabled Debian template with DHCP, "
                         "SCSI cloud-init and autostart disabled")
    if any(config.get(k) for k in ("sshkeys", "cipassword", "cicustom", "hookscript", "args")):
        raise ValueError("Remove inherited credentials, custom metadata and hooks from the template")
    if config.get("arch") == "aarch64" and config.get("bios") != "ovmf":
        raise ValueError("The Arm64 template needs UEFI")


def admin_key(path):
    content = path.read_text().strip()
    fields = content.split()
    if len(content.splitlines()) != 1 or len(fields) < 2 or fields[0] != "ssh-ed25519":
        raise ValueError("Supply one OpenSSH Ed25519 public key")
    data = base64.b64decode(fields[1], validate=True)
    if len(data) != 51 or not data.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"):
        raise ValueError("Malformed Ed25519 public key")
    return " ".join(fields[:2])


def interfaces(api, vm):
    try:
        return api.request("GET", vm + "/agent/network-get-interfaces")["result"]
    except APIError as error:
        # PVE returns HTTP 500 while the agent starts.
        if error.status != 500:
            raise
        return []


def guest_ip(api, vm, mac):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        state = api.request("GET", vm + "/status/current")
        if state.get("status") != "running":
            raise RuntimeError("Guest is no longer running")
        for interface in interfaces(api, vm):
            if interface.get("hardware-address", "").lower() != mac.lower():
                continue
            for addr in interface.get("ip-addresses", []):
                if addr["ip-address-type"] == "ipv4":
                    ip = ipaddress.IPv4Address(addr["ip-address"])
                    if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
                        return str(ip)
        time.sleep(3)
    raise TimeoutError("No guest IPv4 address reported. Inspect the existing VM.")


def secondary_profile(args):
    path = getattr(args, "site", None)
    label = getattr(args, "desktop", None)
    if path is None and label is None:
        return None
    if not path or not label:
        raise ValueError("Specify --site and --desktop together")
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pilot import deployment, guest_network

    site = deployment.load(path)
    member = guest_network.secondary(site, label)
    if (member.node, member.template, member.vmid) != (args.node, args.template, args.vmid):
        raise ValueError("Unexpected site, template or secondary VM")
    return member


def provision(api, args):
    node, source, new = args.node, args.template, args.vmid
    if not all(100 <= n <= 999999999 for n in (source, new)) or source == new:
        raise ValueError("Use distinct template and destination VMIDs in 100..999999999")
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", s) for s in (node, args.pool)):
        raise ValueError("Invalid node or pool")
    key = admin_key(args.ssh_public_key)
    member = secondary_profile(args)
    base = f"/nodes/{node}/qemu"
    config = api.request("GET", f"{base}/{source}/config")
    validate_template(config)
    if member:
        from pilot import guest_network

        guest_network.verify_devices(config)
        print(f"Private bridge {member.bridge}, guest {member.guest_ip}. The clone will remain stopped.")
    try:
        available = api.request("GET", f"/cluster/nextid?vmid={new}")
    except APIError as error:
        if error.status != 400:
            raise
        raise ValueError(f"Proxmox rejected VMID {new}. Check for an existing guest.") from error
    if str(available) != str(new):
        raise RuntimeError("Destination VMID is unavailable")
    name = f"dod-{new}"
    print(f"{node} / {args.pool}: full clone {source} → {new} ({name}), "
          f"{config.get('arch', 'host')}, {config.get('memory')} MiB", flush=True)
    if not args.apply:
        print("Read-only check complete. Use --apply to provision the guest.")
        return

    api.task(node, f"{base}/{source}/clone", newid=new, name=name, pool=args.pool, full=1)
    vm = f"{base}/{new}"
    clone = api.request("GET", vm + "/config")
    if clone.get("template") or clone.get("name") != name or clone.get("lock"):
        raise RuntimeError("Unexpected clone identity or lock")
    mac = clone["net0"].split(",")[0].split("=")[1]
    if mac.lower() in config["net0"].lower():
        raise RuntimeError("The clone inherited the template MAC address")
    values = {}
    if member:
        values = guest_network.clone_network(member)
        if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
            raise ValueError("Unexpected clone MAC")
        values["net0"] = f"virtio={mac},bridge={member.bridge}"
    api.request("PUT", vm + "/config", digest=clone["digest"], sshkeys=quote(key, safe=""), **values)
    if member:
        # Never boot on the template's network. The manager must independently
        # verify bridge isolation and install its private relay before first boot.
        saved = api.request("GET", vm + "/config")
        guest_network.verify_network(member, saved)
        if (saved.get("name") != name or saved.get("net0") != values["net0"]
                or api.request("GET", vm + "/status/current")["status"] != "stopped"):
            raise RuntimeError("Check secondary VM identity, MAC and power state")
        identity, = [field[5:] for field in saved["smbios1"].split(",") if field.startswith("uuid=")]
        if not UUID(identity).int or clone["smbios1"] != saved["smbios1"]:
            raise RuntimeError("Check clone UUID before enrollment")
        print(f"VM {new} staged and stopped. UUID {UUID(identity)}. Compare with setup-desktops before starting.")
        return
    api.task(node, vm + "/status/start")
    print(f"VM {new} running. Waiting for the guest agent.", flush=True)
    address = guest_ip(api, vm, mac)
    print(f"Guest agent reports {name} at {address}. Check cloud-init before assignment.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Proxmox TLS hostname or IP, port 8006")
    parser.add_argument("--ca", required=True, type=Path)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--node", required=True)
    parser.add_argument("--pool", required=True)
    parser.add_argument("--template", type=int, required=True)
    parser.add_argument("--vmid", type=int, required=True)
    parser.add_argument("--ssh-public-key", type=Path, required=True)
    parser.add_argument("--site", type=Path, help="Reviewed site profile for a secondary VM")
    parser.add_argument("--desktop", help="Additional desktop label in --site")
    parser.add_argument("--apply", action="store_true", help="Create the guest. Secondary VMs stay stopped.")
    args = parser.parse_args()
    try:
        provision(PVE.from_file(args.host, args.ca, args.token_file), args)
    except (RuntimeError, OSError, http.client.HTTPException, ValueError, KeyError) as error:
        sys.exit(f"{error}\nNo rollback performed. Check VM {args.vmid} before retrying.")


if __name__ == "__main__":
    main()
