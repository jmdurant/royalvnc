"""Operator snapshots include only display-safe, explicitly typed fields."""

import json
import stat
import tempfile
import unittest
from pathlib import Path

from pilot import status_view


class StatusViewTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.checks = {**dict.fromkeys(status_view.CHECKS, True), "vm": "stopped"}
        self.report = {"checked": 123, "checks": self.checks}

    def test_sleep_is_expected_but_unknown_missing_and_non_boolean_fail(self):
        self.assertEqual(len(status_view.CHECKS), 19)
        self.assertTrue(status_view.healthy(self.checks))

    def test_storage_warning_never_changes_desktop_readiness(self):
        values = {
            "checked": 123,
            "mac_mib": 1024,
            "manager_mib": 4096,
            "reserve_mib": 1024,
        }
        for change, expected in (
            ({}, False),
            ({"mac_mib": 1023}, True),
            ({"manager_mib": 0}, True),
        ):
            self.report["storage"] = {
                **values,
                **change,
                "path": "private",
                "low": not expected,
            }
            storage = status_view.payload(self.report)["storage"]
            self.assertIs(storage["low"], expected)
            self.assertNotIn("path", storage)
            self.assertTrue(status_view.healthy(self.checks))
        for change in (
            {"reserve_mib": 0},
            {"mac_mib": True},
            {"manager_mib": -1},
            {"checked": "private"},
        ):
            self.report["storage"] = values | change
            self.assertIsNone(status_view.payload(self.report)["storage"])

    def test_employee_counts_are_consistent_and_omit_identity_data(self):
        row = {
            "checked": 111,
            "assigned": 3,
            "approved": 1,
            "unavailable": 1,
            "suspended": 1,
            "selected": 2,
            "eligible": 1,
            "running": 2,
            "warm": 1,
        }
        self.report["employees"] = {**row, "email": "private"}
        self.assertEqual(status_view.payload(self.report)["employees"], row)
        self.report["employees"]["roster_pending"] = True
        self.assertTrue(status_view.payload(self.report)["employees"]["roster_pending"])
        self.report["employees"]["maintenance"] = 1
        self.assertEqual(
            status_view.payload(self.report)["employees"]["maintenance"], 1
        )
        for update in (
            {"maintenance": True},
            {"maintenance": 4},
            {"maintenance": -1},
            {"roster_pending": "private"},
            {"warm": True},
            {"warm": 2},
            {"running": 0},
            {"selected": 4},
            {"eligible": 2},
            {"approved": 2},
            {"suspended": -1},
            {"checked": "private"},
        ):
            self.report["employees"] = {**row, **update}
            self.assertIsNone(status_view.payload(self.report)["employees"])

    def test_warmup_budget_only_includes_plausible_aggregate_counts(self):
        row = {
            "checked": 110,
            "assigned": 2,
            "approved": 2,
            "unavailable": 0,
            "suspended": 0,
            "running": 0,
            "selected": 2,
            "eligible": 2,
            "warm": 0,
        }
        budget = {
            "available_mib": 3400,
            "reserve_mib": 1024,
            "max_running": 1,
            "startable": 1,
            "deferred": 1,
        }
        report = {**row, "capacity": {**budget, "identity": "private"}}
        self.assertEqual(status_view.employees(report)["capacity"], budget)
        for change in (
            {"available_mib": 1024},
            {"reserve_mib": 0},
            {"deferred": False},
            {"startable": 2, "deferred": 0},
            {"deferred": 0},
            {"max_running": 9},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                status_view.employees({**row, "capacity": {**budget, **change}})

    def test_running_and_invalid_results(self):
        self.assertTrue(status_view.healthy({**self.checks, "vm": "running"}))
        for change in (
            {"vm": "paused"},
            {"directory": 1},
            {"clinic_binding": "true"},
            {"guest": False},
        ):
            self.assertFalse(status_view.healthy({**self.checks, **change}))
        self.checks.pop("manager")
        self.assertFalse(status_view.healthy(self.checks))
        self.assertFalse(
            status_view.payload(self.report)["groups"]["Desktop services"][
                "Proxmox manager"
            ]
        )

    def test_assignment_report_cannot_outlive_a_power_change(self):
        self.report["employees"] = {
            "checked": 110,
            "assigned": 1,
            "approved": 1,
            "unavailable": 0,
            "suspended": 0,
            "running": 0,
            "selected": 1,
            "eligible": 1,
            "warm": 0,
        }
        self.assertIsNotNone(status_view.payload(self.report)["employees"])
        self.checks["vm"] = "running"
        self.assertIsNone(status_view.payload(self.report)["employees"])
        self.report["employees"].update(running=1, warm=1)
        self.assertEqual(status_view.payload(self.report)["employees"]["warm"], 1)
        self.checks["vm"] = "stopped"
        self.assertIsNone(status_view.payload(self.report)["employees"])

    def test_proxy_failures_survive_recovery_and_expire_after_one_hour(self):
        samples = status_view.proxy_history(None, 1000, {"proxy_source": False})
        samples = status_view.proxy_history(samples, 1022, {})
        self.report.update(checked=1045, proxy_history=samples)
        self.assertEqual(
            status_view.payload(self.report)["proxy"],
            {
                "since": 1000,
                "missing": 1,
                "last_missing": 1000,
                "unknown": 1,
                "samples": 3,
            },
        )
        self.report["checked"] = 4600
        self.assertIsNone(status_view.payload(self.report)["proxy"]["last_missing"])
        self.report["checked"] = 950
        self.assertEqual(status_view.payload(self.report)["proxy"]["samples"], 1)

    def test_expiry_requires_valid_date_and_skips_unavailable_reports(self):
        self.report["certificates"] = {
            "checked": 123,
            "controller": {"expires_utc": "2023-12-14T22:13:20Z"},
            "proxy": {"expires_utc": "2023-12-14T22:13:21Z"},
        }
        self.assertEqual(
            status_view.payload(self.report)["certificates"]["controller"], 1702592000
        )
        for invalid in ({"pending": True}, {"error": "SSH args"}, {}, None):
            self.report["certificates"] = invalid
            self.report["advisories"] = invalid
            model = status_view.payload(self.report)
            self.assertIsNone(model["certificates"])
            self.assertIsNone(model["advisories"])

    def test_mac_certificates_require_the_browser_expiry_and_hide_server_names(self):
        self.report["local_controller"] = True
        item = {"expires_utc": "2027-01-19T20:57:48Z", "host": "private-host"}
        self.report["certificates"] = {
            "checked": 123,
            "controller": item,
            "proxy": item,
        }
        self.assertIsNone(status_view.payload(self.report)["certificates"])
        self.report["certificates"]["browser"] = item
        model = status_view.payload(self.report)
        self.assertTrue(model["local_controller"])
        self.assertEqual(
            model["certificates"]["browser"], model["certificates"]["controller"]
        )
        self.assertNotIn("private-host", json.dumps(model))
        self.report["local_controller"] = "private-host"
        self.assertFalse(status_view.payload(self.report)["local_controller"])
        self.assertNotIn("browser", status_view.payload(self.report)["certificates"])

    def test_private_atomic_page_omits_probe_details(self):
        marker = "</script><script>private_marker()</script>"
        self.checks.update(vm=marker, manager=marker, unexpected=marker)
        self.report.update(email=marker, advisories={"error": marker})
        self.report["proxy_history"] = [[1, marker], [2, "verified", marker]]
        status_view.publish(self.folder, self.report)
        page = self.folder / "OpenEMR Status.html"
        self.assertEqual(stat.S_IMODE(page.stat().st_mode), 0o600)
        text = page.read_text()
        self.assertNotIn("private_marker", text)
        self.assertNotIn("/* STATUS */", text)
        model = json.JSONDecoder().raw_decode(text.split("const data = ", 1)[1])[0]
        self.assertEqual(model["vm"], "unknown")
        self.assertIsNone(model["advisories"])
        self.assertEqual(model["proxy"]["samples"], 1)
        self.report["checked"] = "unsafe"
        with self.assertRaises(ValueError):
            status_view.publish(self.folder, self.report)
        self.assertEqual(page.read_text(), text)
        self.assertEqual(list(self.folder.iterdir()), [page])
