"""Proxmox identity, task tracking and guest-agent readiness."""

import hashlib
import os
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from broker.assignment import Assignment

from .provision import APIError, PVE, interfaces


def vm_path(node, vmid):
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", node)
        or type(vmid) is not int
        or not 100 <= vmid <= 999999999
    ):
        raise ValueError("Invalid Proxmox node or VMID")
    return f"/nodes/{node}/qemu/{vmid}"


def clone_uuid(api, node, vmid):
    config = api.request("GET", vm_path(node, vmid) + "/config")
    if config.get("template") or config.get("lock") or config.get("name") != f"dod-{vmid}":
        raise ValueError("Expected an unlocked dedicated clone")
    fields = dict(pair.split("=", 1) for pair in config["smbios1"].split(","))
    return str(UUID(fields["uuid"]))


def tunnel_ip(api, path):
    for link in interfaces(api, path):
        if link["name"] == "wt0":
            addresses = [
                a["ip-address"]
                for a in link.get("ip-addresses", [])
                if a["ip-address-type"] == "ipv4"
            ]
            if addresses:
                (ip,) = addresses
                return ip
    return None


@dataclass(frozen=True)
class ProxmoxDesktop(Assignment):
    node: str
    vmid: int
    uuid: str
    provider = "proxmox"

    @property
    def identifiers(self):
        return (self.vmid, self.uuid)

    @property
    def path(self):
        return vm_path(self.node, self.vmid)

    def __post_init__(self):
        super().__post_init__()
        vm_path(self.node, self.vmid)
        if str(UUID(self.uuid)) != self.uuid or UUID(self.uuid).int == 0:
            raise ValueError("Invalid clone UUID")

    def verify_local(self):
        if (
            socket.gethostname() != f"dod-{self.vmid}"
            or Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower() != self.uuid
        ):
            raise ValueError("Run on the matching assigned clone")


@dataclass(frozen=True)
class ApplicationDesktop(ProxmoxDesktop):
    """An explicitly named application. Its type is part of the asset digest."""

    application: str
    owner: str

    @staticmethod
    def binding(host, uid):
        if not isinstance(uid, str) or not re.fullmatch("[0-9]{1,40}", uid):
            raise ValueError("Expected the Google subject for this application")
        return hashlib.sha256(f"{host}:{uid}".encode()).hexdigest()

    def matches(self, uid):
        return bool(uid) and self.owner == self.binding(self.host, uid)

    def __post_init__(self):
        super().__post_init__()
        if (
            not isinstance(self.owner, str)
            or not re.fullmatch("[a-f0-9]{64}", self.owner)
            or not isinstance(self.application,str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 &._-]{0,47}", self.application)
            or self.application.strip()!=self.application
            or self.application.casefold()=="openemr"
        ):
            raise ValueError("Expected a distinct application name")


def bind(args):
    api = PVE.from_file(args.host, args.ca, args.token_file)
    uid = clone_uuid(api, args.node, args.vmid)
    peer = tunnel_ip(api, vm_path(args.node, args.vmid))
    if not peer:
        raise ValueError("Enroll this running clone in NetBird before binding")
    return ProxmoxDesktop(
        args.email, args.desktop_host, peer, args.proxy, args.node, args.vmid, uid
    )


class Proxmox:
    def __init__(self, api):
        self.api = api
        self.starts = {}

    @classmethod
    def configured(cls):
        credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
        return cls(
            PVE(
                os.environ["DOD_PVE_HOST"],
                Path(os.environ["DOD_PVE_CA"]),
                (credentials / "wake.token").read_text(),
            )
        )

    def completed(self, desk, task):
        try:
            return self.api.finished(desk.node, task)
        except APIError:
            # A failed status request says nothing about the start job.
            raise
        except RuntimeError:
            # PVE reported a terminal task failure. A later explicit wake
            # may retry after another identity and capacity check.
            self.starts.pop(desk.vmid, None)
            raise

    def ready(self, desk, wake):
        if clone_uuid(self.api, desk.node, desk.vmid) != desk.uuid:
            raise RuntimeError("Clone identity changed")
        task = self.starts.get(desk.vmid)
        if task:
            if not self.completed(desk, task):
                return False
            del self.starts[desk.vmid]
        state = self.api.request("GET", desk.path + "/status/current")
        if state["status"] == "stopped":
            if task:
                raise RuntimeError("Guest stopped during startup")
            if wake:
                self.starts[desk.vmid] = self.api.submit(desk.node, desk.path + "/status/start")
            return False
        if state["status"] != "running":
            raise RuntimeError("Unexpected VM state")
        peer = tunnel_ip(self.api, desk.path)
        if peer and peer != desk.peer:
            raise RuntimeError("Desktop NetBird address changed")
        return bool(peer)
