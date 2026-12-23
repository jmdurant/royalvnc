"""Manage the network of exactly one pinned secondary VM on the retained PVE node."""

import argparse
import json
import os
import re
import signal
import socket
import threading
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from pilot import deployment, guest_network
from pilot.guest_network import check, output

PINS = deployment.MANAGER.parent / "networks"
LAB = Path("/root/dod-application-lab")
CLINIC = Path("/run/dod-clinic-guests")


def private(path):
    for target in (path.parent, path):
        info = target.lstat()
        check(
            target.resolve() == target
            and info.st_uid == 0
            and not info.st_mode & 0o077,
            "Untrusted network input",
        )
    check(
        path.is_file()
        and path.stat().st_nlink == 1
        and 0 < path.stat().st_size <= 8192,
        "Expected one small network record",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)


def resolve(site, label, lab):
    check(
        site.assignment == "https"
        and re.fullmatch(deployment.LABEL, label)
        and label != site.desktop,
        "Use a secondary desktop label",
    )
    if lab:
        check(
            not site.additional_desktops,
            "Lab guests require the retained single-VM profile",
        )
        receipt = private(LAB / (label + ".json"))
        check(
            receipt["site"] == site.fingerprint()
            and receipt["row"]["desktop"] == label,
            "Unrelated lab receipt",
        )
        effective = replace(
            site, additional_desktops=(deployment.Application(**receipt["row"]),)
        )
        identity = receipt["uuid"]
    else:
        from broker.assignment import directory

        effective = site
        desks = directory(
            deployment.MANAGER.parent / "assignments", site.assigned("workspace")
        )
        members = site.require_assignments(desks)
        (identity,) = [
            desks[grant].uuid for grant, m in members.items() if m.desktop == label
        ]
    check(
        str(UUID(identity)) == identity and UUID(identity).int, "Invalid clone identity"
    )
    net = guest_network.GuestNetwork(effective, label)
    return net, {
        "site": site.fingerprint(),
        "member": net.member.fingerprint(),
        "label": label,
        "uuid": identity,
        "lab": lab,
    }


def staged(site, label, revision, *, install=False):
    """Resolve one verified inactive application without activating its roster.

    Only local files are required when systemd reconstructs the bridge at boot.
    The operator also checks live access, certificates and power before install.
    """
    import grp

    from access import renewable
    from pilot import activation, employees, manager, roster

    layout = activation.Layout(
        manager.CONFIG, renewable.CONFIG, grp.getgrnam("dod-workspace").gr_gid
    )
    entry, proxy = employees.settings()
    check(entry == site.assigned("workspace"), "Wrong workspace")
    scopes = roster.private(layout.config / "oauth-client-profiles.json")
    before, _ = layout.active(site, scopes, proxy)
    after, _ = activation.reviewed(employees.STAGING, revision, before, proxy)
    net, pin = application_pin(before, after, label, revision)
    if install:
        check(not any(layout.hold.parent.iterdir()), "Maintenance in progress")
        services = activation.Services()
        services.loaded(before)
        services.drained(after)
        after.eligible(employees.reader())
        (desk,) = (d for d in after.desks.values() if d.vmid == net.member.vmid)
        check(
            manager.application_certificate(net.member, desk),
            "Unverified application certificate",
        )
    return net, pin


CLONES = Path("/root/dod-full-clones")


def application_pin(before, after, label, revision):
    from maintenance.identity import asset
    from pilot import manager

    current = before.site.profiles()
    future = after.site.profiles()
    check(
        future[:-1] == current
        and (
            future[-1].application
            or future[-1].clinic_access == deployment.CREDENTIALING
        )
        and future[-1].desktop == label,
        "Expected a single appended application",
    )
    net = guest_network.GuestNetwork(after.site, label, staged=True)
    member = net.member
    (desk,) = (d for d in after.desks.values() if d.vmid == member.vmid)
    member.require_desk(desk)
    installation, _ = manager.application_boot(member, desk, CLONES)
    state = installation["state"]
    key = asset(desk)
    if member.clinic_access:
        binding = after.clinic["bindings"][key]
        check(
            binding["clinic_access"] == deployment.CREDENTIALING
            and binding["client_id"] == member.provider_client
            and binding["google_id"] == after.access["bindings"][key]["google_id"]
            and installation
            == private(CLONES / str(member.vmid) / "credentialing.json"),
            "Unexpected credentialing assignment",
        )
    else:
        check(key not in after.clinic["bindings"], "Unexpected clinical binding")
    check(
        state["revision"] == revision and state["roster"] == after.fingerprint(),
        "Unexpected application boot evidence",
    )
    return net, {
        "site": after.site.fingerprint(),
        "label": label,
        "uuid": desk.uuid,
        "member": member.fingerprint(),
        "lab": False,
    }


