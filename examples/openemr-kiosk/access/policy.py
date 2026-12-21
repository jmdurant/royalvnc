"""Short-lived decisions shared by the management service and its local broker."""

import ipaddress
import json
import stat
import time
from pathlib import Path

SNAPSHOT = Path("/run/dod-access/allowed.json")
DEFGUARD = Path("/run/dod-defguard/allowed.json")
LIFETIME = 45
PROXY = Path("/run/dod-proxy/source.json")


def proxy_source(key):
    """A fresh controller observation, explicitly bound to this assignment."""
    try:
        info = PROXY.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o027:
            return None
        address = ipaddress.IPv4Address(decision(PROXY, key))
        if address in ipaddress.IPv4Network("100.64.0.0/10"):
            return str(address)
    except (ValueError, OSError, TypeError):
        pass
    return None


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
