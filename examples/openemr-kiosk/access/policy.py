"""Short-lived decisions shared by the management service and its local broker."""

import hashlib
import ipaddress
import json
import os
import re
import stat
import time
from pathlib import Path

SNAPSHOT = Path("/run/dod-access/allowed.json")
DEFGUARD = Path("/run/dod-defguard/allowed.json")
LIFETIME = 45
PROXY = Path("/run/dod-proxy/source.json")
SUSPENSIONS = Path("/etc/dod-workspace/suspensions")
OWNER = 0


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


def suspension(uid):
    """Key local decisions by Directory identity, independent of assignment churn."""
    if not isinstance(uid, str) or not re.fullmatch("[0-9]{1,40}", uid):
        raise ValueError("Missing Directory identity")
    info = SUSPENSIONS.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != OWNER or info.st_mode & 0o027:
        raise ValueError("Untrusted suspension directory")
    return SUSPENSIONS / hashlib.sha256(uid.encode()).hexdigest()


def directory_subject(key):
    """The reader decision only. Used when reviewing a suspended assignment."""
    record = decision(SNAPSHOT, key)
    if isinstance(record, dict) and _permitted(key, record.get("mode")):
        uid = record.get("google_id")
        if isinstance(uid, str) and re.fullmatch("[0-9]{1,40}", uid):
            return uid
    return None


def subject(key):
    uid = directory_subject(key)
    if uid is None:
        return None
    try:
        marker = suspension(uid)
        # Require the parent to exist and be accessible. An unreadable
        # directory or dangling marker is never a reason to grant access.
        fd = os.open(marker.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not os.path.samestat(os.fstat(fd), marker.parent.lstat()):
                return None
            try:
                os.stat(marker.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return uid
        finally:
            os.close(fd)
    except (OSError, ValueError):
        pass
    return None


def allowed(key):
    return subject(key) is not None


def _permitted(key, mode):
    if mode == "google":
        return True
    return mode == "google+defguard" and decision(DEFGUARD, key) is True
