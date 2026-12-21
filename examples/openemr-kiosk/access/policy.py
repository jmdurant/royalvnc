"""Short-lived decisions shared by the management service and its local broker."""

import json
import time
from pathlib import Path

SNAPSHOT = Path("/run/dod-access/allowed.json")
DEFGUARD = Path("/run/dod-defguard/allowed.json")
LIFETIME = 45


def now():
    # Include suspend time on Linux. The decision file lives in volatile /run.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def decision(snapshot, key):
    try:
        data = json.loads(snapshot.read_bytes())
        checked = data["checked"]
        assets = data["assets"]
        if (
            type(checked) in (int, float)
            and 0 <= now() - checked < LIFETIME
            and isinstance(assets, dict)
        ):
            return assets.get(key)
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return None


def subject(key):
    record = decision(SNAPSHOT, key)
    if isinstance(record, dict) and _permitted(key, record.get("mode")):
        return record.get("google_id")
    return None


def allowed(key):
    record = decision(SNAPSHOT, key)
    return _permitted(key, record.get("mode") if isinstance(record, dict) else record)


def _permitted(key, mode):
    if mode == "google":
        return True
    return mode == "google+defguard" and decision(DEFGUARD, key) is True
