"""Controller half of the Mac application switch. Loaded over pinned SSH."""

import contextlib
import fcntl
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from pilot import proxy_preview as preview

    from . import application_access as access
    from . import application_route as route
    from . import enroll, pilot, proxy_check, proxy_source, retained_proxy
    from . import enrollment_login as login
    from . import rollout_files as files
else:
    import application_access as access
    import application_route as route
    import enroll
    import enrollment_login as login
    import proxy_check
    import proxy_preview as preview
    import proxy_source
    import retained_proxy
    import rollout_files as files

    import pilot

require = route.require


def step(label):
    print("step=rollout-" + label, file=sys.stderr, flush=True)


def compose_environment(site):
    # Importing demo for the pinned reader sets this one value. Compose
    # must read all settings from the verified edge file.
    env = os.environ.copy()
    require(
        env.pop("DOD_CONTROLLER_PORT", str(site.controller_port))
        == str(site.controller_port)
    )
    require(not any(name.startswith(("DOD_", "COMPOSE_")) for name in env))
    return env


def command(*args, cwd=None, timeout=15, env=None):
    return subprocess.check_output(
        args, cwd=cwd, timeout=timeout, env=env, stderr=subprocess.DEVNULL, text=True
    ).strip()


def check_proxy(before, after):
    name = before.peer_prefix + "-proxy"
    identities = command(
        "docker", "ps", "-aq", "--no-trunc", "--filter", "name=^/" + name + "$"
    ).split()
    if not identities:
        return None
    (cid,) = identities
    (item,) = json.loads(command("docker", "inspect", cid))
    spec = item["Config"]
    host = item["HostConfig"]
    profile = spec["Labels"]["dod.profile"]
    require(
        re.fullmatch("[a-f0-9]{64}", cid)
        and item["Id"] == cid
        and item["Name"] == "/" + name
        and profile in (before.fingerprint(), after.fingerprint())
        and spec["Image"] == proxy_check.PROXY
        and item["Image"]
        == command(
            "docker", "image", "inspect", "--format", "{{.Id}}", proxy_check.PROXY
        )
        and host["NetworkMode"] == "host"
        and not host["Privileged"]
        and host["ReadonlyRootfs"]
        and host["RestartPolicy"]["Name"] == "unless-stopped"
        and not host["CapAdd"]
        and host["CapDrop"] == ["ALL"]
        and host["SecurityOpt"] == ["no-new-privileges"]
        and len(item["Mounts"]) == 2
        and {(m["Destination"], m["Source"], m["RW"]) for m in item["Mounts"]}
        == {
            ("/certs", str(retained_proxy.ROOT / "tls"), False),
            ("/trust.crt", str(retained_proxy.ROOT / "roots.crt"), False),
        }
    )
    return cid, profile, item["State"]["Running"]


def check_gateway(image):
    edge = Path.home() / "dod-private-edge"
    (r,) = json.loads(command("docker", "inspect", "dod-private-edge-tls-1"))
    labels = r["Config"]["Labels"]
    expected = {
        "/etc/caddy/Caddyfile": str(edge / "Caddyfile.local"),
        **{
            "/run/" + name: str(edge / "private" / name)
            for name in (
                "links",
                "routes",
                "site",
                "clinical",
                "controller.crt",
                "ingress",
            )
        },
    }
    require(
        r["Image"] == image
        and r["State"]["Running"]
        and r["HostConfig"]["NetworkMode"] == "host"
        and labels["com.docker.compose.project"] == "dod-private-edge"
        and labels["com.docker.compose.service"] == "tls"
        and labels["com.docker.compose.project.config_files"]
        == str(edge / "local.yaml")
        and r["HostConfig"]["ReadonlyRootfs"]
        and r["Config"]["User"] == "1000:1000"
        and len(r["Mounts"]) == len(expected)
        and {
            m["Destination"]: m["Source"]
            for m in r["Mounts"]
            if m["RW"] is (m["Destination"] == "/run/ingress")
        }
        == expected
    )
    return r["Id"]


