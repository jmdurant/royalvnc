"""Private, on-demand assignment review on the operator's Mac."""

import argparse
import hashlib
import http.server
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from pilot import clinic, deployment, registration, workspace

HERE = Path(__file__).resolve().parent
MODULE = HERE.parent / "sso/oe-module-workspace-sso"
BASE = deployment.BASE / "administration"


def need(ok):
    if not ok:
        raise ValueError("Review the private assignment inputs")


class TwoStepRequired(ValueError):
    def __init__(self, email, reason):
        self.email, self.reason = email, reason
        super().__init__("Google two-step verification is required")


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def staff(cfg):
    result = subprocess.run(
        ["php", *clinic.php_options(), str(MODULE / "bin/staff-directory.php")],
        cwd=clinic.LAB,
        capture_output=True,
        check=True,
        timeout=26,
        env={"LAB": str(clinic.LAB), "PATH": os.environ["PATH"]},
    )
    values = json.loads(result.stdout, object_pairs_hook=deployment.unique)
    need(values["clinic"] == cfg.origin("clinic"))
    return values["staff"]


def inventory(cfg, label, addresses=(), comparison=None, command=None):
    # Fixed reader code and arguments only. Browser requests cannot supply these.
    source = (HERE / "admin_inventory.py").read_bytes()
    loader = f"import sys; exec(compile(sys.stdin.buffer.read({len(source)}), 'admin_inventory.py', 'exec'))"
    cmd = shlex.join(
        ["sudo", "-n", "/usr/bin/python3", "-B", "-c", loader, cfg.fingerprint(), label]
    )
    raw = subprocess.run(
        [
            *workspace.Workspace(cfg).manager_ssh(),
            cfg.node,
            "cd /opt/dod-workspace && " + cmd,
        ],
        input=source
        + json.dumps(
            {"addresses": addresses, "comparison": comparison, "command": command}
        ).encode(),
        capture_output=True,
        timeout=60,
        check=True,
    )
    return json.loads(raw.stdout, object_pairs_hook=deployment.unique)


def identity(value):
    need(isinstance(value, str) and str(UUID(value)) == value and UUID(value).int)
    return value


def person(row):
    email = row["email"]
    need(
        isinstance(email, str)
        and re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", email)
    )
    groups = row["groups"]
    need(type(row["authorized"]) is bool)
    need(
        isinstance(groups, list)
        and groups
        and len(groups) == len(set(groups))
        and all(
            isinstance(g, str)
            and g
            and g.isprintable()
            and g == g.strip()
            and len(g) <= 200
            for g in groups
        )
    )
    return {
        "key": digest([identity(row["uuid"]), email]),
        "email": email,
        "groups": sorted(groups),
        # Match the retained OpenEMR provider policy in Clinic.registration().
        "clinical": row["authorized"] and groups == ["Clinicians"],
        "credentialing": not row["authorized"] and groups == ["Administrators"],
    }


