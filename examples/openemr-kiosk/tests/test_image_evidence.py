import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pilot import image_evidence as evidence


def encode(obj):
    return json.dumps(obj).encode()


class ProofTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(evidence, "BASE", temp))
        self.addCleanup(os.umask, os.umask(0o077))
        files = dict.fromkeys(evidence.FILES, b"{}")
        prep = {
            "image": "321",
            "source": "310",
            "helper": "322",
            "media": "offline",
            "boot_pin": "1" * 64,
        }
        files["prepared.json"] = files["started.json"] = encode(prep)
        digest = evidence.sha(files["prepared.json"])
        files["candidate.json"] = encode(
            {
                "prepared": digest,
                "image": "321",
                "sha256": "2" * 64,
                "efi": "3" * 64,
                "boot_pin": "1" * 64,
            }
        )
        self.candidate = evidence.sha(files["candidate.json"])
        files["proof/guest.json"] = encode(
            {
                "vm": "323",
                "source": "321",
                "baseline": "2" * 64,
                "efi": "3" * 64,
                "media": "offline",
            }
        )
        files["proof/inputs.json"] = encode({"candidate": self.candidate})
        files["prepare.log"] = f"Private prepared.json SHA256 {digest}".encode()
        files["check.log"] = b"Reviewed Debian update checked a -> b"
        files["apply.log"] = (
            f"Reviewed Debian update applied a -> b\nPrivate candidate.json SHA256 {self.candidate}".encode()
        )
        logs = []
        totals = {"inputs": {"version": "fixture"}, "fixable_by_role": {"other": 1}}
        finding = {"source": "test", "fixed": "2", "known_exploited": False}
        scanned = {"known_exploited": 0, "unmatched_sources": []}
        for label in evidence.BOOTS:
            files["proof/" + label + ".json"] = encode(
                {"efi": "3" * 64, "stopped": True, "kernel": label}
            )
            files["proof/" + label + "-scan.json"] = encode(
                totals
                | {
                    "scan": scanned | {"findings": [finding]},
                    "snapshot": {"kernel": label},
                }
            )
            logs.extend(
                [
                    "PASS signed GRUB payload in both EFI paths and installed module",
                    f"VM 323 {label} canvas clean state, Flutter first frame 150 ms, synthetic staff saved 200 ms, kiosk 400 MiB, service to probe 666 ms",
                    "PASS browser profile, grant, listeners and runtime files cleared",
                    "Stopped and retained 323",
                ]
            )
        logs.extend(
            [
                "Verified single-use GRUB fallback selection",
                "PASS new template and signed EFI paths through three boots. Retain offline for review.",
            ]
        )
        files["proof.log"] = "\n".join(logs).encode()
        self.proof = evidence.sha(
            evidence.manifest({k: files["proof/" + k] for k in evidence.PROOF})
        )
        files["review.json"] = encode(
            totals
            | scanned
            | {
                "candidate": self.candidate,
                "proof": self.proof,
                "review": [{"findings": [finding]}],
            }
        )
        self.files = files

    def test_readback_uses_a_separate_manifest_pin(self):
        folder, digest = evidence.save(self.files, self.candidate, self.proof)
        metrics = evidence.verify(folder, self.candidate, self.proof, digest)
        self.assertEqual([m["boot"] for m in metrics], list(evidence.BOOTS))
        self.assertEqual(metrics[2]["staff_ms"], 200)
        (folder / "check.log").write_text("changed")
        with self.assertRaisesRegex(ValueError, "inventory changed"):
            evidence.verify(folder, self.candidate, self.proof, digest)

    def test_incomplete_or_altered_records_refused(self):
        for name in [
            "started.json",
            "apply.log",
            "candidate.json",
            "proof/fallback-scan.json",
            "proof.log",
        ]:
            files = self.files | {name: b"incomplete"}
            with self.subTest(name=name), self.assertRaises(ValueError):
                evidence.save(files, self.candidate, self.proof)
        self.assertFalse(list(evidence.BASE.iterdir()))

    def test_incomplete_advisory_review_refused(self):
        review = json.loads(self.files["review.json"])
        review["review"] = []
        self.files["review.json"] = encode(review)
        with self.assertRaisesRegex(ValueError, "omitted findings"):
            evidence.save(self.files, self.candidate, self.proof)

    def test_no_out_of_scope_or_duplicate_members(self):
        for extra in ("proof/inputs.json", "../private", "secrets"):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as tar:
                for name, data in [*self.files.items(), (extra, b"x")]:
                    entry = tarfile.TarInfo(name)
                    entry.size = len(data)
                    entry.mode = 0o600
                    tar.addfile(entry, io.BytesIO(data))
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                evidence.unpack(stream.getvalue())
