"""Check opt-in phone access without a live employee or changing DNS."""

import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from pilot import mobile_check as mobile


class MobileTests(unittest.TestCase):
    def setUp(self):
        self.ip = "100.77.40.3"
        self.device = "test-device"
        self.peer = {
            "ID": self.device,
            "Online": True,
            "InNetworkMap": True,
            "OS": "iOS",
            "TailscaleIPs": ["100.77.40.4", "fd7a::3"],
        }
        self.status = {
            "BackendState": "Running",
            "Self": {"Online": True, "TailscaleIPs": [self.ip]},
            "Peer": {"one": self.peer},
        }

    def check(self, device=None, *, serve=None, match=True):
        def query(op, *args):
            if op == "status":
                return self.status
            if op == "serve":
                return {} if serve is None else serve
            self.assertEqual((op, args), ("whois", ("--json", "100.77.40.4")))
            return {"Node": {"StableID": self.device if match else "different"}}

        with patch.object(mobile, "read", side_effect=query):
            return mobile.network(22344, device)

    def test_private_dns_covers_only_the_requested_site_and_all_desktops(self):
        d = mobile.deployment
        site = replace(
            d.load(
                Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
            ),
            assignment="https",
            zone="example.org",
            domain="pilot.example.org",
            desktop="staff",
            additional_desktops=(
                d.Application(
                    "office", 3425, "10.96.91.45", "Billing", "Office employees"
                ),
            ),
        )
        preview = mobile.dns_preview(site, self.ip)
        self.assertEqual(
            preview.splitlines(),
            [name + ". 60 IN A " + self.ip for name in site.plan()["dns"]],
        )
        self.assertEqual(len(preview.splitlines()), 5)

        def reply(cmd, **kwargs):
            self.assertEqual(cmd[1], "@10.0.0.3")
            prefix = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1234\n"
            if cmd[-1] == "AAAA":
                return prefix
            return prefix + cmd[-2] + " 12 IN A " + self.ip + "\n"

        with patch.object(
            mobile.subprocess, "check_output", side_effect=reply
        ) as query:
            mobile.dns_check(site, self.ip, "10.0.0.3")
            self.assertEqual(query.call_count, 10)
            with self.assertRaises(ValueError):
                mobile.dns_check(site, self.ip, "8.8.8.8")
            self.assertEqual(query.call_count, 10)
            for bad in ("empty", "alias", "stale", "ipv6", "servfail"):

                def altered(cmd, *, flaw=bad, **kwargs):
                    response = reply(cmd)
                    if not cmd[-2].startswith("office."):
                        return response
                    if flaw == "empty":
                        return response.splitlines()[0]
                    if flaw == "alias":
                        return response + cmd[-2] + " 60 IN CNAME other.invalid.\n"
                    if flaw == "stale":
                        return response.replace(self.ip, "100.77.44.66")
                    if flaw == "ipv6":
                        return response + (
                            cmd[-2] + " 60 IN AAAA fd00::1" if cmd[-1] == "AAAA" else ""
                        )
                    return response.replace("NOERROR", "SERVFAIL")

                query.side_effect = altered
                with self.assertRaises(ValueError):
                    mobile.dns_check(site, self.ip, "10.0.0.3")

    def test_no_automatic_phone_selection_or_shared_port(self):
        self.assertEqual(self.check(), (self.ip, None))
        for port in (
            {"TCP": {"22344": {}}},
            {"AllowFunnel": {"host:22344": True}},
            {"Web": {"other:22344": {}}},
            {"TCP": []},
            {"Web": True},
        ):
            with self.assertRaises(ValueError):
                self.check(serve=port)

    def test_one_pinned_online_mobile_only(self):
        self.assertEqual(self.check(self.device), (self.ip, "100.77.40.4"))
        with self.assertRaises(ValueError):
            self.check(self.device, match=False)
        for wrong in (
            {"ID": "other"},
            {"Expired": True},
            {"ShareeNode": True},
            {"Online": False},
            {"InNetworkMap": False},
            {"OS": "linux"},
            {"TailscaleIPs": ["10.1.1.1"]},
            {"TailscaleIPs": [self.ip]},
            {"TailscaleIPs": ["100.77.40.5", "100.77.40.4"]},
        ):
            with patch.dict(self.peer, wrong), self.assertRaises(ValueError):
                self.check(self.device)
        with patch.dict(self.peer, OS="android"):
            self.assertEqual(self.check(self.device), (self.ip, "100.77.40.4"))
        self.status["Peer"]["duplicate"] = self.peer
        with self.assertRaises(ValueError):
            self.check(self.device)


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def test_excluded_sources_cannot_connect_and_ending_closes_live_streams(self):
        contacts = []

        async def hold(reader, writer):
            contacts.append(writer)
            writer.write(await reader.readexactly(4))
            await writer.drain()
            await reader.read()
            writer.close()

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "browser.sock"
            window = mobile.Window(path, "100.77.40.4")
            async with (
                await asyncio.start_unix_server(hold, path),
                await asyncio.start_server(window.accept, "127.0.0.1", 0) as server,
            ):
                addr = server.sockets[0].getsockname()

                async def rejected():
                    reader, writer = await asyncio.open_connection(*addr)
                    self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
                    writer.close()
                    await writer.wait_closed()

                await rejected()
                self.assertEqual(contacts, [])
                window.allowed = addr[0]
                reader, writer = await asyncio.open_connection(*addr)
                writer.write(b"test")
                await writer.drain()
                self.assertEqual(
                    await asyncio.wait_for(reader.readexactly(4), 2), b"test"
                )
                await window.close()
                self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
                writer.close()
                await writer.wait_closed()
                await rejected()
                self.assertEqual(len(contacts), 1)
                await asyncio.wait_for(contacts[0].wait_closed(), 2)
                self.assertFalse(window.tasks)
