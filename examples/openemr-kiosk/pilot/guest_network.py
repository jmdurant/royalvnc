"""A private Proxmox bridge and an isolated relay namespace per desktop."""

import json
import re
import subprocess
from pathlib import Path


def check(value, reason):
    if not value:
        raise ValueError(reason)


def output(*cmd, data=None, timeout=30):
    return subprocess.check_output(cmd, text=True, input=data, timeout=timeout).strip()


def devices():
    return Path("/sys/class/net")


def create_bridge(bridge, ns, link, gateway, bits):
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
        output("ip", "-n", ns, "addr", "add", f"{gateway}/{bits}", "dev", "uplink")
        output("ip", "-n", ns, "link", "set", "uplink", "up")
        check_bridge(bridge, ns, link, gateway, bits, None)
    except BaseException:
        for device in reversed(created):
            if (devices() / device).exists():
                output("ip", "link", "del", device)
        output("ip", "netns", "del", ns)
        raise


def check_bridge(bridge, ns, link, gateway, bits, vm):
    ports = {link}
    if vm is not None:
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
        == [(gateway, bits)],
        "Unexpected namespace interface",
    )
    check(
        output("ip", "netns", "exec", ns, "cat", "/proc/sys/net/ipv4/ip_forward")
        == "0",
        "Forwarding enabled",
    )


def release_bridge(bridge, ns, link, gateway, bits):
    check_bridge(bridge, ns, link, gateway, bits, None)
    check(not output("ip", "netns", "pids", ns), "Private relay still active")
    output("ip", "link", "del", link)
    output("ip", "link", "del", bridge)
    output("ip", "netns", "del", ns)


def secondary(site, label):
    """Resolve only a secondary VM selected by the private site profile."""
    matches = [m for m in site.profiles()[1:] if m.desktop == label]
    check(len(matches) == 1, "Expected exactly one secondary desktop")
    member = matches[0]
    check(
        member.bridge == f"vmbr{member.vmid}" and member.bridge != site.bridge,
        "Do not reuse the commissioned primary bridge",
    )
    return member


def clone_network(member):
    # No shared DHCP lease, default route, search domain or external resolver.
    return {
        "net0": "virtio,bridge=" + member.bridge,
        "ipconfig0": f"ip={member.guest_ip}/{member.subnet.prefixlen}",
        "nameserver": "127.0.0.1",
        "searchdomain": "example.invalid",
        "onboot": "0",
    }


def verify_devices(config):
    check(
        {k for k in config if re.fullmatch(r"(net|ipconfig)\d+", k)}
        == {"net0", "ipconfig0"}
        and not any(
            re.fullmatch(
                r"args|hookscript|cicustom|hostpci\d+|usb\d+|virtiofs\d+|cipassword", k
            )
            for k in config
        ),
        "Unexpected secondary desktop devices or inherited credentials",
    )


def verify_network(member, config):
    verify_devices(config)
    expected = clone_network(member)
    expected.pop("net0")
    check(
        all(str(config.get(k)) == v for k, v in expected.items())
        and re.fullmatch(
            r"virtio=(?:[0-9A-F]{2}:){5}[0-9A-F]{2},bridge=" + member.bridge,
            config["net0"],
        ),
        "Unexpected secondary desktop network",
    )


def verify_exclusive(member, inventory=Path("/etc/pve/nodes")):
    """On this single-node lab, a stopped neighbour is also a future bridge peer."""
    expected = inventory / member.node / "qemu-server" / f"{member.vmid}.conf"
    owners = []
    for pattern in ("*/qemu-server/*.conf", "*/lxc/*.conf"):
        for file in inventory.glob(pattern):
            for line in file.read_text().splitlines():
                if re.match(r"^net[0-9]+:", line) and re.search(
                    rf"(?:,|\s)bridge={member.bridge}(?:,|$)", line
                ):
                    owners.append(file)
    check(
        owners == [expected],
        "Another guest uses this bridge or the assigned VM is missing",
    )


def listeners(member, clinic_dir=None):
    """No path from an application guest to a clinic or the shared API relay."""
    services = [(member.controller_port, f"127.0.0.1:{member.controller_port}")]
    if member.application:
        check(clinic_dir is None, "Applications cannot use a clinic relay")
    else:
        check(clinic_dir is not None, "Missing per-VM clinic relay")
        services.append(
            (member.clinic_port, str(Path(clinic_dir) / f"{member.vmid}.sock"))
        )
    return services


CLINIC_GROUP = "dod-clinic-link"


def relay(namespace, address, port, upstream):
    """Listen inside the stand-alone namespace. Only the outbound socket is on the host."""
    import os
    import socket

    # Linux associates a socket with its creating namespace even after setns.
    # The child receives just the listener, drops privileges and proxies opaque TLS.
    with (
        open("/proc/self/ns/net", "rb") as host,
        open("/run/netns/" + namespace, "rb") as guest,
    ):
        os.setns(guest.fileno(), os.CLONE_NEWNET)
        try:
            listener = socket.create_server((address, port), backlog=32)
        finally:
            os.setns(host.fileno(), os.CLONE_NEWNET)
    with listener:
        return subprocess.Popen(
            [
                "/bin/sh",
                "-ec",
                (
                    "exec 3<&0; exec 0</dev/null; export LISTEN_FDS=1 LISTEN_PID=$$; "
                    'exec /usr/lib/systemd/systemd-socket-proxyd --connections-max=64 "$1"'
                ),
                "relay",
                upstream,
            ],
            stdin=listener,
            stdout=subprocess.DEVNULL,
            user="nobody",
            group="nogroup",
            # The relay has no login or broker privileges. Only the clinical
            # process can traverse the operator's setgid socket directory.
            extra_groups=(CLINIC_GROUP,) if upstream.startswith("/") else (),
            cwd="/",
            env={"PATH": "/usr/bin:/bin"},
        )


class GuestNetwork:
    def __init__(self, site, label, *, staged=False):
        self.member = secondary(site, label)
        self.staged = staged
        vm = str(self.member.vmid)
        self.ns = "dodvm" + vm
        self.args = (
            self.member.bridge,
            self.ns,
            "dodv" + vm,
            self.member.gateway,
            self.member.subnet.prefixlen,
        )
        self.proxies = []

    def open(self, clinic_dir=None):
        verify_exclusive(self.member)
        services = listeners(self.member, clinic_dir)
        create_bridge(*self.args)
        try:
            self.start_relays(services)
            self.verify(running=False)
        except BaseException:
            self.close()
            raise

    def start_relays(self, services):
        check(not self.proxies, "Relay already running")
        for port, target in services:
            self.proxies.append(relay(self.ns, self.member.gateway, port, target))

    def verify(self, *, running):
        check_bridge(*self.args, str(self.member.vmid) if running else None)
        check(
            self.proxies and all(p.poll() is None for p in self.proxies),
            "Private relay failed",
        )

    def stop_relays(self):
        for proc in self.proxies:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
        self.proxies.clear()

    def close(self):
        self.stop_relays()
        release_bridge(*self.args)
