"""Prepare a retained status or credentialing VM from an inactive, verified roster on the manager."""

import fcntl
import grp
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import signal
import sys
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from maintenance.identity import asset
from pilot import (
    activation,
    deployment,
    employees,
    enroll_guest,
    enrollment,
    guest_network,
    roster,
)
from pilot import application_bundle as bundle
from pilot import peer_tls as tls
from pilot.guest_network import check


def phase(value):
    print("Application VM step", value, file=sys.stderr, flush=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def issuer():
    ca = tls.read(tls.CA)
    root = tls.cert(ca)
    address = tls.address()
    broker = tls.cert(tls.read(tls.BROKER))
    now = datetime.now(UTC)
    tls.validate(root, broker, address, now)
    tls.local_key(tls.TLS / "lab-ca.key", root)
    tls.live(address, 8445, ca, broker)
    check(root.not_valid_after_utc > now + timedelta(days=91), "Renew CA")
    return address, ca


def issue(root, signer, public, peer, now):
    """Only issue a server leaf for the peer from the manager's checked assignment."""
    key = serialization.load_pem_public_key(public)
    check(
        isinstance(key, ec.EllipticCurvePublicKey)
        and isinstance(key.curve, ec.SECP256R1)
        and key.public_bytes(tls.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        == public
        and root.public_key() == signer.public_key()
        and key != root.public_key()
        and ipaddress.IPv4Address(peer) in tls.VPN
        and root.not_valid_after_utc > now + timedelta(days=90),
        "Unexpected application certificate inputs",
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, peer)]))
        .issuer_name(root.subject)
        .public_key(key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=90))
        .add_extension(x509.BasicConstraints(False, None), True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, False, False, False, False),
            True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address(peer))]),
            False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key), False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(root.public_key()), False
        )
        .sign(signer, hashes.SHA256())
    )
    tls.validate(root, leaf, peer, now)
    return leaf.public_bytes(tls.PEM)


def selected(records, member, expected, manager):
    (desk,) = (d for d in records.desks.values() if d.vmid == member.vmid)
    member.require_desk(desk)
    wanted = {"uuid": desk.uuid, "peer": desk.peer, "proxy": desk.proxy}
    uid = records.access["bindings"][asset(desk)]["google_id"]
    binding = records.clinic["bindings"].get(asset(desk))
    if member.clinic_access == deployment.CREDENTIALING:
        wanted["registration"] = "prepare"
        check(
            not member.application
            and binding
            and binding["google_id"] == uid
            and binding["client_id"] == member.provider_client
            and binding["clinic_access"] == member.clinic_access
            and all(
                row["google_id"] != uid
                for key, row in records.access["bindings"].items()
                if key != asset(desk)
            ),
            "Expected independent credentialing account",
        )
    else:
        check(
            member.application
            and not member.provider_client
            and asset(desk) not in records.clinic["bindings"]
            and desk.matches(uid),
            "Inconsistent application",
        )
    check(
        expected == wanted and desk.peer != manager and manager != desk.proxy,
        "Unexpected guest or manager",
    )
    return desk


def review(site, proposed, member, inputs, revision):
    layout = activation.Layout(
        activation.manager.CONFIG,
        activation.renewable.CONFIG,
        grp.getgrnam("dod-workspace").gr_gid,
    )
    entry, proxy = employees.settings()
    check(
        entry == site.assigned("workspace") and proxy == inputs["frontend"],
        "Different deployment",
    )
    transition = activation.Transition(
        layout,
        employees.STAGING,
        revision,
        proxy,
        roster.private(layout.config / "oauth-client-profiles.json"),
    )
    before, _, after, _ = transition.prepare(site)
    check(after.site == proposed, "Different proposal")
    activation.Services().loaded(before)
    after.eligible(employees.reader())
    manager, ca = issuer()
    desk = selected(
        after, member, inputs["retained"]["desktops"][member.desktop], manager
    )
    clone = Path("/root/dod-full-clones") / str(member.vmid)
    roster.check_file(clone, folder=True)
    check(
        roster.private(clone / "clone.json") == inputs["guests"][0], "Different clone"
    )
    state = {
        "revision": revision,
        "roster": after.fingerprint(),
        "asset": asset(desk),
        "manager": manager,
        "ca": sha(ca),
    }
    if member.clinic_access:
        state["release"] = inputs["release"]
    return state, desk, ca


