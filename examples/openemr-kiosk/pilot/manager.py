"""VM controls on the dedicated retained host. Never take a VM ID from HTTP."""

import argparse
import fcntl
import grp
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
from inspect import getsource
from pathlib import Path

from broker.assignment import changing, directory
from maintenance.identity import asset
from pilot import deployment
from proxmox.desktop import Proxmox, clone_uuid
from proxmox.provision import PVE

CONFIG = Path("/etc/dod-workspace")
RUNTIME = Path("/run/dod-workspace")
ACCESS = Path("/etc/dod-access/access.json")
LOADED = Path("/run/credentials/dod-workspace.service/handoff.json")


def proxy_peers(cfg, desks, report):
    members = cfg.require_assignments(desks)
    if report.get("profile") != cfg.fingerprint():
        raise ValueError("Different controller")
    expected = {
        members[email].peer_prefix + "-guests": desk.peer
        for email, desk in desks.items()
    }
    if report.get("peers") != expected:
        raise ValueError("Controller and assigned desktop addresses differ")
    return members


def identity_records():
    """Use only the manager's existing records, including the loaded grant."""

    def read(path, mask):
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_mode & mask
            or not 0 < info.st_size <= 65536
        ):
            raise ValueError("Untrusted assignment record")
        return path.read_bytes()

    raw = read(CONFIG / "clinic.json", 0o077)
    if read(LOADED, 0o027) != raw:
        raise ValueError("Broker and manager clinic records differ")
    return (
        json.loads(read(ACCESS, 0o077), object_pairs_hook=deployment.unique),
        json.loads(raw, object_pairs_hook=deployment.unique),
    )


def matched_assets(cfg, desks, report, *, audit=False):
    """Bind each route to its Google user without sending Directory IDs to the Mac."""
    access, clinic = identity_records()
    return match_records(cfg, desks, report, access, clinic, audit=audit)


def match_records(cfg, desks, report, access, clinic, *, audit):
    """Share identity checks with preflight. Live decisions always use loaded credentials."""
    from access import policy

    members = proxy_peers(cfg, desks, report)
    owners = report.get("owners")
    nonce = report.get("nonce")
    if (
        not isinstance(owners, dict)
        or owners.keys() != report["peers"].keys()
        or not isinstance(nonce, str)
        or not re.fullmatch("[a-f0-9]{32}", nonce)
    ):
        raise ValueError("Incomplete controller identity check")
    keys = {asset(d) for d in desks.values()}
    clinical = {asset(d) for d in desks.values() if not getattr(d, "application", "")}
    if (
        clinic["server"] != cfg.origin("clinic")
        or keys != access["bindings"].keys()
        or clinical != clinic["bindings"].keys()
    ):
        raise ValueError("Unexpected manager assignments")
    matched = set()
    accounts = {}
    for grant, desk in desks.items():
        member = members[grant]
        key = asset(desk)
        peer = member.peer_prefix + "-guests"
        uid = access["bindings"][key]["google_id"]
        if (
            not isinstance(uid, str)
            or not re.fullmatch("[0-9]{1,40}", uid)
            or access["bindings"][key] != {"policy": "google", "google_id": uid}
            or accounts.setdefault(desk.email, uid) != uid
            or (member.application and not desk.matches(uid))
            or (
                key in clinical
                and (
                    clinic["bindings"][key]["google_id"] != uid
                    or clinic["bindings"][key]["client_id"] != member.provider_client
                    or clinic["bindings"][key].get("clinic_access", "")
                    != member.clinic_access
                )
            )
        ):
            raise ValueError("Clinic and Directory bindings differ")
        expected = hashlib.sha256(f"{nonce}:{peer}:{uid}".encode()).hexdigest()
        if owners[peer] == expected and (not audit or policy.subject(key) == uid):
            matched.add(key)
    if audit and matched != keys:
        raise ValueError("Unverified desktop membership or Directory approval")
    return matched


def controller_report(stream):
    raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError("Oversized controller report")
    report = json.loads(raw, object_pairs_hook=deployment.unique)
    if not isinstance(report, dict):
        raise TypeError("Expected a controller report")
    if set(report) != {"profile", "ip", "peers", "nonce", "owners"}:
        raise ValueError("Incomplete controller report")
    return report


