"""Isolated pair for private clinic checks. Executed on the Proxmox test manager."""

import argparse
import fcntl
import ipaddress
import json
import os
import re
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path


def check(value, reason):
    if not value:
        raise ValueError(reason)


def output(*cmd, data=None, timeout=30):
    return subprocess.check_output(cmd, text=True, input=data, timeout=timeout).strip()


def names(vm):
    check(re.fullmatch("[1-9][0-9]{2,7}", vm), "Invalid test VM number")
    return "vmbr" + vm, "dodc" + vm, "clink" + vm


def subnet(prefix):
    net = ipaddress.IPv4Network(prefix)
    check(
        net.prefixlen == 30 and net.subnet_of(ipaddress.IPv4Network("192.0.2.0/24")),
        "Use a /30 from TEST-NET-1 inside each isolated namespace",
    )
    return str(net[1]), str(net[2])


def config(vm):
    names(vm)
    raw = output("qm", "config", vm)
    fields = dict(row.split(": ", 1) for row in raw.splitlines())
    check(
        set(fields)
        <= {
            "agent",
            "arch",
            "bios",
            "boot",
            "ciupgrade",
            "cores",
            "cpu",
            "efidisk0",
            "ipconfig0",
            "machine",
            "memory",
            "meta",
            "name",
            "nameserver",
            "net0",
            "onboot",
            "scsi0",
            "scsi2",
            "scsihw",
            "searchdomain",
            "serial0",
            "smbios1",
            "template",
            "vga",
        },
        "Unexpected devices or VM options",
    )
    check(
        fields["agent"] == "enabled=1"
        and fields["onboot"] == fields["ciupgrade"] == "0"
        and fields["serial0"] == "socket"
        and fields["boot"] == "order=scsi0"
        and "cloudinit" in fields["scsi2"]
        and fields["scsi0"].startswith("local:"),
        "Check the template and startup settings",
    )
    return fields


def stopped(vm):
    check(output("qm", "status", vm) == "status: stopped", "Expected a stopped guest")


def verify(vm, prefix):
    bridge, _, _ = names(vm)
    _, address = subnet(prefix)
    fields = config(vm)
    check(
        fields["name"] == "dod-clinic-" + vm
        and "template" not in fields
        and fields["ipconfig0"] == "ip=" + address + "/30"
        and fields["nameserver"] == "127.0.0.1"
        and fields.get("searchdomain") == "example.invalid"
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-cloudinit\.qcow2,media=cdrom(?:,size=\d+M)?",
            fields["scsi2"],
        )
        and re.fullmatch(
            rf"local:([1-9][0-9]{{2,7}})/base-\1-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G",
            fields["scsi0"],
        )
        and re.fullmatch(
            r"virtio=(?:[0-9A-F]{2}:){5}[0-9A-F]{2},bridge=" + bridge, fields["net0"]
        ),
        "Not the expected isolated clinic assignment",
    )
    return fields


def provision(template, prefix):
    source = config(template)
    check(
        source.get("template") == "1" and source["ipconfig0"] == "ip=dhcp",
        "Expected a clean offline template",
    )
    stopped(template)
    _, address = subnet(prefix)
    for _ in range(2):
        vm = output("pvesh", "get", "/cluster/nextid")
        bridge, _, _ = names(vm)
        check(not Path("/sys/class/net", bridge).exists(), "Bridge already in use")
        print("Allocating isolated clinic VM", vm, flush=True)
        output(
            "qm",
            "clone",
            template,
            vm,
            "--full",
            "0",
            "--name",
            "dod-clinic-" + vm,
            timeout=90,
        )
        stopped(vm)
        output(
            "qm",
            "set",
            vm,
            "--net0",
            "virtio,bridge=" + bridge,
            "--ipconfig0",
            "ip=" + address + "/30",
            "--nameserver",
            "127.0.0.1",
            "--searchdomain",
            "example.invalid",
            "--cores",
            "2",
            "--memory",
            "1152",
            "--onboot",
            "0",
        )
        verify(vm, prefix)