def verify_clone(net, pin):
    m = net.member
    vm = str(m.vmid)
    check(
        pin["member"] == m.fingerprint() and pin["label"] == m.desktop,
        "Wrong network profile",
    )
    raw = output("qm", "config", vm)
    fields = deployment.unique([line.split(": ", 1) for line in raw.splitlines()])
    guest_network.verify_network(m, fields)
    identity = deployment.unique(
        [pair.split("=", 1) for pair in fields["smbios1"].split(",")]
    )
    check(
        identity["uuid"] == pin["uuid"]
        and fields["name"] == m.guest
        and "template" not in fields
        and "lock" not in fields
        and "pending" not in fields
        and fields["agent"] == "enabled=1",
        "Expected an unlocked secondary clone",
    )
    if not pin["lab"] and (m.application or m.clinic_access):
        import hashlib

        config = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
        check(
            private(CLONES / vm / "clone.json")
            == {"vmid": m.vmid, "uuid": pin["uuid"], "config": config}
            and output("qm", "config", vm, "--current", "1") == raw,
            "Changed application VM configuration",
        )
    if pin["lab"]:
        check(
            m.application
            and "sshkeys" not in fields
            and re.fullmatch(
                rf"local:{m.template}/base-{m.template}-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G",
                fields["scsi0"],
            ),
            "Expected an isolated linked application clone",
        )
    guest_network.verify_exclusive(m)


def load(vm):
    check(re.fullmatch(r"[1-9][0-9]{2,8}", vm), "Invalid VM number")
    pin = private(PINS / (vm + ".json"))
    check(type(pin["lab"]) is bool, "Invalid network mode")
    site = deployment.load(deployment.MANAGER, owner=0)
    if not pin["lab"] and pin["site"] != site.fingerprint():
        # An inactive pin can resolve only its original, reviewed application.
        # Once assigned, normal roster lookups take over without repinning.
        check(all(m.vmid != int(vm) for m in site.profiles()), "Unexpected live pin")
        revision = private(CLONES / vm / "application.json")["state"]["revision"]
        net, current = staged(site, pin["label"], revision)
    else:
        net, current = resolve(site, pin["label"], pin["lab"])
    check(
        site.node == socket.gethostname()
        and str(net.member.vmid) == vm
        and current == pin,
        "Deployment changed. Review the affected guest before restarting.",
    )
    verify_clone(net, pin)
    return net


def check_services(net):
    """An active transient relay alone cannot survive a manager reboot."""
    vm = net.member.vmid
    check(
        output("systemctl", "is-enabled", f"dod-secondary-relay@{vm}.service")
        == "enabled"
        and all(
            output("systemctl", "is-active", f"dod-secondary-{role}@{vm}.service")
            == "active"
            for role in ("bridge", "relay")
        ),
        "Expected persistent, running secondary network",
    )


def check_link(net, *, stopped=False):
    vm = str(net.member.vmid)
    running = (guest_network.devices() / ("tap" + vm + "i0")).exists()
    if stopped:
        check(
            not running and output("qm", "status", vm) == "status: stopped",
            "Drain the VM first",
        )
    guest_network.check_bridge(*net.args, vm if running else None)


def services(net):
    # No clinical socket, including during a reboot of an unassigned guest.
    if net.staged:
        port = net.member.controller_port
        return [(port, f"127.0.0.1:{port}")]
    return guest_network.listeners(
        net.member, None if net.member.application else CLINIC
    )


def check_listeners(net):
    rows = output("ip", "netns", "exec", net.ns, "ss", "-H", "-lnt").splitlines()
    expected = [f"{net.member.gateway}:{port}" for port, _ in services(net)]
    check(
        sorted(row.split()[3] for row in rows) == sorted(expected),
        "Unexpected secondary listener",
    )


def notify():
    address = os.environ["NOTIFY_SOCKET"]
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(b"READY=1", address)


def serve(net):
    """Keep the bridge independent of relay restarts, including while a VM runs."""
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    check_link(net)
    try:
        net.start_relays(services(net))
        check_listeners(net)
        check(all(p.poll() is None for p in net.proxies), "Relay exited during startup")
        notify()
        while not done.wait(2):
            check(all(p.poll() is None for p in net.proxies), "Relay exited")
            if net.member.clinic_access and not net.staged:
                # A rollback removes this member from the installed site.
                # Stop the old relay. systemd re-resolves the staged pin.
                site = deployment.load(deployment.MANAGER, owner=0)
                check(
                    net.member in site.profiles()[1:], "Credentialing route withdrawn"
                )
    finally:
        net.stop_relays()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "release", "serve", "check"))
    parser.add_argument("vm")
    args = parser.parse_args()
    check(os.geteuid() == 0, "Expected the manager")
    net = load(args.vm)
    if args.action == "create":
        check(
            output("qm", "status", args.vm) == "status: stopped",
            "Expected stopped guest",
        )
        guest_network.create_bridge(*net.args)
    elif args.action == "release":
        check_link(net, stopped=True)
        guest_network.release_bridge(*net.args)
    elif args.action == "serve":
        serve(net)
    else:
        check_services(net)
        check_link(net)
        check_listeners(net)
        print("PASS pinned VM, isolated bridge and exact relay listeners")


if __name__ == "__main__":
    main()
