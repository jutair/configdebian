import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.lock_manager import LockManager


class TestLockManagerForkThreads(unittest.TestCase):

    @unittest.skipUnless(hasattr(os, "fork"), "Requer suporte a fork")
    def test_fork_during_concurrent_lock_activity(self):
        with TemporaryDirectory() as temp_dir:
            manager = LockManager(
                lock_dir=Path(temp_dir) / "locks"
            )

            stop_event = threading.Event()
            errors = []

            def worker(worker_id):
                index = 0

                while not stop_event.is_set():
                    resource = f"resource-{index % 4}"

                    try:
                        with manager.resource(resource, timeout=2):
                            time.sleep(0.002)
                    except Exception as exc:
                        errors.append((worker_id, repr(exc)))
                        stop_event.set()

                    index += 1

            threads = [
                threading.Thread(target=worker, args=(i,))
                for i in range(4)
            ]

            for thread in threads:
                thread.start()

            time.sleep(0.2)

            read_fd, write_fd = os.pipe()

            try:
                pid = os.fork()

                if pid == 0:
                    try:
                        os.close(read_fd)
                        os.write(write_fd, b"child-ok")
                    finally:
                        os.close(write_fd)
                        os._exit(0)

                os.close(write_fd)
                write_fd = -1

                result = os.read(read_fd, 100)
                _, status = os.waitpid(pid, 0)

                self.assertEqual(result, b"child-ok")
                self.assertEqual(os.waitstatus_to_exitcode(status), 0)

            finally:
                os.close(read_fd)

                if write_fd >= 0:
                    os.close(write_fd)

                stop_event.set()

                for thread in threads:
                    thread.join(timeout=5)

            self.assertFalse(
                any(thread.is_alive() for thread in threads),
                "Uma ou mais threads ficaram bloqueadas."
            )

            self.assertEqual(errors, [], f"Erros encontrados: {errors}")


if __name__ == "__main__":
    unittest.main()