def publish_proxy(cfg, report):
    from access import policy

    path = policy.PROXY
    path.parent.mkdir(mode=0o755, exist_ok=True)
    if (
        path.parent.is_symlink()
        or path.parent.stat().st_uid
        or path.parent.stat().st_mode & 0o022
    ):
        raise ValueError("Untrusted proxy state")
    try:
        desks = directory(CONFIG / "assignments", None)
        matched = matched_assets(cfg, desks, report)
        if cfg.assignment != "https" or cfg.node != os.uname().nodename:
            raise ValueError("Wrong manager")
        address = str(ipaddress.IPv4Address(report["ip"]))
        if any(
            address in (desk.peer, desk.proxy) for desk in desks.values()
        ) or ipaddress.ip_address(address) not in ipaddress.ip_network("100.64.0.0/10"):
            raise ValueError("Unexpected embedded address")
        accepted = subprocess.check_output(
            ["iptables-save", "-t", "filter"], timeout=4, text=True
        ).splitlines()
        rule = (
            f"-A NETBIRD-ACL-INPUT -s {address}/32 -p tcp -m tcp --dport 8445 -j ACCEPT"
        )
        if rule not in accepted:
            raise ValueError("Broker has no matching NetBird route")
        tmp = path.with_suffix(".next")
        sources = dict.fromkeys(matched, address)
        tmp.write_text(json.dumps({"checked": policy.now(), "assets": sources}))
        os.chown(tmp, 0, grp.getgrnam("dod-workspace").gr_gid)
        tmp.chmod(0o640)
        tmp.replace(path)
        if any(policy.proxy_source(key) != address for key in sources):
            raise ValueError("Failed to publish source")
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        subprocess.SubprocessError,
    ):
        path.unlink(missing_ok=True)
        raise


def handoff(cfg):
    path = (
        CONFIG / "clinic.json"
        if cfg.assignment == "https"
        else Path("/run/dod-pilot/handoff.json")
    )
    return json.loads(path.read_bytes())


def claim(key, digest, now):
    """Match a sign-in once, including its exact PKCE challenge and state."""
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid sign-in")
    path = RUNTIME / (key + ".signin")
    # Compare the opened inode before removing the receipt. Concurrent
    # consumption of the same receipt must fail even across SSH processes.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
        fcntl.flock(source, fcntl.LOCK_EX)
        record = json.loads(source.read(256))
        if (
            not os.path.samestat(os.fstat(source.fileno()), path.lstat())
            or not 0 <= now - record["started"] < 180
            or not hmac.compare_digest(record["digest"], digest)
        ):
            raise ValueError("Stale sign-in")
        path.unlink()


def guest_lease(expected):
    """Runs read-only on the guest. The launcher holds its lock during exchange."""
    import hashlib
    import hmac
    import json
    import re
    import socket
    import subprocess
    import time
    from pathlib import Path

    sid, deadline = json.loads(Path("/run/dod-launch/lease").read_bytes())
    table = json.loads(Path("/run/dod-kiosk-access/tokens.json").read_bytes())
    (token,) = table
    result = subprocess.check_output(
        [
            "systemctl",
            "show",
            "-p",
            "ActiveState",
            "-p",
            "InvocationID",
            "dod-kiosk.service",
        ],
        timeout=2,
        text=True,
    )
    props = dict(line.split("=", 1) for line in result.splitlines())
    return bool(
        socket.gethostname() == expected["guest"]
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == expected["uuid"]
        and Path("/etc/dod-kiosk/asset").read_text().strip() == expected["asset"]
        and not any(
            Path(p).exists()
            for p in (
                "/etc/dod-revoked",
                "/etc/dod-maintenance",
                "/run/dod-idle/powering-off",
            )
        )
        and props["ActiveState"] == "active"
        and re.fullmatch("[a-f0-9]{32}", sid)
        and props["InvocationID"] == sid
        and hmac.compare_digest(
            hashlib.sha256(sid.encode()).hexdigest(), expected["digest"]
        )
        and 0 < deadline - time.monotonic() <= 30
        and re.fullmatch("[a-f0-9]{64}", token)
        and table[token]["role"] == "controller"
    )


