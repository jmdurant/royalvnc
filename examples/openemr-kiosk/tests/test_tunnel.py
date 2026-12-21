"""Cold boot ordering and per-guest tunnel assignment."""

import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from test_workspace import CLOUD, LOCAL

import endpoint
from broker.assign import install_identity
from maintenance.identity import asset


def link(*ips, kind="wireguard"):
    data = {
        "flags": ["UP"],
        "linkinfo": {"info_kind": kind},
        "addr_info": [{"family": "inet", "scope": "global", "local": ip} for ip in ips],
    }
    return CompletedProcess([], 0, stdout=json.dumps([data]))


class TunnelTests(unittest.TestCase):
    def test_waits_for_device_then_address(self):
        results = [CompletedProcess([], 1), link(), link(LOCAL.peer)]
        with (
            patch.object(endpoint.subprocess, "run", side_effect=results),
            patch.object(endpoint.time, "sleep") as sleep,
        ):
            self.assertEqual(endpoint.interface_address("wt0", wait=30), LOCAL.peer)
            self.assertEqual(sleep.call_count, 2)

    def test_bounded_wait_and_no_fallback(self):
        with (
            patch.object(endpoint.subprocess, "run", return_value=link()),
            patch.object(endpoint.time, "monotonic", side_effect=[0, 29.9, 30]),
            patch.object(endpoint.time, "sleep") as sleep,
            self.assertRaises(SystemExit),
        ):
            endpoint.interface_address("wt0", wait=30)
        sleep.assert_called_once()
        for result in (link(LOCAL.peer, kind="veth"), link(LOCAL.peer, CLOUD.peer), link("0.0.0.0")):
            with (
                patch.object(endpoint.subprocess, "run", return_value=result),
                patch.object(endpoint.time, "sleep") as sleep,
                self.assertRaises(SystemExit),
            ):
                endpoint.interface_address("wt0", wait=30)
            sleep.assert_not_called()

    def test_install_and_reinstall_pin_both_providers(self):
        for desk in (LOCAL, CLOUD):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                install_identity(folder, desk)
                install_identity(folder, desk)
                self.assertIn(
                    "DOD_EXPECTED_PEER=" + desk.peer,
                    (folder / "launcher").read_text().splitlines(),
                )
                self.assertEqual((folder / "asset").read_text().strip(), asset(desk))

    def test_legacy_upgrade_needs_matching_asset_and_assignment(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        launcher = folder / "launcher"
        identity = folder / "asset"
        legacy = (f"DOD_LAUNCH_HOST={LOCAL.host}\nDOD_ASSIGNEE={LOCAL.email}\n"
                  f"DOD_PROXY_IP={LOCAL.proxy}\n")
        launcher.write_text(legacy)
        for previous in (None, CLOUD):
            if previous:
                identity.write_text(asset(previous))
            with self.assertRaises(ValueError):
                install_identity(folder, LOCAL)
            self.assertEqual(launcher.read_text(), legacy)
        identity.write_text(asset(LOCAL))
        launcher.write_text(legacy.replace(LOCAL.host, CLOUD.host))
        with self.assertRaises(ValueError):
            install_identity(folder, LOCAL)
        launcher.write_text(legacy)
        install_identity(folder, LOCAL)
        self.assertEqual(launcher.read_text(), legacy + f"DOD_EXPECTED_PEER={LOCAL.peer}\n")
        self.assertEqual(launcher.stat().st_mode & 0o777, 0o600)
