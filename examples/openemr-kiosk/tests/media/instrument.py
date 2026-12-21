"""Enable the synthetic call probe only in a throwaway copy of the guest script."""

import re
import sys
from pathlib import Path


def verify_screen(screen):
    # Keep the complete capture history across viewer replacements. A rejected
    # request is expected. An extra track, even if already ended, is a failure.
    tracks = [entry for entry in screen["states"] if entry != "NotAllowedError"]
    if (
        screen["blocked"] is not True
        or len(tracks) != 2
        or ["audio", "ended"] not in tracks
        or ["video", "ended"] not in tracks
    ):
        raise RuntimeError("Replacement viewer did not release and block both inputs")


def instrument(source, managed=False):
    if "--remote-debugging-" in source or "--autoplay-policy=" in source:
        raise ValueError("Unexpected test options in the normal launcher")
    if len(re.findall(r"^chromium[ \t]+", source, re.MULTILINE)) != 1:
        raise ValueError("Expected one kiosk Chromium invocation")
    result, count = re.subn(
        r'^chromium (?=(?:"\$\{display_options\[@\]\}" )?--ozone-platform=x11 --kiosk )',
        "chromium --remote-debugging-port=0 --autoplay-policy=no-user-gesture-required ",
        source,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError("Unrecognized kiosk Chromium invocation")
    if managed:
        capture = "python3 -B /usr/local/lib/dod-kiosk/capture.py &"
        if result.count(capture) != 1:
            raise ValueError("Missing guest capture monitor")
        result = result.replace(capture, "python3 -B /run/dod-media-capture.py &")
    return result


if __name__ == "__main__":
    sys.stdout.write(
        instrument(Path(sys.argv[1]).read_text(), sys.argv[2:] == ["--managed"])
    )
