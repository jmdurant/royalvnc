"""Keep a checked, private copy of an uninterrupted template rehearsal on the Mac."""

import argparse
import hashlib
import io
import json
import os
import re
import shlex
import tarfile
import tempfile
from pathlib import Path

from pilot import controller_move as move
from pilot import deployment, workspace
from pilot.controller_move import private, require
from pilot.manager_archive import file, write

BASE = deployment.BASE / "image-reviews"
BOOTS = ("patched", "fallback", "restored")
PROOF = (
    "inputs.json",
    *(b + ".json" for b in BOOTS),
    *(b + "-scan.json" for b in BOOTS),
    "guest.json",
)
FILES = (
    "prepared.json",
    "started.json",
    "candidate.json",
    "review.json",
    "prepare.log",
    "check.log",
    "apply.log",
    "proof.log",
    *("proof/" + f for f in PROOF),
)
PIN = r"[a-f0-9]{64}"
LIMIT = 8_000_000


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest(records):
    return "".join(
        sha(raw) + "  " + name + "\n" for name, raw in records.items()
    ).encode()


def unpack(raw):
    records = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as stream:
        for entry in stream:
            require(
                entry.isfile()
                and entry.name in FILES
                and entry.name not in records
                and entry.uid == 0
                and not entry.mode & 0o077
                and 0 < entry.size < LIMIT,
                "Unexpected file in manager evidence",
            )
            records[entry.name] = stream.extractfile(entry).read()
    require(set(records) == set(FILES), "Incomplete manager evidence")
    return {k: records[k] for k in FILES}


def validate(records, candidate_pin, proof_pin):
    require(sha(records["candidate.json"]) == candidate_pin, "Different candidate")
    proof = {k: records["proof/" + k] for k in PROOF}
    require(sha(manifest(proof)) == proof_pin, "Different proof")
    candidate = json.loads(records["candidate.json"])
    review = json.loads(records["review.json"])
    prepared = json.loads(records["prepared.json"])
    guest = json.loads(proof["guest.json"])
    require(
        records["started.json"] == records["prepared.json"]
        and sha(records["prepared.json"]) == candidate["prepared"]
        and review["candidate"]
        == json.loads(proof["inputs.json"])["candidate"]
        == candidate_pin
        and review["proof"] == proof_pin
        and guest["source"] == candidate["image"] == prepared["image"]
        and guest["baseline"] == candidate["sha256"]
        and guest["efi"] == candidate["efi"]
        and guest["media"] == prepared["media"]
        and candidate["boot_pin"] == prepared["boot_pin"],
        "Inconsistent image receipts",
    )
    vm = guest["vm"]
    require(
        re.fullmatch(r"[1-9][0-9]{2,8}", vm)
        and len({vm, guest["source"], prepared["source"], prepared["helper"]}) == 4,
        "Unexpected test VM",
    )
    require(
        ("Private prepared.json SHA256 " + candidate["prepared"]).encode()
        in records["prepare.log"]
        and b"Reviewed Debian update checked " in records["check.log"]
        and b"Reviewed Debian update applied " in records["apply.log"]
        and ("Private candidate.json SHA256 " + candidate_pin).encode()
        in records["apply.log"],
        "Incomplete installation or menu recovery used",
    )
    lines = records["proof.log"].decode().splitlines()
    require(
        lines
        and lines[-1]
        == "PASS new template and signed EFI paths through three boots. Retain offline for review."
        and lines.count(
            "PASS browser profile, grant, listeners and runtime files cleared"
        )
        == 3
        and lines.count(
            "PASS signed GRUB payload in both EFI paths and installed module"
        )
        == 3
        and lines.count("Verified single-use GRUB fallback selection") == 1
        and lines.count("Stopped and retained " + vm) == 3,
        "Incomplete three-boot test",
    )
    metrics = []
    final = json.loads(proof["restored-scan.json"])
    require(
        review["inputs"] == final["inputs"]
        and review["fixable_by_role"] == final["fixable_by_role"]
        and review["known_exploited"] == final["scan"]["known_exploited"]
        and review["unmatched_sources"] == final["scan"]["unmatched_sources"],
        "Review and scan disagree",
    )
    findings = [
        f
        for f in final["scan"]["findings"]
        if f["known_exploited"] or (f["fixed"] and f["source"] != "linux")
    ]
    recorded = [f for row in review["review"] for f in row["findings"]]
    require(
        sorted(json.dumps(v, sort_keys=True) for v in findings)
        == sorted(json.dumps(v, sort_keys=True) for v in recorded),
        "Review omitted findings",
    )
    for label in BOOTS:
        boot = json.loads(proof[label + ".json"])
        scan = json.loads(proof[label + "-scan.json"])
        require(
            boot["stopped"] is True
            and boot["efi"] == guest["efi"]
            and boot["kernel"] == scan["snapshot"]["kernel"]
            and scan["inputs"] == final["inputs"]
            and scan["scan"] == final["scan"],
            "Incomplete boot record",
        )
        pattern = rf"VM {vm} {label} (canvas|skwasm) clean state, Flutter first frame (\d+) ms, synthetic staff saved (\d+) ms, kiosk (\d+) MiB, service to probe (\d+) ms"
        matches = [m.groups() for line in lines if (m := re.fullmatch(pattern, line))]
        require(len(matches) == 1, "Missing or duplicate provider observation")
        renderer, frame, staff, kiosk, elapsed = matches[0]
        metrics.append(
            {
                "boot": label,
                "renderer": renderer,
                "frame_ms": int(frame),
                "staff_ms": int(staff),
                "kiosk_mib": int(kiosk),
                "service_ms": int(elapsed),
            }
        )
    return metrics


