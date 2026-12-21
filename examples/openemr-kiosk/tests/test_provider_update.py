"""Provider deployment safety. No running pilot or credentials required."""

import base64
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, call, patch

from pilot import clinic, deployment, observe, workspace

PILOT = Path(__file__).resolve().parents[1] / "pilot"
with patch.dict(
    sys.modules,
    deployment=deployment,
    clinic=clinic,
    observe=observe,
    workspace=workspace,
):
    cutover = runpy.run_path(str(PILOT / "cutover.py"))
    with patch.dict(
        sys.modules, cutover=Mock(verify_inventory=cutover["verify_inventory"])
    ):
        command = runpy.run_path(str(PILOT / "deploy-search"))


class ProviderUpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Mock()
        self.cfg = self.app.cfg
        self.full = self.root / "full"
        self.search = self.root / "search"
        self.before = (
            "openid api:oemr api:port api:fhir user/Patient.read user/Observation.write"
        )
        self.after = self.before.split(" user/Observation")[0]
        self.manifest = {
            "version": 1,
            "provider": {
                "role": "user",
                "registration": "per_install_private",
                "scopes": self.before.split() + ["offline_access"],
            },
        }
        self.limited = command["LIMIT"](self.manifest)
        for directory, manifest in (
            (self.full, self.manifest),
            (self.search, self.limited),
        ):
            directory.mkdir()
            (directory / "revision").write_text("a" * 40)
            (directory / command["MANIFEST"]).write_text(json.dumps(manifest))
            (directory / "desktop_on_demand_provider_web.json").write_text(
                json.dumps({"webBasePath": "/site/"})
            )
        self.current = {
            "site/main.dart.js": b"full",
            "site/main.dart.wasm": b"full",
            "site/index.html": b"same",
        }
        self.new = {
            **self.current,
            "site/main.dart.js": b"search",
            "site/main.dart.wasm": b"search",
        }
        self.files = Mock(
            side_effect=lambda path, *_: self.current if path == self.full else self.new
        )
        self.env = command["prepare"].__globals__
        self.enterContext(patch.dict(self.env, web_files=self.files))
        self.enterContext(patch.multiple(clinic, BASE=self.root, LAB=self.root))
        (self.root / "scopes").write_text(self.before)
        (self.root / "clinic.py").write_bytes(b"previous")

    def test_restore_reverses_files_and_scopes_without_extra_payload(self):
        update = command["prepare"](self.full, self.search, self.cfg, False)
        reverse = command["prepare"](self.full, self.search, self.cfg, True)
        self.assertEqual(update["old"], reverse["new"])
        self.assertEqual(update["new"], reverse["old"])
        self.assertEqual(
            json.loads(update["next_profile"]), reverse["expected_profile"]
        )
        self.assertEqual(json.loads(reverse["next_profile"]), self.manifest)
        self.assertEqual(
            set(update["changes"]), {"site/main.dart.js", "site/main.dart.wasm"}
        )
        self.assertEqual(
            base64.b64decode(update["changes"]["site/main.dart.js"]), b"search"
        )

    def test_drift_or_mismatched_build_is_rejected(self):
        for name in ("site/index.html", "site/extra.js", "other/main.dart.js"):
            with (
                self.subTest(path=name),
                patch.dict(self.new, {name: b"changed"}),
                self.assertRaises(ValueError),
            ):
                command["prepare"](self.full, self.search, self.cfg, False)
        self.new["site/main.dart.wasm"] = b"full"
        with self.assertRaises(ValueError):
            command["prepare"](self.full, self.search, self.cfg, False)
        (self.search / "revision").write_text("b" * 40)
        self.files.reset_mock()
        with self.assertRaises(ValueError):
            command["prepare"](self.full, self.search, self.cfg, False)
        self.files.assert_not_called()

    def test_higher_permissions_in_search_manifest_stop_before_staging(self):
        (self.search / command["MANIFEST"]).write_text(json.dumps(self.manifest))
        with self.assertRaises(ValueError):
            command["prepare"](self.full, self.search, self.cfg, False)
        self.files.assert_not_called()

    def test_unrevoked_or_persistent_grant_blocks_update(self):
        keys = ["unrevoked", "refresh_unrevoked", "persistent_approvals"]
        for key in keys:
            with (
                self.subTest(key=key),
                patch.object(
                    observe, "counts", return_value={k: int(key == k) for k in keys}
                ),
                self.assertRaises(ValueError),
            ):
                command["clean"](self.cfg)

    def test_failed_preflight_restores_both_the_client_and_adapter(self):
        edit = Mock()
        with (
            patch.object(clinic, "database", return_value=nullcontext()),
            patch.object(
                clinic, "preflight", side_effect=[None, ValueError("bad postcheck")]
            ),
            patch.dict(self.env, edit=edit),
            self.assertRaisesRegex(ValueError, "bad postcheck"),
        ):
            command["switch"](self.cfg, self.before, self.after, b"new")
        self.assertEqual(
            edit.call_args_list,
            [
                call(self.cfg, self.before, self.after),
                call(self.cfg, self.after, self.before),
            ],
        )
        self.assertEqual((self.root / "scopes").read_text(), self.before)
        self.assertEqual((self.root / "clinic.py").read_bytes(), b"previous")

    def test_restore_requires_matching_private_backup(self):
        reverse = command["prepare"](self.full, self.search, self.cfg, True)
        (self.root / "scopes").write_text(self.after)
        with patch.dict(self.env, clean=Mock()), patch("subprocess.Popen") as ssh:
            with self.assertRaises(ValueError):
                command["update"](self.app, reverse, False, True)
            previous = self.root / "previous-provider-scopes"
            previous.write_text(self.before + " user/Patient.write")
            previous.chmod(0o600)
            with self.assertRaises(ValueError):
                command["update"](self.app, reverse, False, True)
            ssh.assert_not_called()
