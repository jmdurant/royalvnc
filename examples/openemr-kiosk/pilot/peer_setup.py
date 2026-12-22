"""Operator-side pipes for the manager and the private enrollment controller."""

import json
import re
import shlex
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from pilot import deployment

ROOT = Path(__file__).resolve().parents[1]


def require(ok):
    if not ok:
        raise ValueError("Expected matching controller, guest and enrollment review")


def send(proc, message):
    proc.stdin.write(json.dumps(message).encode() + b"\n")
    proc.stdin.flush()


def receive(proc):
    raw = proc.stdout.readline(16384)
    require(raw.endswith(b"\n"))
    result = json.loads(raw, object_pairs_hook=deployment.unique)
    require(isinstance(result, dict))
    return result


@contextmanager
def channel(cmd):
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True
    ) as proc:
        try:
            yield proc
        finally:
            # EOF triggers guest shutdown or key removal. Drain responses while
            # waiting so an interrupted request cannot block the other end.
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.stdout.read()
            if proc.wait():
                print(
                    "Check enrollment cleanup on the manager and controller.",
                    file=sys.stderr,
                )
        require(proc.returncode == 0)


@contextmanager
def controller(app, site, candidate, *, lab_command=None):
    source = (ROOT / "netbird/enroll.py").read_bytes()
    lab = lab_command is not None
    loader = f"""import sys
scope={{'__name__':'enroll'}}
try:
    exec(compile(sys.stdin.buffer.read({len(source)}),'enroll.py','exec'),scope)
    scope['serve'](lab={lab})
except Exception as exc:
    print("Controller enrollment stopped ("+type(exc).__name__+"). Check API authorization, policies and guest state.",file=sys.stderr)
    sys.exit(1)"""
    run = "exec python3 -Bu -c " + shlex.quote(loader)
    if lab:
        require(site.zone == "example.invalid" and app is None)
        command = lab_command(run)
    else:
        require(site == app.cfg and site.assignment == "https")
        ssh, host = app.controller_ssh()
        command = [*ssh, host, "cd ~/dod-netbird-pilot && " + run]
    with channel(command) as proc:
        proc.stdin.write(source)
        send(proc, {"current": site.fingerprint(), "candidate": candidate.settings()})
        trust = receive(proc)
        require(
            set(trust) == ({"cert", "pin"} if lab else {"pin"})
            and re.fullmatch("[0-9a-f]{64}", trust["pin"])
        )
        yield proc, trust


def relay(guest, control, members, pin, *, lab=False):
    for m in members:
        ready = receive(guest)
        require(ready == {"ready": m.vmid, "pin": pin})
        send(control, ready)
        row = receive(control)
        require(
            set(row) == {"vmid", "key"}
            and row["vmid"] == m.vmid
            and re.fullmatch(r"[a-zA-Z0-9-]{24,100}", row["key"])
        )
        send(guest, row)
        del row
        receipt = receive(guest)
        require(set(receipt) == {"vmid", "address"} and receipt["vmid"] == m.vmid)
        send(control, receipt)
        result = receive(control)
        require(result == {"verified": m.vmid})
        send(guest, result)
    for prompt, expected in [({"verify": True}, {"confirmed": len(members)})] + (
        [({"remove": True}, {"removed": True})] if lab else []
    ):
        require(receive(guest) == prompt)
        send(control, prompt)
        result = receive(control)
        require(result == expected)
        send(guest, result)