def verify_lease(cfg, desk, key, digest):
    from access import policy

    if not re.fullmatch("[a-f0-9]{64}", digest) or not policy.proxy_source(key):
        raise ValueError("Invalid lease")
    # Fixed program, no shell interpolation of request data. Only a boolean
    # leaves the assigned VM. Any transport or parsing failure denies access.
    script = (
        getsource(guest_lease)
        + """
import json, sys
if not guest_lease(json.load(sys.stdin)):
    sys.exit(1)
print('active')
"""
    )
    expected = {"guest": cfg.guest, "uuid": desk.uuid, "asset": key, "digest": digest}
    result = subprocess.check_output(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=3",
            cfg.desktop,
            "sudo -n /usr/bin/python3 -B -c " + shlex.quote(script),
        ],
        input=json.dumps(expected).encode(),
        timeout=4,
        stderr=subprocess.DEVNULL,
    )
    if result != b"active\n" or not policy.proxy_source(key):
        raise ValueError("Unverified desktop")


def clinician(cfg, request):
    """Only over the pinned SSH link. Never include this in health output."""
    from access import policy

    # Only select within the administrator's directory. The installed
    # deployment must independently pin this exact host, node and VM.
    desk = directory(CONFIG / "assignments", None).get(request["email"])
    if not desk or getattr(desk, "application", ""):
        raise ValueError("Clinic unavailable")
    site = cfg
    cfg = site.for_desk(desk)
    if (site.additional_desktops or "desktop_profile" in request) and request.get(
        "desktop_profile"
    ) != cfg.fingerprint():
        raise ValueError("Clinic desktop profile mismatch")
    key = asset(desk)
    registering = request.get("action") == "registration"
    if registering:
        # Resolve the saved identity for startup cleanup even if an employee
        # has since been suspended. Never use this operation to grant access.
        saved, loaded = identity_records()
        grant = saved["bindings"][key]
        subject = grant["google_id"]
        if grant != {"google_id": subject, "policy": "google"}:
            raise ValueError("Unexpected registration")
    else:
        subject = policy.subject(key)
    if (
        not subject
        or desk.node != os.uname().nodename
        or not re.fullmatch("[0-9]{1,40}", subject)
        or (
            request.get("action") not in ("preflight", "check", "registration")
            and changing(CONFIG / "maintenance")
        )
        or (not registering and (CONFIG / "maintenance" / key).exists())
    ):
        raise ValueError("Clinic unavailable")
    if request.get("action") != "preflight":
        binding = handoff(cfg)
        row = binding["bindings"][key]
        if (
            cfg.assignment != "https"
            or binding["server"] != cfg.origin("clinic")
            or row["google_id"] != subject
            or row["client_id"] != cfg.provider_client
            or row.get("clinic_access", "") != cfg.clinic_access
            or row["uuid"] != request["uuid"]
            or request["action"] not in ("check", "claim", "active", "registration")
        ):
            raise ValueError("Clinic assignment mismatch")
        if registering and (
            binding != loaded
            or not hmac.compare_digest(
                request["digest"], hashlib.sha256(row["secret"].encode()).hexdigest()
            )
        ):
            raise ValueError("Unverified clinic credential")
        if request["action"] == "claim":
            claim(key, request["digest"], policy.now())
        if request["action"] == "active":
            verify_lease(cfg, desk, key, request["digest"])
    return subject


# Use the same lock and activity checks as the installed idle timer. A power
# request must not race an incoming launch. No forced power-off fallback.
STOP = """
import sys
sys.path.insert(0, '/usr/local/lib/dod-kiosk')
import idle
with idle.launch_lock():
    if idle.MAINTENANCE.exists() or not idle.idle():
        sys.exit(1)
    pending=idle.STATE/'powering-off'
    pending.parent.mkdir(exist_ok=True, mode=0o755)
    pending.touch(exist_ok=False)
    try:
        idle.output('systemctl','--no-block','poweroff')
    except Exception:
        pending.unlink(missing_ok=True)
        raise
"""


