"""Private workspace certificate renewal, with generated test keys only."""

import hashlib
import ipaddress
import os
import tempfile
import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from pilot import application_vm, enrollment, manager, roster
from pilot import peer_tls as tls


class PeerTLSTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = datetime.now(UTC)
        self.ip = "100.88.10.2"
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.leaf_key = ec.generate_private_key(ec.SECP256R1())
        self.ca = self.certificate(True)
        self.leaf = self.certificate(False)

    def certificate(self, ca):
        issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test issuer")])
        key = self.key if ca else self.leaf_key
        builder = (
            x509.CertificateBuilder()
            .issuer_name(issuer)
            .subject_name(
                issuer
                if ca
                else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test guest")])
            )
            .not_valid_before(self.now - timedelta(minutes=5))
            .not_valid_after(self.now + timedelta(days=7 if ca else 6))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .add_extension(x509.BasicConstraints(ca, 0 if ca else None), True)
            .add_extension(
                x509.KeyUsage(not ca, False, False, False, False, ca, ca, False, False),
                True,
            )
        )
        if not ca:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [x509.IPAddress(ipaddress.ip_address(self.ip))]
                ),
                False,
            ).add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False
            )
        return builder.sign(self.key, hashes.SHA256())

    def test_issue_application_leaf(self):
        root = tls.issue(self.ca, self.key, self.now, 365)
        public = self.leaf_key.public_key().public_bytes(
            tls.PEM, tls.serialization.PublicFormat.SubjectPublicKeyInfo
        )
        pem = application_vm.issue(root, self.key, public, self.ip, self.now)
        leaf = tls.cert(pem)
        tls.validate(root, leaf, self.ip, self.now)
        self.assertEqual(leaf.public_key(), self.leaf_key.public_key())
        self.assertNotIn(b"PRIVATE KEY", pem)
        for ca, signer, body, address in [
            (self.ca, self.key, public, self.ip),
            (root, self.leaf_key, public, self.ip),
            (root, self.key, public + b"extra", self.ip),
            (root, self.key, public, "192.0.2.1"),
            (
                root,
                self.key,
                self.key.public_key().public_bytes(
                    tls.PEM, tls.serialization.PublicFormat.SubjectPublicKeyInfo
                ),
                self.ip,
            ),
        ]:
            with self.assertRaises(ValueError):
                application_vm.issue(ca, signer, body, address, self.now)

    def test_application_health_requires_verified_boot_and_current_certificate(self):
        folder = self.path / "987"
        folder.mkdir(mode=0o700)
        clone = {"uuid": "expected", "vmid": 987, "config": "pin"}
        member = Mock(application="Demo", vmid=987)
        member.fingerprint.return_value = "profile"
        desk = SimpleNamespace(peer=self.ip, uuid=clone["uuid"], vmid=clone["vmid"])
        ca = self.ca.public_bytes(tls.PEM)
        addr = "100.66.0.4"
        state = {"ca": application_vm.sha(ca), "manager": addr, "asset": "key"}
        receipt = {
            "state": state,
            "sources": "f" * 64,
            "leaf": self.leaf.public_bytes(tls.PEM).decode(),
        }
        roster.save(folder / "clone.json", clone)
        proof = {
            "member": "profile",
            "installation": enrollment.digest(receipt),
            "clone": clone,
        }
        marker = folder / "verified-boot.json"
        self.enterContext(patch.object(tls, "read", return_value=ca))
        address = self.enterContext(patch.object(tls, "address", return_value=addr))
        self.enterContext(patch.object(manager, "asset", return_value="key"))

        def valid(days=0):
            return manager.application_certificate(
                member, desk, root=self.path, now=self.now + timedelta(days=days)
            )

        self.assertFalse(valid())
        manager.record_application_boot(folder, member, desk, clone, receipt)
        manager.record_application_boot(folder, member, desk, clone, receipt)
        self.assertEqual(roster.private(marker), proof)
        with self.assertRaises(ValueError):
            manager.record_application_boot(
                folder, member, desk, clone, {**receipt, "sources": "a" * 64}
            )
        with self.assertRaises(ValueError):
            manager.record_application_boot(
                folder, member, desk, {**clone, "vmid": 123}, receipt
            )
        marker.unlink()
        self.assertFalse(valid())
        roster.save(marker, proof)
        self.assertTrue(valid())
        self.assertFalse(valid(4))
        self.assertFalse(valid(-1))
        with patch.object(desk, "peer", "100.99.1.1"):
            self.assertFalse(valid())
        with patch.object(desk, "uuid", "different"):
            self.assertFalse(valid())
        address.return_value = "100.66.0.5"
        self.assertFalse(valid())
        address.return_value = addr
        marker.chmod(0o644)
        self.assertFalse(valid())
        for row in ({"member": "other"}, {"installation": "invalid"}, {"clone": {}}):
            marker.unlink()
            roster.save(marker, {**proof, **row})
            self.assertFalse(valid())
        marker.unlink()
        marker.symlink_to(folder / "application.json")
        self.assertFalse(valid())

    def test_overlap_and_identity(self):
        new = tls.issue(self.ca, self.key, self.now, 730)
        leaf = tls.issue(self.leaf, self.key, self.now, 90)
        for ca in (new, self.ca):
            for candidate in (leaf, self.leaf):
                tls.validate(ca, candidate, self.ip, self.now)
        tls.validate(new, leaf, self.ip, self.now + timedelta(days=80))
        self.assertEqual(leaf.public_key(), self.leaf.public_key())
        self.assertEqual(list(leaf.extensions), list(self.leaf.extensions))
        self.assertNotEqual(leaf.serial_number, self.leaf.serial_number)
        for addr in ("100.88.10.3", "198.51.100.1"):
            with self.assertRaises(ValueError):
                tls.validate(new, leaf, addr, self.now)
        with self.assertRaises(ValueError):
            tls.validate(new, leaf, self.ip, self.now + timedelta(days=91))
        with self.assertRaises(ValueError):
            tls.cert(self.leaf.public_bytes(tls.PEM) * 2)

    def test_recent_login_and_foreign_hold_are_preserved(self):
        marker = self.path / "hold"
        runtime = self.path / "runtime"
        runtime.mkdir()
        with (
            self.assertRaisesRegex(ValueError, "Recent sign-in"),
            tls.hold(marker, runtime, "renew"),
        ):
            self.fail("Recent login should block maintenance")
        self.assertFalse(marker.exists())
        os.utime(runtime, (1, 1))
        with tls.hold(marker, runtime, "renew"):
            self.assertEqual(marker.read_text(), "renew")
            marker.write_text("other")
        self.assertEqual(marker.read_text(), "other")
        with self.assertRaises(FileExistsError), tls.hold(marker, runtime, "renew"):
            self.fail("Another maintenance operation is active")

    def test_busy_guest_never_restarts(self):
        marker = self.path / "maintenance"
        idle = SimpleNamespace(
            launch_lock=nullcontext,
            STATE=self.path,
            MAINTENANCE=marker,
            idle=Mock(return_value=False),
        )
        with (
            patch.object(Path, "read_text", return_value="/session-24.scope"),
            self.assertRaisesRegex(ValueError, "in use"),
            tls.guest_hold(idle, "renew"),
        ):
            self.fail("Active workstation")
        idle.idle.assert_called_once_with(exclude="24")
        self.assertFalse(marker.exists())

    def test_failed_live_check_reinstates_previous_files(self):
        original = {self.path / "server.crt": b"old", self.path / "ca.crt": b"root"}
        for path, value in original.items():
            path.write_bytes(value)
        new = dict.fromkeys(original, b"candidate")
        with (
            patch.object(tls, "read", side_effect=lambda p: p.read_bytes()),
            patch.object(tls, "restart") as restart,
        ):

            def failed():
                self.assertEqual({p: p.read_bytes() for p in new}, new)
                raise RuntimeError("wrong live certificate")

            with self.assertRaises(RuntimeError):
                tls.install(new, original, "service", failed)
            self.assertEqual(restart.call_count, 2)
            self.assertEqual({p: p.read_bytes() for p in original}, original)
            (self.path / "ca.crt").write_bytes(b"other")
            with self.assertRaises(ValueError):
                tls.install(new, original, "service", failed)
            self.assertEqual(restart.call_count, 2)

    def test_wake_uses_existing_provider_and_stops_on_identity_error(self):
        provider, desk = Mock(), Mock()
        provider.ready.side_effect = (False, True)
        with patch.object(tls.time, "sleep"):
            tls.wake_for_renewal(provider, desk)
        self.assertEqual(provider.ready.call_count, 2)
        provider.ready.assert_called_with(desk, True)
        provider.ready.side_effect = RuntimeError("Clone identity changed")
        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            tls.wake_for_renewal(provider, desk)

    def test_shared_timer_checks_all_pins_without_waking_or_writing(self):
        from proxmox import prewarm

        ctx = self.enterContext
        primary = SimpleNamespace(application="")
        extra = SimpleNamespace(application="Workspace status")
        desk = SimpleNamespace(peer=self.ip, grant="clinic")
        app = SimpleNamespace(peer=self.ip, grant="other")
        site = Mock()
        pairs = (primary, desk, [(extra, app)])
        ctx(patch.object(tls, "CONFIG", self.path))
        ctx(patch.object(manager, "clinic_and_apps", return_value=pairs))
        provider = ctx(patch.object(manager, "checked_provider"))
        receipt = ctx(patch.object(prewarm, "broker_receipt", return_value="same"))
        ctx(patch.object(tls, "address", return_value=self.ip))
        ctx(patch.object(tls, "local_key"))
        ca = self.ca.public_bytes(tls.PEM)
        leaf = self.leaf.public_bytes(tls.PEM)
        ctx(
            patch.object(
                tls, "read", side_effect=lambda path: ca if path == tls.CA else leaf
            )
        )
        proof = {
            "state": {"ca": hashlib.sha256(ca).hexdigest(), "manager": self.ip},
            "leaf": leaf.decode(),
        }
        ctx(patch.object(manager, "application_boot", return_value=(proof, {})))
        listener = ctx(patch.object(tls, "live"))
        mutate = ctx(patch.object(tls, "install"))
        guest = ctx(patch.object(tls, "remote"))
        tls.check_site(site, self.now, 4)
        self.assertEqual(provider.call_count, 2)
        listener.assert_called_once_with(self.ip, 8445, ca, self.leaf)
        receipt.assert_called_with({"clinic": desk, "other": app})
        review = SimpleNamespace(application="", clinic_access="credentialing")
        guest_desk = SimpleNamespace(peer=self.ip, grant="review")
        pairs[2].append((review, guest_desk))
        tls.check_site(site, self.now, 4)
        receipt.assert_called_with({"clinic": desk, "other": app, "review": guest_desk})
        review.clinic_access = ""
        with self.assertRaisesRegex(ValueError, "Unsupported clinical roster"):
            tls.check_site(site, self.now, 4)
        pairs[2].pop()
        with (
            patch.dict(proof["state"], manager="100.88.10.5"),
            self.assertRaisesRegex(ValueError, "boot proof"),
        ):
            tls.check_site(site, self.now, 4)
        with (
            patch.dict(proof["state"], ca="f" * 64),
            self.assertRaisesRegex(ValueError, "boot proof"),
        ):
            tls.check_site(site, self.now, 4)
        near = tls.issue(self.leaf, self.key, self.now, 3).public_bytes(tls.PEM)
        with (
            patch.dict(proof, leaf=near.decode()),
            self.assertRaisesRegex(ValueError, "renewal due"),
        ):
            tls.check_site(site, self.now, 4)
        receipt.side_effect = ["a", "b"]
        with self.assertRaisesRegex(ValueError, "Roster changed"):
            tls.check_site(site, self.now, 4)
        (self.path / "maintenance").mkdir()
        (self.path / "maintenance/roster.pending").touch()
        with self.assertRaisesRegex(ValueError, "pending"):
            tls.check_site(site, self.now, 4)
        guest.assert_not_called()
        mutate.assert_not_called()
        provider.return_value.ready.assert_not_called()

    def test_no_work_outside_renewal_window(self):
        with patch.object(tls, "read", return_value=self.leaf.public_bytes(tls.PEM)):
            self.assertFalse(tls.due(self.now, 5))
            self.assertTrue(tls.due(self.now, 6))
