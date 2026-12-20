"""Internal assignment identity. No user identifiers in operator logs."""

import hashlib
import json
from dataclasses import asdict


def asset(desk):
    payload = json.dumps(dict(provider=desk.provider, **asdict(desk)), sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()