def authorize(before, after, request, folder, *, preview_only=False):
    site = pilot.profile()
    require(
        site in (before, after)
        and site.assignment == "https"
        and site.zone != "example.invalid"
        and pilot.configured_origin() == pilot.demo_origin()
        and before.controller_origin == after.controller_origin
    )
    channel = login.secure_channel(
        pilot.ROOT, files.digest(files.read(pilot.PRIVATE / "tls.crt"))
    )
    token = login.authorize(
        channel, pilot.local_origin(), pilot.demo_origin() + "/oauth2"
    )

    def api(path, method="GET", body=None):
        allowed_read = method == "GET" and body is None and path in login.READ
        require(
            allowed_read
            or (
                not preview_only
                and request["action"] in ("candidate", "original")
                and (
                    (method == "POST" and path in (access.GROUPS, access.SERVICES))
                    or (
                        method == "DELETE"
                        and body is None
                        and any(
                            re.fullmatch(re.escape(base) + r"/[\w-]{1,80}", path)
                            for base in (access.GROUPS, access.SERVICES)
                        )
                    )
                    or (
                        method == "PUT"
                        and re.fullmatch(r"/api/users/[a-zA-Z0-9_-]{8,180}", path)
                        and body.keys() == {"is_blocked", "role", "auto_groups"}
                        and body["role"] == "user"
                        and body["is_blocked"] is False
                    )
                )
            )
        )
        status, location, data = channel(path, method, body, session=token)
        require(status in (200, 201, 204) and not location)
        return login.parse(data) if data else None

    owner = api(login.SELF)
    require(
        owner["role"] == "owner"
        and owner["email"] == pilot.OWNER
        and owner["is_current"] is True
        and owner["is_blocked"] is False
        and owner["is_service_user"] is False
        and owner["pending_approval"] is False
    )
    (provider,) = api(pilot.PROVIDERS)
    (record,) = [r for r in api(proxy_check.TOKENS) if not r["revoked"]]
    current = pilot.check_private(retained_proxy.TOKEN)
    require(
        provider["type"] == "google"
        and record["id"] == current["id"]
        and record["name"] == current["name"]
        and not record.get("expires_at")
        and not any(k["valid"] for k in api(enroll.KEYS) or [])
    )
    original = pilot.api
    try:
        pilot.api = api
        pilot.settings()
        pilot.check_networks()
    finally:
        pilot.api = original
    policies = api("/api/policies")
    require(
        len(policies) == len(pilot.RULES)
        and {p["name"] for p in policies} == pilot.RULES.keys()
    )

    def owners(groups, uid, granted):
        for policy in policies:
            pilot.inspect_rule(policy, groups)
        if not preview_only:
            require(
                files.digest((request["review"] + ":approval:" + uid).encode())
                == request["approval"]
            )
        check_owner(after, groups, provider["id"], uid, granted)

    withdraw = request["action"] == "original"
    if preview_only or (withdraw and not os.path.lexists(folder / "access.json")):
        _, _, groups, uid, *_ = access.inspect(
            api,
            before,
            after,
            provider["id"],
            None,
            offline_restore=False,
            plan=request["plan"],
        )
        owners(groups, uid, False)
        return

    for _ in range(4):
        if access.advance(
            api,
            before,
            after,
            provider["id"],
            request["review"],
            folder,
            owners,
            step,
            withdraw=withdraw,
            plan=request["plan"],
        ):
            return
    raise ValueError("Unconfirmed controller inventory")


def check_owner(after, groups, connector, uid, granted):
    """Read only the assignment from the pinned SQLite reader, even before forwarding starts."""
    import demo

    desktops = {
        groups[m.tester_group]: m.peer_prefix + "-guests"
        for m in after.profiles()
        if m.tester_group in groups
    }
    program = files.read(pilot.ROOT / "proxy_source.py").split(
        b'if __name__ == "__main__":'
    )[0]
    program += b"""
common,desktops=json.loads(sys.argv[1])
with closing(sqlite3.connect("file:/data/idp.db?mode=ro",uri=True)) as idp:
    idp.execute("PRAGMA query_only=ON")
    connector=google_connector(idp)
with closing(sqlite3.connect("file:/data/store.db?mode=ro",uri=True)) as db:
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("BEGIN")
    ((account,),)=db.execute("SELECT id FROM accounts").fetchall()
    print(json.dumps([connector,ownership(db,account,connector,common,desktops)]))
"""
    path = pilot.PRIVATE / proxy_source.READER
    if os.path.lexists(path):
        row = pilot.check_private(path)
        cid = proxy_source.helper(row["id"], demo.PYTHON, pilot.profile().fingerprint())
        args = ["exec", "-i", cid]
    else:
        args = ["run", "--rm", "-i", *proxy_source.LIMITS, demo.PYTHON]
    raw = subprocess.check_output(
        [
            "docker",
            *args,
            "/usr/local/bin/python",
            "-IB",
            "-",
            json.dumps([groups["DOD users"], desktops]),
        ],
        input=program,
        timeout=15,
        stderr=subprocess.DEVNULL,
    )
    actual, report = login.parse(raw)
    require(actual == connector)
    for member in after.profiles():
        key = member.peer_prefix + "-guests"
        expected = (
            None
            if member.application and not granted
            else files.digest(f"{report['nonce']}:{key}:{uid}".encode())
        )
        require(report["owners"].get(key) == expected)


