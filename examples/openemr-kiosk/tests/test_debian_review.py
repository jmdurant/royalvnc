"""Source provenance is review evidence, never a release override."""

import unittest
from pathlib import Path
from unittest.mock import patch

import debian_review as review


def binary(**changes):
    return {
        "Package": "demo",
        "Source": "source (1)",
        "Architecture": "arm64",
        "Version": "1+b3",
        "Built-Using": "compiler (= 2), another (= 3)",
        **changes,
    }


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.known = {
            "source": "source",
            "installed": "1",
            "known_exploited": True,
            "fixed": None,
        }
        self.fixed = {
            "source": "compiler",
            "installed": "2",
            "known_exploited": False,
            "fixed": "4",
        }
        self.kernel = {
            "source": "linux",
            "installed": "3",
            "known_exploited": False,
            "fixed": "5",
        }
        self.scan = {
            "snapshot": {
                "packages": {"demo:arm64": "1+b3", "external": "5"},
                "sources": [["source", "1"], ["compiler", "2"], ["linux", "3"]],
            },
            "fixable_by_role": {"other": 1, "fallback": 1, "running": 0},
            "scan": {
                "known_exploited": 1,
                "fixable": 2,
                "unmatched_sources": ["external"],
                "findings": [self.known, self.fixed, self.kernel],
            },
        }

    def trace(self, *rows):
        return review.trace(self.scan, rows, lambda a, b: (a > b) - (a < b))

    def test_build_reference_and_direct_owner_are_distinct(self):
        result = self.trace(binary(), binary(Version="2"))
        self.assertEqual(result["missing_index_entries"], ["external"])
        compiler, source = result["review"]
        self.assertEqual(compiler["findings"], [self.fixed])
        self.assertEqual(
            compiler["owners"],
            [
                {
                    "binary": "demo:arm64",
                    "version": "1+b3",
                    "via": "built-using",
                    "newer_available": True,
                }
            ],
        )
        self.assertEqual(source["findings"], [self.known])
        self.assertEqual(source["owners"][0]["via"], "source")
        self.assertEqual(len(self.scan["scan"]["findings"]), 3)

    def test_other_architecture_or_version_never_resolves_a_match(self):
        result = self.trace(
            binary(Architecture="all"),
            binary(Architecture="amd64"),
            binary(Version="2"),
        )
        self.assertEqual(result["missing_index_entries"], ["demo:arm64", "external"])
        self.assertTrue(all(not row["owners"] for row in result["review"]))

    def test_no_silent_conflict_or_undercount(self):
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.trace(binary(), binary(Source="wrong"))
        with self.assertRaisesRegex(ValueError, "Invalid Built-Using"):
            self.trace(binary(**{"Built-Using": "compiler (>= 2)"}))
        self.known["known_exploited"] = False
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            self.trace(binary())

    def test_reject_different_efi_before_review(self):
        candidate = {
            "image": "301",
            "sha256": "disk",
            "efi": "efi",
            "prepared": "receipt",
        }
        prepared = {"image": "301", "media": "iso"}
        records = [
            {"candidate": "pin"},
            {"efi": "old"},
            {},
            {"source": "301", "baseline": "disk", "media": "iso", "efi": "efi"},
        ]
        with (
            patch.object(
                review.builder, "read_receipt", side_effect=[candidate, prepared]
            ),
            patch.object(review.rollback, "read_records", return_value=records),
            self.assertRaisesRegex(ValueError, "EFI"),
        ):
            review.evidence(Path("/proof"), "proof", "pin", Path("/plan"))
