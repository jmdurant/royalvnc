"""Exercise private proxy staging with temporary keys and a separate served pair."""

import os
import runpy
import ssl
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from pilot import deployment, proxy_certificate
from pilot import proxy_preview as preview


def routes(site, _cert, port):
    return "\n".join(f"{host} {port}" for host in preview.names(site))


class PreviewTests(unittest.TestCase):
    def setUp(self):
        site = deployment.load(
            Path(deployment.__file__).with_name("deployment.example.json")
        )
        self.site = replace(
            site,
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        app = deployment.Application(
            "docs", 193, "10.26.0.4", "Documents", "Office group"
        )
        self.after = replace(self.site, additional_desktops=(app,))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = self.root / "store"
        self.stage = self.store / self.after.fingerprint()
        self.edge = self.root / "edge"
        self.tls = self.root / "tls"
        self.tls.mkdir(mode=0o700)
        self.edge.mkdir(mode=0o700)
        preview.generate(self.tls, self.site)
        self.port = 20443
        for name, data in (
            ("proxy.crt", (self.tls / "tls.crt").read_bytes()),
            ("employees.caddy", routes(self.site, None, self.port).encode()),
        ):
            (self.edge / name).write_bytes(data)
            (self.edge / name).chmod(0o600)

    def review(self):
        return preview.review(
            self.root, self.edge, self.site, self.after, routes, self.port
        )

    def prepare(self, pin=None, reader=None):
        return preview.prepare(
            self.store,
            self.site,
            self.after,
            routes,
            self.port,
            reader or self.review,
            pin,
        )

    def test_browser_inputs_follow_profile_order_and_reject_key_aliases(self):
        expected = {}
        for index, name in enumerate(self.after.plan()["dns"]):
            folder = self.root / "data/caddy/certificates/example" / name
            folder.mkdir(mode=0o700, parents=True)
            for ext in ("crt", "key"):
                path = folder / (name + "." + ext)
                raw = (name + ext).encode()
                path.write_bytes(raw)
                path.chmod(0o600)
                expected[f"{index}.{ext}"] = raw
        self.assertEqual(preview.browser_inputs(self.root, self.after), expected)
        self.assertEqual(len(preview.browser_inputs(self.root, self.site)), 8)
        os.link(path, self.root / "alias")
        with self.assertRaises(ValueError):
            preview.browser_inputs(self.root, self.after)

    def test_gateway_requires_the_complete_sequence_and_no_issuer_request(self):
        import json

        app = Mock(cfg=self.site)
        with (
            patch.object(
                proxy_certificate.move,
                "gateway_image",
                return_value="sha256:" + "c" * 64,
            ),
            patch.object(proxy_certificate.move, "remote") as remote,
            patch.object(deployment, "load", return_value=self.site),
            patch.object(
                proxy_certificate.workspace, "local_binding", return_value=app.local
            ),
        ):
            with self.assertRaises(ValueError):
                proxy_certificate.inspect(app, self.after, "a" * 64, gateway=True)
            remote.assert_not_called()
            result = {"ready": True, "review": "a" * 64}
            for partial in ([4, 5], [5, 4, 5], [], None):
                remote.return_value = json.dumps(
                    {**result, "gateway": partial}
                ).encode()
                with self.assertRaises(ValueError):
                    proxy_certificate.inspect(app, self.after, gateway=True)
            remote.return_value = json.dumps({**result, "gateway": [4, 5, 4]}).encode()
            self.assertEqual(
                proxy_certificate.inspect(app, self.after, gateway=True), result
            )
            request = json.loads(remote.call_args.kwargs["data"])
            self.assertIsNone(request["approval"])
            self.assertIn("Caddyfile", request["files"])
            self.assertNotIn(self.site.host("workspace"), remote.call_args.args[1])

    def test_credentialing_after_application_requires_distinct_tls_and_private_api_routes(
        self,
    ):
        from netbird import rollout_files
        from pilot import clinic_routes

        before = self.after
        credentialing = deployment.Credentialing(
            "review",
            194,
            "10.26.0.5",
            "review-client",
            "Reviewers",
            deployment.CREDENTIALING,
        )
        candidate = replace(
            before, additional_desktops=(*before.additional_desktops, credentialing)
        )
        self.assertTrue(proxy_certificate.supported(before, candidate))
        self.assertTrue(preview.supported(before, candidate))
        self.assertFalse(preview.supported(self.site, candidate))
        self.assertFalse(preview.supported(before, replace(candidate, clinic="other")))
        self.assertEqual(clinic_routes.clinical_routes(before), "")
        listeners = clinic_routes.clinical_routes(candidate)
        for member in candidate.clinicians():
            block = listeners.split(
                "bind unix//run/ingress/" + member.clinic_route() + ".sock"
            )[1].split("respond 403")[0]
            self.assertEqual(
                "fhir/ProviderOnboarding" in block, bool(member.clinic_access)
            )
            self.assertEqual("fhir/Patient" in block, not member.clinic_access)
        self.assertEqual(listeners.count("bind unix"), 2)
        self.assertIsNone(rollout_files.clinical_change(self.site, before, None))
        self.assertEqual(
            rollout_files.clinical_change(
                before, candidate, clinic_routes.clinical_routes
            ),
            listeners.encode(),
        )
        for invalid in (None, lambda site: "", lambda site: listeners):
            with self.assertRaises(ValueError):
                rollout_files.clinical_change(before, candidate, invalid)
        for old, new in (
            (self.site, candidate),
            (before, replace(candidate, clinic="other")),
            (
                before,
                replace(
                    candidate,
                    additional_desktops=(
                        *before.additional_desktops,
                        deployment.Desktop(
                            "other", 195, "10.26.0.6", "other-id", "Other"
                        ),
                    ),
                ),
            ),
        ):
            with self.assertRaises(ValueError):
                rollout_files.clinical_change(old, new, clinic_routes.clinical_routes)
        self.assertEqual(len(preview.names(candidate)), 4)
        self.assertEqual(preview.names(candidate)[:-1], preview.names(before))

    def test_credentialing_cannot_load_without_proxy_verification(self):
        cmd = runpy.run_path(
            str(Path(deployment.__file__).with_name("activate-roster"))
        )
        candidate = replace(
            self.site,
            additional_desktops=(
                deployment.Credentialing(
                    "review",
                    194,
                    "10.26.0.5",
                    "review-client",
                    "Reviewers",
                    deployment.CREDENTIALING,
                ),
            ),
        )
        app = Mock(cfg=self.site)
        with (
            patch.object(proxy_certificate.mac_roster, "review", return_value=[]),
            patch.object(
                proxy_certificate, "inspect", return_value={"ready": False}
            ) as check,
        ):
            with self.assertRaises(cmd["PreflightFailure"]):
                cmd["gateway_review"](app, candidate, loading=True)
            check.assert_called_once_with(app, candidate)
            check.return_value = {"ready": True}
            cmd["gateway_review"](app, candidate, loading=True)

    def test_idempotent_review_and_explicit_stage(self):
        initial = self.prepare()
        self.assertFalse(initial["ready"])
        self.assertFalse(self.store.exists())
        pin = initial["review"]
        with self.assertRaises(ValueError):
            self.prepare("0" * 64)
        self.assertFalse(self.store.exists())
        self.assertTrue(self.prepare(pin)["ready"])
        key = (self.stage / "tls.key").read_bytes()
        self.assertNotEqual(key, (self.tls / "tls.key").read_bytes())
        self.assertTrue(self.prepare()["ready"])
        self.assertTrue(self.prepare(pin)["ready"])
        self.assertEqual(key, (self.stage / "tls.key").read_bytes())
        self.assertEqual(pin, self.review())
        self.assertEqual(
            (self.stage / "employees.caddy").read_text(),
            routes(self.after, None, self.port),
        )

    def test_staged_tls_rejects_live_pin_and_unrelated_services(self):
        self.prepare(self.review())
        pin = self.stage / "proxy.crt"
        with self.assertRaises(ssl.SSLCertVerificationError):
            preview.handshake(
                self.stage, self.site.host("workspace"), self.edge / "proxy.crt"
            )
        for role in ("login", "clinic"):
            with self.assertRaises(ssl.SSLCertVerificationError):
                preview.handshake(self.stage, self.after.host(role), pin)

    def test_changed_during_staging_never_published(self):
        pin = self.review()
        with self.assertRaises(ValueError):
            self.prepare(pin, Mock(side_effect=[pin, "0" * 64]))
        self.assertEqual(list(self.store.iterdir()), [])

    def test_private_key_match_and_exact_names(self):
        self.prepare(self.review())
        with self.assertRaises(ValueError):
            preview.pair(self.stage, self.site)
        (self.stage / "tls.key").write_bytes((self.tls / "tls.key").read_bytes())
        with self.assertRaises(ssl.SSLError):
            self.prepare()

    def test_changes_to_live_or_staged_routes_are_rejected(self):
        self.prepare(self.review())
        for folder in (self.edge, self.stage):
            for name in ("employees.caddy", "proxy.crt"):
                path = folder / name
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                with (
                    self.subTest(folder=folder.name, name=name),
                    self.assertRaises(ValueError),
                ):
                    self.prepare()
                path.write_bytes(data)
        (self.stage / "review.json").chmod(0o644)
        with self.assertRaises(ValueError):
            self.prepare()

    def test_reject_aliases_extra_files_and_changed_primary(self):
        self.prepare(self.review())
        extra = self.stage / "extra"
        extra.touch()
        with self.assertRaises(ValueError):
            self.prepare()
        extra.unlink()
        os.link(self.stage / "tls.key", self.root / "other")
        with self.assertRaises(ValueError):
            self.prepare()
        self.after = replace(self.after, desktop="other")
        with self.assertRaises(ValueError):
            self.review()

    def test_plan_allows_missing_preview_but_load_requires_verified_copy(self):
        cmd = runpy.run_path(
            str(Path(deployment.__file__).with_name("activate-roster"))
        )
        app = Mock(cfg=self.site)
        with (
            patch.object(proxy_certificate.mac_roster, "review", return_value=[]),
            patch.object(
                proxy_certificate, "inspect", return_value={"ready": False}
            ) as check,
        ):
            cmd["gateway_review"](app, self.after)
            with self.assertRaises(cmd["PreflightFailure"]):
                cmd["gateway_review"](app, self.after, loading=True)
            check.return_value = {"ready": True}
            cmd["gateway_review"](app, self.after, loading=True)
            check.side_effect = ValueError("private failure")
            with self.assertRaises(cmd["PreflightFailure"]) as exc:
                cmd["gateway_review"](app, self.after)
            self.assertNotIn("private failure", str(exc.exception))
            app.local = None
            cmd["gateway_review"](app, self.after, loading=True)
            self.assertEqual(check.call_count, 4)

    def test_failed_browser_review_and_clinical_addition_stop_before_ssh(self):
        app = Mock(cfg=self.site)
        clinical = deployment.Desktop(
            "west", 193, "10.26.0.4", "other-provider", "Other staff"
        )
        with patch.object(
            proxy_certificate.mac_roster, "review", return_value=["missing"]
        ) as check:
            with self.assertRaises(ValueError):
                proxy_certificate.run(
                    app, replace(self.site, additional_desktops=(clinical,)), None
                )
            check.assert_not_called()
            with self.assertRaises(ValueError):
                proxy_certificate.run(app, self.after, None)
            check.assert_called_once()
        app.controller_ssh.assert_not_called()
