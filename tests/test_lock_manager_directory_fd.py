import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.lock_manager import LockManager, LockError


class TestLockManagerDirectoryFD(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.lock_dir = self.base / "locks"

        self.manager = LockManager(lock_dir=self.lock_dir)

    def tearDown(self):
        self.manager.close()
        self.temp_dir.cleanup()

    def test_directory_descriptor_is_persistent(self):
        fd = self.manager._lock_dir_fd

        self.assertIsNotNone(fd)
        self.assertGreaterEqual(fd, 0)
        self.assertTrue(os.fstat(fd))

    def test_lock_file_is_created_in_validated_directory(self):
        with self.manager.resource("network"):
            pass

        lock_file = self.lock_dir / "resource-network.lock"

        self.assertTrue(lock_file.exists())
        self.assertEqual(lock_file.stat().st_mode & 0o777, 0o600)

    def test_renamed_directory_does_not_redirect_lock_file(self):
        renamed_dir = self.base / "locks-renamed"
        replacement_dir = self.base / "locks"

        self.lock_dir.rename(renamed_dir)
        replacement_dir.mkdir(mode=0o700)

        with self.manager.resource("network"):
            pass

        original_lock = renamed_dir / "resource-network.lock"
        replacement_lock = replacement_dir / "resource-network.lock"

        self.assertTrue(original_lock.exists())
        self.assertFalse(replacement_lock.exists())

    def test_close_releases_directory_descriptor(self):
        fd = self.manager._lock_dir_fd

        self.manager.close()

        self.assertIsNone(self.manager._lock_dir_fd)

        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_close_is_idempotent(self):
        self.manager.close()
        self.manager.close()

        self.assertIsNone(self.manager._lock_dir_fd)

    def test_closed_manager_rejects_new_acquisitions(self):
        self.manager.close()

        with self.assertRaises(LockError):
            with self.manager.resource("network"):
                pass

    def test_context_manager_closes_descriptor(self):
        manager = LockManager(
            lock_dir=self.base / "context-locks"
        )

        fd = manager._lock_dir_fd

        with manager:
            self.assertIsNotNone(manager._lock_dir_fd)

        self.assertIsNone(manager._lock_dir_fd)

        with self.assertRaises(OSError):
            os.fstat(fd)


if __name__ == "__main__":
    unittest.main()
