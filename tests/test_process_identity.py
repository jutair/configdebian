import os
import unittest
from pathlib import Path
from unittest.mock import patch

from core.process_identity import (
    ProcessIdentityError,
    _get_process_identity,
    _verify_process_identity,
)


class TestProcessIdentity(unittest.TestCase):

    def test_ep001_current_process_identity(self):
        identity = _get_process_identity()

        self.assertEqual(identity["pid"], os.getpid())
        self.assertGreater(identity["process_start_ticks"], 0)
        self.assertTrue(identity["boot_id"])

    def test_ep002_explicit_pid_identity(self):
        identity = _get_process_identity(os.getpid())

        self.assertEqual(identity["pid"], os.getpid())
        self.assertGreater(identity["process_start_ticks"], 0)
        self.assertTrue(identity["boot_id"])

    def test_ep003_nonexistent_pid(self):
        with self.assertRaises(ProcessIdentityError):
            _get_process_identity(999999999)

    def test_ep004_invalid_pid(self):
        for pid in (0, -1, -100):
            with self.subTest(pid=pid):
                with self.assertRaises(ProcessIdentityError):
                    _get_process_identity(pid)

    def test_ep005_identity_matches(self):
        identity = {
            "pid": 1234,
            "process_start_ticks": 5678,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        self.assertTrue(
            _verify_process_identity(identity, identity.copy())
        )

    def test_ep006_detects_pid_reuse(self):
        expected = {
            "pid": 1234,
            "process_start_ticks": 5678,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        current = {
            "pid": 1234,
            "process_start_ticks": 9999,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        self.assertFalse(
            _verify_process_identity(expected, current)
        )

    def test_ep007_detects_boot_change(self):
        expected = {
            "pid": 1234,
            "process_start_ticks": 5678,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        current = {
            "pid": 1234,
            "process_start_ticks": 5678,
            "boot_id": "22222222-2222-4222-8222-222222222222",
        }

        self.assertFalse(
            _verify_process_identity(expected, current)
        )

    def test_ep008_invalid_identity_fails_closed(self):
        invalid_identities = [
            {},
            {"pid": 1234},
            {
                "pid": 0,
                "process_start_ticks": 5678,
                "boot_id": "11111111-1111-4111-8111-111111111111",
            },
            {
                "pid": 1234,
                "process_start_ticks": -1,
                "boot_id": "11111111-1111-4111-8111-111111111111",
            },
            {
                "pid": 1234,
                "process_start_ticks": 5678,
                "boot_id": "",
            },
        ]

        for identity in invalid_identities:
            with self.subTest(identity=identity):
                with self.assertRaises(ProcessIdentityError):
                    _verify_process_identity(identity, identity)

    def test_ep009_process_stat_with_spaces_and_parentheses(self):
        pid = os.getpid()

        stat_content = (
            f"{pid} (test process (worker)) S "
            + " ".join(["1"] * 18)
            + " 987654 "
            + " ".join(["1"] * 5)
        )

        boot_id = "11111111-1111-4111-8111-111111111111"

        original_read_text = Path.read_text

        def fake_read_text(path, *args, **kwargs):
            if str(path) == f"/proc/{pid}/stat":
                return stat_content

            if str(path) == "/proc/sys/kernel/random/boot_id":
                return boot_id

            return original_read_text(path, *args, **kwargs)

        with patch(
            "pathlib.Path.read_text",
            new=fake_read_text,
        ):
            identity = _get_process_identity(pid)

        self.assertEqual(identity["pid"], pid)
        self.assertEqual(identity["process_start_ticks"], 987654)
        self.assertEqual(identity["boot_id"], boot_id)

    def test_ep010_proc_access_failure(self):
        with patch(
            "pathlib.Path.read_text",
            side_effect=PermissionError("Access denied"),
        ):
            with self.assertRaises(ProcessIdentityError):
                _get_process_identity(os.getpid())

    def test_ep011_detects_different_pid(self):
        expected = {
            "pid": 1234,
            "process_start_ticks": 5678,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        current = {
            "pid": 5678,
            "process_start_ticks": 5678,
            "boot_id": "11111111-1111-4111-8111-111111111111",
        }

        self.assertFalse(
            _verify_process_identity(expected, current)
        )


if __name__ == "__main__":
    unittest.main()
