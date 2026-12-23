import json
import runpy
import tempfile
import unittest
from pathlib import Path

from launcher.access_check import provider_identity

stage = runpy.run_path(str(Path(__file__).resolve().parents[1] / "stage-provider-web"))["stage"]


class ProviderOutput(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "build-batches/run-test/provider"
        self.output = self.root / "dod-web"
        self.package = "example.provider"
        self.server = "https://clinic.invalid/openemr"
        self.client = "provider-web"
        self.settings = {
            "IS_PATIENT_APP": False, "PACKAGE_NAME": self.package, "OPENEMR_URL": self.server,
            "OAUTH_CLIENT_ID": self.client, "OAUTH_CLIENT_SECRET": "", "ALLOW_URL_MODIFICATION": False,
            "ALLOW_GOOGLE_SIGNIN": True, "WEB_BASE_PATH": "/team/staff/", "ADMIN_MODE": False,
        }
        for name in ("oauth-callback.html", "flutter_bootstrap.js", "main.dart.js",
                     "main.dart.wasm", "canvaskit/skwasm.wasm", "canvaskit/chromium/canvaskit.wasm"):
            file = self.source / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("fixture")
        (self.source / "assets/assets").mkdir(parents=True)

    def run_stage(self, mount="/team/staff/", **overrides):
        (self.source / "assets/assets/config.json").write_text(json.dumps(self.settings | overrides))
        (self.source / "index.html").write_text(f'<base href="{mount}">')
        return stage(self.source, self.output, self.package, self.server, self.client)

    def test_selected_entry_with_nested_mount(self):
        self.assertEqual(self.run_stage(), "http://127.0.0.1:8765/team/staff/")
        self.assertTrue((self.output / "team/staff/oauth-callback.html").is_file())
        self.assertFalse((self.output / "index.html").exists())
        with self.assertRaises(ValueError):
            self.run_stage()

    def test_handoff_refuses_full_admin_dashboard_before_copy(self):
        config = self.source / "assets/assets/config.json"
        (self.source / "index.html").write_text('<head><base href="/team/staff/"></head>')
        for mode in (True, "false", None):
            config.write_text(json.dumps(self.settings | {"ENABLE_FIREBASE": False, "ADMIN_MODE": mode}))
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "Launch Admin Tools"):
                stage(self.source, self.output, self.package, self.server, self.client, handoff=True)
            self.assertFalse(self.output.exists())

    def test_handoff_restricts_scripts_only_in_staged_output(self):
        self.settings["ENABLE_FIREBASE"] = False
        (self.source / "assets/assets/config.json").write_text(json.dumps(self.settings))
        html = '<head><base href="/team/staff/"></head>'
        (self.source / "index.html").write_text(html)
        stage(self.source, self.output, self.package, self.server, self.client, handoff=True)
        folder = self.output / "team/staff"
        self.assertTrue((folder / ".dod-handoff").is_file())
        self.assertIn("script-src 'self'", (folder / "index.html").read_text())
        self.assertEqual((self.source / "index.html").read_text(), html)

    def test_launcher_reads_the_staged_registration_at_the_selected_mount(self):
        self.settings["ENABLE_FIREBASE"] = False
        (self.source / "assets/assets/config.json").write_text(json.dumps(self.settings))
        (self.source / "index.html").write_text('<head><base href="/team/staff/"></head>')
        url = stage(self.source, self.output, self.package, self.server, self.client, handoff=True)
        self.assertEqual(provider_identity(url, self.output), (self.server, self.client))
        for path in ("../", "/team/staff/", "?debug=1"):
            with self.assertRaises(ValueError):
                provider_identity(url + path, self.output)
        config = self.output / "team/staff/assets/assets/config.json"
        for change in (
            {"ALLOW_URL_MODIFICATION": True},
            {"WEB_BASE_PATH": "/staff/"},
            {"OAUTH_CLIENT_SECRET": "forbidden"},
            {"OAUTH_CLIENT_ID": "wrong\nclient"},
        ):
            config.write_text(json.dumps(self.settings | change))
            with self.assertRaises(ValueError):
                provider_identity(url, self.output)

    def test_root_mount(self):
        self.assertEqual(self.run_stage("/", WEB_BASE_PATH="/"), "http://127.0.0.1:8765/")
        self.assertTrue((self.output / "index.html").is_file())

    def test_rejects_another_build_or_unsafe_path(self):
        for key, value in {
            "IS_PATIENT_APP": True, "PACKAGE_NAME": "other.provider", "ALLOW_URL_MODIFICATION": True,
            "OPENEMR_URL": "https://other.invalid", "OAUTH_CLIENT_ID": "native", "OAUTH_CLIENT_SECRET": "unexpected",
            "ALLOW_GOOGLE_SIGNIN": False, "WEB_BASE_PATH": "/another/",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_stage(**{key: value})
        for path in ("/../", "/%2e%2e/", "//", "/staff", "/?a/"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.run_stage(path, WEB_BASE_PATH=path)
        self.assertFalse(self.output.exists())

    def test_refuses_links_and_incomplete_output(self):
        link = self.source / "link"
        link.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.run_stage()
        link.unlink()
        (self.source / "oauth-callback.html").unlink()
        with self.assertRaises(ValueError):
            self.run_stage()
        self.assertFalse(self.output.exists())