def snapshot(current, report, linked, candidate=None, *, manage=False):
    site = deployment.parse(report["site"])
    need(current.assignment == "https" and not current.application)
    if manage:
        need(not candidate and current == site)
    if candidate is not None:
        need(current == site)
        site = candidate
    pin = report.get("pin")
    if pin is not None:
        need(candidate and re.fullmatch("[0-9a-f]{64}", pin))
    members = site.profiles()
    preparing = report.get("prepare_clients", [])
    if preparing:
        need(
            pin
            and len(preparing) == len(set(preparing))
            and set(preparing)
            <= {m.desktop for m in registration.additions(current, site)}
        )
    need(members[: len(current.profiles())] == current.profiles())
    rows = {r["vmid"]: r for r in report["rows"]}
    need(len(rows) == len(report["rows"]) and set(rows) <= {m.vmid for m in members})
    people = {r["email"].casefold(): person(r) for r in linked}
    need(len(people) == len(linked) == len({r["uuid"] for r in linked}))
    disabled = set()
    machines = []
    for i, m in enumerate(members):
        row = rows.get(m.vmid)
        assigned = i < len(current.profiles())
        who = None
        if assigned:
            need(
                row and row["state"] in ("Assigned", "Suspended", "Access unavailable")
            )
            need(type(row["warm"]) is bool and type(row["vmid"]) is int)
            email = row["email"]
            who = people.get(email.casefold())
            if m.application:
                need(row["staff"] is None)
            elif who and (
                not who["credentialing" if m.clinic_access else "clinical"]
                or who["key"] != digest([identity(row["staff"]), email])
            ):
                who = None
            state = row["state"]
            if (not who or who["email"] != email) and state != "Suspended":
                state = "Check staff link"
            if state != "Assigned":
                disabled.add(email.casefold())
        else:
            need(
                not row
                or (
                    row["state"] == "Lab only"
                    and row["email"] is None
                    and not row["warm"]
                )
            )
            state = "Lab only" if row else "Planned"
            email = None
        machines.append(
            {
                "vmid": m.vmid,
                "title": m.title,
                "credentialing": bool(m.clinic_access),
                "label": m.desktop,
                "group": m.tester_group,
                "clinical": not m.application,
                "state": state,
                "assigned": assigned,
                "warm": row["warm"] if row else False,
                "email": email,
                "key": digest([m.fingerprint(), identity(row["uuid"]) if row else pin]),
            }
        )
        if m.desktop in preparing:
            machines[-1]["prepare_client"] = True
        if manage:
            need(assigned and re.fullmatch("[a-f0-9]{64}", row["account"]))
            machines[-1]["account"] = row["account"]
    for address, item in people.items():
        item["available"] = address not in disabled
    public = {
        "machines": machines,
        "people": sorted(people.values(), key=lambda p: p["email"].casefold()),
    }
    if pin is not None:
        public["onboarding"] = True
    if manage:
        for machine in machines:
            need(
                all(
                    (m["email"] == machine["email"])
                    == (m["account"] == machine["account"])
                    for m in machines
                )
            )
        public["manage"] = True
    public["version"] = digest([current.fingerprint(), site.fingerprint(), public])
    return public


def selection(model, request):
    need(
        request.keys() == {"version", "changes"}
        and request["version"] == model["version"]
    )
    people = {p["key"]: p for p in model["people"] if p["available"]}
    machines = {m["key"]: m for m in model["machines"] if not m["assigned"]}
    clinical = {
        m["email"].casefold()
        for m in model["machines"]
        if m["assigned"] and m["clinical"]
    }
    titles = {
        (m["email"].casefold(), m["title"].casefold())
        for m in model["machines"]
        if m["assigned"]
    }
    changes = request["changes"]
    need(isinstance(changes, list) and 0 < len(changes) <= len(machines))
    proposals = []
    for change in changes:
        need(
            change.keys() == {"machine", "person", "group", "warm"}
            and type(change["warm"]) is bool
        )
        need(change["machine"] in machines and change["person"] in people)
        m = machines.pop(change["machine"])
        p = people[change["person"]]
        email = p["email"].casefold()
        pair = (email, m["title"].casefold())
        need(pair not in titles and change["group"] in p["groups"])
        titles.add(pair)
        if m["clinical"]:
            need(
                p["credentialing" if m["credentialing"] else "clinical"]
                and email not in clinical
            )
            clinical.add(email)
        proposals.append(
            {
                **change,
                **({"prepare_client": True} if m.get("prepare_client") else {}),
                "vmid": m["vmid"],
                "label": m["label"],
                "application": m["title"],
                "email": p["email"],
                "netbird_group": m["group"],
                "state": m["state"],
            }
        )
    return proposals


