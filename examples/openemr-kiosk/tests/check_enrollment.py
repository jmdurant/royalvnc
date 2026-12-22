"""Exercise controller-only setup using an existing, unassigned application lab VM."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
from contextlib import redirect_stdout
from dataclasses import replace

import clinic_guests as lab
import secondary_vm

from pilot import deployment, enrollment, guest_network, secondary_network
from pilot.guest_network import check, output


def request():
    line = sys.stdin.readline(16384)
    check(line.endswith("\n"), "Enrollment stream closed")
    return json.loads(line, object_pairs_hook=deployment.unique)


def send(**values):
    print(json.dumps(values), flush=True, file=sys.__stdout__)


def repin(peer, member, identity, previous, cert):
    # Prove a real TLS trust failure with the previous pin. An unavailable
    # controller, hostname mismatch or arbitrary network error cannot pass.
    result = peer.guest(
        member,
        identity,
        r"""
cd /run/dod-enroll
[[ ! -e /sys/class/net/wt0 && ! -e once && -s guests.json ]]
[[ $(findmnt -no FSTYPE -T .) == tmpfs && ! -L ca.crt && ! -e ca.next ]]
cat >ca.next
python3 -B - "$3" "$4" <<'PIN'
import hashlib,socket,ssl,sys
from pathlib import Path
old=Path("ca.crt").read_bytes()
new=Path("ca.next").read_bytes()
if hashlib.sha256(old).hexdigest()!=sys.argv[2] or new==old:
    raise ValueError("Unexpected prior pin")
def probe(pem):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=pem.decode())
    with socket.create_connection(("127.0.0.1",int(sys.argv[1])),timeout=6) as raw:
        with ctx.wrap_socket(raw,server_hostname="localhost") as client:
            if client.getpeercert(binary_form=True)!=ssl.PEM_cert_to_DER_cert(pem.decode()):
                raise ValueError("Unexpected controller")
probe(new)
try:
    probe(old)
except ssl.SSLCertVerificationError:
    pass
else:
    raise ValueError("Stale trust still accepted")
Path("ca.next").replace("ca.crt")
print(hashlib.sha256(Path("ca.crt").read_bytes()).hexdigest())
PIN
""",
        str(member.controller_port),
        previous,
        data=cert,
    )
    check(result == hashlib.sha256(cert).hexdigest(), "Unexpected guest pin")
    return result


def rotation(peer, member, identity, pin, address):
    current = pin
    for stopped, phase in (("original", "replacement"), ("replacement", "restored")):
        send(stopped=stopped)
        row = request()
        check(
            row["phase"] == phase and (row["pin"] == pin) == (phase == "restored"),
            "Incorrect phase",
        )
        current = repin(peer, member, identity, current, row["cert"].encode())
        check(row["pin"] == current, "Different controller certificate")
        check(
            peer.start(member, identity, None) == address,
            "Changed peer after certificate switch",
        )
        send(connected=phase, pin=current)
        check(request() == {"accepted": phase}, "Missing peer confirmation")
        print(
            "PASS guest rejected previous pin and reconnected to",
            phase,
            "controller with same identity",
            flush=True,
        )
        peer.stop(member, identity)


def check_peer(member, identity, options):
    from pilot import enroll_guest as peer

    cert = options["cert"].encode()
    pin = hashlib.sha256(cert).hexdigest()
    member = replace(member, peer_prefix=options["prefix"] + "-" + str(member.vmid))
    check(
        pin == options["pin"]
        and re.fullmatch(deployment.LABEL, member.peer_prefix + "-guests"),
        "Invalid lab peer",
    )
    check(
        peer.guest(
            member,
            identity,
            "test ! -e /root/nb; test ! -e /sys/class/net/wt0; echo clean",
        )
        == "clean",
        "Peer already enrolled",
    )
    print("Checking the guest client and preparing volatile peer state", flush=True)
    outcome = peer.prepare(member, identity, cert, peer.client(), retain=False)
    print("PASS verified controller pin and guest NetBird client", outcome, flush=True)
    send(ready=member.vmid, pin=pin)
    reply = request()
    check(reply["vmid"] == member.vmid, "Unexpected guest")
    address = peer.start(member, identity, reply["key"])
    send(vmid=member.vmid, address=address)
    check(request() == {"verified": member.vmid}, "Controller did not confirm peer")
    print(
        "PASS controller and guest agree, one-time enrollment key removed", flush=True
    )
    peer.stop(member, identity)
    check(peer.start(member, identity, None) == address, "Peer changed on reconnect")
    send(verify=True)
    check(request() == {"confirmed": 1}, "Controller did not confirm reconnect")
    print("PASS reconnected the same peer without a setup key", flush=True)
    peer.stop(member, identity)
    if options.get("rehearse_tls"):
        rotation(peer, member, identity, pin, address)
    send(remove=True)
    check(request() == {"removed": True}, "Review peer cleanup")
    check(
        not peer.guest(
            member,
            identity,
            r"""
