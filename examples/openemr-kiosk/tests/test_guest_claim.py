"""Reject bad claims before consuming the disposable clinic's single authorization."""

import http.client
import importlib.util
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import Mock

module = importlib.util.spec_from_file_location(
    "guest_driver", Path(__file__).resolve().parents[1] / "sso/module-tests/guest_driver.py"
)
driver = importlib.util.module_from_spec(module)
module.loader.exec_module(driver)


class GuestTests(unittest.TestCase):
    def test_wrong_peer_request_never_consumes_pending_grant(self):
        with HTTPServer(("127.0.0.1", 0), driver.Claim) as server:
            server.manager = "100.100.1.2"
            server.asset = "a" * 64
            server.session = "b" * 32
            server.used = False
            server.redeem = Mock(return_value=b"test")
            headers = {
                "Host": server.manager + ":8445",
                "X-DOD-Server": "https://localhost:18449",
                "X-DOD-Client": "workspace-test",
                "X-DOD-Asset": server.asset,
                "X-DOD-Session": server.session,
            }

            def send(**changes):
                conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                try:
                    conn.request("POST", "/guest-handoff", b"", {**headers, **changes})
                    response = conn.getresponse()
                    return response.status, response.read()
                finally:
                    conn.close()

            worker = threading.Thread(target=server.serve_forever, args=(0.05,))
            worker.start()
            try:
                for field in [*headers, "Origin", "X-NetBird-User"]:
                    self.assertEqual(send(**{field: "other"})[0], 403)
                server.redeem.assert_not_called()
                self.assertEqual(send(), (200, b"test"))
                self.assertEqual(send()[0], 425)
                server.redeem.assert_called_once_with()
            finally:
                server.shutdown()
                worker.join(timeout=3)
