"""Trace candidate scan results to installed binaries using signed Debian indexes."""

import argparse
import json
import re
from pathlib import Path

import debian_image as builder
from debian_image import kernel, require, rollback


def owners(row):
    name = row["Package"]
    declared = row["Source"] or name
    match = re.fullmatch(r"([a-z0-9+.-]+)(?: \(([0-9][a-zA-Z0-9.:+~-]*)\))?", declared)
    require(match, "Invalid source declaration")
    yield match[1], match[2] or row["Version"], "source"
    if row["Built-Using"]:
        for entry in row["Built-Using"].split(","):
            part = re.fullmatch(r"([a-z0-9+.-]+) \(= ([^() ]+)\)", entry.strip())
            require(part, "Invalid Built-Using declaration")
            yield part[1], part[2], "built-using"


def trace(scan, rows, compare):
    snapshot, matches = scan["snapshot"], scan["scan"]
    packages = snapshot["packages"]
    by_name = {k.removesuffix(":arm64"): k for k in packages}
    require(len(packages) == len(by_name), "Ambiguous guest package")
    installed = {}
    newest = {}
    for row in rows:
        name = row["Package"]
        if name not in by_name or row["Architecture"] not in {"arm64", "all"}:
            continue
        binary = by_name[name]
        version = row["Version"]
        if ":" in binary and row["Architecture"] != "arm64":
            continue
        if binary not in newest or compare(version, newest[binary]) > 0:
            newest[binary] = version
        if packages[binary] != version:
            continue
        require(
            binary not in installed or installed[binary] == row,
            "Conflicting package metadata",
        )
        installed[binary] = row
    index = {}
    for name, row in installed.items():
        for source, rev, relation in owners(row):
            index.setdefault((source, rev), []).append(
                {
                    "binary": name,
                    "version": row["Version"],
                    "via": relation,
                    "newer_available": compare(newest[name], row["Version"]) > 0,
                }
            )
    findings = matches["findings"]
    require(
        all(type(r["known_exploited"]) is bool for r in findings)
        and matches["known_exploited"] == sum(r["known_exploited"] for r in findings)
        and matches["fixable"] == sum(bool(r["fixed"]) for r in findings),
        "Inconsistent advisory totals",
    )
    grouped = {}
    for item in findings:
        if not item["known_exploited"] and (
            not item["fixed"] or item["source"] == "linux"
        ):
            continue
        pair = (item["source"], item["installed"])
        require(list(pair) in snapshot["sources"], "Advisory outside guest inventory")
        grouped.setdefault(pair, []).append(item)
    return {
        "missing_index_entries": sorted(packages.keys() - installed.keys()),
        "unmatched_sources": matches["unmatched_sources"],
        "fixable_by_role": scan["fixable_by_role"],
        "known_exploited": matches["known_exploited"],
        "review": [
            {
                "source": src,
                "version": rev,
                "findings": items,
                "owners": sorted(index.get((src, rev), []), key=lambda x: x["binary"]),
            }
            for (src, rev), items in sorted(grouped.items())
        ],
    }


def evidence(folder, proof_pin, candidate_pin, debian):
    candidate = builder.read_receipt("candidate.json", candidate_pin)
    prepared = builder.read_receipt("prepared.json", candidate["prepared"])
    records = rollback.read_records(
        folder, proof_pin, builder.EVIDENCE + ("guest.json",), max_bytes=8_000_000
    )
    inputs, *results, guest = records
    require(
        inputs.pop("candidate") == candidate_pin
        and guest["source"] == candidate["image"] == prepared["image"]
        and guest["media"] == prepared["media"]
        and guest["baseline"] == candidate["sha256"]
        and guest["efi"] == candidate["efi"]
        and all(x["efi"] == candidate["efi"] for x in results[:3]),
        "Unexpected image or EFI record",
    )
    original, before, after, plan = rollback.read_records(
        debian, inputs["debian_report"], builder.debian.FALLBACK_FILES
    )
    require(
        all(prepared[k] == original[k] for k in ("source", "media", "baseline"))
        and candidate["boot_pin"] == prepared["boot_pin"]
        and plan["provider"] == inputs["provider"]
        and plan["report"] == inputs["kernel_report"]
        and re.fullmatch(rollback.HEX, plan["stable"])
        and kernel.digest(debian / "plan.json") == inputs["plan"],
        "Different update plan or source",
    )
    builder.verify_boots([inputs, *results], before, after)
    return results[-1], plan["stable"]


def main():
    import apt_pkg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("debian", type=Path)
    parser.add_argument("candidate_pin")
    parser.add_argument("proof_pin")
    args = parser.parse_args()
    scan, stable = evidence(
        Path.cwd() / "proof", args.proof_pin, args.candidate_pin, args.debian
    )
    packages = {p.removesuffix(":arm64") for p in scan["snapshot"]["packages"]}
    rows = kernel.signed_index(
        stable_digest=stable, packages=packages
    ) + kernel.signed_index(packages=packages)
    report = trace(scan, rows, apt_pkg.version_compare)
    print(
        json.dumps(
            {
                "candidate": args.candidate_pin,
                "proof": args.proof_pin,
                "inputs": scan["inputs"],
                **report,
            },
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
