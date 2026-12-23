#!/usr/bin/env python3
"""Bundle only a verified provider, launcher scripts and offline probe for QEMU."""

import io
import json
import runpy
import sys
import tarfile
from contextlib import redirect_stdout
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "pilot"))
import cutover
import deployment


def package(folder, client=None, *, credentialing=False):
    manifest = folder / "oauth-client-profiles.json"
    if not manifest.is_file():
        raise ValueError("Missing provider scope manifest")
    cutover.verify_inventory(
        folder,
        " ".join(deployment.CREDENTIAL_SCOPES)
        if credentialing
        else "openid api:oemr api:port api:fhir user/Patient.read",
    )
    checker = runpy.run_path(str(BASE / "pilot/check-provider"))
    cfg = deployment.load(folder / "deployment.json")
    if client is not None:
        import os

        from clinic_provider import test_profile

        candidate = Path(os.environ["DOD_SEARCH_CANDIDATE"])
        cutover.verify_inventory(
            candidate, "openid api:oemr api:port api:fhir user/Patient.read"
        )
        mounted = test_profile(client, credentialing=credentialing)
        if mounted.settings() != cfg.settings() or any(
            (candidate / name).read_bytes() != (folder / name).read_bytes()
            for name in (
                "revision",
                "desktop_on_demand_provider_web.json",
                *([] if credentialing else ["oauth-client-profiles.json"]),
            )
        ):
            raise ValueError(
                "Expected the same provider source, scope and test registration"
            )
        cfg = mounted
    with redirect_stdout(sys.stderr):
        checker["verify"](folder, cfg)
    mount = json.loads((folder / "desktop_on_demand_provider_web.json").read_bytes())[
        "webBasePath"
    ]
    with tarfile.open(folder / "web.tgz", "r:gz") as archive:
        seen = set()
        for member in archive:
            if (
                not (member.isfile() or member.isdir())
                or member.name.startswith("/")
                or ".." in member.name.split("/")
                or member.name in seen
            ):
                raise ValueError("Expected distinct regular provider files")
            seen.add(member.name)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as out:
        for item in (
            "start",
            "endpoint.py",
            "browser-access",
            "launcher/desktop_request.py",
            "launcher/capture.py",
            "tests/pair_claim.py",
            "tests/offline_pair.py",
        ):
            source = BASE / item
            if not source.is_file() or source.is_symlink():
                raise ValueError("Expected a regular test input")
            out.add(source, arcname=source.name, recursive=False)
        out.add(folder / "web.tgz", arcname="web.tgz", recursive=False)
        info = tarfile.TarInfo("mount")
        info.size = len(mount)
        out.addfile(info, io.BytesIO(mount.encode("ascii")))


if __name__ == "__main__":
    if (
        len(sys.argv) == 4
        and sys.argv[1] in ("--clinic", "--credentialing")
        and not sys.stdout.isatty()
    ):
        package(
            Path(sys.argv[3]),
            sys.argv[2],
            credentialing=sys.argv[1] == "--credentialing",
        )
        sys.exit(0)
    if len(sys.argv) != 2 or sys.stdout.isatty():
        sys.exit("Usage: package_pair.py RELEASE | ...")
    package(Path(sys.argv[1]))
