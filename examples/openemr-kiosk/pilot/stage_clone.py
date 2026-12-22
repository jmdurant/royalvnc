"""Stage a stopped full desktop on the single-node Arm64 Mac pilot."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

from pilot import deployment, guest_network
from pilot.guest_network import check, output
from proxmox.provision import admin_key, validate_template

IMAGES = Path("/var/lib/vz/images")
RECORDS = Path("/root/dod-full-clones")


def phase(name):
    print("step=" + name, file=sys.stderr, flush=True)


def read(*args):
    return json.loads(
        output(*args, "--output-format", "json"), object_pairs_hook=deployment.unique
    )


def config(member, vm):
    return read("pvesh", "get", f"/nodes/{member.node}/qemu/{vm}/config")


def grant(rows, roles, primary, target, token):
    """Reproduce only the current wake pair and its exact three rights."""
    from pilot.employees import WAKE_RIGHTS

    user, key = token.split("!")
    check(
        re.fullmatch(r"[\w.-]+@[\w.-]+", user) and re.fullmatch(r"[\w.-]+", key),
        "Unexpected wake identifier",
    )
    source = [r for r in rows if r["path"] == f"/vms/{primary}"]
    check(
        len(source) == 2
        and {(r["type"], r["ugid"]) for r in source}
        == {("user", user), ("token", token)},
        "Unexpected primary grants",
    )
    (name,) = {r["roleid"] for r in source}
    (role,) = [r for r in roles if r["roleid"] == name]
    check(
        re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", name)
        and set(role["privs"].split(",")) == WAKE_RIGHTS,
        "Unexpected wake role",
    )
    check(
        not any(r["path"] in ("/", "/vms", f"/vms/{target}") for r in rows),
        "Existing or inherited ACL",
    )
    return {"users": user, "tokens": token, "roles": name, "propagate": "0"}


def disks(fields, vm, *, template):
    result = {}
    for device in ("scsi0", "efidisk0"):
        name = fields[device].split(",")[0]
        prefix = "base" if template else "vm"
        check(
            re.fullmatch(rf"local:{vm}/{prefix}-{vm}-disk-\d+\.qcow2", name),
            "Unexpected local disk",
        )
        path = IMAGES / name.split(":")[1]
        check(
            path.resolve(strict=True) == path
            and str(path) == output("pvesm", "path", name),
            "Check disk ownership",
        )
        info = json.loads(output("qemu-img", "info", "--output=json", str(path)))
        check(
            info["format"] == "qcow2"
            and not {"backing-filename", "full-backing-filename"}.intersection(info)
            and not info.get("snapshots"),
            "Expected independent qcow2 disk",
        )
        size = info["virtual-size"]
        check(type(size) is int and size > 0, "Invalid size")
        result[device] = {"size": size}
        if template:
            with path.open("rb") as disk:
                result[device]["sha256"] = hashlib.file_digest(
                    disk, "sha256"
                ).hexdigest()
    return result


def budget(sizes):
    return 1024 + (sum(d["size"] for d in sizes.values()) + 1048575) // 1048576


def room(sizes, reserve, mac, manager):
    need = budget(sizes)
    check(
        all(type(v) is int and v > 0 for v in (reserve, mac, manager))
        and min(mac, manager) > reserve + need,
        "Insufficient storage for full clone",
    )
    return need


def available(candidate, member, inventory=Path("/etc/pve/nodes")):
    vm = str(member.vmid)
    net = guest_network.GuestNetwork(candidate, member.desktop)
    check(
        str(read("pvesh", "get", "/cluster/nextid", "--vmid", vm)) == vm
        and not os.path.lexists(IMAGES / vm),
        "VM number in use",
    )
    check(
        not any(
            os.path.lexists(p)
            for p in (
                guest_network.devices() / member.bridge,
                guest_network.devices() / net.args[2],
                Path("/run/netns") / net.ns,
            )
        ),
        "Existing network",
    )
    for kind in ("qemu-server", "lxc"):
        for path in inventory.glob(f"*/{kind}/*.conf"):
            for line in path.read_text().splitlines():
                if re.match(r"^(?:ipconfig|net)\d+:", line):
                    check(
                        not re.search(
                            rf"(?:,|\s)(?:bridge={member.bridge}|ip={re.escape(member.guest_ip)})(?:,|/|$)",
                            line,
                        ),
                        "Reserved IP or bridge",
                    )


def options(values):
    return [arg for k, v in values.items() for arg in ("--" + k, str(v))]


def plan(current, candidate, member, key, request):
    from pilot import employees, enrollment

    phase("installed-site")
    check(
        callable(getattr(employees, "wake_permissions", None)),
        "Update the manager tools first",
    )
    desks = enrollment.bindings(current)
    enrollment.unused(member)
    phase("guest-availability")
    verifying = request.get("verify") is not None
    if not verifying:
        available(candidate, member)
        check(
            not os.path.lexists(RECORDS / str(member.vmid)), "Review previous attempt"
        )
    phase("template")
    source = config(member, member.template)
    validate_template(source)
    guest_network.verify_devices(source)
    check(
        source["arch"] == "aarch64"
        and source["net0"].endswith(",bridge=" + current.bridge)
        and str(source["ciupgrade"]) == "0"
        and enrollment.power(str(member.template)) == "status: stopped",
        "Check source template",
    )
    check(
        {
            k
            for k in source
            if re.fullmatch(
                r"(?:scsi|ide|sata|virtio|unused|serial|tpmstate|efidisk|parallel|audio)\d+",
                k,
            )
        }
        == {"scsi0", "efidisk0", "scsi2", "serial0"}
        and source["serial0"] == "socket"
        and source["vga"] == "serial0"
        and "ivshmem" not in source,
        "Check template devices",
    )
    sizes = disks(source, member.template, template=True)
    phase("storage")
    manager_free = shutil.disk_usage(IMAGES).free // 1048576
    need = budget(sizes)
    check(
        min(request["mac"], manager_free) > request["reserve"] > 0,
        "Check storage reserve",
    )
    if not verifying:
        room(sizes, request["reserve"], request["mac"], manager_free)
    phase("wake-permissions")
    api = employees.provider().api
    token = api.headers["Authorization"].split("=", 2)[1]
    rows = read("pveum", "acl", "list")
    path = f"/vms/{member.vmid}"
    acl = grant(
        [r for r in rows if not verifying or r["path"] != path],
        read("pveum", "role", "list"),
        current.vmid,
        member.vmid,
        token,
    )
    if verifying:
        agree(rows, path, acl)
    record = {
        "site": current.fingerprint(),
        "candidate": candidate.fingerprint(),
        "assignments": sorted(d.uuid for d in desks),
        "template": source["digest"],
        "disks": sizes,
        "required_mib": need,
        "reserve": request["reserve"],
        "wake": enrollment.digest(acl),
        "operator": enrollment.digest(key),
        "vmid": member.vmid,
    }
    return record, source, acl


def agree(rows, path, acl):
    active = [r for r in rows if r["path"] == path]
    check(
        len(active) == 2
        and {(r["type"], r["ugid"], r["roleid"], r["propagate"]) for r in active}
        == {
            ("user", acl["users"], acl["roles"], 0),
            ("token", acl["tokens"], acl["roles"], 0),
        },
        "Unexpected target permissions",
    )


def verify(current, candidate, member, record):
    """Recheck a stopped, recorded clone without changing any VM or grant."""
    from pilot import enrollment, roster

    folder = RECORDS / str(member.vmid)
    roster.check_file(folder, folder=True)
    check(roster.private(folder / "review.json") == record, "Staging record changed")
    pin = roster.private(folder / "clone.json")
    check(
        enrollment.review(current, candidate, require_capacity=False)["guests"]
        == [pin],
        "Review clone configuration",
    )
    sizes = disks(config(member, member.vmid), member.vmid, template=False)
    check(
        all(d["size"] == record["disks"][k]["size"] for k, d in sizes.items()),
        "Disk size changed",
    )
    return pin


def create(current, candidate, member, keyfile, record, source, acl):
    from pilot import enrollment, roster

    vm = str(member.vmid)
    folder = RECORDS / vm
    RECORDS.mkdir(mode=0o700, exist_ok=True)
    roster.check_file(RECORDS, folder=True)
    folder.mkdir(mode=0o700)
    roster.save(folder / "review.json", record)
    phase("clone")
    check(config(member, member.template) == source, "Template changed")
    output(
        "qm",
        "clone",
        str(member.template),
        vm,
        "--full",
        "1",
        "--name",
        member.guest,
        timeout=600,
    )
    phase("identity")
    child = config(member, vm)
    mac = child["net0"].split(",")[0]
    check(
        re.fullmatch(r"virtio=(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac)
        and mac != source["net0"].split(",")[0]
        and child["smbios1"] != source["smbios1"]
        and child["name"] == member.guest
        and enrollment.power(vm) == "status: stopped"
        and not {"template", "lock"}.intersection(child),
        "Invalid new VM",
    )
    phase("isolate")
    values = guest_network.clone_network(member)
    values["net0"] = mac + ",bridge=" + member.bridge
    output(
        "qm",
        "set",
        vm,
        "--digest",
        child["digest"],
        "--sshkeys",
        str(keyfile),
        *options(values),
    )
    phase("clone-check")
    saved = config(member, vm)
    check(
        saved["net0"] == values["net0"]
        and saved["smbios1"] == child["smbios1"]
        and unquote(saved["sshkeys"]).strip() == admin_key(keyfile),
        "Unexpected clone identity or operator",
    )
    pin = enrollment.inspect_clone(member)
    verified = disks(saved, vm, template=False)
    check(
        all(d["size"] == record["disks"][k]["size"] for k, d in verified.items())
        and pin["uuid"] not in record["assignments"]
        and enrollment.power(vm) == "status: stopped",
        "Unexpected clone",
    )
    roster.save(folder / "clone.json", pin)
    phase("wake-acl")
    check(
        grant(
            read("pveum", "acl", "list"),
            read("pveum", "role", "list"),
            current.vmid,
            member.vmid,
            acl["tokens"],
        )
        == acl,
        "Grants changed",
    )
    output("pveum", "acl", "modify", "/vms/" + vm, *options(acl))
    phase("enrollment-review")
    agree(read("pveum", "acl", "list"), "/vms/" + vm, acl)
    check(verify(current, candidate, member, record) == pin, "Unexpected clone")
    roster.save(folder / "verified.json", pin)
    return pin


def manager():
    from pilot import enrollment

    os.umask(0o077)
    phase("profile")
    request = json.loads(
        sys.stdin.buffer.read(20000), object_pairs_hook=deployment.unique
    )
    current = deployment.load(deployment.MANAGER, owner=0)
    check(current.fingerprint() == request["current"], "Unexpected current deployment")
    candidate = deployment.parse(request["candidate"])
    (member,) = enrollment.additions(current, candidate)
    with (
        open("/run/dod-clinic-guests.lock", "a") as lock,
        tempfile.TemporaryDirectory(dir="/run") as temp,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        keyfile = Path(temp) / "operator.pub"
        keyfile.write_text(request["key"])
        check(admin_key(keyfile) == request["key"], "Check operator key")
        with enrollment.employee_lock():
            record, source, acl = plan(
                current, candidate, member, request["key"], request
            )
            review = enrollment.digest(record)
            reply = {
                "review": review,
                "vmid": member.vmid,
                "required_mib": record["required_mib"],
                "disks": record["disks"],
            }
            if request["verify"] is not None:
                phase("verify")
                check(
                    request["apply"] is None and request["verify"] == review,
                    "Different review",
                )
                reply["guest"] = verify(current, candidate, member, record)
            elif request["apply"] is not None:
                phase("review-digest")
                check(review == request["apply"], "New review required")
                reply["guest"] = create(
                    current, candidate, member, keyfile, record, source, acl
                )
            print(json.dumps(reply))


def main():
    from pilot import controller_move, workspace

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--ssh-public-key", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply",
        metavar="REVIEW",
        help="Create exactly the reviewed clone, leaving it stopped",
    )
    mode.add_argument(
        "--verify",
        metavar="REVIEW",
        help="Recheck the saved clone without provisioning or changing permissions",
    )
    args = parser.parse_args()
    selected = args.apply if args.apply is not None else args.verify
    if selected is not None and not re.fullmatch("[a-f0-9]{64}", selected):
        parser.error("Supply the full staging digest")
    current = deployment.load()
    candidate = deployment.load(args.candidate)
    before = current.profiles()
    if candidate.profiles()[:-1] != before:
        parser.error("Append exactly one desktop to the active site")
    app = workspace.Workspace(current)
    capacity = app.storage()
    payload = {
        "current": current.fingerprint(),
        "candidate": candidate.settings(),
        "key": admin_key(args.ssh_public_key),
        "mac": capacity["mac_mib"],
        "reserve": capacity["reserve_mib"],
        "apply": args.apply,
        "verify": args.verify,
    }
    helpers = Path(__file__).with_name("enrollment.py").read_bytes()
    script = Path(__file__).read_bytes()
    loader = f"""import sys,types,pilot