def devices():
    return Path("/sys/class/net")


def network(vm, prefix):
    bridge, ns, link = names(vm)
    gateway, _ = subnet(prefix)
    check(
        not (devices() / bridge).exists()
        and not (devices() / link).exists()
        and not Path("/run/netns", ns).exists(),
        "Network name in use",
    )
    created = []
    output("ip", "netns", "add", ns)
    try:
        output("ip", "link", "add", bridge, "type", "bridge")
        created.append(bridge)
        output(
            "ip",
            "link",
            "add",
            link,
            "type",
            "veth",
            "peer",
            "name",
            "uplink",
            "netns",
            ns,
        )
        created.append(link)
        for device in (bridge, link):
            Path("/proc/sys/net/ipv6/conf", device, "disable_ipv6").write_text("1")
        output("ip", "link", "set", link, "master", bridge)
        for device in (bridge, link):
            output("ip", "link", "set", device, "up")
        output(
            "ip",
            "netns",
            "exec",
            ns,
            "sysctl",
            "-qw",
            "net.ipv4.ip_forward=0",
            "net.ipv6.conf.all.disable_ipv6=1",
        )
        output("ip", "-n", ns, "link", "set", "lo", "up")
        output("ip", "-n", ns, "addr", "add", gateway + "/30", "dev", "uplink")
        output("ip", "-n", ns, "link", "set", "uplink", "up")
        isolated(vm, prefix, running=False)
    except BaseException:
        for device in reversed(created):
            if (devices() / device).exists():
                output("ip", "link", "del", device)
        output("ip", "netns", "del", ns)
        raise


def isolated(vm, prefix, running=True):
    bridge, ns, link = names(vm)
    gateway, _ = subnet(prefix)
    ports = {link}
    if running:
        ports.add("tap" + vm + "i0")
    check(
        {p.name for p in (devices() / bridge / "brif").iterdir()} == ports,
        "Unexpected bridge peer",
    )
    for dev in (bridge, link):
        check(
            not output("ip", "-o", "addr", "show", "dev", dev),
            "Manager has an address on the isolated bridge",
        )
    check(not output("ip", "-n", ns, "route", "show", "default"), "Unexpected route")
    interfaces = json.loads(output("ip", "-n", ns, "-j", "addr", "show"))
    check(
        {i["ifname"] for i in interfaces} == {"lo", "uplink"}
        and [
            (i["local"], i["prefixlen"])
            for iface in interfaces
            if iface["ifname"] == "uplink"
            for i in iface["addr_info"]
        ]
        == [(gateway, 30)],
        "Unexpected namespace interface",
    )
    check(
        output("ip", "netns", "exec", ns, "cat", "/proc/sys/net/ipv4/ip_forward")
        == "0",
        "Forwarding enabled",
    )


def remove(vm, prefix):
    stopped(vm)
    isolated(vm, prefix, running=False)
    bridge, ns, link = names(vm)
    check(not output("ip", "netns", "pids", ns), "Private relay still active")
    output("ip", "link", "del", link)
    output("ip", "link", "del", bridge)
    output("ip", "netns", "del", ns)


def shutdown(vm, prefix):
    verify(vm, prefix)
    bridge, ns, link = names(vm)
    if output("qm", "status", vm) == "status: running":
        isolated(vm, prefix)
        check(not output("ip", "netns", "pids", ns), "Private relay still active")
        output("qm", "shutdown", vm, "--timeout", "95", "--forceStop", "0", timeout=110)
    if (devices() / bridge).exists():
        remove(vm, prefix)
    stopped(vm)
    check(
        not (devices() / link).exists() and not Path("/run/netns", ns).exists(),
        "Inspect remaining clinic network before reuse",
    )
    print("Stopped isolated clinic VM", vm, flush=True)