def checked_provider(cfg, desk):
    cfg.require_desk(desk)
    if desk.node != os.uname().nodename:
        raise ValueError("Unexpected manager")
    pve = PVE.from_file("localhost", CONFIG / "pve-ca.pem", CONFIG / "wake.token")
    if clone_uuid(pve, desk.node, desk.vmid) != desk.uuid:
        raise ValueError("VM identity mismatch")
    return Proxmox(pve), desk


def target(cfg):
    """Keep single-VM maintenance and update tools scoped to a single assignment."""
    (desk,) = directory(CONFIG / "assignments", None).values()
    return checked_provider(cfg, desk)


def clinic_and_apps(site):
    """Resolve the primary by profile, never by file order or employee address."""
    primary, *apps = site.profiles()
    if primary.application or not apps:
        raise ValueError("Expected a primary clinician and additional desktops")
    desks = directory(CONFIG / "assignments", site.assigned("workspace"))
    members = site.require_assignments(desks)
    by_id = {member.vmid: desks[k] for k, member in members.items()}
    return primary, by_id[primary.vmid], [(m, by_id[m.vmid]) for m in apps]


def installed_kind(member, installation):
    """Require explicit Flutter release evidence for a credentialing guest."""
    if member.application:
        return "release" not in installation["state"]
    release = installation["state"].get("release")
    return (
        member.clinic_access == deployment.CREDENTIALING
        and isinstance(release, dict)
        and re.fullmatch(r"/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)*", release["mount"])
        and all(re.fullmatch("[a-f0-9]{64}", release[k]) for k in ("tree", "archive"))
        and type(release["size"]) is int
        and 0 < release["size"] <= 64 * 2**20
    )


def record_application_boot(folder, member, desk, pin, installation):
    """Publish a common receipt after the installer verifies a full cold boot."""
    from pilot import activation, roster

    member.require_desk(desk)
    roster.check_file(folder.parent, folder=True)
    roster.check_file(folder, folder=True)
    if not (
        installed_kind(member, installation)
        and folder.name == str(member.vmid)
        and pin == roster.private(folder / "clone.json")
        and pin["vmid"] == member.vmid
        and pin["uuid"] == desk.uuid
        and installation["state"]["asset"] == asset(desk)
        and re.fullmatch("[0-9a-f]{64}", installation["sources"])
    ):
        raise ValueError("Unexpected application boot record")
    proof = {
        "member": member.fingerprint(),
        "clone": pin,
        "installation": hashlib.sha256(
            json.dumps(installation, sort_keys=True).encode()
        ).hexdigest(),
    }
    for name, data in (
        ("application.json", installation),
        ("verified-boot.json", proof),
    ):
        target = folder / name
        if os.path.lexists(target):
            if roster.private(target) != data:
                raise ValueError("Unexpected application proof")
        else:
            activation.persist(target, data)


def application_boot(member, desk, root):
    """Validate the local boot evidence even when the manager VPN is still starting."""
    from pilot import roster

    member.require_desk(desk)
    if not member.application and member.clinic_access != deployment.CREDENTIALING:
        raise ValueError("Expected assigned application or Credentialing")
    folder = root / str(member.vmid)
    roster.check_file(root, folder=True)
    roster.check_file(folder, folder=True)
    installed = roster.private(folder / "application.json")
    clone = roster.private(folder / "clone.json")
    state = installed["state"]
    proof = roster.private(folder / "verified-boot.json")
    digest = hashlib.sha256(json.dumps(installed, sort_keys=True).encode()).hexdigest()
    if (
        not installed_kind(member, installed)
        or proof
        != {"member": member.fingerprint(), "installation": digest, "clone": clone}
        or clone["vmid"] != member.vmid
        or clone["uuid"] != desk.uuid
        or state["asset"] != asset(desk)
    ):
        raise ValueError("Different application boot receipt")
    return installed, clone


