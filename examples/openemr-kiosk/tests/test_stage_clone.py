"""Single-node staging must stop before it grants rights to any unreviewed VM."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from pilot import deployment, employees, enrollment, roster
from pilot import stage_clone as stage


class CloneTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(
            patch.multiple(
                stage,
                IMAGES=self.root / "images",
                RECORDS=self.root / "records",
                phase=Mock(),
            )
        )
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.candidate = replace(
            self.site,
            additional_desktops=(
                deployment.Application(
                    "office", 314, "10.26.0.4", "Staff documents", "Office staff"
                ),
            ),
        )
        self.member = self.candidate.profiles()[-1]
        self.user = "pilot@pve"
        self.token = self.user + "!wake"
        self.role = {"roleid": "Wake", "privs": ",".join(sorted(employees.WAKE_RIGHTS))}
        self.rows = [
            {
                "path": f"/vms/{self.site.vmid}",
                "type": kind,
                "ugid": who,
                "roleid": "Wake",
                "propagate": 1,
            }
            for kind, who in [("user", self.user), ("token", self.token)]
        ]
        self.expected = {
            "users": self.user,
            "tokens": self.token,
            "roles": "Wake",
            "propagate": "0",
        }
        self.target = [dict(r, path="/vms/314", propagate=0) for r in self.rows]

    def test_only_reuse_pinned_wake_pair_and_role(self):
        def grant(rows, role):
            return stage.grant(rows, [role], self.site.vmid, 314, self.token)

        self.assertEqual(grant(self.rows, self.role), self.expected)
        for rows in [
            self.rows[:1],
            self.rows + self.target,
            self.rows + [dict(self.rows[0], path="/vms")],
            [self.rows[0], dict(self.rows[1], ugid=self.user + "!other")],
        ]:
            with self.assertRaises(ValueError):
                grant(rows, self.role)
        for privs in ["VM.Audit", self.role["privs"] + ",VM.Config.Network"]:
            with self.assertRaises(ValueError):
                grant(self.rows, dict(self.role, privs=privs))
        stage.agree(self.rows + self.target, "/vms/314", self.expected)
        for row in [
            dict(self.target[0], propagate=1),
            dict(self.target[0], roleid="Other"),
        ]:
            with self.assertRaises(ValueError):
                stage.agree([row, self.target[1]], "/vms/314", self.expected)

    def test_budget_includes_both_disks_and_both_storage_reserves(self):
        sizes = {"scsi0": {"size": 9 * 1024**3}, "efidisk0": {"size": 64 * 1024**2}}
        self.assertEqual(stage.room(sizes, 8192, 19000, 19000), 10304)
        for mac, manager in [(18496, 19000), (19000, 18496), (19000, 0)]:
            with self.assertRaises(ValueError):
                stage.room(sizes, 8192, mac, manager)

    def test_no_reuse_of_stopped_guest_address_bridge_or_disk(self):
        vm = str(self.member.vmid)
        with patch.object(stage, "read", return_value=vm):
            stage.available(self.candidate, self.member, self.root)
            path = self.root / "node/lxc/300.conf"
            path.parent.mkdir(parents=True)
            for opt in (
                f"bridge={self.member.bridge}",
                f"ip={self.member.guest_ip}/24",
            ):
                path.write_text("net0: name=eth0," + opt + "\n")
                with self.assertRaisesRegex(ValueError, "Reserved"):
                    stage.available(self.candidate, self.member, self.root)
            path.unlink()
            (stage.IMAGES / vm).mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "in use"):
                stage.available(self.candidate, self.member, self.root)

    def test_disk_filename_alone_cannot_prove_an_independent_copy(self):
        vm = str(self.member.vmid)
        file = stage.IMAGES / vm / f"vm-{vm}-disk-1.qcow2"
        file.parent.mkdir(parents=True)
        file.touch()
        fields = {"scsi0": "local:" + vm + "/" + file.name}
        with (
            patch.object(
                stage,
                "output",
                side_effect=[
                    str(file),
                    json.dumps({"format": "qcow2", "backing-filename": "base"}),
                ],
            ),
            self.assertRaisesRegex(ValueError, "independent"),
        ):
            stage.disks(fields, vm, template=False)

    def test_template_drift_preserves_receipt_and_never_clones(self):
        record = {"operator": "reviewed"}
        with (
            patch.object(stage, "config", return_value={"digest": "new"}),
            patch.object(stage, "output") as execute,
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            stage.create(
                self.site,
                self.candidate,
                self.member,
                Path("unused"),
                record,
                {"digest": "old"},
                self.expected,
            )
        self.assertEqual(roster.private(stage.RECORDS / "314/review.json"), record)
        execute.assert_not_called()

    def test_independent_recheck_compares_saved_review_identity_and_disks(self):
        folder = stage.RECORDS / "314"
        folder.mkdir(parents=True, mode=0o700)
        record = {"disks": {"scsi0": {"size": 12}, "efidisk0": {"size": 3}}}
        pin = {"vmid": 314, "uuid": str(uuid4()), "config": "matched"}
        roster.save(folder / "review.json", record)
        roster.save(folder / "clone.json", pin)
        with (
            patch.object(
                enrollment, "review", return_value={"guests": [pin]}
            ) as review,
            patch.object(stage, "config", return_value={}),
            patch.object(stage, "disks", return_value=record["disks"]) as disks,
            patch.object(stage, "output", side_effect=AssertionError),
        ):

            def verify(data):
                return stage.verify(self.site, self.candidate, self.member, data)

            self.assertEqual(verify(record), pin)
            review.assert_called_once_with(
                self.site, self.candidate, require_capacity=False
            )
            with self.assertRaisesRegex(ValueError, "record"):
                verify(dict(record, operator="new"))
            review.return_value = {"guests": [dict(pin, config="changed")]}
            with self.assertRaisesRegex(ValueError, "configuration"):
                verify(record)
            review.return_value = {"guests": [pin]}
            disks.return_value = {"scsi0": {"size": 5}}
            with self.assertRaisesRegex(ValueError, "size"):
                verify(record)