GENERATE = r"""
[[ ! -e /run/dod-status-stage && ! -L /run/dod-status-stage ]]
mkdir -m700 /run/dod-status-stage
mount -t tmpfs -o mode=0700,size=128m,nodev,nosuid tmpfs /run/dod-status-stage
cd /run/dod-status-stage
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:prime256v1 -out server.key
openssl pkey -in server.key -pubout
"""
INSTALL = r"""
cd /run/dod-status-stage
[[ $(findmnt -no FSTYPE -T .) == tmpfs && $(stat -c %u:%a .) == 0:700 ]]
tar -xzf - --no-same-owner
export CLINIC=$3
action=$4
shift 4
bash pilot/install-status "$action" "$(hostname)" "$(cat /sys/class/dmi/id/product_uuid)" "$@"
"""


def payload(files, member, desk, ca, manager, leaf, release=None):
    data = dict(files)
    if member.clinic_access:
        check(
            member.clinic_access == deployment.CREDENTIALING and release,
            "Missing build",
        )
        data["https.service"] = release["service"].encode()
        web = release["tree"]
        config = bundle.clinical_config(desk, release["mount"])
    else:
        check(member.application and release is None, "Unexpected build")
        data["index.html"] = bundle.render(
            files["pilot/application_status.html"], member.application
        )
        web = sha(data["index.html"])
        config = bundle.config(desk)
    data.update(
        {
            "config": config,
            "manager": (manager + "\n").encode(),
            "manager-ca.pem": ca,
            "server.crt": leaf,
            "pilot/deployment.json": json.dumps(
                member.settings(), sort_keys=True
            ).encode(),
            "assignment.json": json.dumps(
                activation.assignment_data(desk), sort_keys=True
            ).encode(),
        }
    )
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, body in data.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(body)
            entry.mode = 0o700 if body.startswith(b"#!") else 0o600
            archive.addfile(entry, io.BytesIO(body))
    return output.getvalue(), [
        asset(desk),
        manager,
        desk.peer,
        web,
        sha(leaf),
        sha(ca),
        sha(config),
    ] + (
        [
            release["archive"],
            sha(data["https.service"]),
            sha(files["pilot/credentialing_guest.py"]),
        ]
        if release
        else []
    )


def transfer(member, desk, release, body):
    check(
        len(body) == release["size"] and sha(body) == release["archive"],
        "Build changed",
    )
    phase("provider-transfer")
    for offset in range(0, len(body), 2**20):
        enroll_guest.guest(
            member,
            desk.uuid,
            r"""
cd /run/dod-status-stage
[[ $(findmnt -no FSTYPE -T .) == tmpfs && $(stat -c %u:%a .) == 0:700 ]]
[[ ! -L web.tgz && $(stat -c %s web.tgz 2>/dev/null || echo 0) == "$3" ]]
cat >>web.tgz
""",
            str(offset),
            data=body[offset : offset + 2**20],
            reconnect=True,
        )


def install(files, member, desk, ca, manager, action, release=None, body=b""):
    if release:
        enrollment.verify_application(member, desk.uuid, desk.peer)
    phase("key")
    public = (
        enroll_guest.guest(member, desk.uuid, GENERATE, reconnect=True) + "\n"
    ).encode()
    root = tls.cert(ca)
    leaf = issue(
        root,
        tls.local_key(tls.TLS / "lab-ca.key", root),
        public,
        desk.peer,
        datetime.now(UTC),
    )
    data, args = payload(files, member, desk, ca, manager, leaf, release)
    if release:
        transfer(member, desk, release, body)
    phase("installer")
    result = enroll_guest.guest(
        member,
        desk.uuid,
        INSTALL,
        str(member.clinic_port),
        action,
        *args,
        data=data,
        reconnect=True,
    )
    check(
        result == {"install": "installed", "rehearse": "restored"}[action],
        "Check guest installation",
    )
    if action == "rehearse":
        phase("restored")
        enrollment.verify_application(member, desk.uuid, desk.peer)
    return leaf


