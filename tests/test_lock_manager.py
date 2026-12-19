import os
import stat
import tempfile
import threading
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

from core.lock_manager import (
    LockManager,
    LockTimeoutError,
    LockSecurityError,
)


class TestLockManager(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lock_dir = Path(self.temp.name) / "locks"
        self.manager = LockManager(self.lock_dir)

    def tearDown(self):
        # O LockManager mantém um descritor persistente do diretório.
        # Fechá-lo antes de remover o diretório temporário evita
        # vazamento de descritores entre os testes.
        try:
            self.manager.close()
        finally:
            self.temp.cleanup()

    def test_operation_lock(self):
        operation_id = str(uuid.uuid4())

        with self.manager.operation(operation_id):
            self.assertTrue(
                (
                    self.lock_dir /
                    f"operation-{operation_id}.lock"
                ).exists()
            )

    def test_resource_lock(self):
        with self.manager.resource("pki"):
            self.assertTrue(
                (self.lock_dir / "resource-pki.lock").exists()
            )

    def test_timeout(self):
        with self.manager.resource("pki"):
            with self.assertRaises(LockTimeoutError):
                with self.manager.resource("pki", timeout=0):
                    pass

    def test_different_resources(self):
        with self.manager.resource("pki"):
            with self.manager.resource("dns", timeout=0):
                self.assertTrue(True)

    def test_invalid_uuid(self):
        with self.assertRaises(ValueError):
            self.manager.operation("invalid-uuid")

    def test_invalid_resource(self):
        with self.assertRaises(ValueError):
            self.manager.resource("../outside")

    def test_symlink_protection(self):
        target = self.lock_dir / "target"
        target.touch()

        link = self.lock_dir / "resource-pki.lock"
        link.symlink_to(target)

        with self.assertRaises(LockSecurityError):
            with self.manager.resource("pki"):
                pass

    def test_directory_permissions(self):
        os.chmod(self.lock_dir, 0o755)

        with self.assertRaises(LockSecurityError):
            LockManager(self.lock_dir)

    def test_release_after_exception(self):
        with self.assertRaises(RuntimeError):
            with self.manager.resource("pki"):
                raise RuntimeError("Simulated failure")

        with self.manager.resource("pki", timeout=0):
            self.assertTrue(True)

    def test_acquire_multiple_resources_sorted(self):
        operation_id = str(uuid.uuid4())

        original_resource = self.manager.resource
        acquired_order = []

        def tracked_resource(name, timeout=10.0):
            acquired_order.append(name)
            return original_resource(name, timeout)

        with patch.object(
            self.manager,
            "resource",
            side_effect=tracked_resource,
        ):
            with self.manager.acquire(
                operation_id,
                resources=["openvpn", "pki", "dns"],
            ):
                self.assertTrue(True)

        self.assertEqual(
            acquired_order,
            ["dns", "openvpn", "pki"],
        )

    def test_acquire_releases_partial_locks_on_timeout(self):
        operation_id = str(uuid.uuid4())

        with self.manager.resource("pki"):

            with self.assertRaises(LockTimeoutError):
                with self.manager.acquire(
                    operation_id,
                    resources=["pki", "dns"],
                    timeout=0,
                ):
                    pass

            with self.manager.resource("dns", timeout=0):
                self.assertTrue(True)

        with self.manager.operation(operation_id, timeout=0):
            self.assertTrue(True)

    def test_acquire_rejects_duplicate_resources(self):
        with self.assertRaises(ValueError):
            with self.manager.acquire(
                str(uuid.uuid4()),
                resources=["pki", "pki"],
            ):
                pass

    def test_file_descriptor_closed_after_security_error(self):
        lock_file = self.lock_dir / "insecure.lock"
        lock_file.touch()
        os.chmod(lock_file, 0o644)

        original_open = os.open
        opened_fds = []

        def tracked_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            opened_fds.append(fd)
            return fd

        with patch(
            "core.lock_manager.os.open",
            side_effect=tracked_open,
        ):
            with self.assertRaises(LockSecurityError):
                self.manager._open_lock_file("insecure.lock")

        self.assertEqual(len(opened_fds), 1)

        with self.assertRaises(OSError):
            os.fstat(opened_fds[0])

    def test_intermediate_symlink_protection(self):
        real_parent = Path(self.temp.name) / "real"
        real_parent.mkdir()

        symlink_parent = Path(self.temp.name) / "linked"
        symlink_parent.symlink_to(real_parent)

        unsafe_lock_dir = symlink_parent / "locks"

        with self.assertRaises(LockSecurityError):
            LockManager(unsafe_lock_dir)

        self.assertFalse(
            (real_parent / "locks").exists(),
            "Lock directory must not be created through a symlink",
        )

    def test_invalid_timeout_values(self):
        invalid_values = [
            -1,
            float("nan"),
            float("inf"),
            float("-inf"),
            "10",
            True,
        ]

        for value in invalid_values:
            with self.subTest(timeout=value):
                with self.assertRaises(ValueError):
                    with self.manager.operation(
                        str(uuid.uuid4()),
                        timeout=value,
                    ):
                        pass

    def test_invalid_retry_interval_values(self):
        invalid_values = [
            0,
            -1,
            float("nan"),
            float("inf"),
            float("-inf"),
            "0.05",
            True,
        ]

        for value in invalid_values:
            with self.subTest(retry_interval=value):
                with self.assertRaises(ValueError):
                    LockManager(
                        self.lock_dir,
                        retry_interval=value,
                    )

    def test_lock_file_permissions_are_exact(self):
        lock_file = self.lock_dir / "resource-pki.lock"

        with self.manager.resource("pki"):
            mode = stat.S_IMODE(
                lock_file.stat().st_mode
            )

            self.assertEqual(mode, 0o600)

    def test_reject_insecure_lock_file_permissions(self):
        lock_file = self.lock_dir / "resource-pki.lock"
        lock_file.touch()
        os.chmod(lock_file, 0o400)

        with self.assertRaises(LockSecurityError):
            with self.manager.resource("pki"):
                pass

    def test_reject_lock_file_with_multiple_hard_links(self):
        lock_file = self.lock_dir / "resource-pki.lock"
        lock_file.touch()
        os.chmod(lock_file, 0o600)

        second_link = self.lock_dir / "resource-pki-copy"
        os.link(lock_file, second_link)

        with self.assertRaises(LockSecurityError):
            with self.manager.resource("pki"):
                pass

    # ========================================================
    # TESTES DE CONCORRÊNCIA ENTRE THREADS
    # ========================================================

    def test_exclusive_lock_between_threads(self):
        """
        Verifica se duas threads respeitam o mesmo lock.
        """
        started = threading.Event()
        results = []

        def worker():
            started.set()

            try:
                with self.manager.resource("pki", timeout=0.3):
                    results.append("acquired")

            except LockTimeoutError:
                results.append("timeout")

        with self.manager.resource("pki"):
            thread = threading.Thread(target=worker)
            thread.start()

            self.assertTrue(started.wait(timeout=2))

            thread.join(timeout=3)

            self.assertFalse(
                thread.is_alive(),
                "Thread não terminou dentro do prazo",
            )

        self.assertEqual(results, ["timeout"])

        # Depois da liberação, outra aquisição deve funcionar.
        with self.manager.resource("pki", timeout=0):
            self.assertTrue(True)

    def test_different_resources_between_threads(self):
        """
        Verifica se threads conseguem trabalhar simultaneamente
        com recursos diferentes.
        """
        barrier = threading.Barrier(2)
        errors = []

        def worker():
            try:
                with self.manager.resource("dns", timeout=2):
                    barrier.wait(timeout=3)

            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()

        try:
            with self.manager.resource("pki", timeout=2):
                barrier.wait(timeout=3)

        except BaseException as exc:
            errors.append(exc)

        thread.join(timeout=4)

        self.assertFalse(
            thread.is_alive(),
            "Thread não terminou dentro do prazo",
        )

        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
