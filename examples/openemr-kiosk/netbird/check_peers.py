"""Verify the pilot TCP policies with disposable NetBird peers in Docker."""

import ipaddress
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot

IMAGE = "netbirdio/netbird:0.85.2@sha256:51e03e12652d24976bdb6655fc5acb9434700d8db109a54d6cdd3c7d7ae217c2"
NETWORK = "dod-netbird-pilot_default"
ROLES = ("mobile", "frontend", "guests", "broker")


def docker(*args, timeout=25):
    result = subprocess.run(
        ["docker", *args], check=False, capture_output=True, text=True, timeout=timeout
    )
    if result.returncode:
        # Container output can contain credentials or an OIDC response. Only
        # emit known failure categories, never the response or command line.
        failures = (
            "ConnectionRefusedError",
            "TimeoutError",
            "SSLCertVerificationError",
            "SSLError",
            "Expected private NetBird OIDC redirect with S256 PKCE",
        )
        reason = next(
            (kind for kind in failures if kind in result.stderr), "container error"
        )
        raise RuntimeError(f"Docker {args[0]} failed ({result.returncode}, {reason})")
    return result.stdout.strip()


def remove_fixtures(label):
    # Docker can create a container before the CLI returns its ID.
    selector = ["ps", "-aq", "--no-trunc", "--filter", "label=" + label]
    ids = docker(*selector, timeout=60).splitlines()
    if ids:
        docker("rm", "-f", *ids, timeout=90)
    if docker(*selector, timeout=60):
        raise RuntimeError("Disposable container still present")


def start(name, keypath, label, *, trust=None):
    # The controller advertises localhost. Forward the unmodified TLS stream
    # from each isolated network namespace to the test ingress.
    return docker(
        "run",
        "--detach",
        "--label",
        label,
        "--name",
        name,
        "--hostname",
        name,
        "--network",
        NETWORK,
        "--cap-add=NET_ADMIN",
        "--device=/dev/net/tun",
        "--security-opt=no-new-privileges",
        "--cpus=0.5",
        "--memory=256m",
        "--pids-limit=100",
        "-v",
        f"{keypath}:/enroll:ro",
        "-v",
        f"{trust or pilot.PRIVATE / 'tls.crt'}:/trust.crt:ro",
        "-e",
        "SSL_CERT_FILE=/trust.crt",
        "-e",
        "NB_MANAGEMENT_URL=" + pilot.local_origin(),
        "-e",
        "NB_DISABLE_DNS=true",
        "-e",
        "NB_DISABLE_SERVER_ROUTES=true",
        "-e",
        "NB_DISABLE_CLIENT_ROUTES=true",
        "-e",
        "NB_LOG_LEVEL=warn",
        "--entrypoint",
        "/bin/sh",
        IMAGE,
        "-ec",
        "if [ -s /enroll ]; then export NB_SETUP_KEY_FILE=/enroll; fi; "
        f"nc -lk -s 127.0.0.1 -p {pilot.profile().controller_port} -e /usr/bin/nc edge {pilot.profile().controller_port} & exec /usr/local/bin/netbird-entrypoint.sh",
        timeout=90,
    )


def connected(names):
    for _ in range(45):
        peers = pilot.api("/api/peers")
        active = {
            p["name"]: str(ipaddress.IPv4Address(p["ip"]))
            for p in peers
            if p["connected"]
        }
        if all(name in active for name in names.values()):
            return {role: active[name] for role, name in names.items()}
        if any(
            docker("inspect", "-f", "{{.State.Running}}", n) != "true"
            for n in names.values()
        ):
            break
        time.sleep(1)
    for role, name in names.items():
        proc = subprocess.run(
            ["docker", "logs", "--tail", "20", name],
            check=False,
            capture_output=True,
            text=True,
        )
        logs = (proc.stdout + proc.stderr).lower()
        hints = [
            w
            for w in (
                "tls",
                "refused",
                "unreachable",
                "timeout",
                "permission denied",
                "unknown authority",
                "connected",
                "expired",
                "not found",
                "invalid",
                "failed",
                "unauthenticated",
                "error",
            )
            if w in logs
        ]
        print(role, "diagnostic categories", hints)
    raise RuntimeError("Test peers did not all register")


def receive(name, addr, port):
    result = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            name,
            "timeout",
            "4",
            "nc",
            "-n",
            "-w",
            "3",
            addr,
            port,
        ],
        input="check\n",
        text=True,
        check=False,
        capture_output=True,
        timeout=9,
    )
    if result.stdout == "pilot-ok\n":
        return True
    if result.returncode in (1, 124, 143) and not result.stdout:
        return False
    raise RuntimeError("Unexpected fixture response, status " + str(result.returncode))


def exercise(names, addresses):
    for role, ports in [("frontend", ("443", "8444")), ("broker", ("8445", "8444"))]:
        for port in ports:
            docker(
                "exec",
                "-d",
                names[role],
                "nc",
                "-lk",
                "-s",
                addresses[role],
                "-p",
                port,
                "-e",
                "/bin/sh",
                "-c",
                "read -r line && echo pilot-ok",
            )
            time.sleep(0.15)
            if not receive(names[role], addresses[role], port):
                raise RuntimeError("Fixture unavailable")
    for source, dest, port in [
        ("mobile", "frontend", "443"),
        ("guests", "broker", "8445"),
    ]:
        for _ in range(4):
            if receive(names[source], addresses[dest], port):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Expected route failed for " + source)
        if receive(names[source], addresses[dest], "8444"):
            raise RuntimeError("Unapproved test listener reachable")
        if not receive(names[source], addresses[dest], port):
            raise RuntimeError("Lost approved route")
        print("PASS", source, "to", dest, "allowed", port, "denied 8444")


def run():
    pilot.verify()
    pilot.require_empty()
    groups = {g["name"]: g["id"] for g in pilot.api("/api/groups")}
    names = {role: "dod-" + secrets.token_hex(5) + "-" + role for role in ROLES}
    label = "dod.netbird.test=" + secrets.token_hex(16)
    keys = []
    with tempfile.TemporaryDirectory(dir=pilot.PRIVATE) as tmp:
        try:
            for role, name in names.items():
                key = pilot.api(
                    "/api/setup-keys",
                    "POST",
                    {
                        "name": name,
                        "type": "one-off",
                        "expires_in": 86400,
                        "auto_groups": [groups["DOD " + role]],
                        "usage_limit": 1,
                        "ephemeral": True,
                    },
                )
                keys.append(key["id"])
                keypath = Path(tmp) / role
                keypath.write_text(key["key"])
                start(name, keypath, label)
            addresses = connected(names)
            print("All four peers connected.")
            if sys.argv[1:] == ["--proxy"]:
                from proxy_check import check

                check(docker, names, addresses, groups, tmp, label)
            else:
                exercise(names, addresses)
        finally:
            errors = []
            try:
                remove_fixtures(label)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                errors.append("container")
            for peer in pilot.api("/api/peers") or []:
                if peer["name"] in names.values():
                    try:
                        pilot.api("/api/peers/" + peer["id"], "DELETE")
                    except RuntimeError:
                        errors.append("peer")
            for key_id in keys:
                try:
                    pilot.api("/api/setup-keys/" + key_id, "DELETE")
                except RuntimeError:
                    errors.append("setup key")
            if errors or pilot.api("/api/peers") or pilot.api("/api/setup-keys"):
                raise RuntimeError("Check test cleanup: " + str(errors))
            print("Temporary enrollment keys, test peers and containers removed.")


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--proxy"]):
        sys.exit("Expected no arguments or --proxy")
    os.umask(0o077)
    run()
