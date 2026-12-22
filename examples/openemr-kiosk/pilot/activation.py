"""Drained manager roster changes. A persistent hold protects every file transition."""

import fcntl
import grp
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import syslog
import tempfile
import time
from dataclasses import asdict, dataclass
from ipaddress import IPv4Address
from pathlib import Path

from access import policy, refresh, renewable
from broker.assignment import VPN, directory, index
from maintenance.identity import asset
from pilot import deployment, employees, manager, roster
from pilot.roster import require
from proxmox import prewarm
from proxmox.desktop import clone_uuid


@dataclass(frozen=True, repr=False)
class Records:
    site: deployment.Deployment
    desks: dict
    access: dict
    clinic: dict
    selected: dict
    scopes: dict

    def fingerprint(self):
        return roster.fingerprint(
            self.site, self.desks, self.access, self.clinic, self.selected, self.scopes
        )

    def client_pins(self, before):
        """Compare a Mac registration with the reviewed manager row without exporting it."""
        pins = {}
        for member in self.site.clinicians()[len(before.clinicians()) :]:
            (desk,) = [d for d in self.desks.values() if d.vmid == member.vmid]
            row = self.clinic["bindings"][asset(desk)]
            fixture = {
                "client": row["client_id"],
                "secret": row["secret"],
                "uuid": row["uuid"],
                "staffEmail": desk.email,
                "callback": member.callback(),
            }
            pins[member.desktop] = hashlib.sha256(
                json.dumps(fixture, sort_keys=True).encode()
            ).hexdigest()
        return pins

    def eligible(self, lookup):
        rows = self.access["bindings"]
        require(refresh.decisions(self.desks, rows, lookup).keys() == rows.keys())
        for row in rows.values():
            marker = policy.suspension(row["google_id"])
            require(not marker.is_symlink() and not marker.exists())

    def routes(self, report):
        address = IPv4Address(report["ip"])
        require(
            address in VPN
            and all(str(address) not in (d.peer, d.proxy) for d in self.desks.values())
        )
        matched = manager.match_records(
            self.site, self.desks, report, self.access, self.clinic, audit=False
        )
        require(matched == self.access["bindings"].keys())

    def stopped(self, api):
        for d in self.desks.values():
            require(clone_uuid(api, d.node, d.vmid) == d.uuid)
            permissions = f"/vms/{d.vmid}"
            rights = api.request("GET", "/access/permissions?path=" + permissions)[
                permissions
            ]
            require(
                all(
                    rights.get(p) == 1
                    for p in ("VM.Audit", "VM.GuestAgent.Audit", "VM.PowerMgmt")
                )
            )
            require(
                api.request("GET", d.path + "/status/current")["status"] == "stopped"
            )


def check(site, desks, access, clinic, warm, scopes, proxy):
    members = site.require_assignments(desks)
    require(
        site.assignment == "https"
        and not site.application
        and set(access) == {"bindings"}
    )
    require(
        set(clinic) == {"server", "bindings"}
        and clinic["server"] == site.origin("clinic")
    )
    roster.validate(desks, access, clinic, scopes, site.assigned("workspace"), proxy)
    for grant, member in members.items():
        if not member.application:
            binding = clinic["bindings"][asset(desks[grant])]
            require(
                binding["client_id"] == member.provider_client
                and set(binding) == {"client_id", "uuid", "secret", "google_id"}
            )
    selected = {}
    if warm is not None:
        selected = prewarm.select(desks, warm.decode().splitlines())
        require(prewarm.rows(desks, selected, access).encode() == warm)
    return Records(site, desks, access, clinic, selected, scopes)


def checked_file(path, mode, gid):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.geteuid()
        and info.st_gid == gid
        and stat.S_IMODE(info.st_mode) == mode
        and 0 < info.st_size <= 65536
    )
    return path.read_bytes()


def decode(data):
    return json.loads(data, object_pairs_hook=deployment.unique)


def trusted(folder, mode, gid):
    info = folder.lstat()
    require(
        folder.resolve() == folder
        and stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and info.st_gid == gid
        and stat.S_IMODE(info.st_mode) == mode
    )