def application_certificate(
    member, desk, *, root=Path("/root/dod-full-clones"), now=None
):
    """Check the offline proof without waking a guest or exposing its assignment."""
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm

    from pilot import peer_tls

    member.require_desk(desk)
    if not member.application and member.clinic_access != deployment.CREDENTIALING:
        raise ValueError("Expected assigned application or Credentialing")
    try:
        installed, _ = application_boot(member, desk, root)
        state = installed["state"]
        ca = peer_tls.read(peer_tls.CA)
        if (
            state["ca"] != hashlib.sha256(ca).hexdigest()
            or state["manager"] != peer_tls.address()
        ):
            return False
        issuer = peer_tls.cert(ca)
        leaf = peer_tls.cert(installed["leaf"].encode("ascii"))
        when = now or datetime.now(UTC)
        peer_tls.validate(issuer, leaf, desk.peer, when)
        return min(
            issuer.not_valid_after_utc, leaf.not_valid_after_utc
        ) > when + timedelta(days=2)
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        subprocess.SubprocessError,
        InvalidSignature,
        UnsupportedAlgorithm,
        x509.ExtensionNotFound,
        x509.DuplicateExtension,
    ):
        return False


def inspect_applications(site, primary, desk, apps, provider):
    """Aggregate readiness without waking guests or disclosing employee identities."""
    from access import policy
    from pilot import secondary_network

    report = inspect(provider, desk, primary)
    access, handoffs = identity_records()
    bindings = access["bindings"]
    expected = {asset(desk), *(asset(d) for _, d in apps)}
    if (
        set(bindings) != expected
        or set(handoffs["bindings"])
        != {asset(desk), *(asset(d) for m, d in apps if not m.application)}
        or handoffs["server"] != site.origin("clinic")
        or handoffs["bindings"][asset(desk)]["google_id"]
        != bindings[asset(desk)]["google_id"]
    ):
        raise ValueError("Unexpected application or clinic bindings")
    for member, app in apps:
        key = asset(app)
        uid = bindings[key]["google_id"]
        if not member.application:
            row = handoffs["bindings"][key]
            if (
                row["google_id"] != uid
                or row["client_id"] != member.provider_client
                or row.get("clinic_access", "") != member.clinic_access
            ):
                raise ValueError("Unexpected clinical identity")
        if (member.application and not app.matches(uid)) or bindings[key] != {
            "google_id": uid,
            "policy": "google",
        }:
            raise ValueError("Unexpected application identity")
        if member.application or member.clinic_access:
            report["private_tls"] &= application_certificate(member, app)
        net = secondary_network.load(str(member.vmid))
        if net.member != member:
            raise ValueError("Unexpected application network")
        secondary_network.check_services(net)
        secondary_network.check_link(net)
        secondary_network.check_listeners(net)
        report["directory"] &= policy.subject(key) == uid
        report["proxy_source"] &= bool(policy.proxy_source(key))
        state = provider.api.request("GET", app.path + "/status/current")["status"]
        if state == "running":
            report["guest"] &= provider.ready(app, False)
        elif state != "stopped":
            report["guest"] = False
    return report


def shutdown(provider, desk):
    state = provider.api.request("GET", desk.path + "/status/current")["status"]
    if state == "stopped":
        return
    if state != "running":
        raise RuntimeError("Unexpected power state")
    try:
        result = json.loads(
            subprocess.check_output(
                [
                    "qm",
                    "guest",
                    "exec",
                    str(desk.vmid),
                    "--",
                    "/usr/bin/python3",
                    "-B",
                    "-c",
                    STOP,
                ],
                timeout=20,
            )
        )
    except (subprocess.SubprocessError, ValueError):
        # QEMU can close the agent connection before it returns the result.
        # Only the pinned VM's actual stopped state counts as success.
        result = {}
    if result and (result.get("exited") != 1 or result.get("exitcode") != 0):
        raise RuntimeError("Guest is busy or unavailable")
    end = time.monotonic() + 100
    while time.monotonic() < end:
        if (
            provider.api.request("GET", desk.path + "/status/current")["status"]
            == "stopped"
        ):
            return
        time.sleep(2)
    raise TimeoutError("Shutdown pending")


