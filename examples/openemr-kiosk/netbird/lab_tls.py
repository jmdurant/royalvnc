"""Exercise controller trust rotation only in the retained, synthetic Mac lab.

A temporary Compose override switches the two bind mounts and key. The original
files remain in place for rollback even after an operator connection failure.
"""

import contextlib
import fcntl
import hashlib
import http.client
import io
import json
import os
import signal
import socket
import ssl
import stat
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot

PROJECT = "dod-netbird-pilot"
EDGE = "edge"
MANAGEMENT = "management"
CRT = "tls.crt"
KEY = "tls.key"
OVERLAY = "rehearsal.json"
HERE = pilot.PRIVATE / "tls-rehearsal"


def require(value):
    if not value:
        raise ValueError("Check the isolated controller, mounts and test peer")


def command(*args, timeout=20):
    return subprocess.check_output(
        args, text=True, stderr=subprocess.DEVNULL, timeout=timeout
    ).strip()


def compose(*args, candidate=False, timeout=20):
    files = ["-f", "compose.yaml"]
    if candidate:
        files.extend(["-f", str(HERE / OVERLAY)])
    return command("docker", "compose", *files, *args, timeout=timeout)


def restricted(file):
    info = file.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and stat.S_IMODE(info.st_mode) == 0o600
        and 0 < info.st_size < 16384
    )
    return file.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def lab_only():
    cfg = pilot.profile()
    require(
        Path.cwd() == pilot.ROOT == Path.home() / "dod-controller-lab"
        and os.getuid() == 1000
        and cfg.ssh_user == "dodcontrol"
        and cfg.domain == "local.example.invalid"
        and cfg.zone == "example.invalid"
        and cfg.peer_prefix == "local-test"
        and not cfg.additional_desktops
        and not getattr(cfg, "platform_ip", "")
        and cfg.assignment == "https"
        and pilot.configured_origin() == pilot.local_origin()
        and not pilot.PRIVATE.is_symlink()
        and digest(restricted(pilot.ROOT / "compose.yaml"))
        == "b3048d2cf2c015a205ed5a2a55972ba739ea2b30703b01732fdb5a59e48bc063"
        and set(restricted(pilot.ROOT / ".env").decode().splitlines())
        == {f"DOD_CONTROLLER_PORT={cfg.controller_port}", "DOD_RESTART=unless-stopped"}
    )


def override():
    def bind(name, target):
        return {
            "type": "bind",
            "source": str(HERE / name),
            "target": target,
            "read_only": True,
            "bind": {"create_host_path": False},
        }

    return {
        "services": {
            EDGE: {"volumes": [bind(CRT, "/tls.crt"), bind(KEY, "/tls.key")]},
            MANAGEMENT: {"volumes": [bind(CRT, "/etc/netbird/tls.crt")]},
        }
    }


def projection(candidate):
    data = json.loads(compose("config", "--format", "json", candidate=candidate))
    require(data["name"] == PROJECT)
    services = data["services"]
    require(set(services) == {EDGE, MANAGEMENT, "dashboard"})
    (port,) = services[EDGE]["ports"]
    require(
        port["host_ip"] == "127.0.0.1"
        and port["target"] == pilot.profile().controller_port
        and int(port["published"]) == port["target"]
        and services[MANAGEMENT]["environment"]["NB_SETUP_PAT_ENABLED"] == "false"
        and services[MANAGEMENT]["network_mode"] == "service:edge"
        and all(row["restart"] == "unless-stopped" for row in services.values())
    )
    return data


def compare(before, after):
    """Allow only the controller cert/key sources to differ in the whole project."""
    for service, section in override()["services"].items():
        volumes = after["services"][service]["volumes"]
        for mount in section["volumes"]:
            (pos,) = [
                i for i, m in enumerate(volumes) if m["target"] == mount["target"]
            ]
            (original,) = [
                v
                for v in before["services"][service]["volumes"]
                if v["target"] == mount["target"]
            ]
            require(
                volumes[pos] in (mount, mount | {"bind": {}})
                and original["type"] == "bind"
                and original["source"]
                == str(pilot.PRIVATE / Path(mount["source"]).name)
                and original["read_only"] is True
            )
            volumes[pos] = original
    require(before == after)


