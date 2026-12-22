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
def channel(cmd, *, review_only=False):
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
            if proc.wait() and not review_only:
                print(
                    "Check enrollment cleanup on the manager and controller.",
                    file=sys.stderr,
                )
        require(proc.returncode == 0)


@contextmanager
def controller(
    app,
    site,
    candidate,
    *,
    lab_command=None,
    rehearse_tls=False,
    review_only=False,
    owner_login=False,
    reconnect=False,
):
    source = (ROOT / "netbird/enroll.py").read_bytes()
    lab = lab_command is not None
    require(not rehearse_tls or lab)
    require(type(review_only) is bool and not (review_only and lab))
    require(type(owner_login) is bool and not (lab and owner_login))
    require(type(reconnect) is bool and not (lab and reconnect))
    login = (ROOT / "netbird/enrollment_login.py").read_bytes() if owner_login else b""
    trial = (ROOT / "netbird/lab_tls.py").read_bytes() if rehearse_tls else b""
    loader = f"""import sys
scope={{'__name__':'enroll'}}
try:
    exec(compile(sys.stdin.buffer.read({len(source)}),'enroll.py','exec'),scope)
    if {owner_login}:
        auth={{'__name__':'enrollment_login'}}
        exec(compile(sys.stdin.buffer.read({len(login)}),'enrollment_login.py','exec'),auth)
        scope['register'](lab=False,review_only={review_only},login=auth['session'],reconnect={reconnect})
    elif {reconnect}:
        scope['register'](lab=False,review_only={review_only},reconnect=True)
    elif {rehearse_tls}:
        test={{'__name__':'lab_tls'}}
        exec(compile(sys.stdin.buffer.read({len(trial)}),'lab_tls.py','exec'),test)
        test['rehearse'](scope)
    else:
        scope['serve'](lab={lab}, review_only={review_only})
except Exception as exc:
    if isinstance(exc,RuntimeError) and str(exc).endswith(("returned HTTP 401","returned HTTP 403")):
        print("NetBird management API denied enrollment access. Check the controller operator credential. Employee Google login is separate.",file=sys.stderr)
    else:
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
    with channel(command, review_only=review_only) as proc:
        proc.stdin.write(source + login + trial)
        send(proc, {"current": site.fingerprint(), "candidate": candidate.settings()})
        trust = receive(proc)
        if reconnect:
            require(
                set(trust) == {"peers", "pin"}
                and re.fullmatch("[0-9a-f]{64}", trust["peers"])
            )
        else:
            require(set(trust) == ({"cert", "pin"} if lab else {"pin"}))
        require(re.fullmatch("[0-9a-f]{64}", trust["pin"]))
        yield proc, trust


def relay(
    guest, control, members, pin, *, lab=False, rehearse_tls=False, reconnect=False
):
    require(not (lab and reconnect))
    require(not rehearse_tls or (lab and len(members) == 1 and members[0].application))
    for m in members:
        ready = receive(guest)
        require(ready == {"ready": m.vmid, "pin": pin})
        send(control, ready)
        row = receive(control)
        if reconnect:
            require(row == {"resume": m.vmid})
        else:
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

    def exchange(prompt, expected):
        require(receive(guest) == prompt)
        send(control, prompt)
        result = receive(control)
        require(result == expected)
        send(guest, result)

    exchange({"verify": True}, {"confirmed": len(members)})
    if rehearse_tls:
        for current, phase in (
            ("original", "replacement"),
            ("replacement", "restored"),
        ):
            stopped = {"stopped": current}
            require(receive(guest) == stopped)
            send(control, stopped)
            trust = receive(control)
            require(set(trust) == {"phase", "pin", "cert"} and trust["phase"] == phase)
            verify_leaf(trust, pin)
            send(guest, trust)
            exchange({"connected": phase, "pin": trust["pin"]}, {"accepted": phase})
    if lab:
        exchange({"remove": True}, {"removed": True})


def verify_leaf(trust, original):
    import hashlib
    import ssl

    cert = trust["cert"]
    require(
        isinstance(cert, str)
        and cert.count("-----BEGIN") == 1
        and ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(cert)) == cert
        and hashlib.sha256(cert.encode()).hexdigest() == trust["pin"]
        and (trust["pin"] == original) == (trust["phase"] == "restored")
    )
