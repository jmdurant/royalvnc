"""Apply or roll back only the reviewed private NetBird Caddy stream settings."""

import argparse
import fcntl
import hashlib
import os
import stat
import subprocess
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot

ORIGINAL = "fa816aa0019b5de1c156a935753ef5d24cb138829c2b479b9a1e952c02957762"
UPDATED = "1c963e21c0e72b01ad8d2cd5d536f11e89766127d5bc3cfdf73d1effa700355a"


def require(ok):
    if not ok:
        raise ValueError("Unexpected private controller configuration")


def candidate(template, site, proposed, port, rollback=False):
    def render(source):
        require(source.count("@CONTROLLER_PORT@") == 1)
        return source.replace("@CONTROLLER_PORT@", str(port))

    old, new = (UPDATED, ORIGINAL) if rollback else (ORIGINAL, UPDATED)
    require(hashlib.sha256(proposed.encode()).hexdigest() == new)
    require(hashlib.sha256(template.encode()).hexdigest() in (old, new))
    require(render(template) == site)
    return render(proposed)


def edge(*args, data=None):
    return subprocess.check_output(
        ["docker", "compose", "exec", "-T", "edge", *args],
        input=data,
        text=True,
        timeout=12,
        stderr=subprocess.DEVNULL,
    )


def write(stream, contents):
    # Docker bind-mounts this inode. Renaming a replacement over it would
    # update the host while leaving the running container on the old file.
    stream.seek(0)
    stream.write(contents)
    stream.truncate()
    stream.flush()
    os.fsync(stream.fileno())


def update(mode):
    require(Path.cwd() == pilot.ROOT)
    template = Path("Caddyfile.in")
    site = Path("Caddyfile")
    backup = Path("private/Caddyfile.before-streams")
    source = backup if mode == "rollback" else Path("Caddyfile.streams")
    for path in (template, site, source):
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.getuid()
            and info.st_mode & 0o022 == 0
        )
    with site.open("r+") as live, template.open("r+") as base:
        fcntl.flock(live, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before, original, proposed = live.read(), base.read(), source.read_text()
        after = candidate(
            original,
            before,
            proposed,
            pilot.profile().controller_port,
            rollback=mode == "rollback",
        )
        require(edge("cat", "/etc/caddy/Caddyfile") == before)
        require(
            edge("cat", "/proc/1/cmdline").split("\0")
            == [
                "caddy",
                "run",
                "--config",
                "/etc/caddy/Caddyfile",
                "--adapter",
                "caddyfile",
                "",
            ]
        )
        edge("caddy", "validate", "--adapter", "caddyfile", "--config", "-", data=after)
        if mode == "check" or after == before:
            return
        if mode == "apply":
            if not backup.exists():
                with backup.open("x") as stream:
                    write(stream, original)
            require(not backup.is_symlink() and backup.read_text() == original)
        try:
            write(live, after)
            write(base, proposed)
            require(edge("cat", "/etc/caddy/Caddyfile") == after)
            edge("kill", "-USR1", "1")
        except (OSError, ValueError, subprocess.SubprocessError):
            write(live, before)
            write(base, original)
            edge("kill", "-USR1", "1")
            raise


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "apply", "rollback"])
    update(parser.parse_args().mode)