def await_boot(vm):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        result = subprocess.run(
            [
                "qm",
                "guest",
                "exec",
                vm,
                "--timeout",
                "10",
                "--",
                "/bin/bash",
                "-ec",
                "test -f /etc/dod-kiosk-ready; cloud-init status | grep -qx 'status: done'",
            ],
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        if result.returncode == 0 and json.loads(result.stdout).get("exitcode") == 0:
            return
        time.sleep(3)
    raise TimeoutError(f"Guest agent or cloud-init unavailable on {vm}")


def start(vms, prefix):
    with ExitStack() as rollback:
        for vm in vms:
            network(vm, prefix)
            rollback.callback(shutdown, vm, prefix)
            output("qm", "start", vm, timeout=75)
            isolated(vm, prefix)
        for vm in vms:
            await_boot(vm)
            print("Started isolated clinic VM", vm, flush=True)
        rollback.pop_all()


def warm_plan():
    """Run only the installed dry run. Never accept a previous journal entry."""
    unit = "dod-prewarm@plan.service"
    journal = ["journalctl", "--no-pager", "-u", unit]
    cursor = output(*journal, "-n", "0", "--show-cursor").splitlines()[-1]
    check(cursor.startswith("-- cursor: "), "No journal cursor")
    result = subprocess.run(
        ["systemctl", "start", unit], capture_output=True, timeout=60, check=False
    )
    output("journalctl", "--sync")
    messages = output(
        *journal, "--after-cursor", cursor.removeprefix("-- cursor: "), "-o", "cat"
    )
    (receipt,) = [
        json.loads(line) for line in messages.splitlines() if line.startswith("{")
    ]
    deferred = receipt["deferred"]
    check(
        type(deferred) is int
        and deferred in (0, 1)
        and result.returncode == deferred
        and receipt["selected"] == 1
        and receipt["planned"] == 1 - deferred
        and receipt["blocked"] == receipt["pending"] == receipt["tunnel_ready"] == 0,
        "Unexpected capacity, policy or service result",
    )
    print(
        "Warm-up plan",
        receipt["available_mib"],
        "MiB available,",
        receipt["deferred"],
        "deferred",
        flush=True,
    )
    return deferred


def wait_for_capacity():
    # Only retry a verified resource deferral in the unloaded lab. Never
    # retry a power command or hide a denied or stale policy decision.
    for attempt in range(4):
        if attempt:
            time.sleep(5)
        if not warm_plan():
            return
    raise RuntimeError("No capacity for the assigned desktop during the drill")


def running():
    return {
        line.split()[0]
        for line in output("qm", "list").splitlines()[1:]
        if line.split()[2] != "stopped"
    }


def idle_manager():
    check(not running(), "Drain the test manager first")
    for unit in (
        "dod-prewarm.timer",
        "dod-prewarm@run.service",
        "dod-prewarm@plan.service",
    ):
        state = output("systemctl", "show", "-p", "ActiveState", "--value", unit)
        # A prior deferred plan exits nonzero. It is safe to run a fresh
        # read-only plan once the previous one-shot has exited.
        check(
            state == "inactive"
            or (unit == "dod-prewarm@plan.service" and state == "failed"),
            "Pause scheduled warm-ups before this drill",
        )


def pressure(vms, prefix):
    """Exercise the retained pilot's plan under real VM load during downtime."""
    idle_manager()
    wait_for_capacity()
    check(not running(), "Unexpected guest activity")
    with ExitStack() as cleanup:
        start(vms, prefix)
        for vm in vms:
            cleanup.callback(shutdown, vm, prefix)
        check(running() == set(vms), "Unexpected guest activity")
        check(warm_plan() == 1, "Expected a capacity deferral with both guests up")
        check(running() == set(vms), "Unexpected guest activity")
    check(not running(), "Guest still running after capacity test")
    wait_for_capacity()
    check(not running(), "Plan must not start a desktop")
    print("PASS warm-up deferred under load and recovered with both guests stopped")


def clinic_uuid(vm, prefix):
    fields = verify(vm, prefix)
    return dict(pair.split("=", 1) for pair in fields["smbios1"].split(","))["uuid"]


class ClinicPool:
    """Read actual PVE status. Allow one specific isolated boot per trial."""

    host = "localhost"

    def __init__(self, desks, selected, prefix, cleanup):
        self.api = self
        self.paths = {d.path + "/status/current": d.vmid for d in desks.values()}
        self.selected = selected
        self.prefix = prefix
        self.cleanup = cleanup
        self.pid = None

    def request(self, method, path):
        check(method == "GET" and path in self.paths, "Unexpected manager request")
        data = json.loads(output("pvesh", "get", path, "--output-format", "json"))
        check(data["vmid"] == self.paths[path], "Unexpected guest status")
        return data

    def ready(self, desk, wake):
        check(desk == self.selected, "Wrong assignment selected")
        vm = str(desk.vmid)
        check(clinic_uuid(vm, self.prefix) == desk.uuid, "Clinic clone changed")
        if wake:
            check(self.pid is None and not running(), "Unexpected second start")
            start([vm], self.prefix)
            self.cleanup.callback(shutdown, vm, self.prefix)
        isolated(vm, self.prefix)
        state = self.request("GET", desk.path + "/status/current")
        pid = state["pid"]
        check(
            state["status"] == "running"
            and type(pid) is int
            and pid > 0
            and (wake or self.pid == pid),
            "Clinic desktop was restarted",
        )
        result = json.loads(
            output(
                "qm",
                "guest",
                "exec",
                vm,
                "--",
                "/bin/cat",
                "/etc/hostname",
                "/sys/class/dmi/id/product_uuid",
            )
        )
        check(
            result["exitcode"] == 0
            and result["out-data"].lower().split() == ["dod-clinic-" + vm, desk.uuid],
            "Wrong guest identity",
        )
        self.pid = pid
        return True


def clinic_roster(root, vms, prefix, *, applications=False):
    """Match independent fixture registrations to the retained VM inventory."""
    from dataclasses import replace
    from uuid import uuid4

    from broker import assignment
    from pilot import deployment, roster

    # Use the manager's actual node, port, bridge and template constraints.
    # The file and all identities remain private to this drill.
    site = deployment.load(deployment.MANAGER, owner=0)
    address = next(
        str(ip)
        for ip in site.subnet.hosts()
        if str(ip) not in (site.gateway, site.frontend_ip, site.guest_ip)
    )
    pair = replace(
        site,
        zone="example.invalid",
        domain="clinic.example.invalid",
        workspace="workspace",
        login="login",
        clinic="chart",
        desktop="room-a",
        vmid=int(vms[0]),
        provider_client="clinic-a",
        provider_group="Fixture providers",
        tester_group="Fixture staff A",
        additional_desktops=(
            deployment.Application(
                "room-b", int(vms[1]), address, "Reports", "Reports group"
            )
            if applications
            else deployment.Desktop(
                "room-b",
                int(vms[1]),
                address,
                "clinic-b",
                "Fixture staff B",
            ),
        ),
    )
    check(assignment.PROFILE.parent == root, "Expected a private test profile")
    roster.save(assignment.PROFILE, pair.settings())
    cfg = deployment.load(assignment.PROFILE, owner=0)
    check(cfg == pair and cfg.assignment == "https", "Unexpected test deployment")

    machines, staff, directory = [], [], {}
    for i, member in enumerate(cfg.profiles(), 1):
        vm = str(member.vmid)
        uid = "1" if applications else str(i)
        email = f"employee{uid}@example.invalid"
        machines.append(
            {
                "host": member.assigned("desktop"),
                "peer": f"100.64.0.{i}",
                "proxy": "100.64.0.10",
                "node": os.uname().nodename,
                "vmid": int(vm),
                "uuid": clinic_uuid(vm, prefix),
            }
        )
        directory[uid] = {
            "id": uid,
            "primaryEmail": email,
            "suspended": False,
            "archived": False,
            "isEnrolledIn2Sv": True,
            "isEnforcedIn2Sv": True,
        }
        if member.application:
            staff.append(
                {
                    "email": email,
                    "google_id": uid,
                    "host": member.assigned("desktop"),
                    "application": member.application,
                    "warm": False,
                }
            )
            continue
        staff.append(
            {
                "email": email,
                "google_id": uid,
                "warm": True,
                "registration": {
                    "staffEmail": email,
                    "callback": member.callback(),
                    "client": member.provider_client,
                    "uuid": str(uuid4()),
                    "secret": os.urandom(24).hex(),
                },
            }
        )
    folder = roster.stage(
        root,
        entry=cfg.assigned("workspace"),
        proxy="100.64.0.10",
        server=cfg.origin("clinic"),
        machines=machines[::-1],
        employees=staff,
        profile={"provider": {"role": "user", "scopes": roster.SCOPES}},
        lookup=directory.get,
    )
    return folder, directory, cfg


def pool(vms, prefix):
    """Use synthetic access decisions and the installed scheduler, never a live route."""
    import sys
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    idle_manager()
    sys.path.insert(0, "/opt/dod-workspace")
    from access import policy, refresh
    from broker import assignment
    from maintenance.identity import asset
    from pilot import roster
    from proxmox import prewarm

    # Scope every test file to this process in /run. Retain the real RAM and
    # CPU checks, capping the trial at one guest even on a larger manager.
    limits = {**prewarm.limits(), "max_running": 1}
    with (
        TemporaryDirectory(dir="/run", prefix="dod-clinic-pool-") as tmp,
        patch.multiple(
            assignment, PROFILE=Path(tmp) / "profile", GUEST_PROFILE=Path(tmp) / "guest"
        ),
        patch.multiple(
            policy,
            SNAPSHOT=Path(tmp) / "allowed",
            PROXY=Path(tmp) / "proxy",
            SUSPENSIONS=Path(tmp) / "suspensions",
        ),
    ):
        policy.SUSPENSIONS.mkdir(mode=0o700)
        folder, users, cfg = clinic_roster(Path(tmp), vms, prefix)
        (folder / "maintenance").mkdir()
        roster.save(folder / "prewarm-limits.json", limits)
        desks = assignment.directory(folder / "assignments", cfg.assigned("workspace"))
        members = cfg.require_assignments(desks)
        bindings = roster.private(folder / "clinic.json")["bindings"]
        check(
            all(
                bindings[asset(d)]["client_id"] == members[email].provider_client
                for email, d in desks.items()
            ),
            "Crossed clinic registrations",
        )
        print("PASS two pinned desktop profiles and clinic clients", flush=True)
        rows = (folder / "prewarm.list").read_text().splitlines()
        targets = prewarm.select(desks, rows)
        check([str(d.vmid) for d in targets] == vms, "Lost roster priority")
        access = roster.private(folder / "access.json")["bindings"]
        first, second = targets
        marker = policy.suspension(access[asset(first)]["google_id"])

        def verify_batch():
            check(
                assignment.directory(folder / "assignments", None) == desks
                and (folder / "prewarm.list").read_text().splitlines() == rows,
                "Test roster changed",
            )

        def batch(label, *, apply=True, ready=0, deferred=0, blocked=0, planned=0):
            checked = policy.now()
            refresh.publish(
                policy.SNAPSHOT, checked, refresh.decisions(desks, access, users.get)
            )
            refresh.publish(policy.PROXY, checked, {asset(d): d.proxy for d in targets})
            report = prewarm._dispatch(
                provider,
                desks,
                targets,
                verify_batch,
                embedded=True,
                apply=apply,
                timeout=150,
            )
            expected = {
                "selected": 2,
                "ready": ready,
                "deferred": deferred,
                "blocked": blocked,
                "planned": planned,
                "pending": 0,
            }
            print(label, json.dumps(report, sort_keys=True), flush=True)
            check(expected.items() <= report.items(), "Wrong warm-up decision")
            check(
                running() == ({str(selected.vmid)} if provider.pid else set()),
                "Unexpected guest activity",
            )

        with patch.object(prewarm, "CONFIG", folder):
            for selected in (first, second):
                idle_manager()
                with ExitStack() as cleanup:
                    provider = ClinicPool(desks, selected, prefix, cleanup)
                    blocked = int(selected == second)
                    counts = {"deferred": 1 - blocked, "blocked": blocked}
                    batch("Plan", apply=False, planned=1, **counts)
                    batch("Boot", ready=1, **counts)
                    batch("Reuse", ready=1, **counts)
                    if selected == first:
                        marker.touch(mode=0o600)
                        batch("Suspended but occupying capacity", blocked=1, deferred=1)
                check(not running(), "Guest still running after trial")
    print("PASS one slot, two assigned boots, reuse, suspension and release")


def catalog(vms, prefix):
    """Drive the installed broker with one synthetic employee and two isolated clones."""
    import hashlib
    import sys
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    idle_manager()
    sys.path.insert(0, "/opt/dod-workspace")
    from access import policy, refresh
    from broker import assignment
    from broker.handoff import Handoff
    from broker.workspace import Workspace
    from maintenance.identity import asset
    from pilot import manager, roster

    with (
        TemporaryDirectory(dir="/run", prefix="dod-application-check-") as tmp,
        patch.multiple(
            assignment, PROFILE=Path(tmp) / "profile", GUEST_PROFILE=Path(tmp) / "guest"
        ),
        patch.multiple(
            policy,
            SNAPSHOT=Path(tmp) / "allowed",
            PROXY=Path(tmp) / "proxy",
            SUSPENSIONS=Path(tmp) / "suspensions",
        ),
    ):
        policy.SUSPENSIONS.mkdir(mode=0o700)
        folder, users, cfg = clinic_roster(Path(tmp), vms, prefix, applications=True)
        entry = cfg.assigned("workspace")
        desks = assignment.directory(folder / "assignments", entry)
        members = cfg.require_assignments(desks)
        access = roster.private(folder / "access.json")
        clinic = roster.private(folder / "clinic.json")
        clinical, office = sorted(
            desks.values(), key=lambda d: bool(getattr(d, "application", ""))
        )
        check(
            len(users) == 1
            and clinical.email == office.email
            and list(clinic["bindings"]) == [asset(clinical)],
            "Invalid synthetic application mapping",
        )
        proxy = "100.64.0.20"
        holds = folder / "maintenance"
        holds.mkdir()
        handoff = Handoff(
            clinic, {"provider": {"role": "user", "scopes": roster.SCOPES}}
        )
        providers = {}
        app = Workspace(
            entry,
            clinical.proxy,
            desks,
            providers,
            holds,
            folder / "assignments",
            protected=True,
            embedded=True,
            handoff=handoff,
        )

        def publish(withdrawn=None):
            now = policy.now()
            refresh.publish(
                policy.SNAPSHOT,
                now,
                refresh.decisions(desks, access["bindings"], users.get),
            )
            nonce = os.urandom(16).hex()
            report = {
                "profile": cfg.fingerprint(),
                "nonce": nonce,
                "owners": {},
                "peers": {},
            }
            for grant, d in desks.items():
                peer = members[grant].peer_prefix + "-guests"
                uid = access["bindings"][asset(d)]["google_id"]
                report["peers"][peer] = d.peer
                report["owners"][peer] = (
                    None
                    if d == withdrawn
                    else hashlib.sha256(f"{nonce}:{peer}:{uid}".encode()).hexdigest()
                )
            with patch.object(
                manager, "identity_records", return_value=(access, clinic)
            ):
                active = manager.matched_assets(
                    cfg, desks, report, audit=withdrawn is None
                )
            refresh.publish(policy.PROXY, now, dict.fromkeys(active, proxy))

        def send(host, path="/", **extra):
            env = {
                "HTTP_HOST": host,
                "REMOTE_ADDR": proxy,
                "HTTP_X_NETBIRD_USER": clinical.email,
                "PATH_INFO": path,
                "REQUEST_METHOD": "GET" if path == "/" else "POST",
                "HTTP_ORIGIN": "https://" + host,
                "HTTP_X_DOD_REQUEST": "1",
                **extra,
            }
            replies = []
            (body,) = app(
                env,
                lambda status, headers: replies.append(
                    (int(status.split()[0]), dict(headers))
                ),
            )
            return (*replies[0], body)

        publish()
        status, _, body = send(entry)
        check(
            status == 200
            and body.count(b"<a href=") == 2
            and all(
                f"https://{d.host}/workspace".encode() in body for d in desks.values()
            ),
            "Missing application choices",
        )
        check(
            send(office.host, "/signin")[0] == 403
            and send(office.host, "/wake", HTTP_X_NETBIRD_USER="other@example.invalid")[
                0
            ]
            == 403
            and not running(),
            "Unassigned application access",
        )
        print(
            "PASS chooser, no initial boot, no clinical grant on secondary VM",
            flush=True,
        )
        for chosen, other in ((office, clinical), (clinical, office)):
            idle_manager()
            with ExitStack() as cleanup:
                provider = ClinicPool(desks, chosen, prefix, cleanup)
                providers["proxmox"] = provider
                publish()
                check(send(chosen.host)[0] == 200, "Missing application page")
                check(
                    send(chosen.host, "/wake", QUERY_STRING=f"vmid={other.vmid}")[0]
                    == 204,
                    "Wrong wake result",
                )
                check(
                    send(chosen.host, "/ready")[0] == 204
                    and running() == {str(chosen.vmid)},
                    "Selected guest changed or extra guest started",
                )
                publish(chosen)
                check(
                    send(chosen.host, "/access")[0] == 403
                    and send(chosen.host, "/wake")[0] == 403
                    and send(other.host, "/access")[0] == 204,
                    "Independent withdrawal failed",
                )
                status, headers, _ = send(entry)
                check(
                    status == 302
                    and headers["Location"] == f"https://{other.host}/workspace",
                    "Incorrect single assignment redirect",
                )
                print(
                    "PASS selected VM",
                    chosen.vmid,
                    "identity, reuse and individual withdrawal",
                    flush=True,
                )
            check(not running(), "Selected guest did not shut down")
        publish()
        policy.suspension(next(iter(users))).touch(mode=0o600)
        check(
            send(entry)[0] == 403
            and all(send(d.host, "/access")[0] == 403 for d in desks.values()),
            "Suspended user retained application access",
        )
    print("PASS account-wide suspension, both guests stopped and retained")


def main():
    check(os.geteuid() == 0, "Run on the isolated lab manager")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="192.0.2.0/30")
    parser.add_argument(
        "action",
        choices=("create", "start", "check", "stop", "pressure", "pool", "catalog"),
    )
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    vms = args.ids
    prefix = args.prefix
    if args.action == "create":
        (template,) = vms
        provision(template, prefix)
        return
    check(len(vms) == len(set(vms)) == 2, "Select two distinct test guests")
    for vm in vms:
        verify(vm, prefix)
        if args.action in ("start", "pressure", "pool", "catalog"):
            stopped(vm)
    if args.action in ("start", "pressure", "pool", "catalog"):
        available = int(
            Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]
        )
        check(available > 3050000, "Insufficient free RAM on the manager")
        if args.action == "catalog":
            catalog(vms, prefix)
        elif args.action == "pool":
            pool(vms, prefix)
        elif args.action == "pressure":
            pressure(vms, prefix)
        else:
            start(vms, prefix)
    elif args.action == "stop":
        for vm in vms:
            shutdown(vm, prefix)
    else:
        for vm in vms:
            isolated(vm, prefix)
            print("PASS one guest and one private relay on bridge for VM", vm)


if __name__ == "__main__":
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
