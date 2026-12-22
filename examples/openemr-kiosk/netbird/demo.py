"""Switch just the isolated NetBird pilot issuer, preserving the peer database."""

import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import connector_redirect

import pilot

os.environ["DOD_CONTROLLER_PORT"] = str(pilot.profile().controller_port)
CONFIG = pilot.PRIVATE / "config.yaml"
BACKUP = pilot.PRIVATE / "before-demo-issuer"
DISCOVERY = "/oauth2/.well-known/openid-configuration"
PYTHON = (
    "python@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f"
)


def external(path, *, public, redirect=False):
    if not public or not path.startswith("/oauth2/"):
        raise ValueError("Only a public authorization request is permitted")
    conn = http.client.HTTPSConnection(
        pilot.profile().host("login"), pilot.profile().https_port, timeout=8
    )
    try:
        conn.request("GET", path)
        result = conn.getresponse()
        if redirect:
            return result.status, result.getheader("Location", "")
        return result.status, result.read(512 * 1024)
    finally:
        conn.close()


def check():
    if pilot.profile().platform_ip:
        pilot.check_platform()
    (provider,) = pilot.verify()
    if not re.fullmatch("google-[a-z0-9]+", provider["id"]):
        raise ValueError("Unexpected Google connector")
    if (
        provider["client_id"]
        != pilot.check_private(pilot.PRIVATE / "google-web.json")["web"]["client_id"]
    ):
        raise ValueError("Unexpected Google client")
    origin = pilot.configured_origin()
    code, doc = external(DISCOVERY, public=True)
    if code != 200 or json.loads(doc).get("issuer") != origin + "/oauth2":
        raise ValueError("Private edge issuer mismatch")
    if origin == pilot.demo_origin():
        pilot.check_connector(provider, origin, external)
    else:
        pilot.check_connector(provider, origin, pilot.request_local)
    print("Verified controller and Google redirect for", origin)
    return provider["id"]


def callback(target):
    request = {
        "client_id": pilot.check_private(pilot.PRIVATE / "google-web.json")["web"][
            "client_id"
        ],
        "target": target,
        "demo": pilot.demo_callback(),
        "local": pilot.local_issuer() + "/callback",
        "connector": (BACKUP / "connector").read_text(),
    }
    if subprocess.check_output(
        ["docker", "compose", "ps", "--status", "running", "-q", "management"]
    ).strip():
        raise RuntimeError("Stop the management server first")
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--security-opt=no-new-privileges",
            "--cap-drop=ALL",
            "-v",
            "dod-netbird-pilot_data:/data",
            "-v",
            str(pilot.ROOT / "connector_redirect.py") + ":/migration.py:ro",
            PYTHON,
            "python3",
            "-B",
            "/migration.py",
        ],
        input=json.dumps(request).encode(),
        check=True,
        timeout=30,
    )


def rehearsal(backup, provider):
    client = pilot.check_private(pilot.PRIVATE / "google-web.json")["web"]["client_id"]
    with tarfile.open(backup / "db.tar") as archive:
        if not {"store.db", "idp.db", "events.db"}.issubset(
            {Path(f.name).name for f in archive if f.size > 0}
        ):
            raise ValueError("Missing database backup")
        database = sqlite3.connect(":memory:")
        try:
            database.deserialize(archive.extractfile("./idp.db").read())
            original = database.execute(
                "select * from connector order by id"
            ).fetchall()
            for dest in (pilot.demo_callback(), pilot.local_issuer() + "/callback"):
                if not connector_redirect.update(
                    database,
                    provider,
                    client,
                    dest,
                    demo=pilot.demo_callback(),
                    local=pilot.local_issuer() + "/callback",
                ):
                    raise ValueError("Unexpected callback before migration")
            if (
                database.execute("select * from connector order by id").fetchall()
                != original
            ):
                raise ValueError("Connector round trip failed")
        finally:
            database.close()
    print("Offline rehearsal and exact connector rollback passed")


def configure(source, origin):
    data = pilot.check_private(source)
    server = data["server"]
    if server["listenAddress"] != "127.0.0.1:8080" or origin not in (
        pilot.local_origin(),
        pilot.demo_origin(),
    ):
        raise ValueError("Unexpected controller listener or origin")
    # NetBird derives Signal, STUN and relay from exposedAddress. All three
    # retained peers reach the private controller on their own loopback.
    server["exposedAddress"] = pilot.local_origin()
    server["auth"]["issuer"] = origin + "/oauth2"
    with tempfile.NamedTemporaryFile(dir=pilot.PRIVATE, mode="w", delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, CONFIG)