def verify(files, member, desk, ca, manager, leaf, client, pin, release=None):
    phase("verify-boot")
    enrollment.wait_ready(member)
    _, args = payload(files, member, desk, ca, manager, leaf, release)
    script = r"""
set -euo pipefail
umask 077
[[ $(hostname) == "$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ ! -e /etc/dod-revoked && ! -e /etc/dod-maintenance && ! -e /run/dod-status-stage ]]
echo "$3  /usr/local/bin/netbird" | sha256sum --check --status
echo "$4  /root/nb/ca.crt" | sha256sum --check --status
echo "$5  /usr/local/lib/dod-kiosk/deployment.json" | sha256sum --check --status
export CLINIC=$6
for unit in dod-peer@guests.service dod-guest-control.service; do
    systemctl is-active --quiet "$unit"
done
shift 6
bash -es -- "$(hostname)" "$(cat /sys/class/dmi/id/product_uuid)" "$@"
"""
    result = enroll_guest.execute(
        member,
        desk.uuid,
        script,
        client,
        pin,
        sha(json.dumps(member.settings(), sort_keys=True).encode()),
        str(member.clinic_port),
        *args,
        data=files["pilot/check-status-guest"],
    )
    check(result == "checked", "Application boot failed")


def receipt(member):
    return (
        Path("/root/dod-full-clones")
        / str(member.vmid)
        / ("credentialing.json" if member.clinic_access else "status.json")
    )


def machine(site, proposed, inputs, member, request, files, desk, ca, body):
    net = guest_network.GuestNetwork(proposed, member.desktop)
    pin = inputs["guests"][0]
    state = inputs["application"]
    manager = state["manager"]
    action = request["action"]
    folder = Path("/root/dod-full-clones") / str(member.vmid)
    record = receipt(member)
    if action == "verify":
        leaf = roster.private(record)["leaf"].encode()
        check(sha(leaf) == inputs["leaf"], "Different guest certificate")
        tls.validate(tls.cert(ca), tls.cert(leaf), desk.peer, datetime.now(UTC))
    managed = inputs["managed"]
    inspect = enrollment.clone_record if managed else enrollment.inspect_clone
    with enrollment.setup_network(
        net, pin, inspect=inspect, managed_site=proposed if managed else None
    ):
        if action == "verify":
            verify(
                files,
                member,
                desk,
                ca,
                manager,
                leaf,
                inputs["client"],
                inputs["pin"],
                inputs["release"],
            )
            enrollment.respond(ready=member.vmid, pin=inputs["pin"])
            check(
                json.loads(sys.stdin.readline(1024)) == {"resume": member.vmid},
                "Check controller",
            )
            enrollment.respond(vmid=member.vmid, address=desk.peer)
            check(
                json.loads(sys.stdin.readline(1024)) == {"verified": member.vmid},
                "Check guest",
            )
            enrollment.respond(verify=True)
            check(
                json.loads(sys.stdin.readline(1024)) == {"confirmed": 1}, "Check peer"
            )
        else:
            phase("reconnect")
            enrollment.probe(member, pin["uuid"])
            enrollment.enroll(site, proposed, inputs, [net], sys.stdin)
        with enrollment.employee_lock():
            check(
                enrollment.capture(site, proposed, inputs, [net], managed=managed)
                == inputs["retained"],
                "Different inventory",
            )
            check(
                review(site, proposed, member, inputs, state["revision"])[0] == state,
                "Review changed",
            )
        # The enrollment lock and running VM exclude a simultaneous roster
        # activation. Keep employee suspensions available during guest I/O.
        if action != "verify":
            leaf = install(
                files, member, desk, ca, manager, action, inputs["release"], body
            )
            if action == "install":
                activation.persist(
                    record,
                    {
                        "state": state,
                        "sources": inputs["sources"],
                        "leaf": leaf.decode(),
                    },
                )
        if managed:
            enrollment.managed_network(proposed, member, running=True)
        else:
            enrollment.controller_only(net, running=True)
    if action == "verify":
        # An installation receipt does not prove the VM can start by itself.
        # Publish evidence only after shutdown and confirming the final relay state.
        with enrollment.employee_lock():
            enrollment.checked_site(site, proposed, inputs)
            check(inspect(member) == pin, "Guest changed after boot")
            expected = {
                "state": state,
                "sources": inputs["sources"],
                "leaf": leaf.decode(),
            }
            check(
                roster.private(record) == expected, "Installation changed during boot"
            )
            activation.manager.record_application_boot(
                folder, member, desk, pin, expected
            )
            phase("boot-receipt")
    phase("stopped")
    enrollment.respond(stopped=True, action=action, leaf=sha(leaf))


