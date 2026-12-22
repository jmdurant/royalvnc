"""Short, opt-in browser test over the Mac's existing private VPN. No DNS changes."""

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from pilot import controller_move as move
from pilot import deployment, operator_listener, workspace
from pilot.controller_move import require


def read(*args):
    return json.loads(
        workspace.output([operator_listener.TAILSCALE, *args], timeout=5),
        object_pairs_hook=deployment.unique,
    )


def select_peer(status, device):
    require(isinstance(device, str) and 0 < len(device) <= 64)
    (row,) = (peer for peer in status["Peer"].values() if peer["ID"] == device)
    require(
        row["Online"] is True
        and row["InNetworkMap"] is True
        and not row.get("Expired")
        and not row.get("ShareeNode")
        and row["OS"].casefold() in ("ios", "android")
    )
    (ip,) = (v for v in row["TailscaleIPs"] if ":" not in v)
    return str(deployment.gateway_address(ip))


def network(port, device):
    status = read("status", "--json")
    address = operator_listener.vpn_address(
        port, status, read("serve", "status", "--json")
    )
    if device is None:
        return address, None
    peer = select_peer(status, device)
    require(
        peer != address and read("whois", "--json", peer)["Node"]["StableID"] == device
    )
    return address, peer


def dns_preview(site, ip):
    """Exact A records for a private zone include. No wildcard, listener or writes."""
    addr = deployment.gateway_address(ip)
    names = site.plan()["dns"]
    require(
        site.assignment == "https"
        and not site.platform_ip
        and not site.application
        and len(names)
        == len(set(names))
        == len(deployment.ROLES) + len(site.additional_desktops)
    )
    return "".join(f"{name}. 60 IN A {addr}\n" for name in names)


def dns_check(site, ip, resolver):
    """Query a specific private resolver without the Mac's hosts overrides."""
    address = deployment.private_address(resolver)
    expected = set(site.plan()["dns"])
    for name in site.plan()["dns"]:
        for kind, rows in (("A", [ip]), ("AAAA", [])):
            response = subprocess.check_output(
                [
                    "/usr/bin/dig",
                    "@" + str(address),
                    "+time=2",
                    "+tries=1",
                    "+noall",
                    "+comments",
                    "+answer",
                    name + ".",
                    kind,
                ],
                text=True,
                timeout=5,
                stderr=subprocess.DEVNULL,
                env={"HOME": "/var/empty", "LC_ALL": "C"},
            )
            require("status: NOERROR," in response)
            answers = [
                row.split()
                for row in response.splitlines()
                if row and not row.startswith(";")
            ]
            if len(answers) != len(rows) or any(
                len(values) != 5
                or values[0] != name + "."
                or values[2:] != ["IN", kind, ip]
                for values in answers
            ):
                expected.discard(name)
    require(len(expected) == len(site.plan()["dns"]))
    print(
        "PASS private resolver returned only the Mac address for every configured browser name."
    )


def point(site, ip):
    """Resolve explicitly at the checked address without changing the Mac's hosts file."""
    checks = move.browser_checks()

    def fetch(host, path, method="GET"):
        return checks["request"](
            ipaddress.IPv4Address(ip), host, site, path, method=method
        )

    checks["entry"](site, fetch, direct=True)
    for path in ("/_pilot/site", "/_pilot/clinic", *deployment.CLINIC_READ_PATHS):
        require(fetch(site.host("clinic"), path)[0] == 403)


@contextlib.contextmanager
def browser_channel(app, seconds):
    # A private Unix socket prevents unrelated Mac listeners being substituted
    # for the pinned controller. The remote target is always its browser IP.
    ssh, host = app.controller_ssh()
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        path = Path(tmp) / "browser.sock"
        spec = f"{workspace.private_socket(path)}:127.0.0.3:{app.cfg.https_port}"
        args = [
            *ssh,
            "-L",
            spec,
            host,
            "printf 'ready\\n'; exec sleep " + str(seconds + 60),
        ]
        with subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                require(
                    select.select([child.stdout], [], [], 10)[0]
                    and child.stdout.readline(7) == b"ready\n"
                )
                require(
                    path.is_socket()
                    and not path.is_symlink()
                    and path.stat().st_uid == os.getuid()
                )
                yield path, child
            finally:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


async def stream(reader, writer):
    while True:
        data = await reader.read(65536)
        if not data:
            return
        writer.write(data)
        await writer.drain()