def up():
    pilot.compose(
        "up", "-d", "--pull", "never", "--no-deps", "--force-recreate", "management"
    )
    pilot.ready()


def retain():
    check()
    ids = subprocess.check_output(
        ["docker", "compose", "ps", "-q", "management", "dashboard", "edge"], text=True
    ).splitlines()
    if len(ids) != 3 or any(not re.fullmatch("[a-f0-9]{12,64}", row) for row in ids):
        raise ValueError("Expected three running pilot services")
    owners = subprocess.check_output(
        [
            "docker",
            "inspect",
            "--format",
            '{{index .Config.Labels "com.docker.compose.project"}}',
            *ids,
        ],
        text=True,
    ).splitlines()
    if owners != ["dod-netbird-pilot"] * 3:
        raise ValueError("Unexpected Docker project")
    pilot.configure(retain=True)
    pilot.compose("config", "--quiet")
    subprocess.run(
        ["docker", "update", "--restart=unless-stopped", *ids],
        stdout=subprocess.DEVNULL,
        check=True,
    )
    policies = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.HostConfig.RestartPolicy.Name}}", *ids],
        text=True,
    ).splitlines()
    if policies != ["unless-stopped"] * 3:
        raise RuntimeError("Unexpected restart policy")
    print("All three controller services will restart unless explicitly stopped.")


def migrate():
    if pilot.configured_origin() != pilot.local_origin() or BACKUP.exists():
        raise ValueError("Migration already attempted. Use check or restore.")
    source = pilot.ROOT / "connector_redirect.py"
    if source.is_symlink() or source.stat().st_mode & 0o777 != 0o644:
        raise ValueError(
            "Install connector_redirect.py as a regular mode 0644 file inside the private directory."
        )
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "-v",
            str(source) + ":/migration.py:ro",
            PYTHON,
            "python3",
            "-B",
            "-c",
            "import sqlite3; compile(open('/migration.py').read(),'/migration.py','exec')",
        ],
        check=True,
        timeout=15,
    )
    provider = check()
    if pilot.api("/api/reverse-proxies/services") or pilot.api(
        "/api/reverse-proxies/clusters"
    ):
        raise ValueError("Drain proxy services first")
    peers = pilot.api("/api/peers")
    if len(peers) != 3 or {p["name"] for p in peers} != {
        pilot.profile().peer_prefix + "-" + r for r in ("broker", "frontend", "guests")
    }:
        raise ValueError("Unexpected pilot peers")
    if any(p["connected"] != (not p["name"].endswith("guests")) for p in peers):
        raise ValueError("Expect a stopped guest and both management peers online")
    BACKUP.mkdir(mode=0o700)
    (BACKUP / "connector").write_text(provider)
    (BACKUP / "config.yaml").write_bytes(CONFIG.read_bytes())
    pilot.compose("stop", "management")
    try:
        # Stop writers for the backup. Never replace a live database on rollback.
        with (BACKUP / "db.tar").open("xb") as out:
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--pull=never",
                    "--network=none",
                    "--read-only",
                    "-v",
                    "dod-netbird-pilot_data:/data:ro",
                    "--entrypoint",
                    "tar",
                    "caddy@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7",
                    "-cf",
                    "-",
                    "-C",
                    "/data",
                    ".",
                ],
                stdout=out,
                check=True,
                timeout=40,
            )
        rehearsal(BACKUP, provider)
        (BACKUP / "verified").touch(exist_ok=False)
        callback(pilot.demo_callback())
        configure(CONFIG, pilot.demo_origin())
        up()
        check()
        for _ in range(30):
            live = pilot.api("/api/peers")
            if {p["id"] for p in live} == {p["id"] for p in peers} and {
                p["id"] for p in live if p["connected"]
            } == {p["id"] for p in peers if p["connected"]}:
                print("Original pilot peers preserved")
                return
            time.sleep(2)
        raise RuntimeError("Original peers did not reconnect")
    except BaseException:
        print("Restoring previous issuer", flush=True)
        restore()
        raise


def restore():
    pilot.compose("stop", "management")
    if (BACKUP / "verified").is_file():
        callback(pilot.local_issuer() + "/callback")
    configure(BACKUP / "config.yaml", pilot.local_origin())
    up()
    check()


if __name__ == "__main__":
    os.umask(0o077)
    os.chdir(pilot.ROOT)
    actions = {"check": check, "apply": migrate, "restore": restore, "retain": retain}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit("Usage: demo.py check|apply|restore|retain")
    actions[sys.argv[1]]()
