"""Isolated pair for private clinic checks. Executed on the Proxmox test manager."""

import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

# The remote runner sends the shared network code first. Local tests import it.
if "check_bridge" not in globals():
    from pilot.guest_network import (
        check,
        check_bridge,
        create_bridge,
        devices,
        output,
        release_bridge,
    )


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


def config(vm, *, live=False):
    names(vm)
    # The node-local file has the same fields for the fixed lab clones.
    # Avoid starting the qm CLI twice per lease check. Reject sections,
    # pending changes, duplicates or extra options rather than ignoring them.
    if live:
        raw = Path(f"/etc/pve/qemu-server/{vm}.conf").read_text().strip()
        check(
            all(": " in line for line in raw.splitlines()),
            "Unexpected configuration section",
        )
    else:
        raw = output("qm", "config", vm)
    fields = dict(row.split(": ", 1) for row in raw.splitlines())
    check(len(fields) == len(raw.splitlines()), "Duplicate clinic VM option")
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


def verify(vm, prefix, *, live=False):
    bridge, _, _ = names(vm)
    _, address = subnet(prefix)
    fields = config(vm, live=live)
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


def network(vm, prefix):
    bridge, ns, link = names(vm)
    gateway, _ = subnet(prefix)
    create_bridge(bridge, ns, link, gateway, 30)


def isolated(vm, prefix, running=True):
    bridge, ns, link = names(vm)
    gateway, _ = subnet(prefix)
    check_bridge(bridge, ns, link, gateway, 30, vm if running else None)


def remove(vm, prefix):
    stopped(vm)
    release_bridge(*names(vm), subnet(prefix)[0], 30)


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


def clinic_uuid(vm, prefix, *, live=False):
    fields = verify(vm, prefix, live=live)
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


PROBE = """
import os,sys,json
from pathlib import Path
sys.path.insert(0,"/opt/dod-workspace")
from broker.workspace import create
from maintenance.identity import asset
from pilot.deployment import load,MANAGER
config=load(MANAGER,owner=0)
assert config.domain=="clinic.example.invalid"
app=create()
assert app.protected and app.embedded and app.handoff
assert set(app.handoff.bindings)=={asset(d) for d in app.desks.values() if not getattr(d,"application","")}
assert Path(os.environ["RUNTIME_DIRECTORY"],"loaded").read_text().splitlines()==[
    os.environ["INVOCATION_ID"],*sorted(asset(d) for d in app.desks.values())]
def request(employee,host,path):
    reply=[]
    body,=app({"REQUEST_METHOD":"GET","REMOTE_ADDR":"100.64.0.11","HTTP_HOST":host,
               "HTTP_X_NETBIRD_USER":employee,"PATH_INFO":path},
              lambda code,headers:reply.append((int(code.split()[0]),dict(headers))))
    return (*reply[0],body)
if "DOD_RETIRED_TEST_HOST" in os.environ:
    target = os.environ["DOD_RETIRED_TEST_HOST"]
    assert all(d.host != target and d.email != "employee2@example.invalid" for d in app.desks.values())
    assert request("employee2@example.invalid",app.entry,"/")[0]==403
    assert request("employee2@example.invalid",target,"/signin")[0]==403
    assert request("employee2@example.invalid",next(iter(app.desks.values())).host,"/signin")[0]==403
results=set()
for d in app.desks.values():
    code,headers,body=request(d.email,app.entry,"/")
    if code==302:
        assert headers["Location"]=="https://"+d.host+"/workspace"
    for other in app.desks.values():
        if d.email!=other.email:
            assert request(d.email,other.host,"/signin")[0]==403
    results.add((code,body.count(b"<a href=")))
(result,)=results
print(json.dumps([config.fingerprint(),len(app.desks),*result,os.environ["INVOCATION_ID"]]))
"""