def inspect(provider, desk, cfg):
    # No credential material, user information or IP addresses in health output.
    status = provider.api.request("GET", desk.path + "/status/current")["status"]

    def up(name):
        return (
            subprocess.run(
                ["systemctl", "is-active", "--quiet", name], check=False
            ).returncode
            == 0
        )

    def valid_for_two_days(path):
        return (
            subprocess.run(
                ["openssl", "x509", "-in", path, "-noout", "-checkend", "172800"],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )

    from access import policy

    key = asset(desk)
    auth = policy.subject(key)
    grant = handoff(cfg)
    binding = grant["bindings"].get(key)
    health = {
        "manager": True,
        "template": provider.api.host == "localhost"
        and "template: 1"
        in subprocess.check_output(
            ["qm", "config", str(cfg.template)], text=True
        ).splitlines()
        and subprocess.check_output(
            ["qm", "status", str(cfg.template)], text=True
        ).strip()
        == "status: stopped",
        "broker": up("dod-workspace") and Path("/run/dod-workspace/loaded").is_file(),
        "frontend": up("dod-peer@frontend"),
        "proxy_source": bool(policy.proxy_source(key))
        if cfg.assignment == "https"
        else False,
        "private_tls": all(
            valid_for_two_days(file)
            for file in (
                "/root/nb/ca.crt",
                "/root/tls/lab-ca.crt",
                "/etc/dod-workspace/server.crt",
                "/root/tls/guests.crt",
            )
        ),
        "control": up("dod-peer@broker")
        and subprocess.run(
            [
                "curl",
                "-fsS",
                "--max-time",
                "5",
                "--cacert",
                "/root/nb/ca.crt",
                "-o",
                "/dev/null",
                cfg.controller_origin + "/",
            ],
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0,
        "vm": status,
        "guest": status == "stopped"
        or (status == "running" and provider.ready(desk, False)),
        "directory": bool(auth),
        "clinic_binding": bool(
            auth
            and binding
            and auth == binding.get("google_id")
            and binding.get("client_id") == cfg.provider_client
            and binding.get("clinic_access", "") == cfg.clinic_access
            and grant["server"] == cfg.plan()["provider_url"]
        ),
    }
    return health


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["check", "start", "stop", "clinic", "proxy", "check-peers"]
    )
    parser.add_argument("--profile-id")
    args = parser.parse_args()
    cfg = deployment.load(deployment.MANAGER, owner=0)
    if args.profile_id is not None and args.profile_id != cfg.fingerprint():
        raise ValueError("Manager and supervisor profiles differ")
    if args.action == "check-peers":
        if (
            not args.profile_id
            or cfg.assignment != "https"
            or cfg.node != os.uname().nodename
        ):
            raise ValueError("Unexpected retained profile")
        report = controller_report(sys.stdin.buffer)
        desks = directory(CONFIG / "assignments", cfg.assigned("workspace"))
        matched_assets(cfg, desks, report, audit=True)
        print("verified-desktop-memberships")
        return
    if args.action == "proxy":
        if not args.profile_id:
            raise ValueError("Missing profile")
        from access import policy

        try:
            report = controller_report(sys.stdin.buffer)
        except (ValueError, TypeError, OSError):
            policy.PROXY.unlink(missing_ok=True)
            raise
        publish_proxy(cfg, report)
        return
    if args.action == "clinic":
        if not args.profile_id:
            raise ValueError("Missing profile")
        print(clinician(cfg, json.loads(sys.stdin.buffer.read(1024))))
        return
    if cfg.additional_desktops:
        if not args.profile_id:
            raise ValueError("Missing site profile")
        primary, desk, apps = clinic_and_apps(cfg)
        provider, desk = checked_provider(primary, desk)
        if args.action == "check":
            print(json.dumps(inspect_applications(cfg, primary, desk, apps, provider)))
            return
        # Mac start/stop buttons address the primary desktop only.
        cfg = primary
    else:
        provider, desk = target(cfg)
    if args.action == "check":
        print(json.dumps(inspect(provider, desk, cfg)))
        return
    if args.action == "stop":
        shutdown(provider, desk)
        print(f"{cfg.desktop} stopped.")
        return
    if changing(CONFIG / "maintenance"):
        raise ValueError("Wait for roster verification")
    start = time.monotonic()
    while time.monotonic() - start < 150:
        if provider.ready(desk, True):
            print(
                f"{cfg.desktop} guest tunnel ready after {time.monotonic() - start:.1f}s."
            )
            return
        time.sleep(1)
    raise TimeoutError("Desktop startup timed out")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        RuntimeError,
        KeyError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(
            f"Manager check failed ({type(error).__name__}). Check VM identity, activity and services."
        )
