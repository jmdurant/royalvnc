"""Safety checks for the isolated two-guest harness. No actual VM access."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import offline_pair as pair


class OfflinePairTests(unittest.TestCase):
    def test_kernel_pin_compares_booted_release_and_metapackage_before_browser(self):
        def response(abi):
            return [
                abi + "+deb13-cloud-arm64",
                "installed " + abi + "-1",
                "installed " + abi + "-1",
            ]

        first, second = response("6.12.11"), response("6.12.10")
        releases = [first[0], second[0]]
        with patch.object(pair, "run", side_effect=[first, second]) as command:
            pair.check_kernels(["540", "541"], releases)
            for call in command.call_args_list:
                subprocess.run(
                    ["bash", "-n"],
                    input=pair.CHECK + call.args[1],
                    text=True,
                    check=True,
                )
        for wrong in (first, second[:-1], second[:2] + [first[2]], [second[0], "", ""]):
            with (
                patch.object(pair, "run", side_effect=[first, wrong]),
                self.assertRaises(RuntimeError),
            ):
                pair.check_kernels(["540", "541"], releases)

    def test_memory_samples_require_the_matching_process_and_complete_counts(self):
        fields = (
            "Rss: 10000 kB\nAnonHugePages: 4096 kB\nSwap: 0 kB\nPrivate_Dirty: 0 kB"
        )
        args = b"kvm\0-id\x00124\0"
        with (
            patch.object(pair.Path, "read_text", side_effect=["123", fields, "123"]),
            patch.object(pair.Path, "read_bytes", return_value=args),
        ):
            self.assertEqual(
                pair.memory_sample("124"),
                {"Rss": 10000, "AnonHugePages": 4096, "Swap": 0},
            )
        for cmd, stats, pid in (
            (args, fields, "124"),
            (b"kvm\0-id\x00125\0", fields, "123"),
            (args, "Rss: 1 kB", "123"),
        ):
            with (
                self.subTest(cmd=cmd, pid=pid),
                patch.object(pair.Path, "read_text", side_effect=["123", stats, pid]),
                patch.object(pair.Path, "read_bytes", return_value=cmd),
                self.assertRaises(RuntimeError),
            ):
                pair.memory_sample("124")

    def test_missing_memory_read_does_not_mask_a_failed_observation(self):
        with (
            patch.object(pair, "run", side_effect=RuntimeError("no browser probe")),
            patch.object(
                pair, "memory_sample", side_effect=FileNotFoundError
            ) as sample,
            self.assertRaisesRegex(RuntimeError, "no browser probe"),
        ):
            pair.measure(["124", "125"], "initial", memory=True)
        self.assertEqual(sample.call_count, 2)

    def test_browser_pair_requires_exact_packages_executables_and_distinct_hosts(self):
        def response(version, key):
            return [f"installed {version}-1"] * 3 + [
                f"Chromium {version} Debian",
                key * 64,
            ]

        a, b = response("12", "a"), response("11", "b")
        with patch.object(pair, "run", side_effect=[a, b]):
            pair.check_browsers(["124", "125"], ["12-1", "11-1"])
        for wrong in (
            a,
            b[:-1],
            response("11", "a"),
            [*b[:3], a[3], b[4]],
            [b[0], a[1], *b[2:]],
        ):
            with (
                self.subTest(result=wrong),
                patch.object(pair, "run", side_effect=[a, wrong]),
                self.assertRaises(RuntimeError),
            ):
                pair.check_browsers(["124", "125"], ["12-1", "11-1"])

    def test_guest_exec_requires_an_offline_clone(self):
        clean = "name: dod-pair-124\nonboot: 0\nserial0: socket\n"
        with patch.object(pair.subprocess, "check_output") as config:
            config.return_value = clean
            pair.verify("124")
            for bad in (
                "name: dod-pair-125\nonboot: 0",
                "name: dod-pair-124\nonboot: 1",
                clean + "net0: virtio=lab",
                clean + "net5: virtio=lab",
                clean + "hostpci0: test",
                clean + "usb1: test",
                clean + "args: custom",
                clean + "serial0: /dev/tty0",
                clean + "hookscript: custom",
                clean + "virtiofs0: shared",
                clean + "template: 1",
            ):
                config.return_value = bad
                with self.subTest(config=bad), self.assertRaises(RuntimeError):
                    pair.verify("124")
            with self.assertRaises(RuntimeError):
                pair.verify("-1")

    def test_all_guest_programs_parse(self):
        for task in (
            pair.PREPARE,
            pair.START,
            pair.STOP,
            pair.OBSERVE,
            pair.CLEANUP,
            pair.PROVIDER,
        ):
            with self.subTest(step=task.splitlines()[1]):
                subprocess.run(
                    ["bash", "-n"], input=pair.CHECK + task, text=True, check=True
                )

    def test_wait_handles_slow_cloud_init_without_starting_a_vm(self):
        with (
            patch.object(pair, "verify"),
            patch.object(
                pair.subprocess, "check_output", return_value="status: running"
            ),
            patch.object(
                pair, "run", side_effect=[RuntimeError("boot"), [], []]
            ) as guest,
            patch.object(pair.time, "sleep") as pause,
        ):
            pair.wait_for_pair(["124", "125"])
            self.assertEqual(guest.call_count, 3)
            pause.assert_called_once_with(4)
        with (
            patch.object(pair, "verify"),
            patch.object(
                pair.subprocess, "check_output", return_value="status: stopped"
            ),
            patch.object(pair, "run") as guest,
            self.assertRaises(RuntimeError),
        ):
            pair.wait_for_pair(["124", "125"])
        guest.assert_not_called()

    def test_shutdown_requires_both_profiles_clean_and_verifies_power_state(self):
        with (
            patch.object(pair, "verify"),
            patch.object(pair, "run", side_effect=[[], RuntimeError("busy")]),
            patch.object(pair.subprocess, "run") as power,
            self.assertRaises(RuntimeError),
        ):
            pair.shutdown(["124", "125"])
        power.assert_not_called()
        with (
            patch.object(pair, "verify"),
            patch.object(pair, "run", return_value=[]),
            patch.object(pair.subprocess, "run") as power,
            patch.object(
                pair.subprocess, "check_output", return_value="status: stopped"
            ),
        ):
            pair.shutdown(["124", "125"])
            self.assertEqual(
                [call.args[0] for call in power.call_args_list],
                [["qm", "shutdown", vm, "--timeout", "90"] for vm in ("124", "125")],
            )

    def test_cleanup_failure_on_one_guest_still_cleans_the_other(self):
        cleared = []

        def run(vm, command):
            if command == pair.PREPARE:
                return [vm] * 3
            if command == pair.CLEANUP:
                cleared.append(vm)
                if vm == "125":
                    raise RuntimeError("Simulated guest shutdown")

        with (
            patch.object(pair, "run", side_effect=run),
            patch.object(pair, "measure", side_effect=ValueError("Observation failed")),
            self.assertRaisesRegex(RuntimeError, "cleanup"),
        ):
            pair.check(["124", "125"])
        self.assertEqual(cleared, ["125", "124"])

    def test_agent_failure_cannot_log_credentials(self):
        with (
            patch.object(pair, "verify"),
            patch.object(
                pair.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    [],
                    0,
                    stdout=b'{"exitcode":1,"out-data":"private","err-data":"private"}',
                ),
            ),
            self.assertRaisesRegex(RuntimeError, "^VM 125 failed at observe$"),
        ):
            pair.run("125", pair.OBSERVE)

    def test_preserve_other_result_when_one_times_out(self):
        def result(vm, script):
            if vm == "124":
                raise RuntimeError("VM 124 failed at observe (staff timeout)")
            return [
                "private token",
                "private invocation",
                "700-950-canvas",
                "3145728",
                "2200",
            ]

        text = io.StringIO()
        with (
            patch.object(pair, "run", side_effect=result),
            redirect_stdout(text),
            self.assertRaisesRegex(RuntimeError, "staff timeout"),
        ):
            pair.measure(["124", "125"], "parallel")
        self.assertIn("VM 125 parallel canvas", text.getvalue())
        self.assertIn("service to probe 2200 ms", text.getvalue())
        self.assertNotIn("private", text.getvalue())

    def test_probe_exposes_only_fixed_failure_categories(self):
        for code, category in [
            (41, "browser storage"),
            (42, "staff timeout"),
            (43, "staff state"),
            (44, "renderer"),
            (45, "browser probe"),
            (46, "network service crash"),
            (47, "no browser probe"),
        ]:
            data = json.dumps(
                {"exitcode": code, "out-data": "private", "err-data": "private"}
            ).encode()
            with (
                self.subTest(code=code),
                patch.object(pair, "verify"),
                patch.object(
                    pair.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0, stdout=data),
                ),
                self.assertRaisesRegex(RuntimeError, category) as err,
            ):
                pair.run("125", pair.OBSERVE)
            self.assertNotIn("private", str(err.exception))
