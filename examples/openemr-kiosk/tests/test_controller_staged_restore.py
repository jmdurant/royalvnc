"""A recovery drill can include one enrolled application before publication."""

import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from netbird import rotate_store
from pilot import controller_restore as restore
from pilot import deployment


class StagedRestoreTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.proposed = replace(
            self.site,
            additional_desktops=(
                deployment.Application("files", 376, "10.26.0.4", "Documents", "Team"),
            ),
        )
        self.staged = restore.staged_network(self.site, self.proposed)

    def test_explicit_single_application_only(self):
        self.assertIsNone(restore.staged_network(self.site, None))
        self.assertEqual(
            self.staged["peers"][-1],
            self.proposed.profiles()[-1].peer_prefix + "-guests",
        )
        for proposed in (self.site, replace(self.proposed, tester_group="Different")):
            with self.assertRaises(ValueError):
                restore.staged_network(self.site, proposed)

    def inventory(self):
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        db.executescript("""
            CREATE TABLE accounts(id);
            INSERT INTO accounts VALUES(1);
            CREATE TABLE peers(id, name, ip, ephemeral DEFAULT 0, account_id DEFAULT 1,
              user_id, peer_status_login_expired DEFAULT 0,
              peer_status_requires_approval DEFAULT 0, ssh_enabled DEFAULT 0);
            CREATE TABLE groups(id, name, account_id DEFAULT 1);
            INSERT INTO groups(id, name) VALUES(0,'All'),(1,'DOD frontend'),
              (2,'DOD broker'),(3,'DOD guests');
            CREATE TABLE group_peers(peer_id, group_id, account_id DEFAULT 1);
            CREATE TABLE routes(id);
            CREATE TABLE network_routers(id);
            CREATE TABLE network_resources(id);
            CREATE TABLE networks(id);
            CREATE TABLE services(id,domain,proxy_cluster,account_id DEFAULT 1,
              enabled DEFAULT 1,mode DEFAULT 'http',terminated DEFAULT 0,
              pass_host_header DEFAULT 1, private DEFAULT 0, listen_port DEFAULT 0,
              port_auto_assigned DEFAULT 0, rewrite_redirects DEFAULT 0, source DEFAULT 'permanent',
              source_peer DEFAULT '', access_groups, restrictions DEFAULT '{}');
            CREATE TABLE targets(service_id, path, target_id, port, account_id DEFAULT 1,
              enabled DEFAULT 1,target_type DEFAULT 'peer',protocol DEFAULT 'https',
              access_action DEFAULT 'inherit',skip_tls_verify DEFAULT 0,direct_upstream DEFAULT 0,
              custom_headers, path_rewrite DEFAULT '', middlewares);
            INSERT INTO targets(service_id,path,target_id,port)
              VALUES(1,'/',2,8445),(2,'/workspace',2,8445),(2,'/open',3,8444),(2,'/',3,8443);
        """)
        for i, name in enumerate(self.staged["peers"], start=1):
            db.execute(
                "INSERT INTO peers(id,name,ip) VALUES(?,?,?)",
                (i, name, json.dumps(f"100.100.0.{i}")),
            )
            db.execute(
                "INSERT INTO group_peers(peer_id,group_id) VALUES(?,0),(?,?)",
                (i, i, min(i, 3)),
            )
        for i, host in enumerate(self.staged["hosts"], start=1):
            db.execute(
                "INSERT INTO services(id,domain,proxy_cluster) VALUES(?,?,?)",
                (i, host, self.site.domain),
            )
        db.commit()
        rotate_store.check_staged(db, self.staged)
        return db

    def test_refuse_different_peer_or_groups(self):
        db = self.inventory()
        for sql in (
            "UPDATE peers SET name='other' WHERE id=4",
            "UPDATE peers SET ip=(SELECT ip FROM peers WHERE id=3) WHERE id=4",
            """UPDATE peers SET ip='"10.0.0.4"' WHERE id=4""",
            "UPDATE peers SET peer_status_requires_approval=1 WHERE id=4",
            "UPDATE peers SET ssh_enabled=1 WHERE id=4",
            "UPDATE peers SET user_id='other' WHERE id=4",
            "UPDATE group_peers SET group_id=2 WHERE peer_id=4 AND group_id=3",
            "INSERT INTO groups(id,name) VALUES(4,'team')",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError), db:
                db.execute(sql)
                rotate_store.check_staged(db, self.staged)

    def published(self):
        db = self.inventory()
        active = restore.staged_network(self.proposed, None)
        self.assertEqual(
            active["application"], self.proposed.profiles()[1].host("desktop")
        )
        with self.assertRaises(ValueError):
            rotate_store.check_staged(db, active)
        db.executescript("""
            ALTER TABLE services ADD COLUMN auth;
            CREATE TABLE users(id,role,is_service_user,blocked,pending_approval,auto_groups,account_id DEFAULT 1);
            INSERT INTO users VALUES('primary','user',0,0,0,'[4,5,6]',1);
            INSERT INTO targets(service_id,path,target_id,port)
              VALUES(3,'/workspace',2,8445),(3,'/open',4,8444),(3,'/',4,8443);
        """)
        db.execute(
            "INSERT INTO services(id,domain,proxy_cluster) VALUES(3,?,?)",
            (active["application"], self.site.domain),
        )
        for i, group in enumerate(
            ("DOD users", self.site.tester_group, active["group"]), 1
        ):
            db.execute("INSERT INTO groups(id,name) VALUES(?,?)", (i + 3, group))
            auth = {"bearer_auth": {"enabled": True, "distribution_groups": [i + 3]}}
            db.execute("UPDATE services SET auth=? WHERE id=?", (json.dumps(auth), i))
        db.commit()
        rotate_store.check_staged(db, active)
        return db, active

    def test_published_application_requires_the_exact_seven_targets_and_same_tester(
        self,
    ):
        db, active = self.published()
        with self.assertRaises(ValueError):
            rotate_store.check_staged(db, self.staged)
        for sql in (
            "UPDATE targets SET target_id=3 WHERE port=8444 AND service_id=3",
            "UPDATE targets SET skip_tls_verify=1 WHERE service_id=3",
            "UPDATE services SET auth=(SELECT auth FROM services WHERE id=2) WHERE id=3",
            "INSERT INTO group_peers VALUES(4,6,1)",
            "UPDATE users SET blocked=1",
            "UPDATE users SET auto_groups='[4,5]'",
            "INSERT INTO users SELECT * FROM users",
            "UPDATE groups SET name='different' WHERE id=6",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError), db:
                db.execute(sql)
                rotate_store.check_staged(db, active)

    def test_verify_separate_owner_and_exact_routes_at_every_boot(self):
        db, _ = self.published()
        extra = deployment.Credentialing(
            "review",
            377,
            "10.26.0.5",
            "review-client",
            "Reviewers",
            deployment.CREDENTIALING,
        )
        after = replace(
            self.proposed,
            additional_desktops=(*self.proposed.additional_desktops, extra),
        )
        staged = restore.staged_network(self.proposed, after)
        published = restore.published_network(after)
        pins = {"clinician": hashlib.sha256(b"primary").hexdigest()}
        staged["owner_pins"] = pins
        published["owner_pins"] = dict(
            pins, reviewer=hashlib.sha256(b"reviewer").hexdigest()
        )
        with self.assertRaises(ValueError):
            rotate_store.check_staged(db, staged)
        db.execute(
            "INSERT INTO peers(id,name,ip) VALUES(5,?,?)",
            (staged["peers"][-1], json.dumps("100.100.0.5")),
        )
        db.executescript("""
            INSERT INTO group_peers(peer_id,group_id) VALUES(5,0),(5,3);
            INSERT INTO users VALUES('reviewer','user',0,1,1,'[]',1);
        """)
        rotate_store.check_staged(db, staged)
        with self.assertRaises(ValueError):
            rotate_store.check_staged(db, published)
        db.execute("INSERT INTO groups(id,name) VALUES(7,?)", (extra.tester_group,))
        db.execute(
            "INSERT INTO services(id,domain,proxy_cluster,auth) VALUES(4,?,?,?)",
            (
                published["review_host"],
                self.site.domain,
                json.dumps(
                    {"bearer_auth": {"enabled": True, "distribution_groups": [7]}}
                ),
            ),
        )
        db.executescript("""
            INSERT INTO targets(service_id,path,target_id,port)
                 VALUES(4,'/workspace',2,8445),(4,'/open',5,8444),(4,'/',5,8443);
            UPDATE users SET auto_groups='[4,7]',blocked=0,pending_approval=0 WHERE id='reviewer';
        """)
        rotate_store.check_staged(db, published)
        with self.assertRaises(ValueError):
            rotate_store.check_staged(db, staged)
        for sql in (
            "UPDATE users SET id=CASE id WHEN 'primary' THEN 'reviewer' ELSE 'primary' END",
            "UPDATE users SET auto_groups='[4,5,6,7]' WHERE id='primary'",
            "UPDATE users SET auto_groups='[4,5,7]' WHERE id='reviewer'",
            "UPDATE users SET pending_approval=1 WHERE id='reviewer'",
            "UPDATE users SET auto_groups='[4,4,7]' WHERE id='reviewer'",
            "UPDATE targets SET target_id=4 WHERE service_id=4 AND port=8443",
            "UPDATE services SET auth=(SELECT auth FROM services WHERE id=2) WHERE id=4",
            "INSERT INTO group_peers VALUES(5,7,1)",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError), db:
                db.execute(sql)
                rotate_store.check_staged(db, published)

    def test_rehearsal_rejects_a_second_addition_or_a_missing_application(self):
        with self.assertRaises(ValueError):
            restore.staged_network(self.proposed, self.proposed)
        with self.assertRaises(ValueError):
            restore.published_network(self.site)

    def test_refuse_route_drift_even_with_the_same_peer_count(self):
        db = self.inventory()
        for sql in (
            "INSERT INTO routes VALUES(9)",
            "INSERT INTO network_routers VALUES(9)",
            "INSERT INTO network_resources VALUES(9)",
            "UPDATE targets SET target_id=4 WHERE port=8443",
            "UPDATE targets SET skip_tls_verify=1 WHERE port=8444",
            "UPDATE services SET listen_port=444 WHERE id=1",
            "UPDATE services SET domain='other.example.invalid' WHERE id=2",
            "INSERT INTO targets(service_id, target_id, enabled) VALUES(2,4,0)",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError), db:
                db.execute(sql)
                rotate_store.check_staged(db, self.staged)
