"""Save a powered-off Lima VZ manager and verify its encrypted recovery copy."""

import argparse
import fcntl
import hashlib
import json
import os
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from pilot import deployment, workspace
from pilot.controller_move import private, require

ROOT = deployment.BASE / "manager-recovery"
FILES = ("lima.yaml", "vz-efi", "vz-identifier")
STREAM = "manager.raw.zst"
HDI = "/usr/bin/hdiutil"
GIB = 2**30


def run(*args, key=None):
    return subprocess.run(
        args,
        input=None if key is None else key + b"\0",
        check=True,
        capture_output=True,
        timeout=180,
    ).stdout


def file(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and info.st_size > 0,
        "Expected a private regular file",
    )
    return info


def write(path, data):
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def digest(source, limit, dest=None):
    h = hashlib.sha256()
    count = 0
    while block := source.read(4 * 2**20):
        count += len(block)
        require(count <= limit, "Oversized recovery stream")
        h.update(block)
        if dest is not None:
            dest.write(block)
    require(count == limit, "Truncated recovery stream")
    return h.hexdigest()


def key_storage():
    private(deployment.BASE)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    private(ROOT)
    device = run("/bin/df", "-P", ROOT).splitlines()[-1].split()[0]
    info = plistlib.loads(run("/usr/sbin/diskutil", "info", "-plist", device))
    require(
        info.get("Internal") is True and info.get("FileVault") is True,
        "Keep the recovery key on the FileVault volume",
    )


def paths(stage):
    private(stage)
    require(
        stage.parent == ROOT and re.fullmatch(r"offline-[a-z0-9_]{8}", stage.name),
        "Expected the private recovery directory name",
    )
    file(stage / "archive-path")
    archive = Path((stage / "archive-path").read_text())
    require(
        archive.is_absolute() and archive.name == stage.name + ".sparsebundle",
        "Unexpected bundle path",
    )
    private(archive.parent)
    private(archive)
    require(
        plistlib.loads(run(HDI, "isencrypted", "-plist", archive)).get("encrypted")
        is True,
        "Encrypted bundle required",
    )
    require(file(stage / "recovery.key").st_size == 64, "Unexpected key size")
    return archive, (stage / "recovery.key").read_bytes()


@contextmanager
def mounted(stage, *, readonly):
    archive, key = paths(stage)
    view = stage / "view"
    private(view)
    require(not view.is_mount() and not any(view.iterdir()), "Recovery mount in use")
    mode = ["-readonly"] if readonly else []
    run(
        HDI,
        "attach",
        archive,
        "-nobrowse",
        "-noautoopen",
        "-owners",
        "on",
        "-mountpoint",
        view,
        "-stdinpass",
        *mode,
        key=key,
    )
    try:
        require(
            view.is_mount() and view.stat().st_uid == os.getuid(), "Unexpected mount"
        )
        yield view
    finally:
        run(HDI, "detach", view)


def offline(app, disk):
    require(
        app.machine() == "Stopped" and app.manager_disk() == disk,
        "Stop the original manager first",
    )
    for plist in (workspace.PLIST, workspace.CLINIC_PLIST):
        job = f"gui/{os.getuid()}/{plist.stem}"
        state = subprocess.run(
            ["/bin/launchctl", "print", job], capture_output=True, check=False
        )
        require(
            state.returncode == 113 and b"Could not find service" in state.stderr,
            "Check launch agent state before archiving",
        )
    state = subprocess.run(
        ["/usr/sbin/lsof", "-t", disk], capture_output=True, check=False
    )
    require(
        state.returncode == 1 and not state.stderr and not state.stdout,
        "The manager disk may still be open",
    )
    info = file(disk)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def compress(zstd, disk, view, size):
    with (view / STREAM).open("xb") as out, disk.open("rb") as source:
        with subprocess.Popen(
            [zstd, "-q", "-T3", "-1", "-c"], stdin=subprocess.PIPE, stdout=out
        ) as child:
            checksum = digest(source, size, child.stdin)
            child.stdin.close()
            require(child.wait() == 0, "Compression failed")
        out.flush()
        os.fsync(out.fileno())
    return checksum


