"""Build sealed provider archives for the two disposable OpenEMR registrations."""

import argparse
import os
import runpy
import sys
from dataclasses import replace
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "pilot"))
import deployment

CLIENTS = ("workspace-test", "workspace-secondary")
SERVER = "https://clinic.invalid/openemr"


class ClinicProvider(deployment.Deployment):
    """A test-only mount. The ordinary installer must reject these archives."""

    __annotations__ = deployment.Deployment.__annotations__

    def origin(self, role, loopback=False):
        if role == "clinic" and not loopback:
            return SERVER
        return super().origin(role, loopback)


def test_profile(client):
    if client not in CLIENTS:
        raise ValueError("Unknown clinic client")
    cfg = deployment.load(BASE / "pilot/deployment.example.json")
    return replace(
        ClinicProvider(**vars(cfg)),
        zone="example.invalid",
        domain="example.invalid",
        https_port=443,
        assignment="https",
        provider_client=client,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    source = Path(os.environ["DOD_SEARCH_CANDIDATE"])
    import cutover

    cutover.verify_inventory(
        source, "openid api:oemr api:port api:fhir user/Patient.read"
    )
    rev = (source / "revision").read_text().strip()
    build = runpy.run_path(str(BASE / "pilot/build-provider"))["build"]
    args.destination.mkdir(mode=0o700)
    for client in CLIENTS:
        build(
            args.repo.resolve(strict=True),
            args.destination.resolve() / client,
            test_profile(client),
            search=True,
            revision=rev,
        )


if __name__ == "__main__":
    main()
