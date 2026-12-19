import multiprocessing
import tempfile
import time
import unittest
import uuid

from pathlib import Path

from core.lock_manager import LockManager, LockTimeoutError


def lock_holder(lock_dir, acquired, release):
    """
    Processo auxiliar que adquire um bloqueio e o mantém
    até receber autorização para liberá-lo.
    """
    manager = LockManager(lock_dir)

    with manager.resource("pki", timeout=5):
        acquired.set()
        release.wait(10)


def competing_operation(
    lock_dir,
    operation_id,
    resources,
    barrier,
    results,
):
    """
    Processo auxiliar que tenta adquirir múltiplos recursos.

    Os processos começam simultaneamente por meio de uma barreira.
    Cada operação solicita os recursos em uma ordem diferente.
    """

    manager = LockManager(lock_dir)

    try:
        # Aguarda os dois processos estarem prontos.
        barrier.wait(timeout=5)

        with manager.acquire(
            operation_id,
            resources=resources,
            timeout=5,
        ):
            results.put(("success", operation_id))

            # Mantém os bloqueios por um pequeno período,
            # permitindo que o outro processo dispute os recursos.
            time.sleep(0.3)

    except Exception as exc:
        results.put(
            ("error", operation_id, str(exc))
        )


class TestLockManagerProcesses(unittest.TestCase):

    def test_exclusive_lock_between_processes(self):
        """
        Verifica se dois processos diferentes respeitam
        o mesmo bloqueio exclusivo.
        """

        with tempfile.TemporaryDirectory() as temp:
            lock_dir = str(Path(temp) / "locks")

            acquired = multiprocessing.Event()
            release = multiprocessing.Event()

            process = multiprocessing.Process(
                target=lock_holder,
                args=(
                    lock_dir,
                    acquired,
                    release,
                ),
            )

            process.start()

            try:
                # Espera o processo filho adquirir o bloqueio.
                self.assertTrue(
                    acquired.wait(5),
                    "Child process did not acquire the lock",
                )

                manager = LockManager(lock_dir)

                # O processo principal não deve conseguir
                # adquirir o mesmo recurso enquanto ele estiver ocupado.
                with self.assertRaises(LockTimeoutError):
                    with manager.resource("pki", timeout=0.3):
                        pass

            finally:
                # Autoriza a liberação do bloqueio.
                release.set()

                process.join(5)

                if process.is_alive():
                    process.terminate()
                    process.join(5)

            self.assertEqual(
                process.exitcode,
                0,
                "Child process did not exit successfully",
            )

            # Depois da liberação, o recurso deve estar disponível.
            with LockManager(lock_dir).resource(
                "pki",
                timeout=1,
            ):
                self.assertTrue(True)

    def test_different_resource_orders_do_not_deadlock(self):
        """
        Verifica se duas operações concorrentes conseguem
        adquirir os mesmos recursos sem provocar deadlock.

        Operação A solicita: pki, dns
        Operação B solicita: dns, pki

        O LockManager deve ordenar os recursos internamente
        antes de adquirir os bloqueios.
        """

        with tempfile.TemporaryDirectory() as temp:
            lock_dir = str(Path(temp) / "locks")

            barrier = multiprocessing.Barrier(2)
            results = multiprocessing.Queue()

            operations = [
                (
                    str(uuid.uuid4()),
                    ["pki", "dns"],
                ),
                (
                    str(uuid.uuid4()),
                    ["dns", "pki"],
                ),
            ]

            processes = []

            # Inicia os dois processos.
            for operation_id, resources in operations:

                process = multiprocessing.Process(
                    target=competing_operation,
                    args=(
                        lock_dir,
                        operation_id,
                        resources,
                        barrier,
                        results,
                    ),
                )

                processes.append(process)
                process.start()

            try:
                # Aguarda a conclusão dos dois processos.
                for process in processes:
                    process.join(10)

                # Nenhum processo deve permanecer bloqueado.
                self.assertTrue(
                    all(
                        not process.is_alive()
                        for process in processes
                    ),
                    "A process remained blocked; possible deadlock",
                )

                # Ambos devem terminar normalmente.
                self.assertEqual(
                    [process.exitcode for process in processes],
                    [0, 0],
                )

                # Recupera os resultados dos dois processos.
                outcomes = [
                    results.get(timeout=2)
                    for _ in processes
                ]

                successes = [
                    item
                    for item in outcomes
                    if item[0] == "success"
                ]

                errors = [
                    item
                    for item in outcomes
                    if item[0] == "error"
                ]

                self.assertEqual(
                    len(successes),
                    2,
                    f"Not all operations succeeded: {outcomes}",
                )

                self.assertEqual(
                    len(errors),
                    0,
                    f"Unexpected errors: {errors}",
                )

            finally:
                # Evita deixar processos ativos caso algum teste falhe.
                for process in processes:

                    if process.is_alive():
                        process.terminate()
                        process.join(5)

                results.close()
                results.join_thread()


if __name__ == "__main__":
    unittest.main(verbosity=2)