def inspect_mounts(folder):
    ids = compose("ps", "-q").splitlines()
    require(len(ids) == 3)
    rows = json.loads(command("docker", "inspect", *ids))
    services = {r["Config"]["Labels"]["com.docker.compose.service"]: r for r in rows}
    require(set(services) == {EDGE, MANAGEMENT, "dashboard"})
    for row in rows:
        labels = row["Config"]["Labels"]
        require(
            row["State"]["Running"]
            and labels["com.docker.compose.project"] == PROJECT
            and labels["com.docker.compose.project.working_dir"] == str(pilot.ROOT)
        )
    require(
        services[MANAGEMENT]["HostConfig"]["NetworkMode"]
        == "container:" + services[EDGE]["Id"]
    )
    for name, section in override()["services"].items():
        row = services[name]
        for spec in section["volumes"]:
            target = spec["target"]
            file = folder / Path(spec["source"]).name
            (mount,) = [m for m in row["Mounts"] if m["Destination"] == target]
            require(
                mount["Type"] == "bind"
                and not mount["RW"]
                and mount["Source"] == str(file)
            )
            if file.name == CRT:
                require(
                    command("docker", "exec", row["Id"], "sha256sum", target).split()
                    == [digest(restricted(file)), target]
                )
    (volume,) = [
        v
        for v in services[MANAGEMENT]["Mounts"]
        if v["Destination"] == "/var/lib/netbird"
    ]
    require(volume["Type"] == "volume" and volume["Name"] == PROJECT + "_data")
    return {role: (v["Id"], v["Image"]) for role, v in services.items()}


def served(cert):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=cert.decode())
    with (
        socket.create_connection(
            ("127.0.0.1", pilot.profile().controller_port), timeout=5
        ) as raw,
        ctx.wrap_socket(raw, server_hostname="localhost") as client,
    ):
        require(
            client.getpeercert(binary_form=True)
            == ssl.PEM_cert_to_DER_cert(cert.decode())
        )


def verified(folder, rejected=None):
    with contextlib.redirect_stdout(io.StringIO()):
        require(pilot.verify() == [])
    served(restricted(folder / CRT))
    if rejected is not None:
        try:
            served(rejected)
        except ssl.SSLCertVerificationError:
            pass
        else:
            raise ValueError("Previous trust was accepted")
    return inspect_mounts(folder)


@contextlib.contextmanager
def replacement_reads(cert):
    """Read the same API during the drill without editing the installed client's pin."""
    original_api = pilot.api
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=cert.decode())

    def read(path, *, public=False):
        require(path.startswith(("/api/", "/oauth2/")))
        headers = {}
        if not public:
            headers["Authorization"] = (
                "Token " + pilot.check_private(pilot.PRIVATE / "pat.json")["token"]
            )
        with contextlib.closing(
            http.client.HTTPSConnection(
                "localhost", pilot.profile().controller_port, context=ctx, timeout=10
            )
        ) as client:
            client.request("GET", path, headers=headers)
            with client.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError("Check replacement controller health")
                return json.load(response, object_pairs_hook=pilot.deployment.unique)

    # This is the single-threaded lab enrollment process. No writes are
    # permitted during replacement. Always restore the normal API for cleanup.
    pilot.api = read
    try:
        yield
    finally:
        pilot.api = original_api


def restart(candidate):
    compose(
        "up",
        "-d",
        "--no-build",
        "--pull",
        "never",
        "--force-recreate",
        "--no-deps",
        EDGE,
        MANAGEMENT,
        candidate=candidate,
        timeout=110,
    )


