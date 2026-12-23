"""Complete the provider module installation in the isolated Mac pilot."""

import argparse
import fcntl
import gzip
import hashlib
import json
import os
import stat
import subprocess
from datetime import datetime
from pathlib import Path

if __package__:
    from . import clinic, deployment, observe, workspace
else:
    import clinic
    import deployment
    import observe
    import workspace

MODULE = "oe-module-provider-sync"
# Pin only the reviewed provider module. Do not export another working tree,
# local credentials, web entry points, or unrelated background workers.
TREE = "9746da291f7fe96a8794a079112330b0da4f9b10"
MIGRATION = "scripts/install-provider-provisioning.php"
BASE_TABLES = {
    "provider_licenses",
    "provider_dea",
    "provider_malpractice",
    "provider_board_certifications",
    "insurance_payers",
    "provider_insurance_credentials",
    "provider_insurance_applications",
    "provider_caqh_sync",
    "credential_check_log",
    "state_verification_urls",
    "workspace_sync_log",
    "provider_onboarding_status",
}
TABLES = BASE_TABLES | {
    "provider_application_bindings",
    "provider_import_effect",
    "provider_import_resolution",
    "provider_personal_snippets",
    "provider_provisioning_intent",
    "provider_verification_job",
}


def sources(repo):
    """Read immutable Git objects, independent of the currently checked-out branch."""

    def git(*args):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", str(repo), *args], timeout=15
        )

    result = {}
    for line in git("ls-tree", "-r", TREE).decode().splitlines():
        info, name = line.split("\t")
        if name not in (
            MIGRATION,
            "ModuleManagerListener.php",
            "table.sql",
            "openemr.bootstrap.php",
        ) and not name.startswith(("src/", "config/", "templates/", "sql/")):
            continue
        mode, kind, oid = info.split()
        clinic.require(mode in ("100644", "100755") and kind == "blob")
        result[name] = git("cat-file", "blob", oid)
    clinic.require(MIGRATION in result and "sql/table.sql" in result)
    return result


def compare(module, expected):
    clinic.require(module.resolve() == module and module.is_dir())
    pending = []
    for entry in module.rglob("*"):
        clinic.require(not entry.is_symlink())
        if entry.is_dir():
            continue
        name = entry.relative_to(module).as_posix()
        clinic.require(
            entry.is_file()
            and name in expected
            and entry.read_bytes() == expected[name]
        )
    for name in expected:
        if not (module / name).is_file():
            clinic.require(
                name in (MIGRATION, "ModuleManagerListener.php", "table.sql")
                or name.startswith("sql/")
            )
            pending.append(name)
    return pending


