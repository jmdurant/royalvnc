"""Exercise the opt-in guest shutdown policy without contacting systemd."""

import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from launcher import idle


class IdleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = {k: root / k for k in ("STATE", "LOCK", "TOKENS", "RUNTIME", "HOLD")}
        paths["MAINTENANCE"] = root / "maintenance"
        for name in ("STATE", "LOCK"):
            paths[name].mkdir()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(idle, **paths))
        self.clock = stack.enter_context(patch.object(idle.time, "monotonic"))
        stack.enter_context(patch.object(idle, "output", side_effect=self.command))
        self.props = {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "Job": "",
            "Result": "success",
            "ControlGroup": "",
        }
        self.sessions = []
        self.requests = 0
        self.fail = False

    def command(self, *args):
        if args[:2] == ("systemctl", "show"):
            return "\n".join(f"{key}={value}" for key, value in self.props.items())
        if args == ("loginctl", "list-sessions", "--json=short"):
            return json.dumps(self.sessions)
        self.assertEqual(args, ("systemctl", "--no-block", "poweroff"))
        self.requests += 1
        if self.fail:
            raise OSError("Poweroff failed")

    def tick(self, *times):
        for now in times:
            self.clock.return_value = now
            idle.check(60)

    def test_expiry_queued_once(self):
        self.sessions = [{"class": "manager-early"}]
        self.tick(0, 30, 59)
        self.assertEqual(self.requests, 0)
        self.tick(60, 90)
        self.assertEqual(self.requests, 1)
        self.assertTrue((idle.STATE / "powering-off").exists())

    def test_busy_or_unknown(self):
        for key, value in [
            ("ActiveState", "active"),
            ("ActiveState", "failed"),
            ("ControlGroup", "/system.slice/dod-kiosk.service"),
            ("LoadState", "not-found"),
            ("Job", "231"),
        ]:
            with (
                self.subTest(key=key, value=value),
                patch.dict(self.props, {key: value}),
            ):
                self.tick(0, 60)
                self.assertFalse((idle.STATE / "since").exists())
        for flag in (idle.HOLD, idle.RUNTIME):
            flag.touch()
            self.tick(0, 60)
            flag.unlink()
        idle.TOKENS.write_text('{"test": {}}')
        self.tick(0, 60)
        self.assertEqual(self.requests, 0)

    def test_runtime_limit_after_cleanup(self):
        self.props.update(ActiveState="failed", Result="timeout")
        idle.RUNTIME.mkdir()
        self.tick(0, 60)
        idle.RUNTIME.rmdir()
        self.tick(90)
        self.assertEqual(self.requests, 0)
        self.tick(150)
        self.assertEqual(self.requests, 1)

    def test_login_resets_timer(self):
        self.tick(0)
        self.sessions = [{"class": "user"}]
        self.tick(60)
        self.sessions.clear()
        self.tick(90, 120)
        self.assertEqual(self.requests, 0)
        self.tick(150)
        self.assertEqual(self.requests, 1)

    def test_maintenance_resets_shutdown_and_exempts_only_own_session(self):
        self.tick(0)
        idle.MAINTENANCE.touch()
        self.tick(60, 120)
        self.assertEqual(self.requests, 0)
        idle.MAINTENANCE.unlink()
        self.tick(150)
        self.assertEqual(self.requests, 0)
        self.sessions = [{"session": "12", "class": "user"}]
        self.assertTrue(idle.idle(exclude="12"))
        self.assertFalse(idle.idle(exclude="13"))

    def test_short_session_between_samples(self):
        idle.TOKENS.write_text("{}")
        self.tick(0, 30)
        os.utime(idle.TOKENS, (1, 1))
        self.tick(60, 90)
        self.assertEqual(self.requests, 0)
        self.tick(120)
        self.assertEqual(self.requests, 1)

    def test_failed_check_and_gap_reset_countdown(self):
        self.tick(0)
        idle.TOKENS.write_text("bad")
        with self.assertRaises(ValueError):
            self.tick(60)
        idle.TOKENS.unlink()
        self.tick(90, 190, 220)
        self.assertEqual(self.requests, 0)

    def test_second_check_can_veto(self):
        with patch.object(idle, "idle", side_effect=[True, True, False]):
            self.tick(0, 60)
        self.assertEqual(self.requests, 0)

    def test_poweroff_failure_releases_lock_and_marker(self):
        self.fail = True
        with self.assertRaises(OSError):
            self.tick(0, 60)
        self.assertFalse((idle.STATE / "powering-off").exists())
        self.fail = False
        self.tick(90, 150)
        self.assertEqual(self.requests, 2)

    def test_invalid_timeout(self):
        for delay in (59, 86401):
            with self.assertRaises(ValueError):
                idle.check(delay)
