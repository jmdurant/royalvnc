"""Verify site-specific Customizer input and archive checks without a Flutter SDK."""

import io
import json
import runpy
import sys
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from pilot import deployment

PILOT = Path(__file__).resolve().parents[1] / "pilot"
with patch.dict(sys.modules, deployment=deployment):
    build = runpy.run_path(str(PILOT / "build-provider"))
    verify = runpy.run_path(str(PILOT / "check-provider"))["verify"]
    inventory = runpy.run_path(str(PILOT / "cutover.py"))["verify_inventory"]


class ProviderCandidateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.site = replace(
            deployment.load(PILOT / "deployment.example.json"),
            assignment="https",
            zone="example.invalid",
            domain="lab.example.invalid",
            clinic="health",
            https_port=29443,
            provider_client="team-provider",
        )
        self.custom = {
            "appType": "provider",
            "enableAdminMode": False,
            "appName": "Example Provider",
            "systemName": "Example",
            "webBasePath": "/custom/clinical/",
            "allowGoogleSignIn": True,
            "lockUrl": True,
            "packageName": "invalid.example.provider",
            "squareLogoPath": "square.png",
            "horizontalLogoPath": "wide.png",
            "appIconPath": "icon.png",
            "organizationName": "Example Clinic",
            "telehealthMediaOrigins": [],
        }
        (self.root / build["PROFILE"].name).write_text(json.dumps(self.custom))
        self.config = {
            "WEB_BASE_PATH": self.custom["webBasePath"],
            "PACKAGE_NAME": self.custom["packageName"],
            "OPENEMR_URL": self.site.origin("clinic"),
            "IS_PATIENT_APP": False,
            "ADMIN_MODE": False,
            "ALLOW_GOOGLE_SIGNIN": True,
            "ALLOW_URL_MODIFICATION": False,
            "ENABLE_FIREBASE": False,
            "OAUTH_CLIENT_SECRET": "",
            "OAUTH_CLIENT_ID": self.site.provider_client,
        }

    def web(self, *, compiled="fixture", wasm=None, **settings):
        files = {
            "assets/assets/config.json": json.dumps(self.config | settings),
            "index.html": '<base href="/custom/clinical/"><meta http-equiv="Content-Security-Policy">',
            ".dod-handoff": "provider-v1\n",
            "main.dart.wasm": compiled if wasm is None else wasm,
            "main.dart.js": compiled,
            "canvaskit/skwasm.wasm": "fixture",
        }
        with tarfile.open(self.root / "web.tgz", "w:gz") as archive:
            for name, value in files.items():
                info = tarfile.TarInfo("custom/clinical/" + name)
                info.size = len(value.encode())
                archive.addfile(info, io.BytesIO(value.encode()))

    def search_profile(self):
        return {
            "version": 1,
            "provider": {
                "role": "user",
                "registration": "per_install_private",
                "scopes": [
                    "openid",
                    "api:oemr",
                    "api:port",
                    "api:fhir",
                    "offline_access",
                    "user/Patient.read",
                ],
            },
        }

    def test_credentialing_build_keeps_generator_protocol_but_no_patient_or_write_scope(
        self,
    ):
        manifest = self.search_profile()
        scopes = manifest["provider"]["scopes"]
        scopes.extend(
            [
                "user/LicenseVerification.read",
                "user/ProviderOnboarding.read",
                "user/ProviderOnboarding.write",
            ]
        )
        actual = build["credentialing_only"](manifest)["provider"]["scopes"]
        self.assertEqual(actual, [*deployment.CREDENTIAL_SCOPES, "offline_access"])
        self.assertIn("api:port", actual)
        self.assertNotIn("user/Patient.read", actual)
        self.assertFalse(any(s.endswith(".write") for s in actual))
        self.assertIn("user/Patient.read", scopes)
        for invalid in (scopes[:-2], scopes + ["user/LicenseVerification.read"]):
            manifest["provider"]["scopes"] = invalid
            with self.assertRaises(ValueError):
                build["credentialing_only"](manifest)
        with self.assertRaises(ValueError):
            build["build"](
                self.root,
                self.root / "discard",
                replace(self.site, clinic_access=deployment.CREDENTIALING),
                search=True,
            )

    def test_reject_credentialing_manifest_beside_stale_or_overprivileged_code(self):
        admin = replace(self.site, clinic_access=deployment.CREDENTIALING)
        expected = " ".join(deployment.CREDENTIAL_SCOPES)
        manifest = self.search_profile()
        manifest["provider"]["scopes"] = [
            *deployment.CREDENTIAL_SCOPES,
            "offline_access",
        ]
        (self.root / build["SCOPES"].name).write_text(json.dumps(manifest))
        for code in (
            "user/Patient.read",
            expected + " user/ProviderOnboarding.write",
            expected + " user/Patient.read",
        ):
            self.web(compiled=code)
            with self.assertRaises(ValueError):
                verify(self.root, admin)
        landing = expected + " Provider credentialing No providers ready for review"
        for js, wasm in ((expected, landing), (landing, expected)):
            self.web(compiled=js, wasm=wasm)
            with self.assertRaisesRegex(ValueError, "landing page"):
                verify(self.root, admin)
        self.web(compiled=landing)
        with patch("builtins.print"):
            verify(self.root, admin)

    def test_search_only_preserves_source_and_rejects_missing_or_duplicate_scopes(self):
        full = self.search_profile()
        scopes = full["provider"]["scopes"]
        scopes.extend(["user/Patient.write", "user/Observation.read"])
        self.assertEqual(build["search_only"](full), self.search_profile())
        self.assertIn("user/Patient.write", scopes)
        for invalid in (scopes[1:], scopes + ["user/Patient.read"], "openid"):
            full["provider"]["scopes"] = invalid
            with self.assertRaises(ValueError):
                build["search_only"](full)

    def test_inventory_requires_exact_registration_and_every_checksum(self):
        self.web()
        (self.root / "revision").write_text("a" * 40)
        (self.root / "deployment.json").write_text("{}")
        profile = self.root / build["SCOPES"].name
        profile.write_text(json.dumps(self.search_profile()))
        build["record"](self.root)
        scopes = "openid api:oemr api:port api:fhir user/Patient.read"
        inventory(self.root, scopes)
        with self.assertRaisesRegex(ValueError, "registered clinic"):
            inventory(self.root, scopes + " user/Patient.write")
        checksums = self.root / "SHA256SUMS"
        checksums.write_text(
            "".join(
                line
                for line in checksums.read_text().splitlines(True)
                if profile.name not in line
            )
        )
        with self.assertRaises(ValueError):
            inventory(self.root, scopes)
        profile.unlink()
        inventory(self.root, scopes)  # Original, four-file releases.
        profile.symlink_to(self.root / "absent")
        with self.assertRaises(ValueError):
            inventory(self.root, scopes)

    def test_customizer_owns_mount_and_package_and_site_supplies_clinic(self):
        settings = build["production"](self.custom, self.site)
        self.assertEqual(
            settings["app_identity"]["provider_web_base_path"], "/custom/clinical/"
        )
        self.assertEqual(
            settings["app_identity"]["default_package_base"], "invalid.example"
        )
        self.assertEqual(
            settings["openemr_settings"]["site_addr_oath"],
            "https://health.lab.example.invalid:29443",
        )
        for change in (
            {"webBasePath": "/../bad/"},
            {"appType": "patient"},
            {"lockUrl": False},
            {"allowGoogleSignIn": False},
        ):
            with self.assertRaises(ValueError):
                build["production"](self.custom | change, self.site)

    def test_handoff_profile_must_explicitly_disable_launch_admin_tools(self):
        self.web()
        for mode in (True, "false", 0, None):
            custom = self.custom | {"enableAdminMode": mode}
            if mode is None:
                del custom["enableAdminMode"]
            (self.root / build["PROFILE"].name).write_text(json.dumps(custom))
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                build["production"](custom, self.site)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                verify(self.root, self.site)

    def test_mismatched_client_url_or_browser_secret_blocks_candidate(self):
        self.web()
        with patch("builtins.print"):
            verify(self.root, self.site)
        for change in (
            {"OPENEMR_URL": self.site.local_clinic},
            {"OAUTH_CLIENT_ID": "different"},
            {"OAUTH_CLIENT_SECRET": "must-be-empty"},
            {"WEB_BASE_PATH": "/staff/"},
            {"ENABLE_FIREBASE": True},
            {"ADMIN_MODE": True},
            {"ADMIN_MODE": "false"},
            {"ALLOW_URL_MODIFICATION": True},
        ):
            self.web(**change)
            with self.assertRaises(ValueError):
                verify(self.root, self.site)

    def test_fixture_build_cannot_substitute_for_another_client_or_site(self):
        with (
            patch.dict(sys.modules, deployment=deployment),
            patch.object(sys, "path", list(sys.path)),
        ):
            helpers = runpy.run_path(str(PILOT.parent / "tests/clinic_provider.py"))
        first, second = map(helpers["test_profile"], helpers["CLIENTS"])
        self.web(OPENEMR_URL=helpers["SERVER"], OAUTH_CLIENT_ID=first.provider_client)
        with patch("builtins.print"):
            verify(self.root, first)
        for other in (second, deployment.parse(first.settings()), self.site):
            with self.assertRaises(ValueError):
                verify(self.root, other)
        with self.assertRaises(ValueError):
            helpers["test_profile"]("not-a-clinic-registration")
        with self.assertRaises(ValueError):
            build["build"](self.root, self.root / "discard", first, revision="HEAD")
        self.assertFalse((self.root / "discard").exists())
