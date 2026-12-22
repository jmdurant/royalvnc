"""Exercise the actual cold-copy commands using two disposable volumes on the staged VM."""

import fcntl
import io
import os
import secrets
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pilot import controller_move as move


def fixture(folder):
    data = io.BytesIO()
    with tarfile.open(mode="w", fileobj=data) as archive:
        for name in (
            "idp.db",
            "events.db",
            "store.db",
            "access_logs.db",
            "geonames_20260101.db",
        ):
            path = folder / name
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE fixture(name TEXT)")
                db.execute("INSERT INTO fixture VALUES (?)", (name,))
                if name == "store.db":
                    db.execute(
                        "CREATE TABLE sample AS SELECT zeroblob(1048576) AS payload"
                    )
            archive.add(path, name)
        path = folder / "GeoLite2-City_20260101.mmdb"
        path.write_bytes(b"opaque-file-for-copy-test")
        archive.add(path, path.name)
    return data.getvalue()


def test_copy(dest, folder):
    raw_remote = move.remote
    identifier = secrets.token_hex(8)
    label = "dod-copy-" + identifier
    src, dst = (move.volume_name(label + "-" + role) for role in ("source", "dest"))
    root = '"$HOME/.' + label + '"'
    raw_remote(dest, "mkdir -m700 " + root)

    # The same pinned connection and transfer code run with private scratch
    # directories on both sides. Never create a live .dod-move/database.tar.
    def scoped(ssh, script, **options):
        move.require(ssh == dest and move.DATA not in script)
        return raw_remote(ssh, "export HOME=" + root + "\n" + script, **options)

    try:
        for name in (src, dst):
            raw_remote(
                dest,
                f"""
! docker volume inspect {name} >/dev/null 2>&1 || exit 1
docker volume create --label dod.copy={identifier} {name} >/dev/null
test "$(docker volume inspect -f '{{{{index .Labels "dod.copy"}}}}' {name})" = {identifier}
""",
            )
        with patch.object(move, "BASE", folder), patch.object(move, "remote", scoped):
            scoped(
                dest,
                f"""docker run --rm --pull=never --network=none --read-only -i --mount type=volume,src={src},dst=/data,volume-nocopy --entrypoint tar {move.copy_image()} -xf - -C /data""",
                data=fixture(folder),
            )
            archive = move.export_database(dest, src)
            hashes = move.check_backup(archive)
            move.require(len(hashes) == 6)
            move.transfer(archive, "database.tar", dest)
            move.restore_database(dest, dst, hashes)
            try:
                move.restore_database(dest, dst, hashes)
            except ValueError as err:
                if not str(err).endswith("step=restore"):
                    raise
            else:
                raise ValueError(
                    "Second restore should have refused an occupied volume"
                )
            move.require(move.check_backup(move.export_database(dest, dst)) == hashes)
    finally:
        raw_remote(
            dest,
            f"""
for name in {src} {dst}; do
    if docker volume inspect "$name" >/dev/null 2>&1; then
        test "$(docker volume inspect -f '{{{{index .Labels "dod.copy"}}}}' "$name")" = {identifier}
        docker volume rm "$name" >/dev/null
    fi
done
cd {root}
if test -d .dod-move; then
    rm -f .dod-move/database.tar .dod-move/database.tar.new
    rmdir .dod-move
fi
cd "$HOME"
rmdir {root}
""",
        )
    print(
        "PASS six synthetic files restored and compared, second restore refused, scratch volumes removed"
    )


def main():
    os.umask(0o077)
    _, target = move.pair()
    with (
        (move.BASE / "migration.lock").open("a") as lock,
        tempfile.TemporaryDirectory() as d,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        move.require(
            not os.path.lexists(move.BINDING)
            and not os.path.lexists(move.BASE / "database.tar")
        )
        dest = move.workspace.Workspace(target).controller_ssh()
        move.remote(
            dest,
            """test "$(docker inspect -f '{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}' dod-netbird-pilot-management-1)" = 'created no'""",
        )
        test_copy(dest, Path(d))


if __name__ == "__main__":
    main()
