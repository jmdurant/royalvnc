"""Rotate the empty Mac controller with a registered proxy and four lab peers."""

import contextlib
import os
import secrets
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from . import check_peers as peers
    from . import enroll, pilot, retained_proxy
    from . import lab_tls as tls
    from . import proxy_check as proxy
else:
    import check_peers as peers
    import enroll
    import lab_tls as tls
    import proxy_check as proxy
    import retained_proxy

    import pilot

require = tls.require
docker = peers.docker


def inventory(names, groups, connected):
    rows = enroll.inventory()
    require(len(rows) == len(names) and not pilot.api(enroll.KEYS))
    identities = {}
    for role, name in names.items():
        (row,) = [r for r in rows if r["name"] == name]
        if connected:
            identities[role] = enroll.validate_peer(row, name, groups["DOD " + role])
        else:
            identities[role] = row["id"], row["ip"]
    for index in (0, 1):
        require(len({v[index] for v in identities.values()}) == len(names))
    return identities, all(row["connected"] is connected for row in rows)


def remove_test_peers(label, names):
    try:
        peers.remove_fixtures(label)
    finally:
        with contextlib.ExitStack() as cleanup:
            for row in enroll.inventory():
                if row["name"] in names.values():
                    cleanup.callback(
                        pilot.api, enroll.PEERS + "/" + row["id"], "DELETE"
                    )


class Clients:
    def __init__(self, root, groups):
        self.pin = root / "peer.crt"
        self.groups = groups
        self.label = "dod.netbird.test=" + secrets.token_hex(16)
        self.names = {r: "dod-" + secrets.token_hex(5) + "-" + r for r in peers.ROLES}
        self.ids = []

    def register(self, original):
        self.pin.write_bytes(original)
        with contextlib.ExitStack() as keys:
            for role, name in self.names.items():
                password = keys.enter_context(
                    enroll.one_time(name, self.groups["DOD " + role])
                )
                path = self.pin.parent / role
                path.write_text(password)
                self.ids.append(peers.start(name, path, self.label, trust=self.pin))
            peers.connected(self.names)
        for role in self.names:
            (self.pin.parent / role).write_bytes(b"")
        self.identity, active = inventory(self.names, self.groups, True)
        require(active)
        print("PASS four one-use keys consumed and removed")

    def check(self, pin):
        addresses = peers.connected(self.names)
        identities, active = inventory(self.names, self.groups, True)
        require(active and identities == self.identity)
        for cid in self.ids:
            check_mount(cid, self.pin, pin)
        peers.exercise(self.names, addresses)
        print("PASS four original peer IDs, addresses and groups, no setup keys")

    def stop(self):
        docker("stop", "-t", "5", *self.ids, timeout=55)
        for _ in range(25):
            identities, stopped = inventory(self.names, self.groups, False)
            require(identities == self.identity)
            if stopped:
                return
            time.sleep(1)
        raise TimeoutError("Expected four disconnected test peers")

    def restart(self, pin):
        self.pin.write_bytes(pin)
        docker("start", *self.ids, timeout=55)


def check_mount(cid, path, expected):
    fmt = '{{range .Mounts}}{{if eq .Destination "/trust.crt"}}{{.Type}} {{.RW}} {{.Source}}{{end}}{{end}}'
    require(
        tls.restricted(path) == expected
        and docker("inspect", "-f", fmt, cid) == "bind false " + str(path)
        and docker("exec", cid, "sha256sum", "/trust.crt").split()
        == [tls.digest(expected), "/trust.crt"]
    )


def create_cert(stem, name, ext):
    tls.command(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-nodes",
        "-days",
        "1",
        "-subj",
        "/CN=" + name,
        "-addext",
        ext,
        "-keyout",
        str(stem.with_suffix(".key")),
        "-out",
        str(stem.with_suffix(".crt")),
    )


def certificates(root, cfg):
    folder = root / "tls"
    folder.mkdir()
    for stem, name, ext in (
        (root / "broker", "broker.invalid", "basicConstraints=critical,CA:TRUE"),
        (
            folder / "tls",
            cfg.domain,
            "subjectAltName=DNS:"
            + cfg.host("workspace")
            + ",DNS:"
            + cfg.host("desktop"),
        ),
    ):
        create_cert(stem, name, ext)
    return tls.restricted(root / "broker.crt")


class LocalIssuer:
    """Keep the lab's localhost issuer separate from its private proxy hosts."""

    def __init__(self, cfg):
        self.host = cfg.host
        self.cfg = cfg

    def origin(self, role):
        require(role == "login")
        return self.cfg.controller_origin

    def authority(self, role):
        if role == "login":
            return urlsplit(self.cfg.controller_origin).netloc
        return self.cfg.host(role)


def readback(cfg, registration, routes):
    (token,) = [t for t in pilot.api(proxy.TOKENS) if not t["revoked"]]
    (cluster,) = pilot.api(proxy.CLUSTERS)
    services = pilot.api(proxy.SERVICES)
    require(
        (token["id"], token["name"]) == (registration["id"], registration["name"])
        and cluster["address"] == cfg.domain
        and cluster["online"] is True
        and len(services) == len(routes)
        and {s["id"] for s in services} == routes.keys()
    )
    for service_id, spec in routes.items():
        actual = pilot.api(proxy.SERVICES + "/" + service_id)
        require(actual["id"] == service_id)
        retained_proxy.validate_service(spec, actual)


