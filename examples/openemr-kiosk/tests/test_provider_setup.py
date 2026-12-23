"""Exercise installer decisions without a running database or live pilot."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call

from pilot import provider_setup as provider


class ProviderSetupTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(redirect_stdout(io.StringIO()))
        self.setup = provider.Setup(folder)
        self.module = self.setup.module
        self.module.mkdir(parents=True)
        self.expected = {
            "openemr.bootstrap.php": b"module",
            "sql/table.sql": b"base",
            provider.MIGRATION: b"schema",
            "ModuleManagerListener.php": b"listener",
        }
        (self.module / "openemr.bootstrap.php").write_bytes(b"module")
        self.setup.action = Mock()
        self.setup.command = Mock()
        self.setup.hook = Mock()
        self.setup.verify = Mock()
        self.setup.status = Mock()
        self.setup.schemas = Mock()

    def test_fresh_install_uses_explicit_module_sql_if_console_skips_every_table(self):
        self.setup.status.side_effect = ["", "0\t0", "0\t1"]
        self.setup.schemas.side_effect = [set(), set(), provider.BASE_TABLES]
        self.setup.install(self.expected, fresh=True)
        self.assertEqual(
            self.setup.action.call_args_list,
            [call("discover"), call("install"), call("enable")],
        )
        self.assertEqual(
            self.setup.hook.call_args_list,
            [call("base"), call("install"), call("enable")],
        )
        self.setup.command.assert_called_once_with(
            *self.setup.php, str(self.module / provider.MIGRATION)
        )
        self.setup.verify.assert_called_once_with()

    def test_active_legacy_module_does_not_reregister_or_double_install(self):
        self.setup.status.side_effect = ["1\t0", "1\t1", "1\t1"]
        self.setup.schemas.side_effect = [
            set(),
            provider.BASE_TABLES,
            provider.BASE_TABLES,
        ]
        self.setup.install(self.expected)
        self.setup.install(self.expected)
        self.setup.action.assert_called_once_with("install")
        self.setup.hook.assert_called_once_with("install")
        self.setup.command.assert_called_once()
        self.assertEqual(self.setup.verify.call_count, 2)

    def test_unexpected_files_missing_code_and_links_stop_before_install(self):
        root = self.module / "openemr.bootstrap.php"
        root.unlink()
        for kind in ("missing", "different", "link", "extra"):
            with self.subTest(kind=kind):
                if kind == "different":
                    root.write_bytes(b"changed")
                if kind == "link":
                    root.unlink()
                    root.symlink_to(self.module.parent)
                if kind == "extra":
                    root.unlink()
                    root.write_bytes(b"module")
                    (self.module / "unexpected.php").touch()
                with self.assertRaises(ValueError):
                    self.setup.install(self.expected)
        self.setup.status.assert_not_called()
        self.setup.action.assert_not_called()

    def test_dont_patch_over_partially_installed_tables(self):
        self.setup.status.side_effect = ["1\t0", "1\t0", "1\t1"]
        partial = {"provider_licenses"}
        self.setup.schemas.side_effect = [partial, set(), partial, partial]
        with self.assertRaises(ValueError):
            self.setup.install(self.expected)
        self.setup.action.assert_not_called()
        with self.assertRaises(ValueError):
            self.setup.install(self.expected)
        self.setup.hook.assert_not_called()
        self.setup.command.assert_not_called()

    def test_readback_checks_module_acl_and_empty_queues(self):
        self.setup.status.return_value = "1\t1"
        self.setup.schemas.return_value = provider.TABLES

        def counts(table):
            if table.startswith("gacl_aco WHERE"):
                return 1
            if table == "insurance_payers":
                return 9
            return 0

        self.setup.count = Mock(side_effect=counts)
        provider.Setup.verify(self.setup)
        for changed in (
            "gacl_aco_map",
            "provider_provisioning_intent",
            "provider_onboarding_status",
        ):
            with self.subTest(changed=changed):
                self.setup.count.side_effect = lambda table, target=changed: (
                    1 if table.startswith(target) else counts(table)
                )
                with self.assertRaises(ValueError):
                    provider.Setup.verify(self.setup)
