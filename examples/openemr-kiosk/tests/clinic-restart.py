#!/usr/bin/env python3
"""Crash only a private throwaway MariaDB child and verify the supervisor restart path."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot import clinic


def main():
    os.umask(0o077)
    if not os.getuid() or len(sys.argv) != 1:
        sys.exit("Run as an ordinary user with no arguments")
    server = Path(shutil.which("mariadbd") or "").resolve(strict=True)
    root = server.parent.parent
    with tempfile.TemporaryDirectory(prefix="dod-db-", dir="/tmp") as folder:
        base = Path(folder)
        lab = base / "clinic"
        lab.mkdir()
        for name in (
            "retained-clinic",
            "clinic-ready",
            "isolated-lab",
            "fixture.json",
            "scopes",
            "assigned-desktop",
        ):
            (lab / name).write_text("{}")
        cfg = SimpleNamespace(clinic_settings=dict)
        subprocess.run(
            [
                root / "bin/mariadb-install-db",
                "--no-defaults",
                "--basedir=" + str(root),
                "--datadir=" + str(lab / "data"),
                "--skip-test-db",
            ],
            cwd=lab,
            capture_output=True,
            timeout=60,
            check=True,
        )
        with patch.multiple(clinic, BASE=base, LAB=lab):
            pid = lab / "db.pid"
            sock = lab / "mysql.sock"
            with clinic.database(cfg) as child:
                if (
                    stat.S_IMODE(pid.stat().st_mode) != 0o600
                    or int(pid.read_text()) != child.pid
                ):
                    raise RuntimeError("Private PID file check failed")
                child.kill()
                child.wait(timeout=20)
            if not pid.is_file() or not sock.is_socket():
                raise RuntimeError("Did not reproduce stale files")
            with clinic.database(cfg) as restarted:
                if (
                    restarted.poll() is not None
                    or int(pid.read_text()) != restarted.pid
                ):
                    raise RuntimeError("Recovery failed")
            if pid.exists() or sock.exists():
                raise RuntimeError("Database did not shut down cleanly")
    print(
        "PASS private PID, stale PID and socket recovery, live query and clean shutdown"
    )


if __name__ == "__main__":
    main()
