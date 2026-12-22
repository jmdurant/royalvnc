"""Exercise the package review boundary without changing an installed package."""

import hashlib
import unittest
from unittest.mock import patch

from pilot import browser_update as update


def digest(data):
    return hashlib.sha256(data).hexdigest()


class BrowserReviewTests(unittest.TestCase):
    def test_package_manifest_accepts_only_complete_reviewed_sets(self):
        lines = [
            digest(name.encode()) + "  " + stage + "/" + name + ".deb\n"
            for stage in ("before", "after")
            for name in ("chromium", "chromium-common", "chromium-sandbox")
        ]
        good = "".join(lines).encode()
        self.assertEqual(len(update.inventory(good, digest(good))), 6)
        for data in (
            good.replace(b"before/", b"../"),
            good.replace(b"chromium.deb", b"unknown.deb"),
            good.replace(b"chromium-common", b"chromium"),
            good + lines[0].encode(),
            "".join(lines[1:]).encode(),
            good[1:],
        ):
            with self.assertRaises(ValueError):
                update.inventory(data, digest(data))
        with self.assertRaises(ValueError):
            update.inventory(good, digest(b"stale"))

    def test_only_reviewed_package_operations(self):
        rows = ["Inst " + name + " [old] (new)" for name in update.PACKAGES]
        update.plan("\n".join(rows))
        reviewed = [*rows, "Inst libbrotli1 [old] (new)"]
        update.plan("\n".join(reviewed), [*update.PACKAGES, "libbrotli1"])
        with self.assertRaises(ValueError):
            update.plan("\n".join(reviewed))
        with self.assertRaises(ValueError):
            update.plan("\n".join(rows), [*update.PACKAGES, "libbrotli1"])
        for changed in (
            rows[1:],
            rows + ["Remv app"],
            rows + ["Purg app"],
            rows + ["Inst dependency"],
            rows + rows,
        ):
            with self.assertRaises(ValueError):
                update.plan("\n".join(changed))

    def test_reject_partial_install_or_wrong_executable(self):
        version = "1.2.3-1"
        states = ["", *(["installed " + version] * 3), "Chromium 1.2.3 test"]
        with patch.object(update, "output", side_effect=states):
            update.confirm(version)
        for index, bad in enumerate(
            (
                "unfinished",
                "unpacked " + version,
                "installed 1",
                "installed 2",
                "Chromium 1.2.30 test",
            )
        ):
            with (
                self.subTest(index=index),
                patch.object(update, "output", side_effect=states[:index] + [bad]),
                self.assertRaises(ValueError),
            ):
                update.confirm(version)