class Setup:
    def __init__(self, folder):
        self.folder = folder
        self.root = folder / "openemr"
        self.module = self.root / "interface/modules/custom_modules" / MODULE
        self.env = {
            "PATH": os.environ["PATH"],
            "LAB": str(folder),
            "OPENEMR_ROOT": str(self.root),
        }
        self.options = [
            "--no-defaults",
            "--protocol=socket",
            "--socket=" + str(folder / "mysql.sock"),
        ]
        self.php = ["php"]
        for key, val in (
            ("mysqli.default_socket", folder / "mysql.sock"),
            ("pdo_mysql.default_socket", folder / "mysql.sock"),
            ("session.save_path", folder),
            ("display_errors", 0),
            ("log_errors", 0),
        ):
            self.php.extend(["-d", f"{key}={val}"])

    def command(self, *args, cwd=None):
        result = subprocess.run(
            args,
            cwd=cwd or self.folder,
            env=self.env,
            capture_output=True,
            check=False,
            timeout=90,
        )
        if result.returncode:
            raise ValueError(
                f"Provider setup failed in {Path(args[-1]).name}, code {result.returncode}"
            )
        return result.stdout.strip()

    def sql(self, query):
        return self.command(
            "mariadb",
            *self.options,
            "-N",
            "-B",
            "workslab",
            "-e",
            "START TRANSACTION READ ONLY; " + query + "; ROLLBACK",
        ).decode()

    def count(self, table):
        return int(self.sql("SELECT COUNT(*) FROM " + table))

    def status(self):
        clinic.require(
            self.sql("SELECT @@skip_networking, DATABASE()") == "1\tworkslab"
            and self.count("patient_data") == 0
            and self.count(
                "modules WHERE mod_directory='oe-module-workspace-sso' AND mod_active=1 AND sql_run=1"
            )
            == 1
            and self.count("api_token WHERE revoked=0") == 0
            and self.count("api_refresh_token WHERE revoked=0") == 0
            and self.count("oauth_trusted_user WHERE persist_login=1") == 0
        )
        return self.sql(
            "SELECT mod_active,sql_run FROM modules WHERE mod_directory='oe-module-provider-sync'"
        )

    def schemas(self):
        return (
            set(
                self.sql(
                    "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()"
                ).splitlines()
            )
            & TABLES
        )

    def action(self, action):
        out = self.command(
            *self.php,
            "bin/console",
            "openemr:zfc-module",
            "--site=default",
            "--modname=" + MODULE,
            "--modaction=" + action,
            cwd=self.root,
        )
        if action != "discover":
            clinic.require(b"Success" in out)

    def hook(self, action):
        out = self.command(
            *self.php,
            str(Path(__file__).with_name("provider-setup.php").resolve()),
            action,
        )
        clinic.require(out == f"PASS provider module {action}".encode())

    def verify(self):
        clinic.require(self.status() == "1\t1" and self.schemas() == TABLES)
        self.hook("verify")
        clinic.require(
            self.count(
                "gacl_aco WHERE section_value='admin' AND value='provider_onboarding_read'"
            )
            == 1
            and self.count(
                "gacl_aco_map WHERE section_value='admin' AND value='provider_onboarding_read'"
            )
            == 0
            and all(self.count(t) == 0 for t in TABLES if t != "insurance_payers")
            and self.count("insurance_payers") == 9
        )
        print(
            "PASS Provider Sync installation, 18 tables, empty queues and no new read grants"
        )

    def install(self, expected, *, fresh=False):
        pending = compare(self.module, expected)
        state = self.status()
        if state == "1\t1":
            clinic.require(not pending)
            self.verify()
            return
        clinic.require(state == ("" if fresh else "1\t0") and not self.schemas())
        for name in pending:
            target = self.module / name
            target.parent.mkdir(mode=0o700, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(expected[name])
        clinic.require(not compare(self.module, expected))
        if fresh:
            self.action("discover")
            clinic.require(self.status() == "0\t0")
        print("Running OpenEMR provider module install", flush=True)
        self.action("install")
        clinic.require(self.status() == ("0\t1" if fresh else "1\t1"))
        if not self.schemas():
            print(
                "Console skipped the base tables. Running OpenEMR SQLUpgradeService.",
                flush=True,
            )
            self.hook("base")
        clinic.require(self.schemas() == BASE_TABLES)
        self.hook("install")
        if fresh:
            self.action("enable")
            self.hook("enable")
        print("Running required provider provisioning migration", flush=True)
        self.command(*self.php, str(self.module / MIGRATION))
        self.verify()


def checkpoint(setup):
    """Take a protected, readable database dump before nontransactional DDL."""
    target = clinic.BASE / "checkpoints"
    target.mkdir(mode=0o700, exist_ok=True)
    clinic.owned(target, stat.S_ISDIR)
    clinic.require(target.resolve() == target)
    name = target / (
        "before-provider-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sql.gz"
    )
    data = setup.command(
        "mariadb-dump",
        *setup.options,
        "--no-tablespaces",
        "--single-transaction",
        "--quick",
        "--skip-lock-tables",
        "--hex-blob",
        "--events",
        "--routines",
        "--triggers",
        "workslab",
    )
    clinic.require(
        all(
            b"CREATE TABLE `" + table + b"`" in data
            for table in (b"users", b"modules", b"users_secure", b"oauth_clients")
        )
    )
    with gzip.open(name, "xb") as stream:
        stream.write(data)
    with gzip.open(name, "rb") as stream:
        clinic.require(stream.read() == data)
    clinic.owned(name)
    with Path(str(name) + ".sha256").open("x") as out:
        out.write(
            hashlib.sha256(name.read_bytes()).hexdigest() + "  " + name.name + "\n"
        )
    print("Verified private database checkpoint", name.name, flush=True)


def idle(site):
    summary = workspace.Workspace(site).employees()
    clinic.require(
        summary["approved"] == summary["assigned"] == len(site.profiles())
        and not any(
            summary[k] for k in ("running", "maintenance", "suspended", "unavailable")
        )
    )
    observe.drained(site)
    clinic.preflight(site=site)


def retained(repo, apply):
    site = deployment.load()
    folder = clinic.LAB
    clinic.require(
        site.assignment == "https"
        and not site.application
        and folder.resolve() == folder
    )
    clinic.owned(folder, stat.S_ISDIR)
    for name in (
        "isolated-lab",
        "clinic-ready",
        "retained-clinic",
        "assigned-desktop",
        "fixture.json",
        "scopes",
    ):
        clinic.owned(folder / name)
    clinic.require(
        json.loads((folder / "assigned-desktop").read_bytes())
        == site.clinicians()[0].clinic_settings()
        and not any(
            (folder / name).exists()
            for name in ("transport.php", "pair-lab", "mounted", "retained-drill")
        )
    )
    expected = sources(repo)
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        setup = Setup(folder)
        clinic.owned(setup.module, stat.S_ISDIR)
        pending = compare(setup.module, expected)
        idle(site)
        status = setup.status()
        if status == "1\t1":
            clinic.require(not pending)
            setup.verify()
            return
        clinic.require(status == "1\t0" and not setup.schemas())
        summary = [
            TREE,
            site.fingerprint(),
            sorted(pending),
            hashlib.sha256((folder / "fixture.json").read_bytes()).hexdigest(),
        ]
        revision = hashlib.sha256(json.dumps(summary).encode()).hexdigest()
        if apply is None:
            print(
                "Provider Sync is active with no schema. Add",
                len(pending),
                "reviewed installer files and run module setup.",
            )
            print("Review digest", revision)
            return
        clinic.require(apply == revision and site == deployment.load())
        checkpoint(setup)
        idle(site)
        setup.install(expected)
        idle(site)
        clinic.require(site == deployment.load())
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument(
        "--fresh", action="store_true", help="Only during new lab setup"
    )
    parser.add_argument("--apply")
    args = parser.parse_args()
    os.umask(0o077)
    if args.fresh:
        folder = Path.cwd()
        clinic.require(
            not args.apply
            and str(folder) == os.environ["LAB"]
            and (folder / "isolated-lab").is_file()
            and not (folder / "clinic-ready").exists()
            and not (folder / "fixture.json").exists()
            and (folder.name.startswith("dod-sso.") or folder == clinic.LAB)
        )
        Setup(folder).install(sources(args.repo), fresh=True)
    else:
        retained(args.repo, args.apply)


if __name__ == "__main__":
    main()
