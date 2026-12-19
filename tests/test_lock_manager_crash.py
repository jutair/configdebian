import multiprocessing
import os
import signal
import time
import uuid
import unittest

from core.lock_manager import LockManager, LockTimeoutError


LOCK_DIR = "/run/lock/configdebian"


def lock_holder(operation_id, ready):
    """
    Mantém um lock até o processo ser encerrado.
    """

    with LockManager(lock_dir=LOCK_DIR) as manager:
        with manager.acquire(operation_id, timeout=5):
            ready.set()

            while True:
                time.sleep(1)


def try_lock(operation_id, result):
    """
    Tenta adquirir um lock e informa o resultado.
    """

    with LockManager(lock_dir=LOCK_DIR) as manager:
        try:
            with manager.acquire(operation_id, timeout=2):
                result.put("acquired")

        except LockTimeoutError:
            result.put("timeout")


def fork_child_worker(ready, release):
    """
    Mantém o processo filho ativo sem adquirir locks.

    O callback at_fork deve fechar no filho os descritores
    herdados dos arquivos de lock ativos no processo pai.
    """

    ready.set()
    release.wait(timeout=10)


class TestLockManagerCrash(unittest.TestCase):

    def test_lock_released_after_sigkill(self):
        """
        Verifica se o lock é liberado após SIGKILL
        do processo que o mantém.
        """

        operation_id = str(uuid.uuid4())

        ready = multiprocessing.Event()
        result = multiprocessing.Queue()

        process = multiprocessing.Process(
            target=lock_holder,
            args=(operation_id, ready),
        )

        process.start()

        try:
            self.assertTrue(
                ready.wait(timeout=5),
                "Processo não adquiriu o lock",
            )

            os.kill(process.pid, signal.SIGKILL)
            process.join(timeout=5)

            self.assertFalse(
                process.is_alive(),
                "Processo não terminou após SIGKILL",
            )

            tester = multiprocessing.Process(
                target=try_lock,
                args=(operation_id, result),
            )

            tester.start()
            tester.join(timeout=5)

            self.assertFalse(
                tester.is_alive(),
                "Processo de teste ficou bloqueado",
            )

            self.assertEqual(
                result.get(timeout=2),
                "acquired",
                "O lock permaneceu ocupado após SIGKILL",
            )

        finally:
            if process.is_alive():
                process.kill()
                process.join()

    def test_child_inherits_lock_after_fork(self):
        """
        Verifica se o processo filho mantém o lock ocupado
        após o pai liberar sua aquisição.
        """

        if "fork" not in multiprocessing.get_all_start_methods():
            self.skipTest("fork não disponível")

        context = multiprocessing.get_context("fork")

        operation_id = str(uuid.uuid4())
        child_ready = context.Event()

        child = None

        with LockManager(lock_dir=LOCK_DIR) as manager:

            with manager.acquire(operation_id, timeout=5):

                child = context.Process(
                    target=fork_child_worker,
                    args=(child_ready, context.Event()),
                )

                child.start()

                self.assertTrue(
                    child_ready.wait(timeout=3),
                    "Processo filho não iniciou",
                )

                child.join(timeout=0.1)

            # O pai liberou o lock.
            # O filho continua ativo.
            with manager.acquire(operation_id, timeout=1):
                outcome = "acquired"

            self.assertEqual(outcome, "acquired")

        try:
            self.assertTrue(
                child.is_alive(),
                "O processo filho deveria continuar ativo",
            )

        finally:
            if child is not None and child.is_alive():
                child.terminate()
                child.join()

    def test_multiple_simultaneous_forks(self):
        """
        Verifica se vários filhos podem ser criados
        enquanto o processo principal mantém um lock.

        Os filhos não devem manter os descritores herdados
        dos arquivos de lock.
        """

        if "fork" not in multiprocessing.get_all_start_methods():
            self.skipTest("fork não disponível")

        context = multiprocessing.get_context("fork")

        operation_id = str(uuid.uuid4())

        children = []
        release_events = []
        ready_events = []

        with LockManager(lock_dir=LOCK_DIR) as manager:

            try:
                with manager.acquire(operation_id, timeout=5):

                    for _ in range(4):

                        ready = context.Event()
                        release = context.Event()

                        child = context.Process(
                            target=fork_child_worker,
                            args=(ready, release),
                        )

                        child.start()

                        children.append(child)
                        ready_events.append(ready)
                        release_events.append(release)

                    # Aguarda todos os processos iniciarem.
                    for index, ready in enumerate(ready_events):

                        self.assertTrue(
                            ready.wait(timeout=5),
                            f"Processo filho {index} não iniciou",
                        )

                    # Enquanto o pai mantém o lock,
                    # outra aquisição deve falhar.
                    with self.assertRaises(LockTimeoutError):
                        with manager.acquire(
                            operation_id,
                            timeout=0,
                        ):
                            pass

                # O pai liberou o lock.
                # Os filhos continuam ativos.
                with manager.acquire(operation_id, timeout=0):
                    outcome = "acquired"

                self.assertEqual(outcome, "acquired")

            finally:

                # Libera todos os filhos.
                for release in release_events:
                    release.set()

                for child in children:

                    child.join(timeout=3)

                    if child.is_alive():
                        child.terminate()
                        child.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