def audit(folder, event, version, count):
    # Audit events contain neither staff identities nor membership lists.
    record = {
        "at": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Mac system Python 3.9
        "uid": os.getuid(),
        "action": event,
        "revision": version,
        "count": count,
    }
    fd = os.open(
        folder / "audit.jsonl",
        os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(fd, "a") as out:
        info = os.fstat(fd)
        need(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o077
        )
        out.write(json.dumps(record, sort_keys=True) + "\n")
        out.flush()
        os.fsync(fd)


def install(review, *, employee_revision=None):
    """Keep a reviewed local copy independent of external project storage."""
    source = HERE.parent
    files = (
        "pilot/admin.py",
        "pilot/admin.html",
        "pilot/admin_inventory.py",
        "pilot/registration.py",
        "pilot/registration.php",
        "pilot/clinic.py",
        "pilot/workspace.py",
        "pilot/status_view.py",
        "pilot/deployment.py",
        "sso/oe-module-workspace-sso/bin/staff-directory.php",
        "sso/oe-module-workspace-sso/src/StaffDirectory.php",
    )
    if employee_revision is not None:
        need(
            review.candidate
            and not review.manage
            and not review.label
            and not review.enrollment
        )
        review.proposal(employee_revision)
        files += (
            "pilot/credentialing_identity.py",
            "pilot/employee_login.py",
            "pilot/controller.yaml",
            "pilot/controller_move.py",
            "pilot/controller_snapshot.py",
            "netbird/employee_login.py",
            "netbird/enrollment_login.py",
            "netbird/pilot.py",
            "netbird/proxy_source.py",
        )
    code = {name: (source / name).read_bytes() for name in files}
    version = digest(
        {name: hashlib.sha256(data).hexdigest() for name, data in code.items()}
    )[:20]
    folder = review.folder / ("console-" + version)
    if not folder.exists():
        folder.mkdir(mode=0o700)
        for name, data in code.items():
            path = folder / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)
    clinic.owned(folder, stat.S_ISDIR)
    need(
        all(
            (folder / key).resolve() == folder / key
            and (folder / key).read_bytes() == data
            for key, data in code.items()
        )
    )
    entrypoint = (
        "pilot.employee_login" if employee_revision is not None else "pilot.admin"
    )
    command = [
        workspace.agent_python(),
        "-I",
        "-B",
        "-c",
        f"import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('{entrypoint}',run_name='__main__')",
        str(folder),
    ]
    if review.manage:
        command.append("--access")
    elif review.label:
        command.extend(["--lab", review.label])
    elif review.candidate:
        command.extend(["--candidate", str(review.candidate.resolve(strict=True))])
        if review.enrollment:
            command.extend(["--enrollment", review.enrollment])
    if employee_revision is not None:
        command.extend([employee_revision, "--sign-in"])
    marker = "#!/bin/sh\n# DesktopOnDemand workspace administration\n"
    script = (
        marker
        + "set -eu\numask 077\nexport PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin\nexec "
        + shlex.join(command)
        + ' "$@"\n'
    )
    if employee_revision is not None:
        target = deployment.BASE / "Workspace Enrollment.command"
    else:
        target = deployment.BASE / (
            "Workspace Access.command"
            if review.manage
            else "Workspace Administration.command"
        )
    if target.exists():
        clinic.owned(target)
        need(target.read_text().startswith(marker))
    new = review.folder / ("launcher-" + secrets.token_hex(12))
    try:
        with new.open("x") as out:
            out.write(script)
        new.chmod(0o700)
        subprocess.run([new, "--check"], check=True, timeout=100)
        new.replace(target)
    finally:
        new.unlink(missing_ok=True)
    print("Installed", target)


def removal_files(folder, revision):
    need(re.fullmatch("[a-f0-9]{24}", revision))
    return tuple(
        folder / (prefix + revision + ".json")
        for prefix in ("before-", "remaining-", "removal-")
    )


def removal(folder, revision):
    original, remaining, receipt = removal_files(folder, revision)
    for path in (original, remaining, receipt):
        clinic.owned(path)
        need(path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 8192)
    old, new = deployment.load(original), deployment.load(remaining)
    old.removed(new)
    data = json.loads(receipt.read_bytes(), object_pairs_hook=deployment.unique)
    need(
        data
        == {
            "original": old.fingerprint(),
            "candidate": new.fingerprint(),
            "revision": revision,
            "account": data["account"],
        }
        and re.fullmatch("[a-f0-9]{64}", data["account"])
    )
    return old, new, data["account"]


