"""Checks for the isolated controller change, recovery and pin readbacks."""

import contextlib
import copy
import io
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from netbird import enroll
from netbird import lab_tls as drill
from pilot import peer_setup


class ControllerRotation(unittest.TestCase):
    def test_only_unassigned_lab_can_enter_drill(self):
        with self.assertRaises(ValueError):
            enroll.serve(rehearsal=Mock())
        with (
            self.assertRaises(ValueError),
            peer_setup.controller(None, None, None, rehearse_tls=True),
        ):
            self.fail("Employee controller accepted a test")
        for lab, members in (
            (False, [Mock(application=True)]),
            (True, []),
            (True, [Mock(application="")]),
            (True, [Mock(), Mock()]),
        ):
            with self.assertRaises(ValueError):
                peer_setup.relay(
                    None, None, members, "a" * 64, lab=lab, rehearse_tls=True
                )

    def test_only_the_three_expected_bind_mounts_may_change(self):
        after = drill.override()
        before = copy.deepcopy(after)
        for section in before["services"].values():
            for mount in section["volumes"]:
                mount["source"] = str(drill.pilot.PRIVATE / Path(mount["source"]).name)
                mount["bind"] = {"create_host_path": True}
        drill.compare(before, copy.deepcopy(after))
        for mutation in (
            {"read_only": False},
            {"type": "volume"},
            {"source": "/other"},
            {"bind": {"create_host_path": True}},
        ):
            altered = copy.deepcopy(after)
            altered["services"]["edge"]["volumes"][0].update(mutation)
            with self.assertRaises(ValueError):
                drill.compare(before, altered)
        after["services"]["management"]["network_mode"] = "host"
        with self.assertRaises(ValueError):
            drill.compare(before, after)

    def test_connection_must_be_new_and_same_peer(self):
        peer = ("one", "100.96.0.2")
        row = {"name": "guest", "id": peer[0], "ip": peer[1], "connected": False}
        with patch.object(drill.time, "sleep"):
            drill.stopped(
                {"inventory": Mock(side_effect=[[row | {"connected": True}], [row]])},
                peer,
                "guest",
            )
            for difference in (
                {"name": "not-guest"},
                {"id": "two"},
                {"ip": "100.96.0.3"},
            ):
                with self.assertRaises(ValueError):
                    drill.stopped(
                        {"inventory": Mock(return_value=[row | difference])},
                        peer,
                        "guest",
                    )
            with self.assertRaises(TimeoutError):
                drill.stopped(
                    {"inventory": lambda: [row | {"connected": True}]}, peer, "guest"
                )

    def test_leaf_message_requires_exact_public_certificate_and_pin(self):
        def trust(phase, content):
            cert = ssl.DER_cert_to_PEM_cert(content)
            return {"cert": cert, "pin": drill.digest(cert.encode()), "phase": phase}

        before = trust("restored", b"test-before")
        changed = trust("replacement", b"test-after")
        original = before["pin"]
        peer_setup.verify_leaf(changed, original)
        peer_setup.verify_leaf(before, original)
        for row in (
            changed | {"phase": "restored"},
            before | {"phase": "replacement"},
            changed | {"pin": "b" * 64},
            changed | {"cert": changed["cert"] * 2},
        ):
            with self.assertRaises(ValueError):
                peer_setup.verify_leaf(row, original)

    def test_a_socket_error_does_not_prove_retired_trust_is_denied(self):
        with (
            patch.object(drill.pilot, "verify", return_value=[]),
            patch.object(drill, "restricted", return_value=b"current"),
            patch.object(drill, "inspect_mounts") as mounts,
        ):
            for failure in (None, ConnectionRefusedError(), TimeoutError()):
                with (
                    patch.object(drill, "served", side_effect=[None, failure]),
                    self.assertRaises((ValueError, OSError)),
                ):
                    drill.verified(Path("."), b"old")
            mounts.assert_not_called()
            with patch.object(
                drill, "served", side_effect=[None, ssl.SSLCertVerificationError()]
            ):
                drill.verified(Path("."), b"old")
            mounts.assert_called_once()

    def test_interrupted_switch_restores_original_before_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            folder = Path(tmp)
            original = folder / "old"
            candidate = folder / "new"
            for path in (original, candidate):
                path.mkdir()
                for name in (drill.CRT, drill.KEY):
                    (path / name).write_bytes((path.name + name).encode())
                    (path / name).chmod(0o600)
            stack.enter_context(patch.object(drill.pilot, "PRIVATE", original))
            stack.enter_context(patch.object(drill, "HERE", candidate))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            for name in ("command", "compare", "check_services", "projection"):
                stack.enter_context(patch.object(drill, name))
            stack.enter_context(
                patch.object(
                    drill,
                    "generate",
                    return_value=drill.restricted(candidate / drill.CRT),
                )
            )
            stack.enter_context(
                patch.object(
                    drill, "replacement_reads", return_value=contextlib.nullcontext()
                )
            )
            for stage in ("restart", "verify", "inside", "rollback"):
                with (
                    patch.object(drill, "restart") as restart,
                    patch.object(drill, "verified") as verify,
                    patch.object(drill, "clear_trial") as clean,
                    self.assertRaises(RuntimeError),
                ):
                    failure = RuntimeError(stage)
                    if stage == "restart":
                        restart.side_effect = [failure, None]
                    elif stage == "verify":
                        verify.side_effect = [True, failure, True]
                    elif stage == "rollback":
                        restart.side_effect = [None, failure]
                    with drill.temporary_leaf():
                        if stage == "inside":
                            raise failure
                self.assertEqual(restart.call_args_list, [call(True), call(False)])
                if stage == "rollback":
                    clean.assert_not_called()
                else:
                    self.assertEqual(
                        verify.call_args_list[-1], call(original, b"newtls.crt")
                    )
                    clean.assert_called_once_with(b"newtls.crt")
