"""Stream an idle NetBird pilot snapshot inside the isolated, read-only reader."""

# The reader has no network or writable volume. Take overlapping SQLite read
# transactions briefly, then write the tar stream only after closing them.
import io
import os
import re
import sqlite3
import stat
import sys
import tarfile
from contextlib import ExitStack, closing
from pathlib import Path


def inventory(root):
    files = {}
    for path in sorted(root.iterdir()):
        info = path.lstat()
        if not (
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 0, 0o644)
            and 0 < info.st_size < 192 * 1024**2
            and re.fullmatch(
                r"(?:(?:access_logs|events|idp|store|geonames_[0-9]+)\.db|GeoLite2-City_[0-9]+\.mmdb)",
                path.name,
            )
        ):
            raise ValueError()
        files[path.name] = (info.st_ino, info.st_size, info.st_mtime_ns)
    if (
        not {"idp.db", "store.db", "events.db", "access_logs.db"} <= set(files)
        or sum(f[1] for f in files.values()) > 192 * 1024**2
        or sum(f[1] for n, f in files.items() if n.endswith(".db")) > 24 * 1024**2
    ):
        raise ValueError()
    return files


def export(root, out):
    files = inventory(root)
    dbs = {}
    with ExitStack() as stack:
        for name in files:
            if not name.endswith(".db"):
                continue
            uri = (root / name).as_uri() + "?mode=ro"
            db = stack.enter_context(
                closing(sqlite3.connect(uri, uri=True, timeout=0.25))
            )
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                raise ValueError()
            db.execute("BEGIN")
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            dbs[name] = db
        snapshots = {name: db.serialize() for name, db in dbs.items()}
        if inventory(root) != files:
            raise ValueError()
    with tarfile.open(fileobj=out, mode="w|") as archive:
        for name, (_, size, mtime) in files.items():
            data = (
                io.BytesIO(snapshots[name]) if name in dbs else (root / name).open("rb")
            )
            with data:
                if name in dbs and len(snapshots[name]) != size:
                    raise ValueError()
                item = tarfile.TarInfo("./" + name)
                item.size, item.mtime = size, mtime // 10**9
                archive.addfile(item, data)
                if name not in dbs:
                    info = os.fstat(data.fileno())
                    if (info.st_ino, info.st_size, info.st_mtime_ns) != files[name]:
                        raise ValueError()
    if any(
        not n.endswith(".db") and inventory(root).get(n) != v for n, v in files.items()
    ):
        raise ValueError()


if __name__ == "__main__":
    export(Path("/data"), sys.stdout.buffer)
