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


def main():
    check(os.geteuid() == 0, "Run on the isolated lab manager")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="192.0.2.0/30")
    parser.add_argument("action", choices=("create", "start", "check", "stop"))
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
        if args.action == "start":
            stopped(vm)
    if args.action == "start":
        available = int(
            Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]
        )
        check(available > 3050000, "Insufficient free RAM on the manager")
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