class Window:
    """Forward opaque TLS for one source at a time, with no queued admission."""

    def __init__(self, path, allowed):
        self.path = path
        self.allowed = allowed
        self.tasks = {}
        self.connected = False

    def accept(self, reader, writer):
        source = writer.get_extra_info("peername")
        if (
            not self.allowed
            or not source
            or source[0] != self.allowed
            or len(self.tasks) >= 24
        ):
            writer.close()
            return
        task = asyncio.create_task(self.connect(reader, writer))
        self.tasks[task] = writer
        task.add_done_callback(self.finished)

    def finished(self, task):
        writer = self.tasks.pop(task)
        writer.close()
        if not task.cancelled():
            task.result()

    async def connect(self, reader, writer):
        pipes = []
        remote = None
        try:
            incoming, remote = await asyncio.wait_for(
                asyncio.open_unix_connection(self.path), 3
            )
            self.connected = True
            pipes = [
                asyncio.create_task(stream(reader, remote)),
                asyncio.create_task(stream(incoming, writer)),
            ]
            await asyncio.wait(pipes, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, asyncio.TimeoutError):  # noqa: UP041 - macOS Python 3.9
            pass
        finally:
            writer.close()
            if remote:
                remote.close()
            for task in pipes:
                task.cancel()
            await asyncio.gather(*pipes, return_exceptions=True)

    async def close(self):
        self.allowed = None
        tasks = list(self.tasks)
        for task in tasks:
            self.tasks[task].close()
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def exercise(app, path, child, ip, peer, device, seconds):
    site = app.cfg
    window = Window(path, ip)
    server = await asyncio.start_server(
        window.accept,
        ip,
        site.https_port,
        family=socket.AF_INET,
        backlog=24,
        reuse_address=True,
    )
    async with server:
        try:
            (sock,) = server.sockets
            require(sock.getsockname() == (ip, site.https_port))
            await asyncio.wait_for(asyncio.to_thread(point, site, ip), 35)
            require(window.connected and child.poll() is None)
            await window.close()
            print(
                "PASS VPN self-check, trusted browser certificates, login discovery, employee redirects and private clinic denials.",
                flush=True,
            )
            if device is None:
                return
            require(
                peer
                and await asyncio.to_thread(network, site.https_port, device)
                == (ip, peer)
            )
            window.connected = False
            window.allowed = peer
            print(
                "One selected device may now open the normal bookmark. Sign out before this window closes.",
                flush=True,
            )

            async def monitor():
                while True:
                    await asyncio.sleep(4)
                    require(
                        deployment.load() == site
                        and workspace.Workspace(site).local == app.local
                        and child.poll() is None
                        and await asyncio.to_thread(network, site.https_port, device)
                        == (ip, peer)
                    )

            timer = asyncio.create_task(monitor())
            try:
                done, _ = await asyncio.wait([timer], timeout=seconds)
                if done:
                    timer.result()
            finally:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
            require(window.connected, "No connection from the selected device")
            print(
                "Observed a device connection. Verify the employee session separately."
            )
        finally:
            await window.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dns-preview",
        action="store_true",
        help="Print exact records for review on a private resolver",
    )
    parser.add_argument(
        "--check-dns",
        metavar="IP",
        help="Check a specified private resolver before the mobile test",
    )
    mode.add_argument(
        "--device",
        help="Exact mobile device stable ID from the operator's VPN inventory",
    )
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    require(60 <= args.seconds <= 600)
    os.umask(0o077)
    site = deployment.load()
    app = workspace.Workspace(site)
    require(
        app.local is not None and site.assignment == "https" and not site.platform_ip
    )
    ip, peer = network(site.https_port, args.device)
    if args.dns_preview:
        require(args.check_dns is None)
        print(dns_preview(site, ip), end="")
        return
    if args.check_dns:
        dns_check(site, ip, args.check_dns)
        if not args.device:
            return
    require(workspace.status_view.healthy(app.health()) and all(app.routes().values()))
    with browser_channel(app, args.seconds) as (path, child):
        asyncio.run(exercise(app, path, child, ip, peer, args.device, args.seconds))
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((ip, site.https_port))
    print("PASS temporary VPN listener closed.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Test stopped. Verify employee logout separately.")
    except (  # noqa: UP041 - macOS Python 3.9
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        OSError,
        subprocess.SubprocessError,
        asyncio.TimeoutError,
    ):
        sys.exit(
            "Mobile check stopped. Verify the Mac binding, VPN, device selection, private names and browser entry."
        )
