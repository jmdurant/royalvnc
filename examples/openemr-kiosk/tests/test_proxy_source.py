"""Replay the retained NetBird source check on a disposable 0.85.2 schema."""

import base64
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

from netbird import proxy_source


class ReaderTests(unittest.TestCase):
    def test_reader_requires_exact_isolation_and_identity(self):
        identity, profile, digest = "a" * 64, "b" * 64, "sha256:" + "c" * 64
        image = "python@" + digest
        info = {
            "Id": identity,
            "Image": digest,
            "State": {"Status": "running"},
            "Config": {
                "Image": image,
                "Labels": {"dod.reader.profile": profile},
                "User": "65534:65534",
                "Cmd": ["/usr/bin/sleep", "infinity"],
            },
            "HostConfig": {
                "NetworkMode": "none",
                "ReadonlyRootfs": True,
                "CapDrop": ["ALL"],
                "Privileged": False,
                "SecurityOpt": ["no-new-privileges"],
                "PidsLimit": 20,
                "Memory": 96 * 1024**2,
                "RestartPolicy": {"Name": "unless-stopped"},
            },
            "Mounts": [
                {
                    "Type": "volume",
                    "Name": proxy_source.VOLUME,
                    "RW": False,
                    "Destination": "/data",
                }
            ],
        }
        proxy_source.verify_helper(info, identity, image, profile)
        classic = dict(info, Image="sha256:" + "e" * 64)
        for resolved in (classic["Image"], digest, "invalid"):
            with (
                self.subTest(resolved=resolved),
                patch.object(
                    proxy_source.subprocess,
                    "check_output",
                    side_effect=[json.dumps([classic]).encode(), resolved + "\n"],
                ) as inspect,
            ):
                if resolved == classic["Image"]:
                    self.assertEqual(
                        proxy_source.helper(identity, image, profile), identity
                    )
                else:
                    with self.assertRaises(ValueError):
                        proxy_source.helper(identity, image, profile)
                self.assertEqual(inspect.call_args.args[0][-1], image)
        for path, value in (
            (("Id",), "d" * 64),
            (("Image",), "other"),
            (("State", "Status"), "exited"),
            (("Config", "Labels", "dod.reader.profile"), "other"),
            (("Config", "User"), "0"),
            (("Config", "Entrypoint"), ["sh"]),
            (("HostConfig", "NetworkMode"), "bridge"),
            (("HostConfig", "CapAdd"), ["SYS_ADMIN"]),
            (("HostConfig", "Privileged"), True),
            (("HostConfig", "ReadonlyRootfs"), False),
            (("HostConfig", "SecurityOpt"), []),
            (("Mounts", 0, "Name"), "other"),
            (("Mounts", 0, "RW"), True),
            (("Mounts",), info["Mounts"] * 2),
        ):
            with self.subTest(path=path):
                changed = deepcopy(info)
                item = changed
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(ValueError):
                    proxy_source.verify_helper(changed, identity, image, profile)

    def test_fresh_interpreter_each_time_and_no_fallback_on_failure(self):
        identity = "d" * 64
        with patch.object(
            proxy_source.subprocess,
            "check_output",
            side_effect=[b"1", b"2", OSError, b"3"],
        ) as call:
            for expected in (b"1", b"2"):
                self.assertEqual(
                    proxy_source.query("image", ["test"], False, identity), expected
                )
                self.assertEqual(
                    call.call_args.args[0],
                    [
                        "docker",
                        "exec",
                        "-i",
                        identity,
                        "/usr/local/bin/python",
                        "-IB",
                        "-",
                        "routes",
                        "test",
                    ],
                )
                self.assertIn(b"mode=ro", call.call_args.kwargs["input"])
            with self.assertRaises(OSError):
                proxy_source.query("image", ["test"], False, identity)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(proxy_source.query("image", ["test"], True), b"3")
            cmd = call.call_args.args[0]
            self.assertIn("--network=none", cmd)
            self.assertIn("--user=65534:65534", cmd)
            self.assertIn("times", cmd)
            self.assertNotIn("-v", cmd)


class ProxySourceTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.settings = (
            "practice.example.invalid",
            "entry.practice.example.invalid",
            "room.practice.example.invalid",
            "Assigned employees",
            "practice",
            "registration",
        )
        domain, entry, room, group, prefix, token = self.settings
        self.db.executescript("""
            CREATE TABLE management_instances(id,last_seen);
            CREATE TABLE peer_connections(peer_id,account_id,instance_id);
            CREATE TABLE proxies(cluster_address,account_id,status,disconnected_at,last_seen);
            CREATE TABLE proxy_access_tokens(account_id,id,revoked,expires_at,name);
            CREATE TABLE peers(id,account_id,name,ip,ephemeral,proxy_meta_embedded,proxy_meta_cluster);
            CREATE TABLE groups(id,account_id,name);
            CREATE TABLE services(id,account_id,domain,auth,proxy_cluster,enabled,terminated,pass_host_header,meta_status,mode);
            CREATE TABLE targets(account_id,service_id,target_id,target_type,path,port,enabled,protocol,access_action,
                skip_tls_verify,direct_upstream,custom_headers,path_rewrite,middlewares);
            INSERT INTO management_instances VALUES(1,datetime('now'));
            INSERT INTO peer_connections VALUES(1,1,1);
            INSERT INTO groups VALUES(1,1,'DOD users');
        """)
        self.db.execute(
            "INSERT INTO proxies VALUES(?,1,'connected',NULL,datetime('now'))",
            (domain,),
        )
        self.db.execute(
            "INSERT INTO proxy_access_tokens VALUES(1,?,0,NULL,?)",
            (token, prefix + "-proxy"),
        )
        self.db.execute(
            "INSERT INTO peers VALUES(1,1,'embedded',?,1,1,?)",
            (json.dumps("100.72.1.3"), domain),
        )
        self.db.executemany(
            "INSERT INTO peers VALUES(?,1,?,NULL,0,0,NULL)",
            [(2, prefix + "-broker"), (3, prefix + "-guests")],
        )
        self.db.execute("INSERT INTO groups VALUES(2,1,?)", (group,))
        for i, host in enumerate((entry, room), 1):
            auth = {"bearer_auth": {"enabled": True, "distribution_groups": [i]}}
            self.db.execute(
                "INSERT INTO services VALUES(?,1,?,?,?,1,0,1,'active','http')",
                (i, host, json.dumps(auth), domain),
            )
        self.db.executemany(
            """INSERT INTO targets VALUES(1,?,?,'peer',?,?,1,'https','inherit',0,0,NULL,'',NULL)""",
            [
                (1, 2, "/", 8445),
                (2, 2, "/workspace", 8445),
                (2, 3, "/open", 8444),
                (2, 3, "/", 8443),
            ],
        )
        self.db.commit()

    def test_changed_embedded_source_without_reassignment(self):
        self.assertEqual(proxy_source.resolve(self.db, self.settings), "100.72.1.3")
        self.db.execute("UPDATE peers SET ip=? WHERE id=1", (json.dumps("100.78.2.5"),))
        self.assertEqual(proxy_source.resolve(self.db, self.settings), "100.78.2.5")

    def test_guest_route_readback_uses_actual_tunnel_ip(self):
        name = self.settings[4] + "-guests"
        for address in ("100.72.1.3", "10.10.0.3", "127.0.0.1"):
            self.db.execute("UPDATE peers SET ip=? WHERE id=3", (json.dumps(address),))
            with self.assertRaises(ValueError):
                proxy_source.resolve(self.db, self.settings, with_peers=True)
        self.db.execute("UPDATE peers SET ip=? WHERE id=3", (json.dumps("100.72.1.5"),))
        self.assertEqual(
            proxy_source.resolve(self.db, self.settings, with_peers=True),
            {"ip": "100.72.1.3", "peers": {name: "100.72.1.5"}},
        )

    def second_service(self):
        host, group, peer = (
            "second.practice.example.invalid",
            "Staff B",
            "practice-123-guests",
        )
        args = [*self.settings, host, group, peer]
        self.db.execute("INSERT INTO peers VALUES(4,1,?,NULL,0,0,NULL)", (peer,))
        self.db.execute("INSERT INTO groups VALUES(3,1,?)", (group,))
        auth = {"bearer_auth": {"enabled": True, "distribution_groups": [3]}}
        self.db.execute(
            "INSERT INTO services VALUES(3,1,?,?,?,1,0,1,'active','http')",
            (host, json.dumps(auth), self.settings[0]),
        )
        self.db.executemany(
            "INSERT INTO targets VALUES(1,3,?,'peer',?,?,1,'https','inherit',0,0,NULL,'',NULL)",
            [(2, "/workspace", 8445), (4, "/open", 8444), (4, "/", 8443)],
        )
        self.db.commit()
        return args

    def test_two_desktop_services_must_use_their_own_peer_and_group(self):
        args = self.second_service()
        self.assertEqual(proxy_source.resolve(self.db, args), "100.72.1.3")
        for bad in (self.settings, args[:-1], args + args[-3:]):
            with self.assertRaises(ValueError):
                proxy_source.resolve(self.db, bad)
        for change in (
            "UPDATE targets SET target_id=3 WHERE service_id=3 AND port=8444",
            "UPDATE targets SET target_id=4 WHERE service_id=2 AND port=8443",
            "UPDATE targets SET target_id=4 WHERE service_id=3 AND path='/workspace'",
            "UPDATE services SET auth=(SELECT auth FROM services WHERE id=2) WHERE id=3",
            "INSERT INTO peers SELECT 5,1,name,NULL,0,0,NULL FROM peers WHERE id=4",
            "DELETE FROM services WHERE id=3",
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.db.execute(change)
                proxy_source.resolve(self.db, args)
            self.db.rollback()

    def test_google_subject_matches_only_the_installed_connector(self):
        self.db.executescript("""
            CREATE TABLE connector(id,type);
            INSERT INTO connector VALUES('google-test','google'),('local','local');
        """)
        connector = proxy_source.google_connector(self.db)
        expected = b"\x0a\x03123\x12\x0bgoogle-test"

        def encode(value):
            return base64.urlsafe_b64encode(value).decode().rstrip("=")

        self.assertEqual(
            proxy_source.google_subject(encode(expected), connector), "123"
        )
        for ident in (
            None,
            "bad",
            "........",
            "☃" * 10,
            encode(expected) + "=",
            encode(expected + b"x"),
            encode(expected[:-1]),
            encode(expected.replace(b"123", b"a23")),
            encode(expected.replace(b"google-test", b"google-fake")),
            encode(expected.replace(b"\x0a", b"\x12")),
        ):
            with self.subTest(ident=ident):
                self.assertIsNone(proxy_source.google_subject(ident, connector))
        self.db.execute("INSERT INTO connector VALUES('google-next','google')")
        with self.assertRaises(ValueError):
            proxy_source.google_connector(self.db)

    def test_removal_reports_only_salted_outstanding_google_subjects_and_checks_peers(
        self,
    ):
        args = self.second_service()
        retired = args[-1]
        self.db.executescript("""
            CREATE TABLE users(id,account_id,role,is_service_user,blocked,pending_approval,auto_groups);
            UPDATE peers SET ip='"100.72.1.5"' WHERE id=3;
            UPDATE peers SET ip='"100.72.1.6"' WHERE id=4;
        """)
        for uid, groups in ((b"123", "[1,2]"), (b"456", "[1,3]")):
            ident = (
                base64.urlsafe_b64encode(b"\x0a\x03" + uid + b"\x12\x0bgoogle-test")
                .decode()
                .rstrip("=")
            )
            self.db.execute(
                "INSERT INTO users VALUES(?,1,'user',0,0,0,?)", (ident, groups)
            )

        def read(peer=retired):
            return proxy_source.resolve(
                self.db,
                self.settings,
                with_peers=True,
                connector="google-test",
                retired=[peer],
            )

        self.db.execute("DELETE FROM services WHERE id=3")
        self.db.execute("DELETE FROM targets WHERE service_id=3")
        with self.assertRaisesRegex(ValueError, "guest peer remains"):
            read()
        self.db.execute("DELETE FROM peers WHERE id=4")
        for groups, blocked, expected in [
            ("[1,3]", 0, True),
            ("[1,3]", 1, True),
            ("[]", 0, True),
            ("[]", 1, False),
        ]:
            self.db.execute(
                "UPDATE users SET auto_groups=?,blocked=? WHERE rowid=2",
                (groups, blocked),
            )
            report = read()
            nonce = report["nonce"]

            def ref(uid, nonce=nonce):
                return hashlib.sha256(f"{nonce}:retirement:{uid}".encode()).hexdigest()

            self.assertIn(ref("123"), report["outstanding"])
            self.assertEqual(ref("456") in report["outstanding"], expected)
        self.db.execute("DELETE FROM users WHERE rowid=2")
        report = read()
        self.assertEqual(len(report["outstanding"]), 1)
        self.assertEqual(report["absent"], [retired])
        self.assertTrue(all(report["owners"].values()))
        for bad in ("practice-guests", "practice-3-guests", "wrong-123-guests"):
            with self.assertRaises(ValueError):
                read(bad)

    def test_membership_is_per_route_with_independent_removal_and_no_raw_ids(self):
        args = self.second_service()
        self.db.executescript("""
            CREATE TABLE users(id,account_id,role,is_service_user,blocked,pending_approval,auto_groups);
            UPDATE peers SET ip='"100.72.1.5"' WHERE id=3;
            UPDATE peers SET ip='"100.72.1.6"' WHERE id=4;
        """)
        first, second = "practice-guests", args[-1]
        identifiers = []
        for group, uid in enumerate(("111222333", "444555666"), 2):
            raw = b"\x0a\x09" + uid.encode() + b"\x12\x0bgoogle-test"
            ident = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            identifiers.append(ident)
            self.db.execute(
                "INSERT INTO users VALUES(?,1,'user',0,0,0,?)",
                (ident, json.dumps([group, 1])),
            )
        self.db.commit()

        def inspect():
            result = proxy_source.resolve(
                self.db, args, with_peers=True, connector="google-test"
            )
            for value in (*identifiers, "111222333", "444555666"):
                self.assertNotIn(value, json.dumps(result))
            nonce = result["nonce"]

            def digest(peer, uid):
                return hashlib.sha256(f"{nonce}:{peer}:{uid}".encode()).hexdigest()

            self.assertEqual(result["owners"][first], digest(first, "111222333"))
            return (
                result["owners"][second],
                digest(second, "444555666"),
                digest(second, "111222333"),
            )

        original, expected, _ = inspect()
        self.assertEqual(original, expected)
        self.assertNotEqual(inspect()[0], original)
        for change in (
            "UPDATE users SET blocked=1",
            "UPDATE users SET pending_approval=1",
            "UPDATE users SET is_service_user=1",
            "UPDATE users SET role='owner'",
            "UPDATE users SET id='other'",
            "UPDATE users SET auto_groups='[3]'",
            "UPDATE users SET auto_groups='[3,1,1]'",
            "UPDATE users SET auto_groups='[1,3,4]'",
            "DELETE FROM users",
            "INSERT INTO users SELECT * FROM users",
        ):
            with self.subTest(change=change):
                self.db.execute(change + " WHERE rowid=2")
                self.assertIsNone(inspect()[0])
                self.db.rollback()
        # One valid Google account may have several explicit desktop groups.
        self.db.execute("DELETE FROM users WHERE rowid=2")
        self.db.execute("UPDATE users SET auto_groups='[3,1,2]'")
        shared, _, expected = inspect()
        self.assertEqual(shared, expected)

    def test_timing_requires_one_unblocked_member_and_verified_route(self):
        # No email, identifier, credential or session columns are needed.
        self.db.executescript("""
            CREATE TABLE users(account_id,role,is_service_user,blocked,pending_approval,auto_groups,last_login);
            INSERT INTO users VALUES(1,'user',0,0,0,'[2,1]','2026-01-01 00:01:00+00:00');
            INSERT INTO users VALUES(1,'user',0,0,0,'[1,3]','2026-01-01 00:00:00+00:00');
            INSERT INTO users VALUES(1,'owner',0,0,0,'[]',NULL);
            INSERT INTO users VALUES(2,'user',0,0,0,'[1,2]','2026-01-02 00:00:00+00:00');
            INSERT INTO users VALUES(1,'user',1,0,0,'[]','2026-01-02 00:00:00+00:00');
        """)
        self.assertEqual(
            proxy_source.logins(self.db, self.settings), [1767225660, 1767225600]
        )
        for change in (
            "UPDATE users SET blocked=1",
            "UPDATE users SET pending_approval=1",
            "UPDATE users SET role='admin'",
            "UPDATE users SET last_login='invalid'",
            "UPDATE users SET auto_groups='[2]'",
            "UPDATE users SET auto_groups='[1,2,3]'",
            "DELETE FROM users",
            "INSERT INTO users SELECT * FROM users",
            "UPDATE services SET enabled=0",
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                try:
                    self.db.execute(change)
                    proxy_source.logins(self.db, self.settings)
                finally:
                    self.db.rollback()

    def test_stale_or_ambiguous_identity_and_route_changes_fail_closed(self):
        for change in (
            "UPDATE management_instances SET last_seen=datetime('now','-5 minutes')",
            "UPDATE proxies SET last_seen=datetime('now','-5 minutes')",
            "UPDATE proxies SET status='disconnected'",
            "UPDATE proxy_access_tokens SET revoked=1",
            "UPDATE proxy_access_tokens SET id='other'",
            "UPDATE peers SET proxy_meta_embedded=0",
            "UPDATE peer_connections SET account_id=2",
            "INSERT INTO peer_connections SELECT * FROM peer_connections",
            "UPDATE services SET pass_host_header=0 WHERE id=1",
            "UPDATE services SET auth=(SELECT auth FROM services WHERE id=1) WHERE id=2",
            "UPDATE targets SET protocol='http'",
            "UPDATE targets SET skip_tls_verify=1",
            "UPDATE targets SET direct_upstream=1",
            "UPDATE targets SET custom_headers='{}'",
            "UPDATE targets SET target_id=2 WHERE port=8443",
            "INSERT INTO targets SELECT * FROM targets WHERE port=8444",
            "DELETE FROM targets WHERE path='/workspace'",
        ):
            with self.subTest(change=change):
                self.db.execute(change)
                with self.assertRaises(ValueError):
                    proxy_source.resolve(self.db, self.settings)
                self.db.rollback()
