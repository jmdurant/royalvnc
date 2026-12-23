"""Exercise WSGI authorization, provider routing and Proxmox state transitions."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch

from broker.assign import write
from broker.assignment import directory
from broker.workspace import Workspace, create
from ec2.desktop import EC2Desktop
from proxmox.desktop import Proxmox, ProxmoxDesktop

ENTRY = "workspace.example.invalid"
PROXY = "100.71.1.1"
LOCAL = ProxmoxDesktop(
    "local@example.invalid",
    "local.example.invalid",
    "100.71.1.3",
    "100.71.1.2",
    "node",
    2101,
    "627f1fc4-c028-43c2-a52f-a30732cf8adc",
)
CLOUD = EC2Desktop(
    "cloud@example.invalid",
    "cloud.example.invalid",
    "100.71.1.4",
    "100.71.1.2",
    "123456789012",
    "us-east-1",
    "i-0123456789abcdef0",
    "ami-00000000000000001",
)


def request(app, desk, path="/wake", **changes):
    env = {
        "HTTP_X_NETBIRD_USER": desk.email,
        "REMOTE_ADDR": desk.proxy,
        "HTTP_HOST": desk.host,
        "HTTP_ORIGIN": "https://" + desk.host,
        "PATH_INFO": path,
        "REQUEST_METHOD": "POST",
        "HTTP_X_DOD_REQUEST": "1",
    }
    env.update(changes)
    reply = Mock()
    (body,) = app(env, reply)
    status, headers = reply.call_args.args
    return int(status.split()[0]), dict(headers), body


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        # The original format omitted the provider field.
        (self.folder / "local.json").write_text(json.dumps(asdict(LOCAL)))
        write(self.folder / "cloud.json", CLOUD)
        self.providers = {"proxmox": Mock(), "ec2": Mock()}
        self.app = Workspace(ENTRY, PROXY, directory(self.folder, ENTRY), self.providers)

    def test_old_and_new_assignments_together(self):
        for desk in [LOCAL, CLOUD]:
            status, headers, _ = request(
                self.app, desk, "/", HTTP_HOST=ENTRY, REMOTE_ADDR=PROXY, REQUEST_METHOD="GET"
            )
            self.assertEqual(status, 302)
            self.assertEqual(headers["Location"], f"https://{desk.host}/workspace")
            status, headers, body = request(self.app, desk, "/", REQUEST_METHOD="GET")
            self.assertEqual(status, 200)
            self.assertIn(b"Open desktop", body)
            self.assertNotIn(CLOUD.instance_id.encode(), body)
            self.assertEqual(headers["Cache-Control"], "no-store")
            provider = self.providers[desk.provider]
            provider.ready.assert_not_called()
            provider.ready.return_value = False
            self.assertEqual(
                request(self.app, desk, QUERY_STRING="provider=other&vmid=999")[0], 202
            )
            provider.ready.assert_called_once_with(desk, True)
            provider.ready.return_value = True
            self.assertEqual(request(self.app, desk, "/ready")[0], 204)
            provider.ready.assert_called_with(desk, False)

    def test_unassigned_bookmark_explains_retry_without_revealing_assignment(self):
        bodies = []
        for changes in [
            {"HTTP_X_NETBIRD_USER":"wrong@example.invalid"},
            {"HTTP_X_NETBIRD_USER":""},
            {"REMOTE_ADDR":"127.0.0.1"},
        ]:
            code, headers, page = request(self.app, LOCAL, "/", REQUEST_METHOD="GET",
                **{"HTTP_HOST":ENTRY,"REMOTE_ADDR":PROXY,**changes})
            self.assertEqual(code,403)
            self.assertEqual(headers["Cache-Control"],"no-store")
            self.assertNotIn("Location",headers)
            self.assertIn(b"private or incognito",page)
            for excluded in (LOCAL.email,LOCAL.host,PROXY,"wrong@example.invalid","<script"):
                self.assertNotIn(excluded.encode(),page)
            bodies.append(page)
        self.assertEqual(len(set(bodies)),1)
        self.assertEqual(request(self.app, LOCAL, "/access", HTTP_X_NETBIRD_USER="")[2],b"")
        for provider in self.providers.values():
            provider.ready.assert_not_called()

    def test_never_powers_on_without_matching_proxy_origin_and_account(self):
        for change in [
            {"REMOTE_ADDR": PROXY, "HTTP_X_FORWARDED_FOR": LOCAL.proxy},
            {"HTTP_HOST": ENTRY, "REMOTE_ADDR": PROXY},
            {"HTTP_HOST": CLOUD.host},
            {"HTTP_X_NETBIRD_USER": CLOUD.email},
            {"HTTP_X_NETBIRD_USER": "unknown"},
            {"HTTP_ORIGIN": "https://" + ENTRY},
            {"HTTP_X_DOD_REQUEST": ""},
            {"REQUEST_METHOD": "GET"},
        ]:
            self.assertEqual(request(self.app, LOCAL, **change)[0], 403, change)
        self.assertEqual(request(self.app, CLOUD, "/terminate")[0], 404)
        for provider in self.providers.values():
            provider.ready.assert_not_called()

    def test_live_access_tracks_removal_and_replacement_without_waking_vm(self):
        self.app.assignments = self.folder
        self.assertEqual(request(self.app, LOCAL, "/access")[0], 204)
        self.assertEqual(request(self.app, LOCAL, "/access", HTTP_ORIGIN="")[0], 403)
        path = self.folder / "local.json"
        path.unlink()
        for route in ("/access", "/wake", "/ready"):
            self.assertEqual(request(self.app, LOCAL, route)[0], 403)
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 204)
        write(path, replace(LOCAL, vmid=2201))
        self.assertEqual(request(self.app, LOCAL, "/access")[0], 403)
        path.write_text("{")
        self.assertEqual(request(self.app, LOCAL, "/access")[0], 503)
        for provider in self.providers.values():
            provider.ready.assert_not_called()

    def test_misconfiguration_fails_closed(self):
        path = self.folder / "cloud.json"
        for fields in (
            {"host": ENTRY},
            {"peer": LOCAL.peer},
            {"host": LOCAL.host},
            {"email": LOCAL.email.upper()},
            {"provider": "other"},
            {"provider": "proxmox"},
            {"instance_id": "i-wrong"},
            {"peer": CLOUD.proxy},
            {"peer": "127.0.0.1"},
        ):
            data = dict(asdict(CLOUD), provider="ec2")
            data.update(fields)
            path.write_text(json.dumps(data))
            with self.assertRaises((TypeError, ValueError), msg=fields):
                directory(self.folder, ENTRY)

    def test_no_duplicate_target_or_overwrite(self):
        other = replace(
            CLOUD, email="other@example.invalid", host="other.example.invalid", peer="100.71.1.10"
        )
        with self.assertRaises(FileExistsError):
            write(self.folder / "cloud.json", other)
        write(self.folder / "other.json", other)
        with self.assertRaises(ValueError):
            directory(self.folder, ENTRY)

    def test_proxmox_only_never_initializes_aws(self):
        (self.folder / "cloud.json").unlink()
        with (
            patch.dict(
                "os.environ",
                DOD_ASSIGNMENTS=str(self.folder),
                DOD_ENTRY_PROXY=PROXY,
                DOD_ENTRY_HOST=ENTRY,
            ),
            patch("broker.workspace.EC2.configured") as aws,
            patch("broker.workspace.Proxmox.configured"),
        ):
            self.assertEqual(set(create().providers), {"proxmox"})
            aws.assert_not_called()

    def test_failure_is_private(self):
        self.providers["ec2"].ready.side_effect = RuntimeError("private message")
        with self.assertLogs(level="ERROR") as logs:
            status, _, body = request(self.app, CLOUD)
        self.assertEqual((status, body), (503, b""))
        self.assertNotIn("private message", str(logs.output))

    def test_start_task_failure_is_distinct_from_a_status_transport_error(self):
        from proxmox.provision import APIError

        provider = Proxmox(Mock())
        provider.starts[LOCAL.vmid] = "task"
        for error in (APIError("GET", "/status", 500), TimeoutError()):
            provider.api.finished.side_effect = error
            with self.assertRaises(type(error)):
                provider.completed(LOCAL, "task")
            self.assertEqual(provider.starts, {LOCAL.vmid: "task"})
        provider.api.finished.side_effect = RuntimeError("task failed")
        with self.assertRaises(RuntimeError):
            provider.completed(LOCAL, "task")
        self.assertEqual(provider.starts, {})

    def test_proxmox_task_and_tunnel(self):
        api = Mock()
        self.providers["proxmox"] = Proxmox(api)
        config = {"name": "dod-2101", "smbios1": "uuid=" + LOCAL.uuid}
        state = {"status": "stopped"}
        address = {"ip-address-type": "ipv4", "ip-address": LOCAL.peer}
        links = {"result": [{"name": "wt0", "ip-addresses": [address]}]}
        responses = {"config": config, "current": state, "network-get-interfaces": links}
        api.request.side_effect = lambda method, path: responses[path.split("/")[-1]]
        api.finished.return_value = False
        api.submit.return_value = "UPID:node:1"
        self.assertEqual(request(self.app, LOCAL, "/ready")[0], 202)
        api.submit.assert_not_called()
        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(
                list(pool.map(lambda _: request(self.app, LOCAL)[0], range(3))), [202, 202, 202]
            )
        api.submit.assert_called_once_with(LOCAL.node, LOCAL.path + "/status/start")
        api.finished.return_value = True
        state["status"] = "running"
        self.assertEqual(request(self.app, LOCAL, "/ready")[0], 204)
        address["ip-address"] = CLOUD.peer
        with self.assertLogs(level="ERROR"):
            self.assertEqual(request(self.app, LOCAL, "/ready")[0], 503)
        config["smbios1"] = "uuid=00000000-0000-0000-0000-000000000001"
        with self.assertLogs(level="ERROR"):
            self.assertEqual(request(self.app, LOCAL)[0], 503)
        self.assertEqual(api.submit.call_count, 1)