[[ ! -e /root/nb && ! -e /sys/class/net/wt0 && ! -e /run/dod-enroll/once ]]
[[ $(findmnt -no FSTYPE -T /run/dod-enroll) == tmpfs ]]
""",
        ),
        "Enrollment state persisted",
    )
    print(
        "PASS no persistent network identity, no tunnel, empty test controller",
        flush=True,
    )


def exercise(label, reserve, options=None):
    check(
        os.geteuid() == 0 and re.fullmatch(deployment.LABEL, label) and reserve > 0,
        "Check manager arguments",
    )
    current = deployment.load(deployment.MANAGER, owner=0)
    record = secondary_network.private(secondary_network.LAB / (label + ".json"))
    candidate = secondary_vm.profile(current, record["row"])
    net = guest_network.GuestNetwork(candidate, label)
    member = net.member
    vm = str(member.vmid)
    bridge = f"dod-secondary-bridge@{vm}.service"
    relay = f"dod-secondary-relay@{vm}.service"

    def identify(m):
        check(
            m == member
            and m.application
            and record["site"] == current.fingerprint()
            and record
            == secondary_network.private(secondary_network.LAB / (label + ".json"))
            and record["uuid"] == secondary_vm.pinned(m),
            "Different lab VM",
        )
        guest_network.verify_exclusive(m)
        return record

    lab.idle_manager()
    before = enrollment.bindings(current)
    check({d.proxy for d in before} == {enrollment.proxy_address()}, "Unexpected proxy")
    check(
        enrollment.additions(current, candidate) == (member,)
        and all(d.uuid != record["uuid"] for d in before),
        "Check lab inventory",
    )
    check(
        shutil.disk_usage("/var/lib/vz").free // 2**20 > reserve + 512
        and enrollment.prewarm.resources()[0] > 2300,
        "Insufficient headroom",
    )
    identify(member)
    check(
        secondary_vm.persistent(net)
        and output("systemctl", "is-enabled", relay) == "enabled",
        "Expected active lab network",
    )
    secondary_network.check_link(net, stopped=True)
    try:
        enrollment.review(current, candidate)
    except ValueError as exc:
        check(str(exc) == "Existing network pin", "Unexpected guard")
    else:
        raise RuntimeError("Setup accepted a lab VM")
    print("PASS active site, frontend source and refusal of a pinned lab guest")
    # Stop the lab relay only. Leave its enabled state and pin in place.
    try:
        output("systemctl", "stop", relay, timeout=65)
        output("systemctl", "stop", bridge, timeout=65)
        print("Stopped lab network temporarily for VM", vm)
        target = options["port"] if options else None
        cert = options["cert"] if options else None
        with enrollment.setup_network(net, record, inspect=identify, local_port=target):
            print("Started isolated VM", vm)
            enrollment.probe(member, record["uuid"], certificate=cert)
            enrollment.controller_only(net, running=True)
            if options:
                check_peer(member, record["uuid"], options)
                enrollment.controller_only(net, running=True)
            else:
                secondary_vm.verify_guest(member, record["uuid"])
            print(
                "PASS verified localhost controller TLS and no clinic listener or assignment"
            )
    finally:
        lab.stopped(vm)
        identify(member)
        output("systemctl", "start", relay, timeout=100)
        check(
            secondary_vm.persistent(net)
            and output("systemctl", "is-enabled", relay) == "enabled",
            "Verify lab services",
        )
        secondary_network.check_link(net, stopped=True)
        print("PASS VM stopped, original lab bridge and relay restored")
    check(enrollment.bindings(current) == before, "Assignment changed")
    print("PASS unchanged employee roster")


def run(label, reserve, options=None):
    with (
        open("/run/dod-clinic-guests.lock", "a") as outer,
        open("/run/dod-install-employees.lock", "a") as inner,
    ):
        for lock in (outer, inner):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        exercise(label, reserve, options)


if __name__ == "__main__":
    if sys.argv[3:] == ["--local"]:
        options = request()
        with redirect_stdout(sys.stderr):
            run(sys.argv[1], int(sys.argv[2]), options)
        send(stopped=True)
    else:
        run(sys.argv[1], int(sys.argv[2]))
