import tempfile
import threading
import time
import unittest
import uuid

from pathlib import Path

from core.lock_manager import (
    LockManager,
    LockTimeoutError,
)


class TestLockManagerTimeout(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lock_dir = Path(self.temp.name) / "locks"
        self.manager = LockManager(self.lock_dir)

    def tearDown(self):
        self.temp.cleanup()

    def test_zero_timeout_when_lock_is_free(self):
        """
        Timeout zero deve permitir aquisição imediata
        quando o lock está livre.
        """

        with self.manager.resource("pki", timeout=0):
            self.assertTrue(True)

    def test_zero_timeout_when_lock_is_occupied(self):
        """
        Timeout zero deve falhar imediatamente
        quando o lock está ocupado.
        """

        with self.manager.resource("pki"):

            start = time.monotonic()

            with self.assertRaises(LockTimeoutError):
                with self.manager.resource("pki", timeout=0):
                    pass

            elapsed = time.monotonic() - start

            self.assertLess(
                elapsed,
                0.1,
                f"Timeout zero demorou {elapsed:.4f}s",
            )

    def test_extremely_large_timeout_validation(self):
        """
        Valores extremamente grandes não devem provocar
        overflow durante a validação.
        """

        with self.assertRaises(ValueError):
            with self.manager.resource(
                "pki",
                timeout=1e308,
            ):
                pass

    def test_extremely_large_retry_interval_validation(self):
        """
        Intervalos extremamente grandes devem ser rejeitados
        para evitar problemas em time.sleep().
        """

        with self.assertRaises(ValueError):
            LockManager(
                self.lock_dir,
                retry_interval=1e308,
            )

    def test_timeout_respects_deadline(self):
        """
        Verifica se o timeout respeita aproximadamente
        o prazo configurado.
        """

        started = threading.Event()

        def holder():
            with self.manager.resource("dns"):
                started.set()
                time.sleep(0.5)

        thread = threading.Thread(target=holder)
        thread.start()

        try:
            self.assertTrue(started.wait(timeout=2))

            start = time.monotonic()

            with self.assertRaises(LockTimeoutError):
                with self.manager.resource(
                    "dns",
                    timeout=0.2,
                ):
                    pass

            elapsed = time.monotonic() - start

            self.assertGreaterEqual(elapsed, 0.15)
            self.assertLess(elapsed, 0.4)

        finally:
            thread.join(timeout=2)

            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main(verbosity=2)