def verify(folder, candidate, proof, expected):
    private(folder)
    private(folder / "proof")
    require(
        {str(p.relative_to(folder)) for p in folder.rglob("*")}
        == set(FILES) | {"proof", "SHA256SUMS"},
        "Unexpected local file set",
    )
    for name in (*FILES, "SHA256SUMS"):
        require(file(folder / name).st_size < LIMIT, "Oversized record")
    records = {k: (folder / k).read_bytes() for k in FILES}
    sums = (folder / "SHA256SUMS").read_bytes()
    require(
        sha(sums) == expected and sums == manifest(records), "Local inventory changed"
    )
    return validate(records, candidate, proof)


def save(records, candidate, proof):
    require(tuple(records) == FILES, "Unexpected manager file set")
    validate(records, candidate, proof)
    sums = manifest(records)
    folder = Path(tempfile.mkdtemp(prefix="evidence-", dir=BASE))
    (folder / "proof").mkdir(mode=0o700)
    for name, raw in records.items():
        write(folder / name, raw)
    write(folder / "SHA256SUMS", sums)
    return folder, sha(sums)


def fetch(runner):
    require(
        re.fullmatch(r"/root/dod-[a-z0-9-]+\.[A-Za-z0-9_]{8}", runner),
        "Use the private runner path",
    )
    site = deployment.load()
    app = workspace.Workspace(site)
    # Bound the transfer before tar reads a remote file. Pass fixed names only.
    script = """set -euo pipefail
test ! -L "$1"
cd "$1"
shift
test "$(stat -c %u:%a .)" = 0:700
test "$(stat -c %u:%a proof)" = 0:700
for f in "$@"; do
    test -f "$f" && test ! -L "$f" || exit 1
    test "$(stat -c %u:%a:%h "$f")" = 0:600:1
    test "$(stat -c %s "$f")" -lt 8000000
done
tar --no-recursion -cf - -- "$@"
"""
    return unpack(
        move.remote(
            (app.manager_ssh(), site.node),
            shlex.join(
                ["sudo", "-n", "bash", "-c", script, "evidence", runner, *FILES]
            ),
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate")
    parser.add_argument("proof")
    opts = parser.add_mutually_exclusive_group(required=True)
    opts.add_argument("--collect", metavar="RUNNER")
    opts.add_argument("--verify", nargs=2, metavar=("DIRECTORY", "MANIFEST_PIN"))
    args = parser.parse_args()
    os.umask(0o077)
    private(deployment.BASE)
    BASE.mkdir(mode=0o700, exist_ok=True)
    private(BASE)
    require(
        all(re.fullmatch(PIN, p) for p in (args.candidate, args.proof)),
        "Expected reviewed SHA-256 digests",
    )
    if args.collect:
        folder, pin = save(fetch(args.collect), args.candidate, args.proof)
    else:
        name, pin = args.verify
        require(
            re.fullmatch(r"evidence-[a-z0-9_]{8}", name) and re.fullmatch(PIN, pin),
            "Expected folder name and digest",
        )
        folder = BASE / name
    metrics = verify(folder, args.candidate, args.proof, pin)
    print("Verified local records", folder.name, "manifest SHA256", pin)
    print(json.dumps(metrics))


if __name__ == "__main__":
    main()
