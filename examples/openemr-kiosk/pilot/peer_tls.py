"""Check shared-site certificates or renew a single manager and launcher pair.

Run on the Linux manager. The pinned guest gets this code over SSH and only
public certificates. Signing keys never leave their original hosts.
"""

import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
import select
import shlex
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID

TLS = Path("/root/tls")
CONFIG = Path("/etc/dod-workspace")
GUEST = Path("/etc/dod-kiosk")
LIB = Path("/usr/local/lib/dod-kiosk")
CA = TLS / "lab-ca.crt"
BROKER = CONFIG / "server.crt"
LAUNCH = GUEST / "server.crt"
TRUST = GUEST / "manager-ca.pem"
PEM = serialization.Encoding.PEM
VPN = ipaddress.IPv4Network("100.64.0.0/10")


def require(value, why):
    if not value:
        raise ValueError(why)


def read(path, private=False):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and info.st_size <= 16384
        and not info.st_mode & (0o077 if private else 0o022),
        "Unsafe input file",
    )
    return path.read_bytes()


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        try:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
            os.replace(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def cert(pem):
    certificate = x509.load_pem_x509_certificate(pem)
    require(certificate.public_bytes(PEM) == pem, "Expected one canonical certificate")
    return certificate


def local_key(path, certificate):
    key = serialization.load_pem_private_key(read(path, private=True), password=None)
    require(
        isinstance(key, ec.EllipticCurvePrivateKey)
        and key.public_key() == certificate.public_key(),
        "Local key mismatch",
    )
    return key


def address():
    data = subprocess.check_output(
        ["ip", "-j", "-4", "addr", "show", "dev", "wt0"], timeout=4
    )
    (link,) = json.loads(data)
    (addr,) = link["addr_info"]
    value = ipaddress.IPv4Address(addr["local"])
    require(value in VPN, "Unexpected tunnel address")
    return str(value)


def validate(root, leaf, ip, now):
    expected = ipaddress.IPv4Address(ip)
    require(expected in VPN and root.issuer == root.subject, "Wrong peer or issuer")
    root.verify_directly_issued_by(root)
    leaf.verify_directly_issued_by(root)
    for item in (root, leaf):
        require(
            item.not_valid_before_utc <= now < item.not_valid_after_utc,
            "Expired or future certificate",
        )

    def extension(item, kind):
        return item.extensions.get_extension_for_class(kind).value

    require(
        extension(root, x509.BasicConstraints) == x509.BasicConstraints(True, 0)
        and extension(root, x509.KeyUsage).key_cert_sign
        and extension(leaf, x509.BasicConstraints) == x509.BasicConstraints(False, None)
        and extension(leaf, x509.KeyUsage).digital_signature
        and not extension(leaf, x509.KeyUsage).key_cert_sign
        and list(extension(leaf, x509.ExtendedKeyUsage))
        == [ExtendedKeyUsageOID.SERVER_AUTH]
        and list(extension(leaf, x509.SubjectAlternativeName))
        == [x509.IPAddress(expected)],
        "Wrong issuer constraints, purpose or peer address",
    )


def issue(current, signer, now, days):
    # Preserve the enrolled subject, public key, issuer, key identifiers and
    # exact checked extensions. No general-purpose CSR or SAN input is accepted.
    builder = (
        x509.CertificateBuilder()
        .subject_name(current.subject)
        .issuer_name(current.issuer)
        .public_key(current.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
    )
    for ext in current.extensions:
        builder = builder.add_extension(ext.value, ext.critical)
    return builder.sign(signer, hashes.SHA256())


def live(ip, port, ca, expected, wait=0):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=ca.decode("ascii"))
    deadline = time.monotonic() + wait
    while True:
        try:
            with (
                socket.create_connection((ip, port), timeout=3) as sock,
                context.wrap_socket(sock, server_hostname=ip) as client,
            ):
                require(
                    client.getpeercert(binary_form=True)
                    == expected.public_bytes(serialization.Encoding.DER),
                    "Listener certificate differs from the file",
                )
            return
        except (ConnectionRefusedError, ConnectionResetError, TimeoutError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def restart(unit):
    subprocess.run(["systemctl", "restart", unit], check=True, timeout=30)


def save(files, backup):
    backup.mkdir(mode=0o700)
    for path, data in files.items():
        (backup / path.name).write_bytes(data)


def install(files, original, unit, verify):
    require(
        files.keys() == original.keys()
        and all(read(p) == v for p, v in original.items()),
        "Certificate changed during renewal",
    )
    try:
        for path, value in files.items():
            if value != original[path]:
                replace(path, value)
        restart(unit)
        verify()
    except Exception:
        for path, value in original.items():
            replace(path, value)
        restart(unit)
        raise


@contextmanager
def guest_hold(idle, ticket):
    own = re.search(r"/session-([0-9]+)\.scope", Path("/proc/self/cgroup").read_text())
    with idle.launch_lock():
        require(
            own
            and idle.idle(exclude=own[1])
            and not (idle.STATE / "powering-off").exists(),
            "Guest is in use or shutting down",
        )
        with idle.MAINTENANCE.open("x") as marker:
            marker.write(ticket)
    try:
        yield
    finally:
        if idle.MAINTENANCE.read_text() == ticket:
            idle.MAINTENANCE.unlink()


def guest(data):
    sys.path.insert(0, str(LIB))
    import deployment
    import idle
    from access_check import configured

    cfg = deployment.load(LIB / "deployment.json", owner=0)
    ip = address()
    require(
        cfg.assignment == "https"
        and cfg.guest == socket.gethostname()
        and cfg.fingerprint() == data["profile"]
        and data["peer"] == ip
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == data["uuid"]
        and read(GUEST / "asset").decode().strip() == data["asset"]
        and read(GUEST / "manager").decode().strip() == data["broker"],
        "Guest identity mismatch",
    )
    old = {LAUNCH: read(LAUNCH), TRUST: read(TRUST)}
    now = datetime.now(UTC)
    root, leaf = cert(old[TRUST]), cert(old[LAUNCH])
    validate(root, leaf, ip, now)
    local_key(GUEST / "server.key", leaf)
    require(
        old[TRUST].decode() == data["root"] and old[LAUNCH].decode() == data["leaf"],
        "Guest trust differs from manager",
    )
    live(ip, 8444, old[TRUST], leaf)
    if data["op"] == "check":
        return
    if data["op"] == "idle":
        with guest_hold(idle, secrets.token_hex(16)):
            return
    require(data["op"] == "apply", "Unknown guest operation")
    ticket = data["ticket"]
    require(re.fullmatch("[0-9a-f]{32}", ticket), "Invalid ticket")
    new = {LAUNCH: data["new_leaf"].encode(), TRUST: data["new_root"].encode()}
    ca, replacement = cert(new[TRUST]), cert(new[LAUNCH])
    validate(ca, replacement, ip, now)
    require(
        ca.public_key() == root.public_key()
        and replacement.public_key() == leaf.public_key(),
        "Re-enrollment is separate",
    )
    url = dict(s.split("=", 1) for s in read(GUEST / "config").decode().splitlines())[
        "DOD_URL"
    ]

    def verify():
        live(ip, 8444, new[TRUST], replacement, 10)
        require(
            configured(GUEST, provider_url=url)(),
            "Guest could not verify broker policy",
        )

    with guest_hold(idle, ticket):
        save(old, Path("/root") / ("dod-peer-tls-" + ticket))
        install(new, old, "dod-launch", verify)


def remote(cfg, data):
    # No secrets or account addresses in the command line or the payload.
    code = Path(__file__).read_text()
    cmd = "sudo -n /usr/bin/python3 -B -c " + shlex.quote(code) + " guest"
    subprocess.run(
        [
            "ssh",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            cfg.desktop,
            cmd,
        ],
        input=json.dumps(data).encode(),
        timeout=95,
        check=True,
    )


@contextmanager
def hold(path, runtime, ticket):
    with path.open("x") as marker:
        marker.write(ticket)
    try:
        # A sign-in receipt changes the directory mtime even when consumed.
        # Preserve all pending OAuth requests until the broker's 300s limit.
        require(
            time.time() - runtime.stat().st_mtime > 310
            and all(
                time.time() - p.lstat().st_mtime > 310 for p in runtime.glob("*.signin")
            ),
            "Recent sign-in or broker startup, retry when idle",
        )
        yield
    finally:
        if path.read_text() == ticket:
            path.unlink()


def inspect(cfg, desk, key, now):
    ip = address()
    current = {p: read(p) for p in (CA, BROKER, TLS / "broker.crt", TLS / "guests.crt")}
    root, broker, launcher = map(
        cert, (current[CA], current[BROKER], current[TLS / "guests.crt"])
    )
    require(
        current[BROKER] == current[TLS / "broker.crt"] and ip != desk.peer,
        "Broker identity mismatch",
    )
    validate(root, broker, ip, now)
    validate(root, launcher, desk.peer, now)
    local_key(CONFIG / "server.key", broker)
    live(ip, 8445, current[CA], broker)
    request = {
        "op": "check",
        "profile": cfg.fingerprint(),
        "asset": key,
        "uuid": desk.uuid,
        "broker": ip,
        "peer": desk.peer,
        "root": current[CA].decode(),
        "leaf": current[TLS / "guests.crt"].decode(),
    }
    remote(cfg, request)
    for name, item in (("CA", root), ("broker", broker), ("launcher", launcher)):
        print(
            name, "valid until", item.not_valid_after_utc.isoformat(), file=sys.stderr
        )
    return current, request


def wake_for_renewal(provider, desk):
    """Only a due renewal may wake the preassigned VM. Never force power off."""
    limit = time.monotonic() + 140
    while time.monotonic() < limit:
        if provider.ready(desk, True):
            return
        time.sleep(2)
    raise RuntimeError("Guest did not reconnect for certificate renewal")


def check_site(site, now, days):
    """Check every installed identity. Never mutate trust during a shared session."""
    from broker.assignment import changing
    from pilot import manager as vm
    from proxmox import prewarm

    require(not changing(CONFIG / "maintenance"), "Roster change pending")
    primary, desk, apps = vm.clinic_and_apps(site)
    from pilot import deployment

    require(
        all(
            m.application or m.clinic_access == deployment.CREDENTIALING
            for m, _ in apps
        ),
        "Unsupported clinical roster",
    )
    assignments = [(primary, desk), *apps]
    desks = {d.grant: d for _, d in assignments}
    invocation = prewarm.broker_receipt(desks)
    for member, assigned in assignments:
        vm.checked_provider(member, assigned)

    ca = read(CA)
    root = cert(ca)
    broker = cert(read(BROKER))
    ip = address()
    require(read(TLS / "broker.crt") == broker.public_bytes(PEM), "Broker copy changed")
    validate(root, broker, ip, now)
    local_key(CONFIG / "server.key", broker)
    live(ip, 8445, ca, broker)
    primary_leaf = cert(read(TLS / "guests.crt"))
    validate(root, primary_leaf, desk.peer, now)
    leaves = [broker, primary_leaf]
    for member, assigned in apps:
        proof, _ = vm.application_boot(member, assigned, Path("/root/dod-full-clones"))
        require(
            proof["state"]["ca"] == hashlib.sha256(ca).hexdigest()
            and proof["state"]["manager"] == ip,
            "Application boot proof differs from the broker",
        )
        leaf = cert(proof["leaf"].encode("ascii"))
        validate(root, leaf, assigned.peer, now)
        leaves.append(leaf)
    require(
        not changing(CONFIG / "maintenance")
        and vm.clinic_and_apps(site) == (primary, desk, apps)
        and prewarm.broker_receipt(desks) == invocation,
        "Roster changed during certificate check",
    )
    require(
        min(c.not_valid_after_utc for c in [root, *leaves])
        > now + timedelta(days=days),
        "Shared roster renewal due. Schedule coordinated certificate maintenance.",
    )


def manager(args):
    sys.path.insert(0, "/opt/dod-workspace")
    from access import policy
    from maintenance.identity import asset
    from pilot import deployment
    from pilot import manager as vm

    cfg = deployment.load(deployment.MANAGER, owner=0)
    require(
        cfg.assignment == "https" and cfg.fingerprint() == args.profile,
        "Manager profile mismatch",
    )
    now = datetime.now(UTC)
    require(
        7 <= args.days <= 180 and 1 <= args.renew_before < args.days,
        "Invalid renewal or certificate lifetime",
    )
    if cfg.additional_desktops:
        require(args.action == "due", "Shared roster requires coordinated maintenance")
        check_site(cfg, now, args.renew_before)
        print(
            "Verified the live broker and recorded guest certificates. No renewal due."
        )
        return
    provider, desk = vm.target(cfg)
    key = asset(desk)
    if args.action == "due":
        if not due(now, args.renew_before):
            print("No renewal due.")
            return
        require(
            cert(read(CA)).not_valid_after_utc > now + timedelta(days=args.days + 1),
            "Renew the CA first",
        )
        require(
            policy.subject(key)
            and policy.proxy_source(key)
            and not (CONFIG / "maintenance" / key).exists(),
            "Access unavailable or already draining",
        )
        if not provider.ready(desk, False):
            with hold(CONFIG / "maintenance" / key, vm.RUNTIME, secrets.token_hex(16)):
                wake_for_renewal(provider, desk)
    elif not provider.ready(desk, False):
        raise RuntimeError("Requires the existing running guest")
    old, request = inspect(cfg, desk, key, now)
    if args.action == "check":
        print(cert(old[CA]).fingerprint(hashes.SHA256()).hex())
        return
    signer = local_key(TLS / "lab-ca.key", cert(old[CA]))
    root = cert(old[CA])
    if args.action == "stage-ca":
        require(90 <= args.ca_days <= 1825, "CA validity out of range")
        candidate = issue(root, signer, now, args.ca_days)
        require(
            candidate.not_valid_after_utc > root.not_valid_after_utc,
            "Would shorten root validity",
        )
        for path, ip in ((BROKER, request["broker"]), (TLS / "guests.crt", desk.peer)):
            validate(candidate, cert(old[path]), ip, now)
        next_ca = TLS / "next-ca.crt"
        if next_ca.exists():
            candidate = cert(read(next_ca))
            require(
                candidate.public_key() == signer.public_key()
                and candidate.not_valid_after_utc > root.not_valid_after_utc,
                "Unexpected staged root",
            )
            validate(candidate, cert(old[BROKER]), request["broker"], now)
        else:
            with next_ca.open("xb") as out:
                out.write(candidate.public_bytes(PEM))
        # Keep new logins drained across the proxy restart. The operator
        # closes its SSH pipe on failure, releasing the hold automatically.
        with hold(CONFIG / "maintenance" / key, vm.RUNTIME, secrets.token_hex(16)):
            remote(cfg, dict(request, op="idle"))
            print(
                json.dumps(
                    {
                        "active": old[CA].decode(),
                        "staged": candidate.public_bytes(PEM).decode(),
                    }
                ),
                flush=True,
            )
            require(
                select.select([sys.stdin], [], [], 330)[0]
                and sys.stdin.readline(128).strip()
                == candidate.fingerprint(hashes.SHA256()).hex(),
                "Controller did not confirm the next CA",
            )
        return
    if args.action == "activate-ca":
        root = cert(read(TLS / "next-ca.crt"))
        require(
            root.public_key() == signer.public_key()
            and root.not_valid_after_utc > cert(old[CA]).not_valid_after_utc
            and args.fingerprint == root.fingerprint(hashes.SHA256()).hex(),
            "Staged CA mismatch",
        )
    require(
        root.not_valid_after_utc > now + timedelta(days=args.days + 1),
        "Renew the CA first",
    )
    broker = issue(cert(old[BROKER]), signer, now, args.days)
    launcher = issue(cert(old[TLS / "guests.crt"]), signer, now, args.days)
    validate(root, broker, request["broker"], now)
    validate(root, launcher, desk.peer, now)
    new = {
        CA: root.public_bytes(PEM),
        BROKER: broker.public_bytes(PEM),
        TLS / "broker.crt": broker.public_bytes(PEM),
        TLS / "guests.crt": launcher.public_bytes(PEM),
    }
    ticket = secrets.token_hex(16)
    require(
        policy.subject(key) and policy.proxy_source(key),
        "Directory or proxy unavailable",
    )
    # Preflight outside the broker hold so an active call remains undisturbed.
    # The actual write rechecks the idle lock after the broker is drained.
    remote(cfg, dict(request, op="idle"))
    with hold(CONFIG / "maintenance" / key, vm.RUNTIME, ticket):
        # Replace the guest first while it can still verify the old broker.
        request.update(
            op="apply",
            ticket=ticket,
            new_root=new[CA].decode(),
            new_leaf=new[TLS / "guests.crt"].decode(),
        )
        backup = TLS / ("before-" + ticket)
        save(old, backup)
        remote(cfg, request)
        try:

            def verify_broker():
                live(request["broker"], 8445, new[CA], broker, 10)
                remote(
                    cfg,
                    dict(
                        request,
                        op="check",
                        root=request["new_root"],
                        leaf=request["new_leaf"],
                    ),
                )

            install(
                new,
                old,
                "dod-workspace",
                verify_broker,
            )
        except Exception:
            request.update(
                root=request["new_root"],
                leaf=request["new_leaf"],
                new_root=request["root"],
                new_leaf=request["leaf"],
                ticket=secrets.token_hex(16),
            )
            remote(cfg, request)
            raise
        if args.action == "activate-ca":
            (TLS / "next-ca.crt").unlink()
    print("Updated the enrolled TLS pair. Backup", backup.name)


def due(now, days):
    return any(
        cert(read(p)).not_valid_after_utc <= now + timedelta(days=days)
        for p in (BROKER, TLS / "guests.crt")
    )


def main():
    os.umask(0o077)
    require(os.geteuid() == 0, "Expected root")
    if sys.argv[1:] == ["guest"]:
        guest(json.loads(sys.stdin.buffer.read(16384)))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "stage-ca", "activate-ca", "due"))
    parser.add_argument("--profile", required=True)
    parser.add_argument("--fingerprint")
    parser.add_argument("--ca-days", type=int, default=730)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--renew-before", type=int, default=21)
    with Path("/run/dod-peer-tls.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manager(parser.parse_args())


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        RuntimeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(
            "TLS maintenance refused: "
            + (
                str(exc)
                if isinstance(exc, (ValueError, RuntimeError))
                else type(exc).__name__
            )
        )