def check_services(initial, current):
    require(initial["dashboard"] == current["dashboard"])
    for role in (EDGE, MANAGEMENT):
        require(
            initial[role][0] != current[role][0]
            and initial[role][1] == current[role][1]
        )


def generate():
    HERE.mkdir(mode=0o700)
    command(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:3072",
        "-nodes",
        "-days",
        "30",
        "-subj",
        "/CN=localhost",
        "-addext",
        "subjectAltName=DNS:localhost,IP:127.0.0.1",
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "extendedKeyUsage=serverAuth",
        "-keyout",
        str(HERE / KEY),
        "-out",
        str(HERE / CRT),
    )
    with (HERE / OVERLAY).open("x") as stream:
        json.dump(override(), stream)
    restricted(HERE / KEY)
    return restricted(HERE / CRT)


@contextlib.contextmanager
def temporary_leaf():
    original = restricted(pilot.PRIVATE / CRT)
    key = digest(restricted(pilot.PRIVATE / KEY))
    command(
        "openssl",
        "x509",
        "-in",
        str(pilot.PRIVATE / CRT),
        "-checkend",
        "3600",
        "-noout",
    )
    before = verified(pilot.PRIVATE)
    config = projection(False)
    replacement = generate()
    require(replacement != original and digest(restricted(HERE / KEY)) != key)
    try:
        compare(config, projection(True))
    except Exception:
        clear_trial(replacement)
        raise
    print("Verified lab controller mounts and replacement plan", file=sys.stderr)
    try:
        restart(True)
        with replacement_reads(replacement):
            check_services(before, verified(HERE, original))
            yield replacement
    finally:
        require(
            restricted(pilot.PRIVATE / CRT) == original
            and digest(restricted(pilot.PRIVATE / KEY)) == key
            and projection(False) == config
        )
        restart(False)
        check_services(before, verified(pilot.PRIVATE, replacement))
        clear_trial(replacement)
        print(
            "PASS restored original controller certificate, services and private mounts",
            file=sys.stderr,
        )


def clear_trial(replacement):
    require(
        restricted(HERE / CRT) == replacement
        and pilot.check_private(HERE / OVERLAY) == override()
    )
    for file in (KEY, CRT, OVERLAY):
        (HERE / file).unlink()
    HERE.rmdir()


def stopped(enroll, peer, name):
    # A stale connected flag is insufficient evidence of a fresh connection.
    for _ in range(25):
        (row,) = enroll["inventory"]()
        require((row["id"], row["ip"], row["name"]) == (*peer, name))
        if row["connected"] is False:
            return
        time.sleep(1)
    raise TimeoutError("Guest did not disconnect")


def trial(enroll, name, group, peer):
    original = restricted(pilot.PRIVATE / CRT)

    def reconnect(phase, cert):
        pin = digest(cert)
        enroll["send"](phase=phase, pin=pin, cert=cert.decode())
        require(enroll["receive"]() == {"connected": phase, "pin": pin})
        require(
            enroll["connected"](name, group) == peer
            and not pilot.api("/api/setup-keys")
        )
        enroll["send"](accepted=phase)

    require(enroll["receive"]() == {"stopped": "original"})
    stopped(enroll, peer, name)
    with temporary_leaf() as new:
        stopped(enroll, peer, name)
        reconnect("replacement", new)
        require(enroll["receive"]() == {"stopped": "replacement"})
        stopped(enroll, peer, name)
    stopped(enroll, peer, name)
    reconnect("restored", original)


@contextlib.contextmanager
def locked_lab():
    os.umask(0o077)
    lab_only()
    with (pilot.PRIVATE / ".lab-maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pilot.require_empty()
        require(not os.path.lexists(HERE))
        # Do not leave a switched mount if the terminal is closed mid-test.
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        yield


def rehearse(enroll):
    with locked_lab():
        enroll["serve"](lab=True, rehearsal=lambda *args: trial(enroll, *args))