def switch(before, after, request, folder, original, proposed):
    candidate = request["action"] == "candidate"
    require(
        request["action"] in ("original", "candidate")
        and re.fullmatch("[a-f0-9]{64}", request["approval"])
    )
    desired, prior = (proposed, original) if candidate else (original, proposed)
    site = after if candidate else before
    edge = Path.home() / "dod-private-edge"
    step("preflight")
    env = compose_environment(site)
    check_gateway(request["image"])
    proxy = check_proxy(before, after)
    step("memberships")
    authorize(before, after, request, folder)
    step("remove-reader")
    reader = pilot.PRIVATE / proxy_source.READER
    if os.path.lexists(reader):
        proxy_source.configure_reader(remove=True)
    step("proxy-stop")
    require(proxy == check_proxy(before, after))
    if proxy and (proxy[1] != site.fingerprint() or not proxy[2]):
        command("docker", "rm", "-f", proxy[0], timeout=45)
    step("install")
    files.install(Path.home(), prior, desired)
    require(
        pilot.profile() == site
        and pilot.deployment.load(edge / "deployment.json") == site
    )
    step("gateway")
    require(compose_environment(site) == env)
    command(
        "docker",
        "compose",
        "--env-file",
        "private/edge.env",
        "-f",
        "local.yaml",
        "up",
        "-d",
        "--force-recreate",
        "--pull",
        "never",
        "--no-build",
        "tls",
        cwd=edge,
        env=env,
        timeout=75,
    )
    check_gateway(request["image"])
    step("proxy-start")
    retained_proxy.launch(site, pilot.check_private(retained_proxy.TOKEN))
    require(check_proxy(before, after)[1:] == (site.fingerprint(), True))
    step("reader")
    for _ in range(35):
        try:
            report = login.parse(
                command(sys.executable, "-B", "proxy_source.py", "source")
            )
            require(
                report["profile"] == site.fingerprint()
                and all(report["owners"].values())
            )
            break
        except subprocess.CalledProcessError:
            time.sleep(1)
    else:
        raise ValueError("Missing current proxy report")
    proxy_source.configure_reader()
    step("verify")
    require(files.files(Path.home(), desired) == desired)
    authorize(before, after, request, folder)
    require(check_proxy(before, after)[1:] == (site.fingerprint(), True))


def run(request):
    os.umask(0o077)
    home = Path.home()
    before = pilot.deployment.parse(request["current"])
    after = pilot.deployment.parse(request["candidate"])
    action = request["action"]
    revision = request["revision"]
    require(
        re.fullmatch("[0-9a-f]{24}", revision)
        and re.fullmatch("[0-9a-f]{64}", request["review"])
        and re.fullmatch("sha256:[a-f0-9]{64}", request["image"])
        and action in ("prepare", "candidate", "original", "read")
    )
    step("tools")
    for name, expected in request["hashes"].items():
        require(files.digest((home / name).read_bytes()) == expected)
    parent = home / ".dod-workspace-rosters"
    preview.directory(parent)
    folder = parent / ("before-" + revision)
    with contextlib.ExitStack() as stack:
        fd = os.open(parent, os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = os.path.lexists(folder)
        require(saved or action == "prepare")
        if saved:
            preview.directory(folder)
        step("files")
        original, proposed = files.changes(
            before, after, request["image"], folder if saved else home, preview=preview
        )
        require(
            len(original) == 11
            and all(
                data in (original[name], proposed[name])
                for name, data in files.files(home, original).items()
            )
        )
        if saved:
            step("rollback")
            review = files.read(folder / "review.json")
            pins = login.parse(review)
            for key in ("plan", "proxy"):
                require(
                    re.fullmatch("[0-9a-f]{64}", pins[key])
                    and request.get(key, pins[key]) == pins[key]
                )
                request[key] = pins[key]
            require(
                files.files(folder, original) == original
                and files.manifest(request, original, proposed) == review
            )
        if action == "prepare":
            step("original")
            require(files.files(home, original) == original)
            initial = check_proxy(before, after)
            require(initial and initial[1:] == (before.fingerprint(), True))
            step("check-gateway")
            active = check_gateway(request["image"])
            step("review")
            claim = route.current(
                {
                    "current": before.fingerprint(),
                    "candidate": request["candidate"],
                    "after": after.fingerprint(),
                    "nonce": secrets.token_hex(16),
                }
            )
            step("compare")
            require(claim["service_plan"] == request["plan"])
            proposal = pilot.check_private(parent / after.fingerprint() / "review.json")
            require(proposal["review"] == request["proxy"])
            step("authorization")
            authorize(before, after, request, folder, preview_only=True)
            step("reversal")
            files.drill(original, proposed)
            require(
                files.files(home, original) == original
                and check_proxy(before, after) == initial
                and check_gateway(request["image"]) == active
            )
            if not saved:
                step("save")
                files.backup(
                    folder, original, files.manifest(request, original, proposed)
                )
                require(files.files(folder, original) == original)
        elif action != "read":
            switch(before, after, request, folder, original, proposed)
        return {
            **{k: request[k] for k in ("review", "plan", "proxy")},
            "count": len(original),
        }