def remove_proxy(name, cfg):
    # The launcher assigns only the deployment label. Require both it and the
    # random per-run name even if the Docker client timed out during launch.
    selector = (
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        "name=^/" + name + "$",
        "--filter",
        "label=dod.profile=" + cfg.fingerprint(),
    )
    ids = docker(*selector).splitlines()
    if ids:
        (cid,) = ids
        docker("rm", "-f", cid)
    require(not docker(*selector))


@contextlib.contextmanager
def running(cfg, record, pin, broker):
    bundle = pin + b"\n" + broker
    path = retained_proxy.ROOT / "roots.crt"
    path.write_bytes(bundle)
    try:
        retained_proxy.launch(cfg, record)
        check_mount(record["name"], path, bundle)
        for _ in range(35):
            clusters = pilot.api(proxy.CLUSTERS) or []
            if (
                len(clusters) == 1
                and clusters[0]["online"]
                and clusters[0]["address"] == cfg.domain
            ):
                try:
                    with socket.create_connection(
                        ("127.0.0.1", record["port"]), timeout=2
                    ):
                        break
                except ConnectionRefusedError:
                    pass
            time.sleep(1)
        else:
            raise TimeoutError("Proxy did not come online")
        yield
    finally:
        remove_proxy(record["name"], cfg)


PROBES = (
    ("workspace", "/", "GET"),
    ("desktop", "/workspace", "GET"),
    ("desktop", "/open", "GET"),
    ("desktop", "/", "GET"),
    ("desktop", "/workspace/wake", "POST"),
)


def redirects(cfg, record):
    for role, path, method in PROBES:
        retained_proxy.probe(LocalIssuer(cfg), record["port"], role, path, method)
        print("PASS", role, method, path, "requires sign-in")


def remove_cluster(domain):
    if any(row["address"] == domain for row in pilot.api(proxy.CLUSTERS) or []):
        pilot.api(proxy.CLUSTERS + "/" + domain, "DELETE")


def exercise(root, cfg, clients, original, gateway=None, *, rotate=True):
    broker = certificates(root, cfg)
    targets = {role: row[0] for role, row in clients.identity.items()}
    targets[cfg.peer_prefix + "-guests"] = targets.pop("guests")
    specs = proxy.service_specs(targets, clients.groups, deployment=cfg)
    routes = {}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    name = "dod-rotation-" + secrets.token_hex(8)
    require(not docker("ps", "-aq", "--filter", "name=^/" + name + "$"))
    with contextlib.ExitStack() as cleanup:
        cleanup.callback(remove_cluster, cfg.domain)
        token = pilot.api(proxy.TOKENS, "POST", {"name": name, "expires_in": 3600})
        cleanup.callback(pilot.api, proxy.TOKENS + "/" + token["id"], "DELETE")
        record = {
            "name": name,
            "id": token["id"],
            "port": port,
            "token": token["plain_token"],
        }

        if gateway:
            check_gateway = cleanup.enter_context(
                gateway(root, cfg, record, original, clients.label)
            )

        def phase(label, pin):
            print("Checking", label, "controller and proxy")
            clients.check(pin)
            with running(cfg, record, pin, broker):
                if label == "original":
                    for spec in specs:
                        row = pilot.api(proxy.SERVICES, "POST", spec)
                        cleanup.callback(
                            pilot.api, proxy.SERVICES + "/" + row["id"], "DELETE"
                        )
                        routes[row["id"]] = spec
                require(len(routes) == len(specs))
                readback(cfg, record, routes)
                redirects(cfg, record)
                if gateway:
                    check_gateway(label, pin)
                print(
                    "PASS",
                    label,
                    "proxy trust bundle, registration, services and SSO policies",
                )

        phase("original", original)
        if not rotate:
            return
        clients.stop()
        with tls.temporary_leaf() as replacement:
            clients.restart(replacement)
            phase("replacement", replacement)
            clients.stop()
        clients.restart(original)
        phase("restored", original)


def main(gateway=None):
    with tls.locked_lab():
        registered(gateway, rotate=True)


def registered(gateway, *, rotate):
    """Use only an empty lab under the caller's exclusive maintenance lock."""
    pilot.require_empty()
    providers, groups, _ = pilot.inspect_pilot()
    require(
        not providers
        and not os.path.lexists(retained_proxy.ROOT)
        and not any(pilot.PRIVATE.glob("proxy-test-*"))
    )
    cfg = pilot.profile()
    original = tls.restricted(pilot.PRIVATE / tls.CRT)
    require(cfg.tester_group not in groups)
    with contextlib.ExitStack() as cleanup:
        tmp = cleanup.enter_context(
            tempfile.TemporaryDirectory(dir=pilot.PRIVATE, prefix="proxy-test-")
        )
        group = pilot.api(
            "/api/groups", "POST", {"name": cfg.tester_group, "peers": []}
        )
        cleanup.callback(pilot.api, "/api/groups/" + group["id"], "DELETE")
        groups[cfg.tester_group] = group["id"]
        # The existing launcher reads its working directory from this module
        # variable. Give this single-use process only the temporary path.
        retained_proxy.ROOT = Path(tmp)
        os.environ["DOD_PILOT_TESTER"] = "test@example.invalid"
        clients = Clients(Path(tmp), groups)
        try:
            clients.register(original)
            exercise(Path(tmp), cfg, clients, original, gateway, rotate=rotate)
        finally:
            remove_test_peers(clients.label, clients.names)
    pilot.require_empty()
    require(not any(g["name"] == cfg.tester_group for g in pilot.api("/api/groups")))
    print("PASS removed test identities, proxy, routes and credentials")


if __name__ == "__main__":
    main()