def activation_trial(vms, prefix, *, clinical=False):
    """Use transient systemd credentials, mount and network namespaces. Never restart the retained service."""
    import grp
    import sys
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    sys.path.insert(0, "/opt/dod-workspace")
    from access import policy, refresh
    from broker import assignment
    from maintenance.identity import asset
    from pilot import activation, employees, roster
    from proxmox import prewarm

    idle_manager()
    baseline = output(
        "systemctl", "show", "-p", "InvocationID", "--value", "dod-workspace.service"
    )
    gid = grp.getgrnam("dod-workspace").gr_gid
    scopes = {"provider": {"role": "user", "scopes": roster.SCOPES}}
    proxy = "100.64.0.10"
    seen = set()
    with (
        TemporaryDirectory(dir="/run", prefix="dod-roster-test-") as folder,
        patch.multiple(
            assignment,
            PROFILE=Path(folder) / "profile",
            GUEST_PROFILE=Path(folder) / "guest",
        ),
    ):
        root = Path(folder)
        full, users, site = clinic_roster(root, vms, prefix, applications=not clinical)
        base = site.profiles()[0]
        entry = site.assigned("workspace")
        desks = assignment.directory(full / "assignments", entry)
        access = roster.private(full / "access.json")
        handoff = roster.private(full / "clinic.json")
        warm = prewarm.select(desks, (full / "prewarm.list").read_text().splitlines())
        inputs = employees.current_inputs(
            desks, site.require_assignments(desks), access, handoff, warm
        )
        first = roster.stage(
            root,
            entry=entry,
            proxy=proxy,
            server=site.origin("clinic"),
            machines=inputs["machines"][:1],
            employees=inputs["employees"][:1],
            profile=scopes,
            lookup=users.get,
        )
        cfg = root / "broker"
        reader = root / "reader"
        for path in (
            cfg,
            cfg / "assignments",
            cfg / "maintenance",
            cfg / "suspensions",
            root / "proxy",
            root / "directory",
        ):
            path.mkdir()
            os.chown(path, 0, gid)
            path.chmod(0o750)
        reader.mkdir(mode=0o700)
        layout = activation.Layout(cfg, reader, gid)
        files = {
            key: (first / key).read_bytes()
            for key in layout.paths(base)
            if key != "deployment.json"
        }
        files["deployment.json"] = json.dumps(base.settings()).encode()
        layout.replace(base, files)
        assignment.PROFILE = cfg / "deployment.json"
        old, _ = layout.active(base, scopes, proxy)
        roster.save(cfg / "oauth-client-profiles.json", scopes)
        (cfg / "wake.token").write_text("test@example.invalid!synthetic=unusable")

        def stage():
            revision = os.urandom(12).hex()
            version = roster.stage(
                root,
                entry=entry,
                proxy=proxy,
                profile=scopes,
                lookup=users.get,
                candidate=site,
                review={
                    "revision": revision,
                    "base": base.fingerprint(),
                    "previous": old.fingerprint(),
                },
                **inputs,
            )
            version.rename(root / ("roster-" + revision))
            return activation.Transition(layout, root, revision, proxy, scopes)

        def probe(records, status, *, retired=False):
            # A fresh broker process receives only synthetic credentials and isolated files.
            for path, values in (
                (
                    root / "directory/allowed.json",
                    refresh.decisions(
                        records.desks, records.access["bindings"], users.get
                    ),
                ),
                (
                    root / "proxy/source.json",
                    {asset(d): "100.64.0.11" for d in records.desks.values()},
                ),
            ):
                refresh.publish(path, policy.now(), values)
                os.chown(path, 0, gid)
            unit = "dod-roster-trial-" + os.urandom(8).hex()
            props = [
                "User=dod-workspace",
                "Group=dod-workspace",
                "PrivateNetwork=yes",
                "ProtectSystem=strict",
                "NoNewPrivileges=yes",
                "PrivateTmp=yes",
                "ProtectHome=yes",
                "InaccessiblePaths=/etc/dod-access",
                "RuntimeDirectory=" + unit,
                "RuntimeDirectoryMode=0700",
                "UMask=0077",
                f"BindReadOnlyPaths={cfg}:/etc/dod-workspace {root}/directory:/run/dod-access {root}/proxy:/run/dod-proxy",
                f"LoadCredential=handoff.json:{cfg}/clinic.json",
                f"LoadCredential=oauth-client-profiles.json:{cfg}/oauth-client-profiles.json",
                f"LoadCredential=wake.token:{cfg}/wake.token",
            ]
            env = [
                "DOD_ENTRY_HOST=" + entry,
                "DOD_ENTRY_PROXY=" + proxy,
                "DOD_ASSIGNMENTS=/etc/dod-workspace/assignments",
                "DOD_PVE_HOST=localhost",
                "DOD_PVE_CA=/etc/ssl/certs/ca-certificates.crt",
                "DOD_ACCESS=directory",
                "DOD_HANDOFF=1",
                "DOD_EMBEDDED_PROXY=1",
                "DOD_CLINIC_RECEIPTS=1",
            ]
            if retired:
                env.append(
                    "DOD_RETIRED_TEST_HOST=" + site.profiles()[1].assigned("desktop")
                )
            answer = output(
                "systemd-run",
                "--quiet",
                "--pipe",
                "--collect",
                "--wait",
                "--unit=" + unit,
                *("--property=" + p for p in props),
                *("--setenv=" + v for v in env),
                "/usr/bin/python3",
                "-IB",
                "-c",
                PROBE,
            )
            result = json.loads(answer)
            check(
                result[:4]
                == [
                    records.site.fingerprint(),
                    len(records.desks),
                    status,
                    2 if status == 200 else 0,
                ]
                and re.fullmatch("[0-9a-f]{32}", result[4])
                and result[4] not in seen,
                "Wrong isolated broker response",
            )
            seen.add(result[4])

        def match_clients(change, current, outcome):
            if not clinical:
                return
            record = inputs["employees"][1]["registration"]
            pin = hashlib.sha256(
                json.dumps(record, sort_keys=True).encode()
            ).hexdigest()
            label = site.clinicians()[1].desktop
            body = {
                "original": base.fingerprint(),
                "candidate": site.fingerprint(),
                "outcome": outcome,
                "registrations": {label: pin},
            }
            try:
                change.clients(
                    current,
                    {**body, "registrations": {label: "0" * 64}},
                    trial,
                    lambda: users.get,
                )
            except ValueError:
                pass
            else:
                raise RuntimeError("Accepted the wrong registration")
            if outcome == "candidate":
                with patch.dict(users["2"], {"isEnrolledIn2Sv": False}):
                    try:
                        change.clients(current, body, trial, lambda: users.get)
                    except ValueError:
                        pass
                    else:
                        raise RuntimeError("Accepted unenrolled clinician")
            verified = change.clients(current, body, trial, lambda: users.get)
            check(
                verified.site == current and layout.hold.is_file(),
                "Clinic check opened access",
            )

        class Trial:
            fail = True

            def loaded(self, records):
                probe(records, 403)

            def stop(self):
                check(layout.hold.is_file(), "Missing hold")

            def drained(self, records, remaining=None):
                idle_manager()
                for d in records.desks.values():
                    check(clinic_uuid(str(d.vmid), prefix) == d.uuid, "Changed guest")

            def start(self, records):
                probe(records, 403)
                if records.site == site and self.fail:
                    self.fail = False
                    raise RuntimeError("injected reload failure")

        trial = Trial()
        probe(old, 302)
        with patch.object(policy, "SUSPENSIONS", cfg / "suspensions"):

            def verify_records(records):
                trial.drained(records)
                records.eligible(users.get)
                probe(records, 403)

            change = stage()
            try:
                change.load(change.prepare(base), trial)
            except RuntimeError as failure:
                check(str(failure) == "injected reload failure", "Unexpected failure")
            else:
                raise RuntimeError("Expected a rollback")
            check(layout.read(base) == files, "Rollback drift")
            match_clients(change, base, "original")
            probe(change.release(base, verify_records), 302)
            print(
                "PASS failure after broker load, held rollback and original redirect",
                flush=True,
            )
            change = stage()
            change.load(change.prepare(base), trial)
            match_clients(change, site, "candidate")
            live = change.release(site, verify_records)
            probe(live, 302 if clinical else 200)
            if clinical:
                revision = os.urandom(12).hex()
                target = next(d for d in live.desks.values() if d.vmid == int(vms[1]))
                marker = policy.suspension("2")
                roster.save(
                    marker,
                    {
                        "asset": asset(target),
                        "boot": Path("/proc/sys/kernel/random/boot_id")
                        .read_text()
                        .strip(),
                        "since": policy.now(),
                    },
                )
                users["2"]["suspended"] = True
                account = roster.account_ref(
                    live.desks, live.access["bindings"], target.email
                )
                roster.stage_removal(
                    root,
                    live.desks,
                    live.access,
                    live.clinic,
                    live.selected,
                    entry=entry,
                    proxy=proxy,
                    key=asset(target),
                    profile=scopes,
                    lookup=users.get,
                    site=site,
                    revision=revision,
                )
                change = activation.Transition(layout, root, revision, proxy, scopes)
                prior = layout.read(site)
                change.load(change.prepare(site), trial, removal=account)
                change.rollback(trial)
                check(
                    prior == layout.read(site) and marker.exists(),
                    "Removal rollback drift",
                )
                try:
                    change.release(site, lambda _: None)
                except ValueError:
                    pass
                else:
                    raise RuntimeError("Attempted to release suspended roster")
                change.load(
                    change.prepare(site, retry=True), trial, removal=account, retry=True
                )
                body = {
                    "original": site.fingerprint(),
                    "candidate": base.fingerprint(),
                    "outcome": "candidate",
                    "registrations": live.client_pins(base),
                    "removal": account,
                }
                change.clients(base, body, trial, lambda: users.get)
                current = change.release(base, verify_records)
                check(
                    current.fingerprint() == old.fingerprint() and marker.is_file(),
                    "Incomplete retirement",
                )
                # Re-present the old identity. No guest lookup or handoff should remain.
                users["2"]["suspended"] = False
                probe(current, 302, retired=True)
                print(
                    "PASS held removal, exact rollback, denied original release, retry and retired identity refusal",
                    flush=True,
                )
        check(len(seen) == (17 if clinical else 8), "Missing systemd invocation")
    idle_manager()
    check(
        baseline
        == output(
            "systemctl",
            "show",
            "-p",
            "InvocationID",
            "--value",
            "dod-workspace.service",
        ),
        "Live broker changed",
    )
    print(
        "PASS seventeen private brokers, held registration and removal, separate redirects, crossed accounts denied"
        if clinical
        else "PASS eight private broker invocations, loaded receipts, two released tiles, retained service unchanged"
    )


def main():
    check(os.geteuid() == 0, "Run on the isolated lab manager")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="192.0.2.0/30")
    parser.add_argument(
        "action",
        choices=(
            "create",
            "start",
            "check",
            "stop",
            "pressure",
            "pool",
            "catalog",
            "activation",
            "clinic-activation",
        ),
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
    if args.action in ("activation", "clinic-activation"):
        for vm in vms:
            stopped(vm)
        with open("/run/dod-install-employees.lock", "a") as install:
            fcntl.flock(install, fcntl.LOCK_EX | fcntl.LOCK_NB)
            activation_trial(vms, prefix, clinical=args.action == "clinic-activation")
    elif args.action in ("start", "pressure", "pool", "catalog"):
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
