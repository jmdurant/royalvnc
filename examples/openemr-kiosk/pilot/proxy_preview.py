"""Prepare an inactive loopback certificate and edge routes on the controller."""

import hashlib
import json
import os
import runpy
import ssl
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

if __package__:
    from netbird.mac_gateway import private_file
else:
    from mac_gateway import private_file


def require(condition):
    if not condition:
        raise ValueError("Unexpected proxy configuration")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def directory(path):
    info = path.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and path.resolve() == path
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
    )


def names(site):
    return [site.host("workspace"), *(p.host("desktop") for p in site.profiles())]


def generate(folder, site):
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-days",
            "365",
            "-subj",
            "/CN=" + site.domain,
            "-addext",
            "subjectAltName=DNS:" + ",DNS:".join(names(site)),
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            folder / "tls.key",
            "-out",
            folder / "tls.crt",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=20,
    )
    (folder / "tls.crt").chmod(0o600)
    (folder / "tls.key").chmod(0o600)


def pair(folder, site):
    directory(folder)
    cert, key = folder / "tls.crt", folder / "tls.key"
    raw = private_file(cert)
    private_file(key)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=b"")
    (leaf,) = x509.load_pem_x509_certificates(raw)
    leaf.verify_directly_issued_by(leaf)
    extension = leaf.extensions.get_extension_for_class
    constraints = extension(x509.BasicConstraints)
    require(
        constraints.critical
        and not constraints.value.ca
        and list(extension(x509.ExtendedKeyUsage).value)
        == [ExtendedKeyUsageOID.SERVER_AUTH]
        and list(extension(x509.SubjectAlternativeName).value)
        == [x509.DNSName(name) for name in names(site)]
    )
    subprocess.run(
        ["openssl", "x509", "-noout", "-in", cert, "-checkend", "604800"],
        capture_output=True,
        check=True,
        timeout=5,
    )
    return raw


def handshake(folder, name, trust):
    """Exercise the staged key and hostname verification without opening a listener."""
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(folder / "tls.crt", folder / "tls.key", password=b"")
    client = ssl.create_default_context(cafile=trust)
    # Feed the output of each TLS session directly into the input of the peer.
    inbound, outbound = ssl.MemoryBIO(), ssl.MemoryBIO()
    edge = client.wrap_bio(inbound, outbound, server_hostname=name)
    proxy = server.wrap_bio(outbound, inbound, server_side=True)
    for _ in range(10):
        completed = 0
        for session in (edge, proxy):
            try:
                session.do_handshake()
                completed += 1
            except ssl.SSLWantReadError:
                continue
        if completed == 2:
            require(
                edge.getpeercert(binary_form=True)
                == ssl.PEM_cert_to_DER_cert(trust.read_text())
            )
            return
    raise ValueError("Incomplete proxy handshake")


def supported(before, after):
    # The live single-clinic gateway has no per-guest clinic configuration.
    # Appending a credentialing guest needs two independent private listeners.
    guest = after.profiles()[-1]
    return (
        after.profiles()[:-1] == before.profiles()
        and len(before.clinicians()) == 1
        and bool(guest.application or guest.clinic_access == "credentialing")
    )


def review(root, routes, before, after, render, port):
    require(
        before.assignment == "https"
        and not before.application
        and supported(before, after)
        and type(port) is int
        and 1024 <= port <= 65535
    )
    directory(root)
    directory(routes)
    original = pair(root / "tls", before)
    content = render(before, root / "tls/tls.crt", port).encode()
    require(
        {p.name for p in routes.iterdir()} == {"employees.caddy", "proxy.crt"}
        and private_file(routes / "proxy.crt") == original
        and private_file(routes / "employees.caddy") == content
    )
    return digest(
        json.dumps(
            [
                before.fingerprint(),
                after.fingerprint(),
                port,
                digest(original),
                digest(content),
            ]
        ).encode()
    )


