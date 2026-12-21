"""Match the installed kiosk invocation before enabling disposable media probes."""

import subprocess
import unittest
from pathlib import Path

from media.instrument import instrument, verify_screen


class MediaStartTests(unittest.TestCase):
    def test_only_permission_denials_may_follow_the_two_ended_tracks(self):
        tracks = [["video", "ended"], ["audio", "ended"]]
        verify_screen({"blocked": True, "states": tracks})
        verify_screen({"blocked": True, "states": [*tracks, "NotAllowedError"]})
        for extra in ("NotReadableError", ["audio", "live"], ["video", "ended"]):
            with self.assertRaises(RuntimeError):
                verify_screen({"blocked": True, "states": [*tracks, extra]})
        for state in (tracks[:1], [tracks[0], ["audio", "live"]], tracks[:1] * 2):
            with self.assertRaises(RuntimeError):
                verify_screen({"blocked": True, "states": state})
        with self.assertRaises(RuntimeError):
            verify_screen({"blocked": False, "states": tracks})

    def test_current_and_previous_launcher_keep_all_display_arguments(self):
        current = Path(__file__).resolve().parents[1].joinpath("start").read_text()
        for source in (current, current.replace('"${display_options[@]}" ', "")):
            result = instrument(source)
            self.assertEqual(result.count("--remote-debugging-port=0"), 1)
            self.assertEqual(
                result.replace(
                    "--remote-debugging-port=0 --autoplay-policy=no-user-gesture-required ",
                    "",
                ),
                source,
            )
            subprocess.run(["bash", "-n"], input=result, text=True, check=True)
            with self.assertRaises(ValueError):
                instrument(result)

    def test_changed_or_duplicated_browser_command_is_rejected(self):
        for source in (
            "",
            "chromium --something-else",
            "chromium --ozone-platform=x11 --kiosk x\n" * 2,
        ):
            with self.assertRaises(ValueError):
                instrument(source)

    def test_temporary_monitor_only_in_managed_copy(self):
        current = Path(__file__).resolve().parents[1].joinpath("start").read_text()
        self.assertNotIn("/run/dod-media-capture.py", instrument(current))
        self.assertIn("/run/dod-media-capture.py", instrument(current, managed=True))
        with self.assertRaises(ValueError):
            instrument(current.replace("capture.py", "changed.py"), managed=True)