def sync(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Layout:
    config: Path
    access: Path
    group: int

    @property
    def hold(self):
        return self.config / "maintenance" / "roster.pending"

    def paths(self, site):
        return {
            "deployment.json": self.config / "deployment.json",
            "access.json": self.access / "access.json",
            "clinic.json": self.config / "clinic.json",
            "prewarm.list": self.config / "prewarm.list",
            **{
                f"assignments/{m.vmid}.json": self.config
                / "assignments"
                / f"{m.vmid}.json"
                for m in site.profiles()
            },
        }

    def permissions(self, name):
        if name in ("access.json", "clinic.json"):
            return 0o600, os.getegid()
        return 0o640, self.group

    def read(self, site):
        for folder in (
            self.config,
            self.config / "maintenance",
            self.config / "assignments",
        ):
            trusted(folder, 0o750, self.group)
        trusted(self.access, 0o700, os.getegid())
        paths = self.paths(site)
        require(
            set((self.config / "assignments").iterdir())
            == {p for k, p in paths.items() if k.startswith("assignments/")}
        )
        files = {}
        for name, path in paths.items():
            if name == "prewarm.list" and not path.exists() and not path.is_symlink():
                continue
            files[name] = checked_file(path, *self.permissions(name))
        return files

    def replace(self, site, files):
        """Only touch the reviewed set. During unwind, delete only known new files."""
        paths = self.paths(site)
        require(files.keys() <= paths.keys())
        for name, path in paths.items():
            if name not in files:
                require(name == "prewarm.list" or name.startswith("assignments/"))
                path.unlink(missing_ok=True)
                continue
            mode, gid = self.permissions(name)
            # A sudden loss of power must not leave a temporary file inside
            # assignments. The recovery reader requires an exact file set.
            parent = self.config if name.startswith("assignments/") else path.parent
            with tempfile.NamedTemporaryFile(dir=parent, delete=False) as tmp:
                try:
                    tmp.write(files[name])
                    tmp.flush()
                    os.fchown(tmp.fileno(), -1, gid)
                    os.fchmod(tmp.fileno(), mode)
                    os.fsync(tmp.fileno())
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        for folder in (self.config / "assignments", self.access, self.config):
            sync(folder)

    def active(self, site, scopes, proxy):
        files = self.read(site)
        require(deployment.parse(decode(files["deployment.json"])) == site)
        desks = directory(self.config / "assignments", site.assigned("workspace"))
        records = check(
            site,
            desks,
            decode(files["access.json"]),
            decode(files["clinic.json"]),
            files.get("prewarm.list"),
            scopes,
            proxy,
        )
        for desk in desks.values():
            require(
                decode(files[f"assignments/{desk.vmid}.json"]) == assignment_data(desk)
            )
        return records, files


def assignment_data(desk):
    return dict(provider=desk.provider, **asdict(desk))


def reviewed(root, revision, old, proxy):
    require(re.fullmatch("[a-f0-9]{24}", revision))
    roster.check_file(root, folder=True)
    path = root / ("roster-" + revision)
    roster.check_file(path, folder=True)
    roster.check_file(path / "assignments", folder=True)
    receipt = roster.private(path / "review.json")
    require(
        receipt["revision"] == revision
        and receipt["base"] == old.site.fingerprint()
        and receipt["previous"] == old.fingerprint()
    )
    site = deployment.parse(receipt["candidate"])
    members = site.profiles()
    n = len(old.desks)
    require(len(members) > n and members[:n] == old.site.profiles())
    clinical, application = roster.candidate_types(site)
    files = {
        "deployment.json": (json.dumps(site.settings(), sort_keys=True) + "\n").encode()
    }
    require(len(files["deployment.json"]) <= 8192)
    expected = {"access.json", "clinic.json", "assignments", "review.json"}
    if (path / "prewarm.list").exists():
        expected.add("prewarm.list")
    require({p.name for p in path.iterdir()} == expected)
    require(
        {p.name for p in (path / "assignments").iterdir()}
        == {f"{m.vmid}.json" for m in members}
    )
    machines = []
    for name in sorted(
        expected - {"assignments", "review.json"}
        | {f"assignments/{m.vmid}.json" for m in members}
    ):
        data = files[name] = checked_file(path / name, 0o600, os.getegid())
        if name.startswith("assignments/"):
            row = decode(data)
            require(row.pop("provider") == "proxmox")
            d = (application if "application" in row else clinical)(**row)
            require(name == f"assignments/{d.vmid}.json")
            machines.append(d)
    desks = index(machines, site.assigned("workspace"))
    new = check(
        site,
        desks,
        decode(files["access.json"]),
        decode(files["clinic.json"]),
        files.get("prewarm.list"),
        old.scopes,
        proxy,
    )
    require(new.fingerprint() == receipt["contents"])
    for grant, d in old.desks.items():
        key = asset(d)
        require(
            key == asset(desks[grant])
            and old.access["bindings"][key] == new.access["bindings"][key]
            and old.clinic["bindings"].get(key) == new.clinic["bindings"].get(key)
        )
    warm = [asset(d) for d in new.selected]
    previous = [asset(d) for d in old.selected]
    require(
        warm[: len(previous)] == previous
        and [key for key in warm if key in old.access["bindings"]] == previous
    )
    return new, files


def persist(path, data):
    roster.save(path, data)
    sync(path.parent)


class Transition:
    """Record an exact rollback before making any mutable state visible."""

    def __init__(self, layout, root, revision, proxy, scopes):
        require(re.fullmatch("[a-f0-9]{24}", revision))
        roster.check_file(root, folder=True)
        self.layout = layout
        self.root = root
        self.revision = revision
        self.proxy = proxy
        self.scopes = scopes
        self.backup = root / ("before-" + revision)

    def prepare(self, current):
        before, originals = self.layout.active(current, self.scopes, self.proxy)
        after, files = reviewed(self.root, self.revision, before, self.proxy)
        require(not any(self.layout.hold.parent.iterdir()))
        require(not self.backup.exists() and not self.backup.is_symlink())
        return before, originals, after, files

    def hold(self, before, originals, after):
        require(self.layout.read(before.site) == originals)
        self.backup.mkdir(mode=0o700)
        sync(self.root)
        # JSON and warm rows are UTF-8. Preserve byte-for-byte formatting, too.
        record = {
            "revision": self.revision,
            "previous": before.fingerprint(),
            "contents": after.fingerprint(),
            "registrations": after.client_pins(before.site),
            "candidate": after.site.settings(),
            "base": before.site.settings(),
            "files": {key: value.decode() for key, value in originals.items()},
        }
        persist(self.backup / "rollback.json", record)
        require(not any(self.layout.hold.parent.iterdir()))
        persist(self.layout.hold, {"revision": self.revision})

    def pending(self):
        require(roster.private(self.layout.hold) == {"revision": self.revision})
        roster.check_file(self.backup, folder=True)
        record = roster.private(self.backup / "rollback.json")
        require(record["revision"] == self.revision)
        old = deployment.parse(record["base"])
        new = deployment.parse(record["candidate"])
        require(
            len(new.profiles()) > len(old.profiles())
            and new.profiles()[: len(old.profiles())] == old.profiles()
        )
        return old, new, record

    def verify(self, site, expected):
        result, _ = self.layout.active(site, self.scopes, self.proxy)
        require(result.fingerprint() == expected)
        return result

    def rollback(self, services):
        old, new, record = self.pending()
        files = {key: value.encode() for key, value in record["files"].items()}
        require(
            set(self.layout.paths(old)) - {"prewarm.list"}
            <= files.keys()
            <= self.layout.paths(old).keys()
        )
        services.stop()
        self.layout.replace(new, files)
        restored = self.verify(old, record["previous"])
        services.start(restored)
        require(self.layout.read(old) == files)
        self.pending()
        return restored

    def load(self, prepared, services):
        before, originals, after, files = prepared
        self.hold(before, originals, after)
        # Do not automatically open either revision. External routes and the
        # broker's loaded copy must agree, even after a successful recovery.
        try:
            services.stop()
            require(self.layout.read(before.site) == originals)
            services.drained(after)
            self.layout.replace(after.site, files)
            loaded = self.verify(after.site, after.fingerprint())
            services.start(loaded)
            require(self.layout.read(after.site) == files)
            self.pending()
            return loaded
        except BaseException:
            self.rollback(services)
            raise

    def clients(self, site, data, services, lookup):
        """Let the offline clinic match only the client set in a held transition."""
        old, new, record = self.pending()
        enabling = data["outcome"] == "candidate"
        require(
            {"original": old, "candidate": new}[data["outcome"]] == site
            and data["original"] == old.fingerprint()
            and data["candidate"] == new.fingerprint()
            and data["registrations"]
            and data["registrations"] == record["registrations"]
        )
        current = self.verify(site, record["contents" if enabling else "previous"])
        services.loaded(current)
        services.drained(current)
        if enabling:
            require(current.client_pins(old) == record["registrations"])
            current.eligible(lookup())
        require(self.pending() == (old, new, record))
        return current

    def release(self, site, verify):
        old, new, record = self.pending()
        require(site in (old, new))
        expected = record["previous" if site == old else "contents"]
        current = self.verify(site, expected)
        verify(current)
        require(self.pending() == (old, new, record))
        self.verify(site, expected)
        require(list(self.layout.hold.parent.iterdir()) == [self.layout.hold])
        # The rollback stays private. Only the last, durable removal grants access.
        self.layout.hold.unlink()
        sync(self.layout.hold.parent)
        return current


def system(*args):
    return subprocess.check_output(
        ["systemctl", *args], timeout=50, stderr=subprocess.DEVNULL, text=True
    ).strip()


class Services:
    def __init__(self):
        self.api = employees.provider().api

    def drained(self, records):
        for name in (
            "dod-prewarm@plan.service",
            "dod-prewarm@run.service",
            "dod-prewarm.timer",
        ):
            require(system("show", "-p", "ActiveState", "--value", name) == "inactive")
        records.stopped(self.api)

    def stop(self):
        system(
            "stop", "dod-workspace.service", "dod-access.timer", "dod-access.service"
        )
        policy.SNAPSHOT.unlink(missing_ok=True)
        policy.PROXY.unlink(missing_ok=True)

    def start(self, records):
        system(
            "start", "dod-access.service", "dod-access.timer", "dod-workspace.service"
        )
        for _ in range(60):
            try:
                prewarm.broker_receipt(records.desks)
                break
            except (ValueError, OSError, subprocess.SubprocessError):
                time.sleep(0.25)
        self.loaded(records)

    def loaded(self, records):
        invocation = prewarm.broker_receipt(records.desks)
        require(employees.read_loaded("clinic.json", "handoff.json") == records.clinic)
        require(
            employees.read_loaded(
                "oauth-client-profiles.json", "oauth-client-profiles.json"
            )
            == records.scopes
        )
        require(
            system("show", "-p", "ActiveState", "--value", "dod-access.timer")
            == "active"
        )
        require(prewarm.broker_receipt(records.desks) == invocation)

    def idle(self):
        now = time.time()
        require(
            now - manager.RUNTIME.stat().st_mtime > 310
            and all(
                now - p.lstat().st_mtime > 310 for p in manager.RUNTIME.glob("*.signin")
            )
        )

    def confirm(self, records, report):
        from pilot import secondary_network

        self.drained(records)
        self.loaded(records)
        records.eligible(employees.reader())
        records.routes(report)
        manager.matched_assets(records.site, records.desks, report, audit=True)
        require(
            all(
                policy.proxy_source(asset(d)) == report["ip"]
                for d in records.desks.values()
            )
        )
        if len(records.site.clinicians()) > 1:
            from pilot import clinic_relay

            clinic_relay.verify(records.site)
            clinic_relay.probe(records.site)
        for member in records.site.profiles()[1:]:
            net = secondary_network.load(str(member.vmid))
            require(net.member == member)
            secondary_network.check_link(net, stopped=True)
            secondary_network.check_listeners(net)
        self.loaded(records)
        require(
            all(
                policy.subject(k) == v["google_id"]
                for k, v in records.access["bindings"].items()
            )
        )


def dispatch(action, profile, revision, stream):
    layout = Layout(
        manager.CONFIG, renewable.CONFIG, grp.getgrnam("dod-workspace").gr_gid
    )
    scopes = roster.private(layout.config / "oauth-client-profiles.json")
    entry, proxy = employees.settings()
    services = Services()
    if action == "rollback":
        # A half-written profile or failed systemd start must not prevent recovery.
        change = Transition(layout, employees.STAGING, revision, proxy, scopes)
        old, _, _ = change.pending()
        require(
            old.node == os.uname().nodename
            and old.fingerprint() == profile
            and entry == old.assigned("workspace")
        )
        return change.rollback(services)
    site = deployment.load(deployment.MANAGER, owner=0)
    require(
        site.fingerprint() == profile
        and site.node == os.uname().nodename
        and site.assigned("workspace") == entry
    )
    if action == "check":
        require(revision == "-" and not any(layout.hold.parent.iterdir()))
        records, _ = layout.active(site, scopes, proxy)
        services.confirm(records, manager.controller_report(stream))
        return records
    change = Transition(layout, employees.STAGING, revision, proxy, scopes)
    if action == "clients":
        data = decode(stream.read(65537))
        return change.clients(site, data, services, employees.reader)
    if action == "release":
        data = decode(stream.read(65537))
        old, new, _ = change.pending()
        require({"original": old, "candidate": new}[data["outcome"]] == site)
        report = manager.controller_report(
            io.BytesIO(json.dumps(data["report"]).encode())
        )
        return change.release(site, lambda records: services.confirm(records, report))
    require(action in ("plan", "load"))
    prepared = change.prepare(site)
    before, _, after, _ = prepared
    request = decode(stream.read(65537))
    require(request["candidate"] == after.site.fingerprint())
    require(request.get("registrations", {}) == after.client_pins(before.site))
    reviewed_rows = roster.private(
        employees.STAGING / ("roster-" + revision) / "review.json"
    )
    changes = request["changes"]
    require(
        hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()
        == reviewed_rows["choices"]
    )
    require(len(changes) == len(after.desks) - len(before.desks))
    for member in after.site.profiles()[len(before.desks) :]:
        (item,) = [c for c in changes if c["label"] == member.desktop]
        (desk,) = [d for d in after.desks.values() if d.vmid == member.vmid]
        uid = after.access["bindings"][asset(desk)]["google_id"]
        require(
            item["vmid"] == desk.vmid
            and item["application"] == (member.application or "OpenEMR")
            and item["email"] == desk.email
            and item["subject"] == hashlib.sha256(uid.encode("ascii")).hexdigest()
            and item["warm"] is (desk in after.selected)
        )
    services.loaded(before)
    services.drained(after)
    after.eligible(employees.reader())
    if action == "plan":
        return after
    services.idle()
    return change.load(prepared, services)


def main():
    os.umask(0o077)
    require(os.geteuid() == 0 and len(sys.argv) == 4)
    action, profile, revision = sys.argv[1:]
    require(
        action in ("check", "plan", "load", "rollback", "clients", "release")
        and re.fullmatch("[a-f0-9]{64}", profile)
    )
    require(re.fullmatch("[a-f0-9]{24}|-", revision))
    log = f"action={action} revision={revision}"
    syslog.openlog("dod-roster", facility=syslog.LOG_AUTHPRIV)
    with open("/run/dod-install-employees.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        syslog.syslog(syslog.LOG_NOTICE, log + " result=requested")
        try:
            records = dispatch(action, profile, revision, sys.stdin.buffer)
        except BaseException:
            syslog.syslog(syslog.LOG_WARNING, log + " result=unconfirmed")
            raise
        syslog.syslog(
            syslog.LOG_NOTICE, log + f" result=verified count={len(records.desks)}"
        )
        print(
            json.dumps(
                {"profile": records.site.fingerprint(), "count": len(records.desks)}
            )
        )


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - never expose roster secrets or API responses
        sys.exit(
            "Roster operation unconfirmed. Check the manager journal and maintenance state."
        )
