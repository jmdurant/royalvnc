"""Readbacks and failure handling for the private proxy certificate drill."""

import contextlib
import copy
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from netbird import lab_proxy as drill
from pilot import deployment


class ProxyRotation(unittest.TestCase):
    def setUp(self):
        self.cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        self.record = {"id": "registration", "name": "proxy-test"}
        self.groups = {"DOD users": "general", self.cfg.tester_group: "one"}
        self.peers = {"broker": "b", self.cfg.peer_prefix + "-guests": "g"}
        specs = drill.proxy.service_specs(self.peers, self.groups, deployment=self.cfg)
        self.routes = {spec["domain"]: spec for spec in specs}

    def test_changed_proxy_credential_service_group_or_target_is_rejected(self):
        proxy = drill.proxy
        data = {
            proxy.TOKENS: [dict(self.record, revoked=False)],
            proxy.CLUSTERS: [{"address": self.cfg.domain, "online": True}],
            proxy.SERVICES: [{"id": key} for key in self.routes],
            **{
                proxy.SERVICES + "/" + key: dict(copy.deepcopy(spec), id=key)
                for key, spec in self.routes.items()
            },
        }
        desk = data[proxy.SERVICES + "/" + self.cfg.host("desktop")]
        with patch.object(drill.pilot, "api", side_effect=data.__getitem__):
            drill.readback(self.cfg, self.record, self.routes)
            for row, changes in (
                (data[proxy.TOKENS][0], {"id": "new"}),
                (data[proxy.CLUSTERS][0], {"online": False}),
                (data[proxy.SERVICES][0], {"id": "replacement"}),
                (desk["auth"]["bearer_auth"], {"distribution_groups": ["general"]}),
                (desk["targets"][-1], {"target_id": "wrong"}),
                (desk["targets"][-1]["options"], {"skip_tls_verify": True}),
            ):
                with patch.dict(row, changes), self.assertRaises(ValueError):
                    drill.readback(self.cfg, self.record, self.routes)

    def test_stale_mount_or_missing_broker_ca_stops_proxy_before_probe(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(drill.retained_proxy, "ROOT", Path(tmp)),
            patch.object(drill.retained_proxy, "launch"),
            patch.object(drill, "remove_proxy") as remove,
            patch.object(drill, "docker") as docker,
            patch.object(drill.pilot, "api") as api,
        ):
            path = Path(tmp) / "roots.crt"
            path.touch(mode=0o600)
            for mount, digest in [
                ("bind true " + str(path), b"leaf\nbroker"),
                ("bind false " + str(path), b"old\nbroker"),
                ("bind false " + str(path), b"leaf"),
            ]:
                docker.side_effect = [mount, drill.tls.digest(digest) + "  /trust.crt"]
                with (
                    self.assertRaises(ValueError),
                    drill.running(self.cfg, self.record, b"leaf", b"broker"),
                ):
                    self.fail("Invalid trust accepted")
                self.assertEqual(path.read_bytes(), b"leaf\nbroker")
            self.assertEqual(remove.call_count, 3)
            api.assert_not_called()

    def test_interrupted_launch_cleans_only_exact_label_and_name(self):
        with patch.object(drill, "docker", side_effect=["created", "", ""]) as docker:
            drill.remove_proxy("one", self.cfg)
        ls, rm, again = docker.call_args_list
        self.assertIn("name=^/one$", ls.args)
        self.assertIn("label=dod.profile=" + self.cfg.fingerprint(), ls.args)
        self.assertEqual(rm, call("rm", "-f", "created"))
        self.assertEqual(again, ls)
        for ids in (["one\ntwo"], ["one", "", "one"]):
            with (
                patch.object(drill, "docker", side_effect=ids),
                self.assertRaises(ValueError),
            ):
                drill.remove_proxy("one", self.cfg)

    def test_disconnect_checks_identity_even_when_all_peers_report_offline(self):
        clients = drill.Clients(Path("/unused"), self.groups)
        clients.identity = {
            role: (role, str(i)) for i, role in enumerate(clients.names)
        }
        rows = [
            {"id": role, "ip": str(i), "name": name, "connected": False}
            for i, (role, name) in enumerate(clients.names.items())
        ]
        with (
            patch.object(drill, "docker"),
            patch.object(drill.enroll, "inventory", return_value=rows),
            patch.object(drill.pilot, "api", return_value=[]) as keys,
        ):
            clients.stop()
            with (
                patch.dict(rows[0], connected=True),
                patch.object(drill.time, "sleep"),
                self.assertRaises(TimeoutError),
            ):
                clients.stop()
            for change in ({"id": "different"}, {"ip": "0.0.0.0"}):
                with patch.dict(rows[0], change), self.assertRaises(ValueError):
                    clients.stop()
            keys.return_value = [{"id": "unused"}]
            with self.assertRaises(ValueError):
                clients.stop()

    def test_failed_replacement_rolls_back_before_deleting_services(self):
        events = []
        clients = Mock(
            groups=self.groups,
            identity={"guests": ("guest", "1"), "broker": ("broker", "2")},
        )

        @contextlib.contextmanager
        def switch():
            events.append("new")
            try:
                yield b"new"
            finally:
                events.append("restored")

        def api(path, method="GET", args=None):
            events.append(method)
            if method == "POST":
                return {"id": str(len(events)), "plain_token": "placeholder"}
            return []

        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(drill, "docker", return_value=""),
            patch.object(drill, "certificates", return_value=b"ca"),
            patch.object(
                drill, "running", side_effect=lambda *a: contextlib.nullcontext()
            ),
            patch.object(drill, "readback"),
            patch.object(drill.tls, "temporary_leaf", switch),
            patch.object(drill.pilot, "api", side_effect=api),
            patch.object(
                drill, "redirects", side_effect=[None, RuntimeError("offline")]
            ),
            self.assertRaisesRegex(RuntimeError, "offline"),
        ):
            drill.exercise(Path("/unused"), self.cfg, clients, b"old")
        self.assertEqual(
            events, ["POST"] * 3 + ["new", "restored"] + ["DELETE"] * 3 + ["GET"]
        )
        clients.restart.assert_called_once_with(b"new")