def main():
    os.umask(0o077)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, enrollment.interrupted)
    request = json.loads(
        sys.stdin.buffer.readline(1100000), object_pairs_hook=deployment.unique
    )
    site = deployment.load(deployment.MANAGER, owner=0)
    proposed = deployment.parse(request["candidate"])
    (member,) = enrollment.additions(site, proposed)
    action = request["action"]
    check(
        site.fingerprint() == request["current"]
        and (member.application or member.clinic_access == deployment.CREDENTIALING)
        and member.desktop == request["desktop"]
        and action in ("rehearse", "install", "verify")
        and type(request["managed"]) is bool
        and (not request["managed"] or action == "verify")
        and os.geteuid() == 0,
        "Check target",
    )
    release = request["release"]
    if member.clinic_access:
        check(
            not request["managed"]
            and isinstance(release, dict)
            and set(release) == {"archive", "mount", "size", "tree", "service"}
            and type(release["size"]) is int
            and 0 < release["size"] <= 64 * 2**20
            and all(
                re.fullmatch("[a-f0-9]{64}", release[k]) for k in ("tree", "archive")
            )
            and re.fullmatch(r"/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)*", release["mount"]),
            "Check web release",
        )
    else:
        check(release is None, "Status does not use a provider release")
    files = bundle.checked(request["files"], clinical=bool(member.clinic_access))
    reserve = request["reserve"]
    check(
        type(reserve) is int
        and 0 < reserve < shutil.disk_usage("/var/lib/vz").free // 2**20,
        "Check free space",
    )
    phase("review")
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with enrollment.reviewed_site(
            site, proposed, managed=request["managed"]
        ) as inputs:
            inputs.update(
                action=action,
                managed=request["managed"],
                client=sha(enroll_guest.client()),
                pin=sha(tls.read(Path("/root/nb/ca.crt"))),
                peers=request["peers"],
                owner_login=request["owner_login"],
                tools=request["tools"],
                release=release,
                sources=bundle.source_digest(request["files"], release),
            )
            check(inputs["pin"] == request["pin"], "Controller changed")
            inputs["retained"] = enrollment.retained(
                proposed, (member,), inputs, request["inventory"], inputs["peers"]
            )
            state, desk, ca = review(
                site, proposed, member, inputs, request["revision"]
            )
            inputs["application"] = state
            record = receipt(member)
            if action == "verify":
                stored = roster.private(record)
                check(
                    stored["state"] == state and stored["sources"] == inputs["sources"],
                    "Unexpected installation",
                )
                inputs["leaf"] = sha(stored["leaf"].encode())
            else:
                check(not os.path.lexists(record), "Already commissioned")
            digest = enrollment.digest(inputs)
            if request["begin"] is None:
                enrollment.respond(
                    review=digest,
                    vmid=member.vmid,
                    action=action,
                    sources=inputs["sources"],
                )
                return
            check(request["begin"] == digest, "New review required")
        body = b""
        if release and action != "verify":
            enrollment.respond(upload=release["archive"])
            body = sys.stdin.buffer.read(release["size"])
            check(
                sha(body) == release["archive"]
                and dict(
                    bundle.web_release(body, release["mount"]),
                    service=release["service"],
                )
                == release,
                "Provider archive mismatch",
            )
        machine(site, proposed, inputs, member, request, files, desk, ca, body)


def run():
    try:
        main()
    except Exception as error:  # noqa: BLE001 - redact private command data
        # No command arguments or guest output in diagnostics.
        where = error.__traceback__
        while where.tb_next:
            where = where.tb_next
        reason = (
            f"{Path(where.tb_frame.f_code.co_filename).name} line {where.tb_lineno}"
        )
        if re.fullmatch(
            r"Guest enrollment step failed at line (unknown|\d+) \(exit \d+\)",
            str(error),
        ):
            reason = str(error)
        sys.exit(f"Desktop commissioning stopped at {reason} ({type(error).__name__})")