class Review:
    def __init__(
        self, label="", candidate=None, folder=BASE, *, manage=False, enrollment=None
    ):
        need(not label or (not candidate and re.fullmatch(deployment.LABEL, label)))
        need(not manage or (not label and not candidate))
        need(
            enrollment is None
            or (candidate and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}\.json", enrollment))
        )
        self.enrollment = enrollment
        self.manage = manage
        self.pending = None
        self.label, self.candidate, self.folder = label, candidate, folder
        folder.mkdir(mode=0o700, exist_ok=True)
        clinic.owned(folder, stat.S_ISDIR)
        need(folder.resolve() == folder)
        self.model = None

    def read(self, addresses=(), comparison=None):
        cfg = deployment.load()
        candidate = deployment.load(self.candidate) if self.candidate else None
        if self.enrollment:
            need(comparison is None)
            comparison = {
                "candidate": candidate.settings(),
                "enrollment": self.enrollment,
            }
        report = inventory(cfg, self.label, addresses, comparison)
        if "two_step" in report:
            position = report["position"]
            need(
                set(report) == {"two_step", "position"}
                and report["two_step"] in ("enrollment", "enforcement")
                and type(position) is int
                and 0 <= position < len(addresses)
            )
            raise TwoStepRequired(addresses[position], report["two_step"])
        if self.enrollment:
            need(report.get("pin"))
        return snapshot(cfg, report, staff(cfg), candidate, manage=self.manage), report[
            "verified"
        ]

    def show(self):
        self.pending = None
        self.model = None
        model, _ = self.read()
        audit(self.folder, "review", model["version"], len(model["machines"]))
        self.model = model
        return model

    def save(self, request):
        need(not self.manage)
        previous, self.model = self.model, None
        need(previous)
        selected = self.recheck(previous, request)
        data = {
            "version": previous["version"],
            "changes": selected,
            "created": int(time.time()),
            "nonce": secrets.token_hex(12),
        }
        data["revision"] = revision = digest(data)[:24]
        path = self.folder / ("proposal-" + revision + ".json")
        with path.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            json.dump(data, out, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        try:
            audit(self.folder, "proposal", revision, len(selected))
        except Exception:
            path.unlink()
            raise
        result = {"revision": revision, "count": len(selected)}
        if self.enrollment and len(selected) == sum(
            not m["assigned"] for m in previous["machines"]
        ):
            self.pending = revision
            result["can_stage"] = True
        return result

    def prepare(self, request):
        """Issue a one-use confirmation for all of one employee's commissioned grants."""
        model, self.model, self.pending = self.model, None, None
        need(self.manage and model and model.get("manage"))
        need(
            request.keys() == {"version", "account", "action"}
            and request["version"] == model["version"]
        )
        action = request["action"]
        targets = [m for m in model["machines"] if m["account"] == request["account"]]
        need(targets and all(m["assigned"] for m in targets))
        if action == "suspend":
            need(all(m["state"] != "Suspended" for m in targets))
        else:
            need(
                action == "stage-removal"
                and len(targets) < len(model["machines"])
                and all(m["state"] == "Suspended" for m in targets)
            )
        operation = secrets.token_hex(12)
        self.pending = (operation, request.copy(), time.monotonic(), targets)
        return {
            "operation": operation,
            "action": action,
            "migration": action == "stage-removal" and model["machines"][0] in targets,
            "email": targets[0]["email"],
            "desktops": [{"title": m["title"], "vmid": m["vmid"]} for m in targets],
        }

    def commit_access(self, request):
        pending, self.pending = self.pending, None
        need(self.manage and pending and request.keys() == {"operation", "email"})
        operation, plan, created, targets = pending
        need(
            0 <= time.monotonic() - created < 120
            and request["operation"] == operation
            and request["email"] == targets[0]["email"]
        )
        cfg = deployment.load()
        model, _ = self.read()
        need(model["version"] == plan["version"] and deployment.load() == cfg)
        action = plan["action"]
        command = {"action": action, "account": plan["account"], "operation": operation}
        audit(self.folder, action + "-requested", operation, len(targets))
        try:
            result = inventory(cfg, "", command=command)
            need(result["count"] == len(targets))
            if action == "stage-removal":
                need(re.fullmatch("roster-[a-f0-9]{24}", result["roster"]))
                vmids = [m["vmid"] for m in targets]
                if cfg.vmid not in vmids:
                    need(
                        result["roster"] == "roster-" + operation
                        and deployment.load() == cfg
                    )
                    candidate = cfg.without(vmids)
                    original, remaining, receipt = removal_files(self.folder, operation)
                    registration.save(self.folder, original.name, cfg.settings())
                    registration.save(self.folder, remaining.name, candidate.settings())
                    registration.save(
                        self.folder,
                        receipt.name,
                        {
                            "original": cfg.fingerprint(),
                            "candidate": candidate.fingerprint(),
                            "revision": operation,
                            "account": plan["account"],
                        },
                    )
                    need(
                        removal(self.folder, operation)
                        == (cfg, candidate, plan["account"])
                    )
            else:
                need(result.keys() == {"count"})
        except Exception:
            audit(self.folder, action + "-unconfirmed", operation, len(targets))
            raise
        audit(self.folder, action, operation, len(targets))
        return result

    def recheck(self, previous, request, comparison=None):
        choices = selection(previous, request)
        emails = sorted({choice["email"] for choice in choices})
        # Re-read the authoritative ACLs, roster and VM identities after review.
        model, verified = self.read(emails, comparison)
        selected = selection(model, request)
        need(selected == choices and set(verified) == set(emails))
        for row in selected:
            subject = verified[row["email"]]
            need(re.fullmatch("[a-f0-9]{64}", subject))
            row["subject"] = subject
        return selected

    def proposal(self, revision):
        need(re.fullmatch("[a-f0-9]{24}", revision))
        path = self.folder / ("proposal-" + revision + ".json")
        clinic.owned(path)
        need(path.stat().st_size <= 65536 and path.stat().st_nlink == 1)
        data = json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)
        need(data.pop("revision") == revision and digest(data)[:24] == revision)
        return data

    def verified_changes(self, revision, roster_name=None):
        data = self.proposal(revision)
        request = {
            "version": data["version"],
            "changes": [
                {key: row[key] for key in ("machine", "person", "warm", "group")}
                for row in data["changes"]
            ],
        }
        # Validate the local choices against current clinic records before
        # looking up any Directory account named by a proposal.
        model, _ = self.read()
        comparison = None
        if roster_name is not None:
            need(
                self.candidate
                and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}\.json", roster_name)
            )
            comparison = {
                "candidate": deployment.load(self.candidate).settings(),
                "changes": selection(model, request),
                "name": roster_name,
            }
        fresh = self.recheck(model, request, comparison)
        need(fresh == data["changes"])
        return fresh

    def verify(self, revision, roster_name=None):
        fresh = self.verified_changes(revision, roster_name)
        audit(
            self.folder,
            "roster-match" if roster_name else "verified",
            revision,
            len(fresh),
        )
        return len(fresh)

    def stage(self, request):
        revision, self.pending = self.pending, None
        need(self.enrollment and revision and request == {"revision": revision})
        cfg = deployment.load()
        candidate = deployment.load(self.candidate)
        fresh = self.verified_changes(revision)
        need(deployment.load() == cfg and deployment.load(self.candidate) == candidate)
        # The manager recomputes the enrollment pin bound to each machine.
        command = {
            "action": "stage-additions",
            "operation": revision,
            "changes": fresh,
            "candidate": candidate.settings(),
            "name": self.enrollment,
        }
        audit(self.folder, "stage-additions-requested", revision, len(fresh))
        try:
            if any(item.get("prepare_client") for item in fresh):
                linked = {person(row)["key"]: row for row in staff(cfg)}
                command["clients"] = registration.prepare(cfg, candidate, fresh, linked)
                audit(
                    self.folder, "clients-prepared", revision, len(command["clients"])
                )
                need(
                    deployment.load() == cfg
                    and deployment.load(self.candidate) == candidate
                )
            result = inventory(cfg, "", command=command)
            need(result == {"roster": "roster-" + revision, "count": len(fresh)})
        except Exception:
            audit(self.folder, "stage-additions-unconfirmed", revision, len(fresh))
            raise
        audit(self.folder, "stage-additions", revision, len(fresh))
        return result


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def exact(self, name, value):
        return self.headers.get_all(name) == [value]

    def do_GET(self):
        if self.path != "/" or not self.exact("Host", self.server.authority):
            return self.reply(403, {})
        self.reply(200, self.server.page, "text/html")

    def do_POST(self):
        if (
            self.path not in self.server.paths
            or not self.exact("Host", self.server.authority)
            or not self.exact("Origin", "http://" + self.server.authority)
            or not self.exact("Content-Type", "application/json")
            or "Transfer-Encoding" in self.headers
            or len(self.headers.get_all("X-Operator", [])) != 1
            or not secrets.compare_digest(
                self.headers.get("X-Operator", "").encode(), self.server.key.encode()
            )
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self.reply(403, {})
        try:
            size = int(self.headers["Content-Length"])
            need(0 < size <= 16384)
            data = json.loads(
                self.rfile.read(size), object_pairs_hook=deployment.unique
            )
            need(isinstance(data, dict))
            if self.path == "/review":
                need(not data)
                result = self.server.review.show()
            elif self.path == "/prepare":
                result = self.server.review.prepare(data)
            elif self.path == "/confirm":
                result = self.server.review.commit_access(data)
            elif self.path == "/stage":
                result = self.server.review.stage(data)
            else:
                result = self.server.review.save(data)
        except TwoStepRequired as exc:
            audit(self.server.review.folder, "two-step-required", None, 0)
            return self.reply(409, {"two_step": exc.reason, "email": exc.email})
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            OSError,
            subprocess.SubprocessError,
        ):
            audit(self.server.review.folder, "refused", None, 0)
            return self.reply(409, {})
        self.reply(200, result)


