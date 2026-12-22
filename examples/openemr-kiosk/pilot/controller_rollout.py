"""Prepare or switch the retained controller for one approved second application."""

import argparse
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from pilot import (
    application_route,
    clinic,
    deployment,
    proxy_certificate,
)
from pilot import controller_move as move
from pilot import mac_application as mac
from pilot.controller_move import require


def controller(app, request):
    code = "import sys,types,json,os\n"
    source = bytearray()
    for folder, name in (
        ("pilot", "proxy_preview"),
        ("netbird", "enroll"),
        ("netbird", "enrollment_login"),
        ("netbird", "application_route"),
        ("netbird", "application_access"),
        ("netbird", "rollout_files"),
        ("netbird", "controller_rollout"),
    ):
        raw = (move.ROOT / folder / (name + ".py")).read_bytes()
        code += f"""mod=types.ModuleType('{name}')
sys.modules[mod.__name__]=mod
exec(compile(sys.stdin.buffer.read({len(raw)}),'{name}.py','exec'),mod.__dict__)
"""
        source.extend(raw)
    code += """
out = os.dup(1)
os.dup2(2,1)
request=json.load(sys.stdin.buffer)
try:
    result=mod.run(request)
except Exception as exc:
    import traceback
    frame=traceback.extract_tb(exc.__traceback__)[-1]
    print("step=failure-"+type(exc).__name__.lower()+"-"+str(frame.lineno),file=sys.stderr)
    raise
os.write(out,json.dumps(result).encode())
"""
    data = dict(
        request,
        image=move.gateway_image(),
        hashes={
            file: digest.hex()
            for file, digest in move.copied_inputs(move.code_tar()).items()
        },
    )
    raw = move.remote(
        app.controller_ssh(),
        "cd ~/dod-netbird-pilot && " + shlex.join(["python3", "-B", "-c", code]),
        data=bytes(source) + json.dumps(data).encode(),
        timeout=215,
    )
    require(len(raw) < 1024)
    result = json.loads(raw, object_pairs_hook=deployment.unique)
    require(
        set(result) == {"review", "plan", "proxy", "count"}
        and result["review"] == request["review"]
        and all(re.fullmatch(r"[a-f0-9]{64}", result[key]) for key in ("plan", "proxy"))
        and result["count"] == 11
    )
    return result


def run(after, revision, review, action):
    before, target, old, new, current = mac.profiles(revision, review, after)
    app = mac.local_app(before, target)
    request = {
        "current": before.settings(),
        "candidate": after.settings(),
        "revision": revision,
        "review": review,
        "action": action,
    }
    if action == "prepare":
        require(
            current == old and application_route.review(app, after, revision) == review
        )
        proxy = proxy_certificate.inspect(app, after, gateway=True)
        require(proxy["ready"])
        request["proxy"] = proxy["review"]
        request["plan"] = application_route.control(app, after, os.urandom(16).hex())[
            "service_plan"
        ]
        result = controller(app, request)
        require(all(result[k] == request[k] for k in ("plan", "proxy")))
        print(
            "Verified private rollback and reversal of all 11 controller files. Live configuration unchanged."
        )
        return
    outcome = action
    require(outcome in ("original", "candidate"))
    site = before if outcome == "original" else after
    app = mac.local_app(site, target)
    pins = controller(app, {**request, "action": "read"})
    request["approval"] = mac.verify_hold(
        app, before, after, revision, outcome, {"controller_review": pins}
    )
    require(
        mac.profiles(revision, review, after) == (before, target, old, new, current)
    )
    require(controller(app, {**request, **pins}) == pins)
    move.recovery(site, app.local, app.controller_ssh())
    mac.held(app, before, after, revision, outcome, mac.routes(app))
    print(
        "Verified held controller, proxy, gateway, restart service and route ownership. Sign-ins remain paused."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "candidate", "original"))
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--route-review", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd = os.open(clinic.LAB, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(
                deployment.load(args.candidate),
                args.revision,
                args.route_review,
                args.action,
            )
        finally:
            os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        subprocess.SubprocessError,
    ) as exc:
        marker = re.fullmatch(
            r"Controller operation stopped at step=([a-z0-9_-]{1,35})", str(exc)
        )
        sys.exit(
            "Controller change unconfirmed. Check the hold and private rollback. Step "
            + (marker[1] if marker else "preflight")
        )
