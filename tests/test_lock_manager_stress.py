import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import core.lock_manager as lock_module
from core.lock_manager import LockManager


class TestLockManagerStress(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.manager = LockManager(
            lock_dir=Path(self.temp_dir.name) / "locks"
        )

    def tearDown(self):
        self.manager.close()
        self.temp_dir.cleanup()

    def test_concurrent_acquisition_and_exception_cleanup(self):
        thread_count = 8
        iterations = 50

        barrier = threading.Barrier(thread_count)
        errors = []

        def worker(worker_id):
            try:
                barrier.wait(timeout=5)

                for i in range(iterations):
                    resource = f"resource-{i % 4}"

                    try:
                        with self.manager.resource(resource, timeout=5):
                            if i % 10 == 0:
                                raise RuntimeError("exception de teste")
                    except RuntimeError as exc:
                        if str(exc) != "exception de teste":
                            raise

            except Exception as exc:
                errors.append((worker_id, repr(exc)))

        threads = [
            threading.Thread(target=worker, args=(i,))
            for i in range(thread_count)
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=30)

        self.assertFalse(
            any(thread.is_alive() for thread in threads),
            "Uma ou mais threads não terminaram."
        )

        self.assertEqual(errors, [], f"Erros nas threads: {errors}")

        with lock_module._FD_REGISTRY_LOCK:
            self.assertEqual(
                len(lock_module._ACTIVE_LOCK_FDS),
                0,
                "Existem descritores de lock não liberados."
            )

        for i in range(4):
            with self.manager.resource(f"resource-{i}", timeout=0):
                pass


if __name__ == "__main__":
    unittest.main()
