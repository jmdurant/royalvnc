"""A live update may change only the reviewed long-lived gRPC routes."""

import os
import tempfile
import unittest
from contextlib import ExitStack, chdir
from pathlib import Path
from unittest.mock import Mock, patch

from netbird import stream_policy as stream


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.updated = (stream.pilot.ROOT / "Caddyfile.in").read_text()
        self.previous = (
            self.updated[: self.updated.index("\t# These bidi")]
            + self.updated[self.updated.index("\t@grpc header") :]
        )
        self.port = 18211
        self.site = self.previous.replace("@CONTROLLER_PORT@", str(self.port))

    def test_only_pinned_transition_and_configured_port(self):
        rendered = stream.candidate(self.previous, self.site, self.updated, self.port)
        self.assertEqual(
            stream.candidate(self.updated, rendered, self.previous, self.port, True),
            self.site,
        )
        for template, site, updated, port in (
            (self.previous, self.site, self.updated, self.port + 1),
            (self.previous, self.site + "# custom", self.updated, self.port),
            (self.previous, self.site, self.updated.replace("30m", "0"), self.port),
            (self.previous + "# custom", self.site, self.updated, self.port),
        ):
            with self.assertRaises(ValueError):
                stream.candidate(template, site, updated, port)

    def test_apply_repeat_and_restore_preserve_bound_inode(self):
        with ExitStack() as scope:
            root = Path(scope.enter_context(tempfile.TemporaryDirectory())).resolve()
            scope.enter_context(chdir(root))
            scope.enter_context(patch.object(stream.pilot, "ROOT", root))
            scope.enter_context(
                patch.object(
                    stream.pilot,
                    "profile",
                    return_value=Mock(controller_port=self.port),
                )
            )
            Path("private").mkdir()
            site = Path("Caddyfile")
            site.write_text(self.site)
            template = Path("Caddyfile.in")
            template.write_text(self.previous)
            Path("Caddyfile.streams").write_text(self.updated)
            for path in (site, template, Path("Caddyfile.streams")):
                path.chmod(0o600)
            bound = os.stat(site)
            signals = []

            def edge(*args, data=None):
                if args == ("cat", "/proc/1/cmdline"):
                    return "caddy\0run\0--config\0/etc/caddy/Caddyfile\0--adapter\0caddyfile\0"
                if args[0] == "cat":
                    return site.read_text()
                if args[0] == "kill":
                    self.assertEqual(args, ("kill", "-USR1", "1"))
                    signals.append(site.read_text())
                    return ""
                self.assertIn("validate", args)
                self.assertIn("localhost:18211", data)
                return ""

            scope.enter_context(patch.object(stream, "edge", side_effect=edge))
            stream.update("check")
            self.assertEqual(signals, [])
            stream.update("apply")
            stream.update("apply")
            self.assertEqual(len(signals), 1)
            self.assertIn("read_timeout 30m", site.read_text())
            self.assertEqual(template.read_text(), self.updated)
            stream.update("rollback")
            self.assertTrue(os.path.samestat(bound, site.stat()))
            self.assertEqual(template.read_text(), self.previous)
            self.assertEqual(site.read_text(), self.site)
            self.assertEqual(len(signals), 2)