pilot.enrollment=types.ModuleType('pilot.enrollment')
sys.modules['pilot.enrollment']=pilot.enrollment
exec(compile(sys.stdin.buffer.read({len(helpers)}),'enrollment.py','exec'),pilot.enrollment.__dict__)
exec(compile(sys.stdin.buffer.read({len(script)}),'stage_clone.py','exec'),{{'__name__':'manager_stage'}})"""
    command = "cd /opt/dod-workspace && " + shlex.join(
        ["sudo", "-n", "/usr/bin/python3", "-Bu", "-c", loader]
    )
    reply = json.loads(
        controller_move.remote(
            (app.manager_ssh(), current.node),
            command,
            data=helpers + script + json.dumps(payload).encode(),
            timeout=900,
        )
    )
    check(
        reply["vmid"] == candidate.profiles()[-1].vmid
        and re.fullmatch("[a-f0-9]{64}", reply["review"]),
        "Unexpected staging review",
    )
    print(
        "Template",
        current.template,
        "to VM",
        reply["vmid"],
        "maximum disk budget including overhead (MiB)",
        reply["required_mib"],
    )
    for k, v in reply["disks"].items():
        print(k, "SHA-256", v["sha256"])
    if selected:
        check(
            reply["review"] == selected and reply["guest"]["vmid"] == reply["vmid"],
            "Review changed",
        )
        print("Stopped full clone UUID", reply["guest"]["uuid"])
    else:
        print("Review digest", reply["review"])


if __name__ == "manager_stage":
    manager()
elif __name__ == "__main__":
    main()