def prepare(parent, before, after, render, port, current, approval):
    """Keep the private key outside the active proxy and its mounted directories."""
    pin = current()
    require(approval is None or approval == pin)
    dest = parent / after.fingerprint()

    def verify(folder):
        directory(folder)
        require(
            {p.name for p in folder.iterdir()}
            == {"tls.key", "tls.crt", "proxy.crt", "employees.caddy", "review.json"}
        )
        raw = pair(folder, after)
        routes = render(after, folder / "tls.crt", port).encode()
        require(
            private_file(folder / "proxy.crt") == raw
            and private_file(folder / "employees.caddy") == routes
            and private_file(folder / "review.json") == manifest(raw, routes)
        )
        for name in names(after):
            handshake(folder, name, folder / "proxy.crt")

    def manifest(raw, routes):
        return json.dumps(
            {
                "source": before.fingerprint(),
                "target": after.fingerprint(),
                "review": pin,
                "port": port,
                "certificate": digest(raw),
                "routes": digest(routes),
            },
            sort_keys=True,
        ).encode()

    if os.path.lexists(parent):
        directory(parent)
    if os.path.lexists(dest):
        verify(dest)
    elif approval is None:
        return {"review": pin, "ready": False}
    else:
        parent.mkdir(mode=0o700, exist_ok=True)
        directory(parent)
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            stage = Path(temp) / "preview"
            stage.mkdir(mode=0o700)
            generate(stage, after)
            raw = pair(stage, after)
            routes = render(after, stage / "tls.crt", port).encode()
            for name, data in (
                ("proxy.crt", raw),
                ("employees.caddy", routes),
                ("review.json", manifest(raw, routes)),
            ):
                with (stage / name).open("xb") as out:
                    os.fchmod(out.fileno(), 0o600)
                    out.write(data)
            verify(stage)
            require(current() == pin and not os.path.lexists(dest))
            stage.rename(dest)
        verify(dest)
    require(current() == pin)
    return {"review": pin, "ready": True}


def browser_inputs(private, site):
    """Collect only the browser certificate pairs in the deployment's host order."""
    pairs = {}
    for i, host in enumerate(site.plan()["dns"]):
        (folder,) = (private / "data/caddy/certificates").glob("*/" + host)
        directory(folder)
        for ext in ("crt", "key"):
            pairs[f"{i}.{ext}"] = private_file(folder / (host + "." + ext))
    return pairs