class Console(http.server.HTTPServer):
    def __init__(self, review):
        super().__init__(("127.0.0.1", 0), Handler)
        self.review = review
        self.paths = (
            ("/review", "/prepare", "/confirm")
            if review.manage
            else ("/review", "/save")
        )
        if review.enrollment:
            self.paths += ("/stage",)
        self.authority = "127.0.0.1:" + str(self.server_port)
        self.key = secrets.token_urlsafe(32)
        self.page = (HERE / "admin.html").read_bytes()

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(8)
        return sock, address

    def handle_error(self, *args):
        print("Local review request closed.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arg = parser.add_mutually_exclusive_group()
    arg.add_argument("--lab", default="", metavar="LABEL")
    arg.add_argument("--candidate", type=Path)
    arg.add_argument(
        "--access",
        action="store_true",
        help="Manage commissioned employee access on this manager",
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--install", action="store_true")
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--verify", metavar="REVISION")
    parser.add_argument("--compare-roster", metavar="BASENAME")
    parser.add_argument(
        "--enrollment",
        metavar="BASENAME",
        help="Private manager inventory for the additional VMs only",
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.access and args.verify:
        parser.error("Access controls are separate from proposal verification.")
    if args.enrollment is not None and (not args.candidate or args.compare_roster):
        parser.error("Use --enrollment with --candidate and without --compare-roster.")
    review = Review(
        args.lab, args.candidate, manage=args.access, enrollment=args.enrollment
    )
    if args.compare_roster and not (args.verify and args.candidate):
        parser.error("Use --compare-roster with --verify and --candidate.")
    if args.install:
        install(review)
        return
    if args.verify:
        try:
            count = review.verify(args.verify, args.compare_roster)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OSError,
            subprocess.SubprocessError,
        ):
            audit(review.folder, "refused", None, 0)
            sys.exit("Review could not be confirmed. Reopen the current records.")
        print("Verified", count, "proposed assignments. No live access changed.")
        return
    if args.check:
        view = review.show()
        print(
            "Staff",
            len(view["people"]),
            "VMs",
            len(view["machines"]),
            "states",
            [m["state"] for m in view["machines"]],
        )
        return
    with Console(review) as server:
        url = "http://" + server.authority + "/#" + server.key
        need(webbrowser.open(url, new=1))
        print(
            "Workspace administration is open. Keep this window open. Press Control-C to close."
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
