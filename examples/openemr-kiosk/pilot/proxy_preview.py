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


def review(root, routes, before, after, render, port):
    require(
        before.assignment == "https"
        and not before.application
        and after.profiles()[:-1] == before.profiles()
        and after.profiles()[-1].application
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
    print(json.dumps(result))
