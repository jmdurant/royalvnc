"""Exercise the actual controller and edge installation code without SSH."""

import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PILOT = Path(__file__).resolve().parents[1] / "pilot"


class GatewayReaderTest(unittest.TestCase):
    def setUp(self):
        with (
            patch.object(sys, "path", [str(PILOT), *sys.path]),
            patch.dict(sys.modules),
        ):
            script = runpy.run_path(str(PILOT / "check-employee-routes"))["VERIFY"]
        self.program = (
            script.split("phase=reader-check\n", 1)[1]
            .split("<<'PY'\n", 1)[1]
            .split("\nPY\n", 1)[0]
        )
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.control = root / "dod-netbird-pilot"
        self.edge = root / "dod-private-edge"
        self.tmp = root / "stage"
        self.source = self.tmp / "controller"
        for d in [
            self.control,
            self.control / "private",
            self.edge,
            self.tmp,
            self.source,
        ]:
            d.mkdir(mode=0o700)
        for folder in [self.control, self.source]:
            for name in (
                "deployment",
                "pilot",
                "proxy_check",
                "retained_proxy",
                "demo",
                "connector_redirect",
            ):
                (folder / (name + ".py")).write_text("# current\n")
            (folder / "proxy_source.py").write_text(
                'print(\'{"owners":{"fixture":true}}\')\n'
            )
        for folder in [self.tmp, self.edge]:
            (folder / "render-routes").write_text("# renderer\n")
            for name in ["deployment.py", "clinic_routes.py"]:
                (folder / name).write_text(
                    "# old\n" if folder == self.edge else "# current\n"
                )
        (self.tmp / "report").write_text(json.dumps({"owners": {"fixture": True}}))
        (self.edge / "Caddyfile").write_text("existing mounted file")

    def invoke(self, mode):
        return subprocess.run(
            [sys.executable, "-IB", "-", self.control, self.edge, mode],
            input=self.program,
            check=False,
            cwd=self.source,
            text=True,
            capture_output=True,
            timeout=10,
        )

    def test_mismatch_backup_and_install(self):
        result = self.invoke("current")
        self.assertIn("Different controller or edge code", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(list((self.control / "private").iterdir()))
        (self.control / "deployment.py").write_text("# other old\n")
        result = self.invoke("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        (backup,) = (self.control / "private").iterdir()
        self.assertEqual((backup / "deployment.py").read_text(), "# other old\n")
        for name in ["deployment.py", "clinic_routes.py"]:
            self.assertEqual((backup / ("edge-" + name)).read_text(), "# old\n")
            self.assertEqual((self.edge / name).read_text(), "# current\n")
        self.assertEqual((self.edge / "Caddyfile").read_text(), "existing mounted file")

    def test_failed_membership_restores_both_readers(self):
        (self.source / "proxy_source.py").write_text("print('{\"owners\":{}}')\n")
        result = self.invoke("install")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing Google membership", result.stderr)
        for name in ["deployment.py", "clinic_routes.py"]:
            self.assertEqual((self.edge / name).read_text(), "# old\n")
        self.assertEqual(
            (self.control / "proxy_source.py").read_bytes().count(b"fixture"), 1
        )

    def test_renderer_change_requires_separate_review(self):
        (self.edge / "render-routes").write_text("# edited")
        result = self.invoke("install")
        self.assertIn("Review the installed render-routes", result.stderr)
        self.assertFalse(list((self.control / "private").iterdir()))