def check_gateway(edge, before, after, settings):
    import re

    import mac_gateway

    import pilot

    image = settings["image"]
    private = edge / "private"
    require(
        os.getuid() == 1000
        and re.fullmatch("sha256:[0-9a-f]{64}", image)
        and supported(before, after)
        and digest(private_file(pilot.ROOT / "mac_gateway.py"))
        == settings["mac_gateway"]
        and len(Path("/proc/swaps").read_text().splitlines()) == 1
        and subprocess.check_output(
            ["findmnt", "-n", "-o", "FSTYPE", "-T", "/dev/shm"], timeout=5
        ).strip()
        == b"tmpfs"
    )
    for path in (edge, private, private / "site", private / "clinical"):
        directory(path)
    source = private_file(edge / "Caddyfile").decode()
    controller = private_file(private / "controller.crt")
    require(
        controller == private_file(pilot.PRIVATE / "tls.crt")
        and private_file(edge / "local.yaml").decode()
        == mac_gateway.edge_compose(private_file(edge / "edge-compose.yaml").decode())
        and private_file(edge / "Caddyfile.local").decode()
        == mac_gateway.caddy(source, before)
        and not any((private / "clinical").iterdir())
    )
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="dod-edge-") as tmp:
        script = Path(tmp) / "check_employee_edge.py"
        script.write_text(settings["probe"])
        runtime = runpy.run_path(str(script))
        installer = Path(tmp) / "rollout_files.py"
        installer.write_text(settings["installer"])
        rollout = runpy.run_path(str(installer))
    output = runtime["output"]

    def running():
        (cid,) = output(
            "docker",
            "ps",
            "--no-trunc",
            "-q",
            "--filter",
            "label=com.docker.compose.project=dod-private-edge",
            "--filter",
            "label=com.docker.compose.service=tls",
        ).split()
        (item,) = json.loads(output("docker", "inspect", cid))
        require(
            item["Id"] == cid
            and item["Image"] == image
            and item["State"]["Running"]
            and item["HostConfig"]["ReadonlyRootfs"]
            and item["Config"]["User"] == "1000:1000"
        )
        return cid

    active = running()
    network = output(
        "docker",
        "network",
        "inspect",
        "dod-netbird-pilot_default",
        "--format",
        "{{(index .IPAM.Config 0).Subnet}}",
    )
    original = browser_inputs(private, before)
    require({p.name: private_file(p) for p in (private / "site").iterdir()} == original)
    planned = browser_inputs(private, after)
    require(all(planned[name] == raw for name, raw in original.items()))
    print("step=load-rollout", file=sys.stderr, flush=True)
    live, proposed = rollout["changes"](
        before,
        after,
        image,
        Path.home(),
        preview=sys.modules[__name__],
        render=runtime["clinical_routes"],
    )
    print("step=check-active-files", file=sys.stderr)
    read = rollout["files"]
    require(
        len(live) == 11 + int(len(after.clinicians()) > 1)
        and read(Path.home(), live) == live
    )
    counts = []

    def inspect_copy(copy, candidate):
        print("step=check-installed-files", file=sys.stderr)
        site, pairs = (after, planned) if candidate else (before, original)
        installed = copy / "dod-private-edge"
        staged = installed / "private"
        routes = staged / "routes"
        tls = copy / "dod-netbird-pilot/private/retained-proxy/tls"
        require(private_file(routes / "proxy.crt") == pair(tls, site))
        for name in names(site):
            handshake(tls, name, routes / "proxy.crt")
        expected = runtime["clinical_routes"](site)
        require(
            read(staged, ["clinical/clinic.caddy"])["clinical/clinic.caddy"]
            == (expected.encode() if expected else None)
        )
        require(
            private_file(installed / "deployment.json")
            == (json.dumps(site.settings(), indent=2) + "\n").encode()
        )
        require(
            private_file(installed / "deployment.json")
            == private_file(copy / "dod-netbird-pilot/deployment.json")
        )
        with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="dod-edge-") as tmp:
            root = Path(tmp)
            site_dir = root / "site"
            site_dir.mkdir(mode=0o700)
            for name, raw in pairs.items():
                # Only the two new certificate files belong to the installer.
                source_dir = private if name in original else staged
                served = private_file(source_dir / "site" / name)
                require(served == raw)
                (site_dir / name).write_bytes(served)
            (root / "controller.crt").write_bytes(controller)
            (root / "Caddyfile.local").write_bytes(
                private_file(installed / "Caddyfile.local")
            )
            folder = root / "pair"
            folder.mkdir(mode=0o700)
            clinical = folder / "clinical"
            clinical.mkdir(mode=0o700)
            if expected:
                (clinical / "clinic.caddy").write_bytes(
                    private_file(staged / "clinical/clinic.caddy")
                )
            for name in ("employees.caddy", "proxy.crt"):
                (folder / name).write_bytes(private_file(routes / name))
            (folder / "verify-local").write_text(runtime["PROBE"])
            file = installed / "deployment.json"
            sites = dict(
                line.split("=", 1)
                for line in output(
                    sys.executable, "-B", str(edge / "deployment.py"), "edge", str(file)
                ).splitlines()
            )
            require(
                sites["DOD_SITES"].split(", ")
                == [
                    site.origin(role)
                    for role in ("workspace", "desktop", "clinic", "login")
                ]
                + [m.origin("desktop") for m in site.profiles()[1:]]
            )
            env = dict(
                line.split("=", 1)
                for line in private_file(staged / "edge.env").decode().splitlines()
            )
            require(
                all(env[k] == v for k, v in sites.items())
                and env["DOD_CONTROLLER_NET"] == network
                and env["DOD_CADDY_IMAGE"] == image
            )
            sites["SYSTEM_CA"] = "/etc/ssl/certs/ca-certificates.crt"
            print("step=local-" + str(len(site.plan()["dns"])), file=sys.stderr)
            args = runtime["arguments"](
                image, folder, clinical, root / "controller.crt", sites, network
            )
            runtime["verify_local"](root, site, args)
            counts.append(len(site.plan()["dns"]))

    print("step=copy-rollout", file=sys.stderr)
    rollout["drill"](live, proposed, inspect_copy=inspect_copy)
    require(
        running() == active
        and browser_inputs(private, after) == planned
        and read(Path.home(), live) == live
        and not any((private / "clinical").iterdir())
    )
    return counts


def controller(request):
    import deployment
    import retained_proxy

    import pilot

    os.umask(0o077)
    edge = Path.home() / "dod-private-edge"
    root = retained_proxy.ROOT
    for file, expected in request["files"].items():
        require(digest(private_file(edge / file)) == expected)
    sys.path.insert(0, str(edge))
    render = runpy.run_path(str(edge / "render-routes"))["render"]
    before = pilot.profile()
    after = deployment.parse(request["candidate"])
    require(
        before.fingerprint() == request["before"]
        and after.fingerprint() == request["after"]
    )
    port = pilot.check_private(retained_proxy.TOKEN)["port"]

    def current():
        record = pilot.check_private(retained_proxy.TOKEN)
        require(
            pilot.profile() == deployment.load(edge / "deployment.json") == before
            and record["profile"] == before.fingerprint()
            and record["name"] == before.peer_prefix + "-proxy"
            and type(record["port"]) is int
            and record["port"] == port
        )
        return review(root, edge / "private/routes", before, after, render, port)

    result = prepare(
        Path.home() / ".dod-workspace-rosters",
        before,
        after,
        render,
        port,
        current,
        request["approval"],
    )
    if request.get("gateway"):
        require(result["ready"] and request["approval"] is None)
        result["gateway"] = check_gateway(edge, before, after, request["gateway"])
        require(current() == result["review"])
    print(json.dumps(result))
