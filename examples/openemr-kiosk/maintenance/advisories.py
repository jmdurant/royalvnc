"""Debian 13 source-package triage. All inventory matching stays local."""

import json
import re
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

DEBIAN = "https://security-tracker.debian.org/tracker/data/json"
CISA = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"


def download(url, limit):
    with urllib.request.urlopen(url, timeout=90) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("Unexpected feed response")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Excessive feed size")
        return json.loads(data), response.headers.get("Last-Modified")


def feeds():
    tracker, modified = download(DEBIAN, 200_000_000)
    catalog, _ = download(CISA, 10_000_000)
    now = datetime.now(UTC)
    for stamp, days in [
        (parsedate_to_datetime(modified), 3),
        (datetime.fromisoformat(catalog["dateReleased"]), 14),
    ]:
        if not 0 <= (now - stamp).total_seconds() <= days * 86400:
            raise ValueError("Stale or future feed")
    kev = {v["cveID"] for v in catalog["vulnerabilities"]}
    if (
        not kev
        or len(kev) != catalog["count"]
        or not all(re.fullmatch(r"CVE-\d{4}-\d{4,}", v) for v in kev)
        or not all(tracker.get(p) for p in ["linux", "chromium", "openssl"])
    ):
        raise ValueError("Incomplete feed")
    return (
        tracker,
        kev,
        {"debian_updated": modified, "kev_version": catalog["catalogVersion"]},
    )


def scan(snapshot, tracker, kev, compare=None):
    if compare is None:
        import apt_pkg

        apt_pkg.init_system()
        compare = apt_pkg.version_compare
    findings = []
    unmatched = set()
    for package, version in snapshot["sources"]:
        if package not in tracker:
            unmatched.add(package)
            continue
        for cve, record in tracker[package].items():
            info = record["releases"].get("trixie")
            if not info:
                continue
            status = info["status"]
            fixed = info.get("fixed_version")
            if status == "resolved":
                if not fixed:
                    raise ValueError("Missing fixed version")
                if fixed == "0" or compare(version, fixed) >= 0:
                    continue
            elif status not in ("open", "undetermined"):
                raise ValueError("Unexpected Debian advisory state")
            findings.append(
                {
                    "source": package,
                    "installed": version,
                    "id": cve,
                    "fixed": fixed,
                    "urgency": info["urgency"],
                    "known_exploited": cve in kev,
                }
            )
    findings.sort(
        key=lambda f: (not f["known_exploited"], not f["fixed"], f["source"], f["id"])
    )
    return {
        "findings": findings,
        "unmatched_sources": sorted(unmatched),
        "known_exploited": sum(f["known_exploited"] for f in findings),
        "fixable": sum(bool(f["fixed"]) for f in findings),
    }


PROJECTS = (
    "netbirdio/netbird",
    "selkies-project/selkies",
    "jitsi/jitsi-meet",
    "jitsi/lib-jitsi-meet",
    "openemr/openemr",
)


def upstream(since):
    """Recent public notices for human review. No package applicability claim."""
    notices = {}
    for project in PROJECTS:
        url = f"https://api.github.com/repos/{project}/security-advisories?per_page=100&sort=updated&direction=desc"
        # A busy project can publish more than one page between checks.
        for _ in range(15):
            with urllib.request.urlopen(url, timeout=30) as response:
                if response.status != 200 or response.geturl() != url:
                    raise ValueError("Unexpected advisory response")
                body = response.read(20_000_001)
                if len(body) > 20_000_000:
                    raise ValueError("Oversized response")
                rows = json.loads(body)
                links = response.headers.get("Link", "")
            if not isinstance(rows, list):
                raise TypeError("Unexpected notice list")
            for row in rows:
                if datetime.fromisoformat(row["updated_at"]).timestamp() < since:
                    break
                advisory = row["ghsa_id"]
                if not re.fullmatch(
                    r"GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}", advisory
                ):
                    raise ValueError("Invalid advisory ID")
                notices[advisory] = {
                    "project": project,
                    "url": f"https://github.com/{project}/security/advisories/{advisory}",
                    "cve": row.get("cve_id"),
                    "severity": row["severity"],
                    "updated": row["updated_at"],
                    "state": row["state"],
                }
            else:
                if 'rel="next"' in links:
                    match = re.search(
                        r'<(https://api\.github\.com/repositories/\d+/security-advisories\?[^>]+)>; rel="next"',
                        links,
                    )
                    if not match:
                        raise ValueError("Unknown advisory pagination")
                    url = match[1]
                    continue
            break
        else:
            raise ValueError("Incomplete advisory history")
    return notices
