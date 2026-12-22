"""Exercise controller-only setup using an existing, unassigned application lab VM."""

import fcntl
import os
import re
import shutil
import sys

import clinic_guests as lab
import secondary_vm

from pilot import deployment, enrollment, guest_network, secondary_network
from pilot.guest_network import check, output


def exercise(label, reserve):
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
        with enrollment.setup_network(net, record, inspect=identify):
            print("Started isolated VM", vm)
            enrollment.probe(member, record["uuid"])
            enrollment.controller_only(net, running=True)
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


if __name__ == "__main__":
    with (
        open("/run/dod-clinic-guests.lock", "a") as outer,
        open("/run/dod-install-employees.lock", "a") as inner,
    ):
        for lock in (outer, inner):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        exercise(sys.argv[1], int(sys.argv[2]))
