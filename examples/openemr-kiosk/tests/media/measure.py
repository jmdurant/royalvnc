"""Resource counters for the isolated Debian kiosk probe."""

import itertools
import re
import subprocess
import time
from pathlib import Path


def sockets():
    # Selkies may use a worker for WebSockets. Count the established TCP
    # streams on the server side once, including TLS and WebSocket framing.
    result = subprocess.check_output(
        ["ss", "-HntiO", "state", "established", "( sport = :8443 )"], text=True
    )
    active = {}
    for line in result.splitlines():
        fields = line.split()
        if len(fields) < 4 or not fields[2].endswith(":8443"):
            raise RuntimeError("Unexpected ss output")
        counts = dict(re.findall(r"(bytes_sent|bytes_received):([0-9]+)", line))
        active[fields[3]] = (int(counts["bytes_sent"]), int(counts["bytes_received"]))
    if not active:
        raise RuntimeError("No Selkies TCP streams")
    return active


def snapshot():
    group = Path("/sys/fs/cgroup/system.slice/dod-kiosk.service")
    cpu = dict(row.split() for row in (group / "cpu.stat").read_text().splitlines())
    available = next(
        row.split()[1]
        for row in Path("/proc/meminfo").read_text().splitlines()
        if row.startswith("MemAvailable:")
    )
    return {
        "elapsed": time.monotonic(),
        "unix": time.time(),
        "sockets": sockets(),
        "cpu": int(cpu["usage_usec"]),
        "memory": int((group / "memory.current").read_text()),
        "available": int(available),
    }


def summarize(points, samples):
    first, last = points[0], points[-1]
    seconds = last["elapsed"] - first["elapsed"]
    traffic = [0, 0]
    for before, after in itertools.pairwise(points):
        for endpoint, current in after["sockets"].items():
            previous = before["sockets"].get(endpoint, (0, 0))
            for i in range(2):
                traffic[i] += max(0, current[i] - previous[i])
    return {
        "start_utc_epoch": round(first["unix"], 3),
        "end_utc_epoch": round(last["unix"], 3),
        "seconds": round(seconds, 3),
        "kiosk_cores": round((last["cpu"] - first["cpu"]) / (seconds * 1e6), 3),
        "kiosk_max_sample_mib": round(max(p["memory"] for p in points) / 2**20, 1),
        "guest_min_available_mib": round(min(p["available"] for p in points) / 1024, 1),
        "viewer_rx_mbps": round(traffic[0] * 8 / (seconds * 1e6), 3),
        "viewer_tx_mbps": round(traffic[1] * 8 / (seconds * 1e6), 3),
        "decoded_fps": round(
            (samples[-1]["decoded"] - samples[0]["decoded"])
            / (points[-1]["elapsed"] - points[1]["elapsed"]),
            2,
        ),
    }
