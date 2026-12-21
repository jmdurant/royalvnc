"""Signal a managed viewer when the guest stops using both Selkies inputs."""

import json
import subprocess
import time
from pathlib import Path

QUIET = Path("/run/dod-capture/quiet")
CAMERA = "/run/dod-kiosk/selkies_webcam0.sock"


def using_inputs(sources, sockets):
    (mic,) = (s["state"] for s in sources if s["name"] == "SelkiesVirtualMic")
    # The interposer holds a connected socket (03) for each camera reader.
    # The listening socket (01) exists even with no capture.
    states = {
        row[5]
        for line in sockets.splitlines()
        if len(row := line.split()) == 8 and row[7] == CAMERA
    }
    if mic not in ("RUNNING", "IDLE", "SUSPENDED") or "01" not in states:
        raise ValueError("Virtual devices unavailable")
    return mic == "RUNNING" or "03" in states


def sample():
    data = subprocess.check_output(
        ["pactl", "-f", "json", "list", "sources"], timeout=2, stderr=subprocess.DEVNULL
    )
    return using_inputs(json.loads(data), Path("/proc/net/unix").read_text())


def monitor():
    # systemd prepares RuntimeDirectory again before ExecStart. Let the
    # launcher's supplementary group stat only the signal, never the profile.
    QUIET.parent.chmod(0o750)
    active = False
    idle_since = None
    while True:
        time.sleep(0.75)
        try:
            busy = sample()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            # Selkies provisions the source on first connection. Missing
            # readings must never be mistaken for a hang-up.
            idle_since = None
            continue
        if busy:
            if not active:
                (QUIET.parent / "active").touch()
            active, idle_since = True, None
        elif active:
            if idle_since is None:
                idle_since = time.monotonic()
            elif time.monotonic() - idle_since >= 1.5:
                QUIET.touch()
                (QUIET.parent / "active").unlink(missing_ok=True)
                active = False


if __name__ == "__main__":
    monitor()
