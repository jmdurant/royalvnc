"""Manager side of the temporary network for unassigned secondary desktops."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from ipaddress import IPv4Address
from pathlib import Path
from uuid import UUID

from broker.assignment import VPN, directory
from maintenance.identity import asset
from pilot import deployment, employees, guest_network, roster, secondary_network
from pilot.guest_network import check, output
from proxmox import prewarm
from proxmox.desktop import clone_uuid, vm_path
from proxmox.provision import interfaces

INPUTS = Path("/root/dod-roster-inputs")


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def additions(current, proposed):
    before = current.profiles()
    after = proposed.profiles()
    check(
        current.assignment == "https"
        and not current.application
        and after[: len(before)] == before
        and len(after) > len(before),
        "Append new desktops to the installed HTTPS site",
    )
    return after[len(before) :]


def proxy_address():
    """The configured frontend peer is distinct from a rotating embedded proxy."""
    (link,) = json.loads(
        output("ip", "-n", "frontend", "-j", "-4", "addr", "show", "dev", "wt0")
    )
    (address,) = [row["local"] for row in link["addr_info"] if row["family"] == "inet"]
    check(
        link["ifname"] == "wt0"
        and IPv4Address(address) in VPN
        and address == employees.settings()[1],
        "Check the retained frontend peer",
    )
    return address


def unused(member):
    vm = str(member.vmid)
    pin = secondary_network.PINS / (vm + ".json")
    check(not pin.exists() and not pin.is_symlink(), "Existing network pin")
    for role in ("relay", "bridge"):
        name = f"dod-secondary-{role}@{vm}.service"
        check(
            output("systemctl", "show", name, "-p", "ActiveState", "--value")
            == "inactive",
            "Existing secondary network",
        )


def verify_full_clone(member, fields):
    vm = str(member.vmid)
    guest_network.verify_network(member, fields)
    # The dedicated Arm64 pilot uses full local disks. Never adopt a linked
    # lab overlay or a shared filesystem from an already commissioned VM.
    check(
        fields["name"] == member.guest
        and fields["agent"] == "enabled=1"
        and fields["arch"] == "aarch64"
        and fields["bios"] == "ovmf"
        and fields.get("serial0") == "socket"
        and fields.get("vga") == "serial0"
        and not any(
            re.fullmatch(r"serial[1-9]\d*|parallel\d+|ivshmem|audio\d+", k)
            for k in fields
        )
        and fields["boot"] == "order=scsi0"
        and str(fields["ciupgrade"]) == "0"
        and not {"template", "lock", "pending"}.intersection(fields)
        and {
            key
            for key in fields
            if re.fullmatch(r"(?:scsi|ide|sata|virtio|unused|efidisk|tpmstate)\d+", key)
        }
        == {"scsi0", "scsi2", "efidisk0"}
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G", fields["scsi0"]
        )
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-disk-\d+\.qcow2,efitype=4m,pre-enrolled-keys=0,size=\d+M",
            fields["efidisk0"],
        )
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-cloudinit\.qcow2,media=cdrom(?:,size=\d+M)?",
            fields["scsi2"],
        ),
        "Expected a new full Arm64 clone on local storage",
    )
    raw = deployment.unique([v.split("=", 1) for v in fields["smbios1"].split(",")])[
        "uuid"
    ]
    check(str(UUID(raw)) == raw and UUID(raw).int, "Invalid VM identity")
    return raw


def approved_config(member, api, inventory=Path("/etc/pve/nodes")):
    """Compare a flat node config with both views from the existing PVE daemon."""
    path = vm_path(member.node, member.vmid) + "/config"
    raw = (inventory / member.node / "qemu-server" / f"{member.vmid}.conf").read_text()
    lines = raw.splitlines()
    check(
        lines
        and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*: .+", line) for line in lines),
        "Unexpected guest configuration section",
    )
    fields = deployment.unique([line.split(": ", 1) for line in lines])
    saved = api.request("GET", path)
    current = api.request("GET", path + "?current=1")
    check(
        saved == current
        and fields == {k: str(v) for k, v in current.items() if k != "digest"},
        "Pending guest configuration",
    )
    return fields


def inspect_clone(member, *, api=None):
    unused(member)
    return clone_record(member, api=api)


def clone_record(member, *, api=None):
    """Inspect VM identity independently of relay state, including during shutdown."""
    vm = str(member.vmid)

    def config(*extra):
        return deployment.unique(
            [
                line.split(": ", 1)
                for line in output("qm", "config", vm, *extra).splitlines()
            ]
        )

    if api is None:
        # Staging before the wake ACL is installed still needs local qm.
        fields = config()
        check(fields == config("--current", "1"), "Pending guest configuration")
    else:
        fields = approved_config(member, api)
    identity = verify_full_clone(member, fields)
    guest_network.verify_exclusive(member)
    return {"vmid": member.vmid, "uuid": identity, "config": digest(fields)}


def bindings(current):
    check(
        deployment.load(deployment.MANAGER, owner=0) == current
        and current.node == socket.gethostname(),
        "Unexpected active site",
    )
    report = employees.audit(current.fingerprint())
    check(not report.get("roster_pending"), "Finish the active roster change")
    desks = directory(employees.CONFIG / "assignments", current.assigned("workspace"))
    current.require_assignments(desks)
    return tuple(desks.values())


class CapacityDeferred(ValueError):
    """An idle check can briefly overlap a memory-intensive Proxmox command."""


@contextmanager
def reviewed_site(current, proposed, *, managed=False):
    for attempt in range(4):
        with employee_lock():
            try:
                approved = review(current, proposed, managed=managed)
            except CapacityDeferred:
                if attempt == 3:
                    raise
            else:
                yield approved
                return
        # Never hold the employee lock across a wait. Recheck every binding,
        # power state, permission and resource limit on the next attempt.
        time.sleep(2)


def review(current, proposed, *, require_capacity=True, managed=False):
    members = additions(current, proposed)
    if managed:
        (member,) = members
        managed_network(proposed, member, running=False)
    desks = bindings(current)
    frontend = proxy_address()
    check(all(d.proxy == frontend for d in desks), "Check site proxy assignments")
    api = employees.provider().api
    inspect = clone_record if managed else inspect_clone
    rows = [inspect(m, api=api) for m in members]
    check(
        len({d.uuid for d in desks} | {r["uuid"] for r in rows})
        == len(desks) + len(rows),
        "Duplicate VM identity",
    )
    states = {}
    for m, row in zip(members, rows, strict=True):
        check(clone_uuid(api, m.node, m.vmid) == row["uuid"], "Different API identity")
        state = api.request("GET", vm_path(m.node, m.vmid) + "/status/current")
        check(state["status"] == "stopped", "Drain the new VM first")
        states[m.vmid] = state
        path = f"/vms/{m.vmid}"
        rights = api.request("GET", "/access/permissions?path=" + path)[path]
        check(
            employees.wake_permissions(rights),
            "Review VM-scoped wake permissions",
        )
    for d in desks:
        states[d.vmid] = api.request("GET", d.path + "/status/current")
    if require_capacity:
        starts, blocked, _ = prewarm.capacity(
            states, [m.vmid for m in members], prewarm.limits(), *prewarm.resources()
        )
        if blocked or len(starts) != len(members):
            raise CapacityDeferred("Insufficient startup capacity")
    return {
        "site": current.fingerprint(),
        "assignments": sorted(map(asset, desks)),
        "profile": proposed.fingerprint(),
        "frontend": frontend,
        "guests": rows,
    }


def controller_only(net, *, running):
    m = net.member
    guest_network.check_bridge(*net.args, str(m.vmid) if running else None)
    rows = output("ip", "netns", "exec", net.ns, "ss", "-H", "-lnt").splitlines()
    check(
        [r.split()[3] for r in rows] == [f"{m.gateway}:{m.controller_port}"]
        and len(net.proxies) == 1
        and net.proxies[0].poll() is None,
        "Expected only the controller relay during enrollment",
    )


def managed_network(proposed, member, *, running):
    """Borrow only the enabled systemd network of the reviewed application."""
    vm = str(member.vmid)
    check(
        (member.application or member.clinic_access == deployment.CREDENTIALING)
        and member in proposed.profiles()[1:],
        "Expected an application or credentialing guest",
    )
    # Use the existing PVE daemon and node file, as in the enrollment review.
    # Spawning qm twice here temporarily consumes the manager's startup reserve.
    active = deployment.load(deployment.MANAGER, owner=0)
    folder = secondary_network.CLONES / vm
    revision = secondary_network.private(folder / "application.json")["state"][
        "revision"
    ]
    net, expected = secondary_network.staged(active, member.desktop, revision)
    pin = secondary_network.private(secondary_network.PINS / (vm + ".json"))
    check(
        active.node == socket.gethostname()
        and net.member == member
        and net.staged
        and pin == expected
        and clone_record(member, api=employees.provider().api)
        == secondary_network.private(folder / "clone.json")
        and pin["lab"] is False
        and pin["site"] == proposed.fingerprint(),
        "Unexpected managed network",
    )
    secondary_network.check_services(net)
    guest_network.check_bridge(*net.args, vm if running else None)
    secondary_network.check_listeners(net)


def power(vm):
    return output("qm", "status", vm)


@contextmanager
def setup_network(
    net, approved, *, inspect=inspect_clone, local_port=None, managed_site=None
):
    member = net.member
    vm = str(member.vmid)

    def unchanged():
        check(inspect(member) == approved, "Reviewed clone changed")

    unchanged()
    check(power(vm) == "status: stopped", "Expected stopped VM")

    def verify(running):
        if managed_site is None:
            controller_only(net, running=running)
        else:
            managed_network(managed_site, member, running=running)

    if managed_site is None:
        guest_network.create_bridge(*net.args)
    else:
        check(local_port is None and not net.proxies, "Do not alter a managed network")
    started = False
    try:
        if managed_site is None:
            # Clinical guests also receive only the controller during setup.
            port = member.controller_port
            target = port if local_port is None else local_port
            check(
                type(target) is int and 1024 <= target <= 65535,
                "Invalid controller relay port",
            )
            net.start_relays([(port, f"127.0.0.1:{target}")])
        verify(False)
        unchanged()
        check(power(vm) == "status: stopped", "VM started outside setup")
        # A disconnect during a successful start must still trigger shutdown.
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP, signal.SIGTERM})
        try:
            output("qm", "start", vm, timeout=95)
            started = True
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        verify(True)
        yield
    finally:
        # Never force-stop a guest, kill an unknown clone or detach a live tap.
        try:
            if started and power(vm) == "status: running":
                unchanged()
                output(
                    "qm",
                    "shutdown",
                    vm,
                    "--timeout",
                    "95",
                    "--forceStop",
                    "0",
                    timeout=110,
                )
        finally:
            if managed_site is None:
                net.stop_relays()
        check(
            power(vm) == "status: stopped", "Verify shutdown and bridge before retrying"
        )
        if managed_site is None:
            guest_network.release_bridge(*net.args)
        else:
            verify(False)


def checked_site(current, proposed, approval):
    desks = bindings(current)
    frontend = proxy_address()
    check(
        approval["site"] == current.fingerprint()
        and approval["assignments"] == sorted(map(asset, desks))
        and approval["profile"] == proposed.fingerprint()
        and approval["frontend"] == frontend
        and all(d.proxy == frontend for d in desks),
        "Deployment or frontend changed",
    )
    return desks, frontend


def peer_address(api, member):
    links = interfaces(api, vm_path(member.node, member.vmid))
    (link,) = [row for row in links if row["name"] == "wt0"]
    (peer,) = [
        addr["ip-address"]
        for addr in link["ip-addresses"]
        if addr["ip-address-type"] == "ipv4"
    ]
    return peer


def capture(current, proposed, approval, networks, *, managed=False):
    inspect = clone_record if managed else inspect_clone
    desks, frontend = checked_site(current, proposed, approval)
    used = {frontend, *(d.peer for d in desks)}
    api = employees.provider().api
    rows = {}
    for m, net, pin in zip(
        additions(current, proposed), networks, approval["guests"], strict=True
    ):
        check(
            m == net.member
            and inspect(m) == pin
            and power(str(m.vmid)) == "status: running"
            and clone_uuid(api, m.node, m.vmid) == pin["uuid"],
            "Different running VM",
        )
        if managed:
            managed_network(proposed, m, running=True)
        else:
            controller_only(net, running=True)
        peer = peer_address(api, m)
        check(
            isinstance(peer, str) and IPv4Address(peer) in VPN and peer not in used,
            "Verify each new guest has its own enrolled peer",
        )
        used.add(peer)
        rows[m.desktop] = {"uuid": pin["uuid"], "peer": peer, "proxy": frontend}
        if not m.application:
            rows[m.desktop]["registration"] = "prepare"
    return {"profile": proposed.fingerprint(), "desktops": rows}


def publish(data):
    INPUTS.mkdir(mode=0o700, exist_ok=True)
    roster.check_file(INPUTS, folder=True)
    target = INPUTS / ("setup-" + digest(data)[:32] + ".json")
    with tempfile.TemporaryDirectory(dir=INPUTS) as temp:
        staged = Path(temp) / "ready"
        roster.save(staged, data)
        try:
            os.link(staged, target)
        except FileExistsError:
            pass
    check(roster.private(target) == data, "Enrollment file differs")
    return target.name


# Check the same guest and private bridge before and after the VPN comes up.
UNASSIGNED = r"""
set -euo pipefail
[[ $(hostname) == "$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -f /etc/dod-kiosk-ready && $(cloud-init status) == "status: done" ]]
[[ $(systemctl is-enabled dod-kiosk || :) == disabled ]]
for f in /etc/dod-kiosk/{asset,launcher,manager} /etc/dod-revoked; do [[ ! -e $f && ! -L $f ]]; done
for service in dod-kiosk dod-launch dod-guest-clinic; do
    ! systemctl is-active --quiet "$service" || exit 1
done
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
python3 -IB - "$3" "$4" "$5" "$6" "$7" <<'CHECK'
import json, socket, subprocess, sys
source,gateway,controller,clinic,network=sys.argv[1:]
route,=json.loads(subprocess.check_output(["ip","-j","-4","route","show","dev","eth0"]))
assert route["dst"]==network and route["prefsrc"]==source
for port in (int(clinic),8006,8445):
    try:
        socket.create_connection((gateway,port),2).close()
    except ConnectionRefusedError:
        continue
    raise RuntimeError("Unexpected listener")
CHECK
"""

# Expose a temporary localhost controller for a one-off NetBird enrollment.
# The listener is transient and unprivileged. A reboot removes it.
PROBE = (
    UNASSIGNED
    + r"""
cert=$(mktemp)
trap 'rm -f "$cert"' EXIT
cat >"$cert"
controller_port=$5
verify() {
    timeout 10 openssl s_client -connect "$1:$controller_port" -servername localhost -verify_hostname localhost -CAfile "$cert" -verify_return_error -brief </dev/null 2>&1 | grep 'Verification: OK' >/dev/null
}
verify "$4"
[[ -z $(ss -H -lnt "sport = :$5") ]]
systemd-run --quiet --collect --unit=dod-enroll-controller --uid=nobody --gid=nogroup --property=NoNewPrivileges=yes \
    /usr/bin/socat "TCP4-LISTEN:$5,bind=127.0.0.1,reuseaddr,fork" "TCP4:$4:$5"
for i in {1..15}; do
    if verify 127.0.0.1; then echo ready; exit 0; fi
    sleep 1
done
exit 1
"""
)


APPLICATION_ONLINE = (
    UNASSIGNED
    + r"""
systemctl is-active --quiet dod-enroll-controller
systemctl is-active --quiet dod-enroll-peer
[[ ! -e /run/dod-enroll/once && ! -L /run/dod-enroll/once ]]
[[ ! -e /etc/systemd/system/dod-guest-clinic.service && ! -L /etc/systemd/system/dod-guest-clinic.service ]]
[[ $(systemctl show dod-guest-clinic -p LoadState --value) == not-found ]]
[[ -d /srv/dod-web && ! -L /srv/dod-web ]]
handoff=$(find /srv/dod-web -name .dod-handoff -print -quit)
[[ -z $handoff ]]
listeners=$(ss -Hlt "sport = :$6 or sport = :8443 or sport = :8765 or sport = :8766")
[[ -z $listeners ]]
peer=$(ip -4 -o addr show dev wt0 | awk '{split($4,addr,"/");print addr[1]}')
[[ $peer == "$8" ]]
echo isolated
"""
)


def verify_application(member, identity, address):
    from pilot import enroll_guest

    check(
        (member.application or member.clinic_access == deployment.CREDENTIALING)
        and IPv4Address(address) in VPN,
        "Expected unassigned application peer",
    )
    result = enroll_guest.guest(
        member,
        identity,
        APPLICATION_ONLINE,
        member.guest_ip,
        member.gateway,
        str(member.controller_port),
        str(member.clinic_port),
        str(member.subnet),
        address,
        reconnect=True,
    )
    check(result == "isolated", "Check online application isolation")


def wait_ready(member):
    vm = str(member.vmid)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        reply = subprocess.run(
            [
                "qm",
                "guest",
                "exec",
                vm,
                "--timeout",
                "8",
                "--",
                "/bin/bash",
                "-ec",
                "test -f /etc/dod-kiosk-ready && cloud-init status | grep -qx 'status: done'",
            ],
            capture_output=True,
            timeout=19,
            check=False,
        )
        if not reply.returncode and json.loads(reply.stdout).get("exitcode") == 0:
            break
        check(power(vm) == "status: running", "Setup VM stopped")
        time.sleep(3)
    else:
        raise RuntimeError("Guest did not finish initialization")


def probe(member, identity, *, certificate=None):
    wait_ready(member)
    vm = str(member.vmid)
    result = json.loads(
        output(
            "qm",
            "guest",
            "exec",
            vm,
            "--pass-stdin",
            "1",
            "--timeout",
            "60",
            "--",
            "/bin/bash",
            "-ec",
            PROBE,
            "enrollment",
            member.guest,
            identity,
            member.guest_ip,
            member.gateway,
            str(member.controller_port),
            str(member.clinic_port),
            str(member.subnet),
            data=Path("/root/nb/ca.crt").read_text()
            if certificate is None
            else certificate,
            timeout=75,
        )
    )
    check(
        result.get("exitcode") == 0
        and result.get("exited") == 1
        and result.get("out-truncated") == 0
        and result.get("out-data", "").strip() == "ready",
        "Check guest initialization, assignment markers and controller TLS",
    )


def respond(**message):
    print(json.dumps(message), flush=True)


@contextmanager
def employee_lock():
    with open("/run/dod-install-employees.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def retained(proposed, members, approved, name, peers):
    check(
        isinstance(name, str)
        and re.fullmatch(r"setup-[0-9a-f]{32}\.json", name)
        and isinstance(peers, str)
        and re.fullmatch(r"[a-f0-9]{64}", peers),
        "Check previous enrollment",
    )
    roster.check_file(INPUTS, folder=True)
    data = roster.private(INPUTS / name)
    check(
        name == "setup-" + digest(data)[:32] + ".json"
        and data.keys() == {"profile", "desktops"}
        and data["profile"] == proposed.fingerprint()
        and set(data["desktops"]) == {m.desktop for m in members},
        "Inventory changed",
    )
    for m, pin in zip(members, approved["guests"], strict=True):
        row = data["desktops"][m.desktop]
        fields = {"uuid", "peer", "proxy"}
        if not m.application:
            fields.add("registration")
            check(row.get("registration") == "prepare", "Unexpected registration")
        check(set(row) == fields, "Unexpected inventory fields")
        check(
            row["uuid"] == pin["uuid"]
            and row["proxy"] == approved["frontend"]
            and IPv4Address(row["peer"]) in VPN,
            "Unexpected saved assignment",
        )
    return data


def enroll(current, proposed, reviewed, networks, stream):
    from pilot import enroll_guest

    def receive():
        line = stream.readline(1024)
        check(line.endswith("\n"), "Controller enrollment stopped")
        return json.loads(line, object_pairs_hook=deployment.unique)

    binary = enroll_guest.client()
    certificate = Path("/root/nb/ca.crt").read_bytes()
    check(
        hashlib.sha256(binary).hexdigest() == reviewed["client"]
        and hashlib.sha256(certificate).hexdigest() == reviewed["pin"],
        "Enrollment inputs changed",
    )
    pairs = list(zip(networks, reviewed["guests"], strict=True))
    previous = reviewed.get("retained")
    for net, pin in pairs:
        m = net.member
        check(inspect_clone(m) == pin, "Reviewed clone changed")
        controller_only(net, running=True)
        if previous is None:
            enroll_guest.prepare(m, pin["uuid"], certificate, binary, retain=True)

    addresses = {}
    for net, pin in pairs:
        m = net.member
        with employee_lock():
            checked_site(current, proposed, reviewed)
            check(inspect_clone(m) == pin, "Reviewed clone changed")
            controller_only(net, running=True)
        respond(ready=m.vmid, pin=reviewed["pin"])
        reply = receive()
        if previous is not None:
            check(reply == {"resume": m.vmid}, "Unexpected enrollment request")
            address = enroll_guest.reconnect(
                m, pin["uuid"], certificate, reviewed["client"]
            )
            check(address == previous["desktops"][m.desktop]["peer"], "Tunnel changed")
        else:
            check(set(reply) == {"vmid", "key"} and reply["vmid"] == m.vmid, "Wrong VM")
            address = enroll_guest.start(m, pin["uuid"], reply["key"], retain=True)
        del reply
        check(address not in addresses.values(), "Repeated address")
        addresses[m.desktop] = address
        respond(vmid=m.vmid, address=address)
        check(receive() == {"verified": m.vmid}, "Unconfirmed guest")
    respond(verify=True)
    check(receive() == {"confirmed": len(pairs)}, "Unexpected inventory")
    for net, pin in pairs:
        member = net.member
        if member.application:
            controller_only(net, running=True)
            verify_application(member, pin["uuid"], addresses[member.desktop])
    return addresses


def session(current, proposed, reviewed, reserve, stream):
    members = additions(current, proposed)
    nets = [guest_network.GuestNetwork(proposed, m.desktop) for m in members]
    with ExitStack() as stack:
        for net, pin in zip(nets, reviewed["guests"], strict=True):
            # Do not hold up employee changes during guest initialization,
            # enrollment or operator review. Lock only through the start.
            with employee_lock():
                checked_site(current, proposed, reviewed)
                check(
                    shutil.disk_usage("/var/lib/vz").free // 2**20 > reserve,
                    "Check manager storage",
                )
                stack.enter_context(setup_network(net, pin))
            probe(net.member, pin["uuid"])
            controller_only(net, running=True)
            respond(ready=net.member.vmid)
        respond(action="enroll")
        command = stream.readline(32)
        expected = None
        if "pin" in reviewed:
            check(command == "enroll\n", "Automatic enrollment expected")
            expected = enroll(current, proposed, reviewed, nets, stream)
            command = stream.readline(32)
        if not command or command == "stop\n":
            return
        check(command == "read\n", "Unknown enrollment action")
        with employee_lock():
            data = capture(current, proposed, reviewed, nets)
            check(
                capture(current, proposed, reviewed, nets) == data, "Inventory changed"
            )
            if expected is not None:
                check(
                    {k: v["peer"] for k, v in data["desktops"].items()} == expected,
                    "Unconfirmed tunnel addresses",
                )
            if "retained" in reviewed:
                check(data == reviewed["retained"], "Inventory changed")
            name = publish(data)
        respond(inventory=name, count=len(nets))
        check(stream.readline(32) in ("", "stop\n"), "End setup after staging")


def interrupted(*_):
    raise InterruptedError("Enrollment interrupted")


def main():
    os.umask(0o077)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupted)
    check(os.geteuid() == 0, "Run on the manager")
    request = json.loads(sys.stdin.readline(20000), object_pairs_hook=deployment.unique)
    current = deployment.load(deployment.MANAGER, owner=0)
    check(request["current"] == current.fingerprint(), "Check installed profile")
    proposed = deployment.parse(request["candidate"])
    reserve = request["reserve"]
    check(type(reserve) is int and reserve > 0, "Check space reserve")
    with open("/run/dod-clinic-guests.lock", "a") as outer:
        fcntl.flock(outer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with reviewed_site(current, proposed) as approved:
            if request.get("automatic") is True:
                from pilot import enroll_guest

                approved["owner_login"] = request.get("owner_login") is True
                if request.get("reconnect") is not None:
                    approved["retained"] = retained(
                        proposed,
                        additions(current, proposed),
                        approved,
                        request["reconnect"],
                        request.get("peers"),
                    )
                    approved["peers"] = request["peers"]
                approved["pin"] = hashlib.sha256(
                    Path("/root/nb/ca.crt").read_bytes()
                ).hexdigest()
                approved["client"] = hashlib.sha256(enroll_guest.client()).hexdigest()
                check(
                    request.get("pin") == approved["pin"],
                    "Different controller certificate",
                )
            if request["review"] is None:
                respond(
                    review=digest(approved),
                    client=approved.get("client"),
                    guests=[
                        {"vmid": r["vmid"], "uuid": r["uuid"]}
                        for r in approved["guests"]
                    ],
                )
                return
            check(request["review"] == digest(approved), "New review required")
        # Roster staging needs the employee lock. Activation independently
        # requires all proposed guests stopped, so keep only the guest lock.
        session(current, proposed, approved, reserve, sys.stdin)
        respond(stopped=True)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        # Never include CLI arguments, guest payloads or inventory in SSH logs.
        reason = (
            str(error)
            if type(error) in (ValueError, CapacityDeferred)
            and str(error)
            in {
                "Existing network pin",
                "Check installed profile",
                "New review required",
                "Insufficient startup capacity",
                "Review VM-scoped wake permissions",
                "Pending guest configuration",
                "Existing secondary network",
                "Drain the new VM first",
                "Check manager storage",
                "Expected a new full Arm64 clone on local storage",
                "Verify each new guest has its own enrolled peer",
                "Reviewed clone changed",
                "Check guest initialization, assignment markers and controller TLS",
            }
            else type(error).__name__
        )
        sys.exit("Manager refused setup. " + reason)