def create(app, zstd):
    folder = app.ssh_config.parent
    private(folder)
    disk = app.manager_disk()
    private(disk.parent)
    state = offline(app, disk)
    size = state[2]
    reserve_path = app.desk / "storage-reserve-mib"
    reserve = int(reserve_path.read_text()) if reserve_path.exists() else 8192
    capacity = (size + GIB - 1) // GIB + 2
    require(
        reserve > 0 and shutil.disk_usage(disk).free > capacity * GIB + reserve * 2**20,
        "Insufficient space for the archive and reserve",
    )
    stage = Path(tempfile.mkdtemp(prefix="offline-", dir=ROOT))
    print("Recovery directory", stage.name, flush=True)
    archive = disk.parent / (stage.name + ".sparsebundle")
    require(not os.path.lexists(archive), "Choose a fresh archive path")
    key = secrets.token_urlsafe(48).encode()
    write(stage / "recovery.key", key)
    write(stage / "archive-path", str(archive).encode())
    (stage / "view").mkdir(mode=0o700)
    run(
        HDI,
        "create",
        "-type",
        "SPARSEBUNDLE",
        "-size",
        f"{capacity}g",
        "-fs",
        "APFS",
        "-volname",
        "Manager Recovery",
        "-encryption",
        "AES-256",
        "-stdinpass",
        archive,
        key=key,
    )
    with mounted(stage, readonly=False) as view:
        require(shutil.disk_usage(view).free > size, "Insufficient bundle capacity")
        files = {}
        for name in FILES:
            file(folder / name)
            raw = (folder / name).read_bytes()
            write(view / name, raw)
            files[name] = hashlib.sha256(raw).hexdigest()
        checksum = compress(zstd, disk, view, size)
        require(offline(app, disk) == state, "Manager disk changed during backup")
        for name in FILES:
            require(
                (folder / name).read_bytes() == (view / name).read_bytes(),
                "Manager state changed during backup",
            )
        receipt = json.dumps(
            {
                "profile": app.cfg.fingerprint(),
                "files": files,
                "disk_bytes": size,
                "disk_sha256": checksum,
                "archive_bytes": file(view / STREAM).st_size,
            }
        ).encode()
        write(view / "manifest.json", receipt)
        write(stage / "manifest.json", receipt)
    return stage


def check_files(view, receipt, profile, zstd):
    file(view / "manifest.json")
    require(
        (view / "manifest.json").read_bytes() == receipt, "Recovery receipt mismatch"
    )
    meta = json.loads(receipt)
    require(
        meta["profile"] == profile and set(meta["files"]) == set(FILES),
        "Unexpected deployment or incomplete manager metadata",
    )
    for name in FILES:
        size = file(view / name).st_size
        with (view / name).open("rb") as src:
            require(
                digest(src, size) == meta["files"][name], "Manager metadata changed"
            )
    stream = view / STREAM
    require(file(stream).st_size == meta["archive_bytes"], "Compressed size mismatch")
    with subprocess.Popen([zstd, "-q", "-dc", stream], stdout=subprocess.PIPE) as child:
        checksum = digest(child.stdout, meta["disk_bytes"])
        require(
            child.wait() == 0 and checksum == meta["disk_sha256"],
            "Disk verification failed",
        )
    return meta["disk_bytes"]


def verify(stage, profile, zstd):
    file(stage / "manifest.json")
    receipt = (stage / "manifest.json").read_bytes()
    with mounted(stage, readonly=True) as view:
        size = check_files(view, receipt, profile, zstd)
    print("PASS verified manager recovery stream and metadata.", size, "disk bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument(
        "--create", action="store_true", help="Requires a stopped manager"
    )
    options.add_argument(
        "--verify", metavar="DIRECTORY", help="Private recovery directory name"
    )
    args = parser.parse_args()
    os.umask(0o077)
    key_storage()
    zstd = "/opt/homebrew/bin/zstd"
    require(os.access(zstd, os.X_OK), "Install zstd before maintenance")
    app = workspace.Workspace(deployment.load())
    with (ROOT / "archive.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.create:
            stage = create(app, zstd)
        else:
            require(
                re.fullmatch(r"offline-[a-z0-9_]{8}", args.verify),
                "Use the directory name only",
            )
            stage = ROOT / args.verify
        verify(stage, app.cfg.fingerprint(), zstd)


if __name__ == "__main__":
    main()
