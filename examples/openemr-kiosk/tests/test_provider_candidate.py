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
            "ALLOW_GOOGLE_SIGNIN": True,
            "ALLOW_URL_MODIFICATION": False,
            "ENABLE_FIREBASE": False,
            "OAUTH_CLIENT_SECRET": "",
            "OAUTH_CLIENT_ID": self.site.provider_client,
        }

    def web(self, **settings):
        files = {
            "assets/assets/config.json": json.dumps(self.config | settings),
            "index.html": '<base href="/custom/clinical/"><meta http-equiv="Content-Security-Policy">',
            ".dod-handoff": "provider-v1\n",
            "main.dart.wasm": "fixture",
            "main.dart.js": "fixture",
            "canvaskit/skwasm.wasm": "fixture",
        }
        with tarfile.open(self.root / "web.tgz", "w:gz") as archive:
            for name, value in files.items():
                info = tarfile.TarInfo("custom/clinical/" + name)
                info.size = len(value.encode())
                archive.addfile(info, io.BytesIO(value.encode()))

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
            {"ALLOW_URL_MODIFICATION": True},
        ):
            self.web(**change)
            with self.assertRaises(ValueError):
                verify(self.root, self.site)
