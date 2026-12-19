import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.lock_manager import LockManager, LockError, LockTimeoutError


class TestLockManagerCloseConcurrency(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.lock_dir = Path(self.temp_dir.name) / "locks"
        self.manager = LockManager(lock_dir=self.lock_dir)

    def tearDown(self):
        self.manager.close()
        self.temp_dir.cleanup()

    def test_close_during_active_lock_preserves_lock(self):
        contender = LockManager(lock_dir=self.lock_dir)

        try:
            with self.manager.resource("network"):
                self.manager.close()

                with self.assertRaises(LockTimeoutError):
                    with contender.resource("network", timeout=0):
                        pass

            # Após liberar o lock original, outro gerenciador
            # deve conseguir adquiri-lo.
            with contender.resource("network", timeout=0):
                pass

        finally:
            contender.close()

    def test_multiple_threads_can_close_simultaneously(self):
        fd = self.manager._lock_dir_fd
        thread_count = 10
        barrier = threading.Barrier(thread_count)
        errors = []

        def worker():
            try:
                barrier.wait(timeout=5)
                self.manager.close()
            except Exception as exc:
                errors.append(repr(exc))

        threads = [
            threading.Thread(target=worker)
            for _ in range(thread_count)
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=5)

        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [])
        self.assertIsNone(self.manager._lock_dir_fd)

        with self.assertRaises(OSError):
            import os
            os.fstat(fd)

    def test_close_racing_with_new_acquisitions(self):
        stop_event = threading.Event()
        errors = []
        unexpected = []

        def worker():
            while not stop_event.is_set():
                try:
                    with self.manager.resource(
                        "network",
                        timeout=1,
                    ):
                        pass

                except LockError:
                    # Esperado quando close() vence a corrida.
                    break

                except Exception as exc:
                    unexpected.append(repr(exc))
                    break

        threads = [
            threading.Thread(target=worker)
            for _ in range(4)
        ]

        for thread in threads:
            thread.start()

        self.manager.close()
        stop_event.set()

        for thread in threads:
            thread.join(timeout=5)

        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(unexpected, [])
        self.assertIsNone(self.manager._lock_dir_fd)

    def test_close_does_not_interrupt_existing_lock_context(self):
        entered = threading.Event()
        release = threading.Event()
        errors = []

        def worker():
            try:
                with self.manager.resource("database"):
                    entered.set()

                    if not release.wait(timeout=5):
                        raise TimeoutError("Teste excedeu o prazo")

            except Exception as exc:
                errors.append(repr(exc))

        thread = threading.Thread(target=worker)
        thread.start()

        self.assertTrue(entered.wait(timeout=5))

        self.manager.close()

        # O contexto que já adquiriu o lock deve continuar válido.
        release.set()
        thread.join(timeout=5)

        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
