"""Run the kiosk on a retained secondary application clone with no employee access."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import socket
import sys
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from uuid import UUID

import clinic_guests as lab

from pilot import deployment, guest_network, secondary_network
from pilot.guest_network import check, output

ROOT = Path("/root/dod-application-lab")


def profile(site, row):
    check(
        not site.additional_desktops and site.assignment == "https",
        "Expected the retained primary",
    )
    return replace(site, additional_desktops=(deployment.Application(**row),))


def pinned(member):
    vm = str(member.vmid)
    fields = lab.config(vm)
    guest_network.verify_network(member, fields)
    base = member.template
    check(
        fields["name"] == member.guest
        and "sshkeys" not in fields
        and "template" not in fields
        and re.fullmatch(
            rf"local:{base}/base-{base}-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G",
            fields["scsi0"],
        )
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-cloudinit\.qcow2,media=cdrom(?:,size=\d+M)?",
            fields["scsi2"],
        ),
        "Unexpected linked application clone",
    )
    return str(
        UUID(dict(v.split("=", 1) for v in fields["smbios1"].split(","))["uuid"])
    )


def create(site, args):
    template = str(site.template)
    source = lab.config(template)
    lab.stopped(template)
    guest_network.verify_devices(source)
    check(
        source.get("template") == "1"
        and "sshkeys" not in source
        and str(source.get("onboot", 0)) == "0"
        and source["ipconfig0"] == "ip=dhcp"
        and source["net0"].endswith(",bridge=" + site.bridge),
        "Wrong template",
    )
    vm = output("pvesh", "get", "/cluster/nextid")
    lab.names(vm)
    row = deployment.Application(
        args.desktop, int(vm), args.guest_ip, args.title, args.group
    )
    cfg = profile(site, asdict(row))
    member = guest_network.secondary(cfg, args.desktop)
    check(not (guest_network.devices() / member.bridge).exists(), "Bridge already used")
    print("Allocating one private application clone", vm, flush=True)
    output(
        "qm", "clone", template, vm, "--full", "0", "--name", member.guest, timeout=95
    )
    lab.stopped(vm)
    settings = dict(guest_network.clone_network(member), cores="2", memory="1152")
    output(
        "qm", "set", vm, *(item for k, v in settings.items() for item in ("--" + k, v))
    )
    check(
        lab.config(vm)["net0"].split(",")[0] != source["net0"].split(",")[0],
        "Inherited MAC",
    )
    return {"site": site.fingerprint(), "row": asdict(row), "uuid": pinned(member)}


def guest(vm, code, data=None, timeout=60):
    raw = output(
        "qm",
        "guest",
        "exec",
        vm,
        "--timeout",
        str(timeout),
        *(["--pass-stdin", "1"] if data is not None else []),
        "--",
        "/bin/bash",
        "-ec",
        "set -euo pipefail\n" + code,
        data=data,
        timeout=timeout + 12,
    )
    reply = json.loads(raw)
    if reply.get("exitcode") != 0 or reply.get("out-truncated"):
        # Never include raw guest output, journals or credentials in a failure.
        step = re.search(
            r"(?:guest step |Observation failed at line )(\d+)",
            reply.get("err-data", ""),
        )
        print(
            "Guest command failed",
            reply.get("exitcode"),
            "line",
            step[1] if step else "unknown",
            file=sys.stderr,
        )
        raise RuntimeError("Application guest command failed")
    return reply.get("out-data", "").strip()


CHECK = r"""
[[ $(hostname) == "$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -f /etc/dod-kiosk-ready && $(systemctl is-enabled dod-kiosk || :) == disabled ]]
for f in /etc/dod-kiosk/{asset,launcher,manager} /root/nb/guests.json /etc/netbird/config.json /etc/dod-revoked; do
    [[ ! -e $f && ! -L $f ]]
done
[[ -z $(find /srv/dod-web -name .dod-handoff -print -quit) ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
python3 -IB - "$3" "$4" "$5" "$6" "$7" <<'GUEST'
import json, socket, subprocess, sys
source,gateway,controller,clinic,network=sys.argv[1:]
route,=json.loads(subprocess.check_output(["ip","-j","-4","route","show"]))
assert route["dev"]=="eth0" and route["dst"]==network and route["prefsrc"]==source
assert not subprocess.check_output(["ip","-6","route","show","default"])
for port in (int(clinic), 8006, 8445):
    try:
        socket.create_connection((gateway,port),2).close()
    except ConnectionRefusedError:
        continue
    raise RuntimeError("Unexpected clinic or management listener")
GUEST
cert=$(mktemp)
trap 'rm -f "$cert"' EXIT
cat >"$cert"
openssl s_client -connect "$4:$5" -servername localhost -verify_hostname localhost -CAfile "$cert" -verify_return_error -brief </dev/null 2>&1 | grep -q 'Verification: OK'
echo "PASS pinned controller TLS, no clinic or management listener, no default route"
for tool in chromium selkies socat ip openssl; do command -v "$tool" >/dev/null; done
python3 -m gunicorn --version >/dev/null
"""


def verify_guest(member, identity):
    import shlex

    args = [
        member.guest,
        identity,
        member.guest_ip,
        member.gateway,
        str(member.controller_port),
        str(member.clinic_port),
        str(member.subnet),
    ]
    code = "set -- " + shlex.join(args) + "\n" + CHECK
    print(
        guest(str(member.vmid), code, Path("/root/nb/ca.crt").read_text()), flush=True
    )


@contextmanager
def provider_session(vm):
    if vm is None:
        yield None
        return
    import offline_pair as offline

    offline.verify(vm)
    lab.stopped(vm)
    folder = Path(offline.__file__).parent
    digest = (folder / "web.sha256").read_text()
    # Keep the synthetic identity issuer exclusively in the VM with no NIC.
    for cache in Path("/root").glob("pair-run.*"):
        archive = cache / "web.tgz"
        if (
            cache.resolve() == cache
            and cache.stat().st_uid == 0
            and not cache.stat().st_mode & 0o077
            and archive.is_file()
            and not archive.is_symlink()
            and not archive.stat().st_mode & 0o077
            and archive.stat().st_size <= 80 * 2**20
        ):
            # Older tar extractions preserve the Mac owner's numeric UID.
            # Check the exact bytes we pin in root-only tmpfs before launch.
            data = archive.read_bytes()
            if hashlib.sha256(data).hexdigest() == digest:
                (folder / "web.tgz").write_bytes(data)
                del data
                break
    else:
        raise ValueError("Missing verified provider archive in the retained pair cache")
    output("qm", "start", vm, timeout=75)
    try:
        offline.wait_for_pair([vm])
        offline.run(vm, offline.PREPARE)
        try:
            offline.stage_provider(vm)
            offline.run(vm, offline.START)
            (original,) = offline.measure([vm], "before application", memory=True)

            def unchanged(session):
                check(
                    offline.run(vm, offline.OBSERVE)[:2] == list(original),
                    "OpenEMR session changed",
                )
                check(
                    session["session"] != original[1]
                    and hashlib.sha256(session["token"].encode()).hexdigest()
                    != original[0],
                    "Application shared an OpenEMR session",
                )
                print(
                    "PASS independent application session, original Flutter grant and invocation intact",
                    flush=True,
                )

            yield unchanged
        finally:
            offline.run(vm, offline.CLEANUP)
    finally:
        offline.verify(vm)
        if output("qm", "status", vm) == "status: running":
            output(
                "qm", "shutdown", vm, "--timeout", "95", "--forceStop", "0", timeout=110
            )
        lab.stopped(vm)
        print("PASS stopped and retained offline provider VM", flush=True)


def persistent(net):
    """Never take ownership of the manager's network, even if the relay is down."""
    vm = str(net.member.vmid)
    pin = secondary_network.PINS / (vm + ".json")
    if not pin.exists() and not pin.is_symlink():
        return False
    managed = secondary_network.load(vm)
    check(managed.member == net.member, "Different network profile")
    for role in ("bridge", "relay"):
        check(
            output("systemctl", "is-active", f"dod-secondary-{role}@{vm}.service")
            == "active",
            "Check the manager network service",
        )
    secondary_network.check_listeners(net)
    return True


def verify_link(net, managed, running):
    if not managed:
        net.verify(running=running)
        return
    guest_network.check_bridge(*net.args, str(net.member.vmid) if running else None)
    secondary_network.check_listeners(net)


def run(site, record, session, provider):
    check(site.fingerprint() == record["site"], "Primary profile changed")
    cfg = profile(site, record["row"])
    net = guest_network.GuestNetwork(cfg, record["row"]["desktop"])
    member = net.member
    vm = str(member.vmid)
    lab.stopped(vm)
    check(record["uuid"] == pinned(member), "Different application guest")
    print("Checked dedicated clone", vm, "and", member.bridge, flush=True)
    managed = persistent(net)
    if managed:
        verify_link(net, True, False)
        print("Using persistent manager network", flush=True)
    else:
        net.open()
    try:
        output("qm", "start", vm, timeout=75)
        verify_link(net, managed, True)
        lab.await_boot(vm)
        verify_link(net, managed, True)
        verify_guest(member, record["uuid"])
        if session:
            import secondary_session

            secondary_session.launch(net, ROOT, record["uuid"], guest, provider)
            verify_link(net, managed, True)
    finally:
        if output("qm", "status", vm) == "status: running":
            check(record["uuid"] == pinned(member), "Wrong guest on cleanup")
            output(
                "qm", "shutdown", vm, "--timeout", "95", "--forceStop", "0", timeout=110
            )
        lab.stopped(vm)
        if managed:
            check(persistent(net), "Missing manager network")
            verify_link(net, True, False)
            print(
                "PASS stopped application clone with persistent bridge and listeners",
                flush=True,
            )
        else:
            net.close()
            print(
                "PASS retained stopped application clone, removed private bridge and listeners",
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "check", "session"))
    parser.add_argument("desktop")
    parser.add_argument("--guest-ip")
    parser.add_argument("--title")
    parser.add_argument("--group")
    parser.add_argument("--provider")
    args = parser.parse_args()
    site = deployment.load(deployment.MANAGER, owner=0)
    check(os.geteuid() == 0 and socket.gethostname() == site.node, "Wrong manager")
    check(
        re.fullmatch(deployment.LABEL, args.desktop) and args.desktop != site.desktop,
        "Use a new label",
    )
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    check(
        ROOT.resolve() == ROOT
        and ROOT.stat().st_uid == 0
        and ROOT.stat().st_mode & 0o077 == 0,
        "Untrusted lab state",
    )
    receipt = ROOT / (args.desktop + ".json")
    lab.idle_manager()
    available = int(
        Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]
    )
    check(
        available > (3050000 if args.provider else 2300000)
        and os.statvfs("/var/lib/vz").f_bavail * os.statvfs("/var/lib/vz").f_frsize
        > 6 * 2**30,
        "Insufficient space or memory",
    )
    check(
        args.provider is None or args.action == "session",
        "Only use a provider with a session",
    )
    if args.action == "create":
        check(
            not receipt.exists() and not receipt.is_symlink(),
            "Use check to reuse the recorded VM",
        )
        record = create(site, args)
        with receipt.open("x") as file:
            json.dump(record, file)
    else:
        check(
            not any((args.title, args.group, args.guest_ip)),
            "Use the saved clone identity",
        )
    check(
        receipt.is_file()
        and not receipt.is_symlink()
        and receipt.stat().st_uid == 0
        and not receipt.stat().st_mode & 0o077,
        "Untrusted clone identity",
    )
    record = json.loads(receipt.read_bytes(), object_pairs_hook=deployment.unique)
    check(args.desktop == record["row"]["desktop"], "Wrong saved application")
    with provider_session(args.provider) as provider:
        run(site, record, args.action == "session", provider)


if __name__ == "__main__":
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
