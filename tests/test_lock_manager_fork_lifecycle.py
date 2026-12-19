import os
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

import core.lock_manager as lock_manager_module

from core.lock_manager import LockManager, LockError


def fork_and_collect(manager, child_function):
    """
    Executa uma função no processo filho e devolve seu resultado
    serializado ao processo pai.

    O processo filho termina com os._exit() para evitar executar
    rotinas de encerramento herdadas do processo pai.
    """
    read_fd, write_fd = os.pipe()

    try:
        pid = os.fork()
    except BaseException:
        os.close(read_fd)
        os.close(write_fd)
        raise

    if pid == 0:
        try:
            os.close(read_fd)

            try:
                result = child_function(manager)
                payload = ("OK:" + str(result)).encode()

            except BaseException as exc:
                payload = (
                    "ERROR:"
                    + type(exc).__name__
                    + ":"
                    + str(exc)
                ).encode()

            os.write(write_fd, payload[:4096])

        finally:
            os.close(write_fd)
            os._exit(0)

    os.close(write_fd)

    try:
        chunks = []

        while True:
            chunk = os.read(read_fd, 4096)

            if not chunk:
                break

            chunks.append(chunk)

        _, status = os.waitpid(pid, 0)

    finally:
        os.close(read_fd)

    result = b"".join(chunks).decode(errors="replace")

    exit_code = os.waitstatus_to_exitcode(status)

    if exit_code != 0:
        return f"ERROR:child-exit-code:{exit_code}"

    return result


class TestLockManagerForkLifecycle(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.lock_dir = Path(self.temp.name) / "locks"
        self.managers = []

    def tearDown(self):
        try:
            for manager in reversed(self.managers):
                manager.close()
        finally:
            self.temp.cleanup()

    def new_manager(self):
        """
        Cria um LockManager e registra a instância
        para fechamento durante o tearDown.
        """
        manager = LockManager(self.lock_dir)
        self.managers.append(manager)
        return manager

    @staticmethod
    def _check_fd_closed(fd):
        """
        Confirma que um descritor não está mais aberto.
        """
        try:
            os.fstat(fd)

        except OSError:
            return

        raise AssertionError(
            f"File descriptor {fd} is still open"
        )

    # ========================================================
    # TESTE 1: FECHAMENTO DO DESCRITOR NO PROCESSO FILHO
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_directory_descriptor_is_closed_in_child(self):
        """
        O descritor persistente deve ser fechado no filho,
        sem alterar o estado da instância no processo pai.
        """
        manager = self.new_manager()
        inherited_fd = manager._lock_dir_fd

        def check_child(inherited_manager):
            self._check_fd_closed(inherited_fd)

            if inherited_manager._lock_dir_fd is not None:
                raise AssertionError(
                    "Inherited manager directory FD was not invalidated"
                )

            if not inherited_manager._closed:
                raise AssertionError(
                    "Inherited manager was not marked as closed"
                )

            return "closed-and-invalidated"

        result = fork_and_collect(manager, check_child)

        self.assertEqual(
            result,
            "OK:closed-and-invalidated"
        )

        self.assertFalse(manager._closed)
        self.assertEqual(manager._lock_dir_fd, inherited_fd)

    # ========================================================
    # TESTE 2: REJEIÇÃO DE NOVAS AQUISIÇÕES NO FILHO
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_inherited_manager_rejects_new_acquisitions(self):
        """
        Uma instância herdada não pode adquirir novos locks
        no processo filho.
        """
        manager = self.new_manager()

        def check_child(inherited_manager):
            try:
                with inherited_manager.resource(
                    "fork-inherited",
                    timeout=0
                ):
                    pass

            except LockError:
                return "inherited-manager-rejected"

            raise AssertionError(
                "Inherited manager unexpectedly acquired a lock"
            )

        result = fork_and_collect(manager, check_child)

        self.assertEqual(
            result,
            "OK:inherited-manager-rejected"
        )

    # ========================================================
    # TESTE 3: PROTEÇÃO CONTRA REUTILIZAÇÃO DE DESCRITOR
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_close_in_child_does_not_close_reused_descriptor(self):
        """
        Fechar uma instância herdada no filho não pode fechar
        um descritor que tenha reutilizado o mesmo número.
        """
        manager = self.new_manager()
        inherited_fd = manager._lock_dir_fd

        def check_child(inherited_manager):
            self._check_fd_closed(inherited_fd)

            opened_fds = []

            try:
                while True:
                    fd = os.open("/dev/null", os.O_RDONLY)
                    opened_fds.append(fd)

                    if fd == inherited_fd:
                        break

                    if fd > inherited_fd:
                        raise AssertionError(
                            "Could not reuse inherited descriptor"
                        )

                inherited_manager.close()

                os.fstat(inherited_fd)

                return "reused-descriptor-preserved"

            finally:
                for fd in opened_fds:
                    os.close(fd)

        result = fork_and_collect(manager, check_child)

        self.assertEqual(
            result,
            "OK:reused-descriptor-preserved"
        )

        self.assertFalse(manager._closed)
        self.assertEqual(manager._lock_dir_fd, inherited_fd)

    # ========================================================
    # TESTE 4: NOVA INSTÂNCIA NO PROCESSO FILHO
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_new_manager_works_in_child(self):
        """
        Uma nova instância criada no filho deve funcionar
        normalmente após o callback at-fork.
        """
        manager = self.new_manager()

        def check_child(inherited_manager):
            child_manager = LockManager(self.lock_dir)

            try:
                with child_manager.resource(
                    "child-new-manager",
                    timeout=0
                ):
                    pass

                return "new-manager-works"

            finally:
                child_manager.close()

        result = fork_and_collect(manager, check_child)

        self.assertEqual(
            result,
            "OK:new-manager-works"
        )

        self.assertFalse(manager._closed)

    # ========================================================
    # TESTE 5: INSTÂNCIA DO PAI APÓS FORK
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_parent_manager_remains_usable_after_fork(self):
        """
        O processo pai deve continuar podendo utilizar
        sua instância depois da criação do processo filho.
        """
        manager = self.new_manager()

        def check_child(inherited_manager):
            return "child-finished"

        result = fork_and_collect(manager, check_child)

        self.assertEqual(
            result,
            "OK:child-finished"
        )

        with manager.resource(
            "parent-after-fork",
            timeout=0
        ):
            self.assertTrue(True)

        self.assertFalse(manager._closed)

    # ========================================================
    # TESTE 6: CONTEXTO ANTIGO NÃO FECHA DESCRITOR NOVO
    # ========================================================

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requer suporte a fork"
    )
    def test_stale_inherited_context_does_not_close_new_descriptor(self):
        """
        Reproduz a seguinte situação:

        1. O pai mantém um lock adquirido.
        2. Ocorre fork().
        3. O filho fecha os descritores herdados.
        4. O filho cria um novo LockManager.
        5. O novo lock reutiliza o número do descritor antigo.
        6. O contexto herdado termina no filho.
        7. O novo descritor precisa continuar aberto.
        """

        manager = self.new_manager()

        inherited_context = manager.resource(
            "parent-active",
            timeout=0
        )

        inherited_context.__enter__()

        inherited_fds = set(
            lock_manager_module._ACTIVE_LOCK_FDS
        )

        self.assertEqual(len(inherited_fds), 1)

        inherited_fd = next(iter(inherited_fds))

        try:
            def check_child(inherited_manager):

                # O descritor antigo precisa estar fechado.
                self._check_fd_closed(inherited_fd)

                # Criamos um novo gerenciador no filho.
                child_manager = LockManager(self.lock_dir)

                new_context = child_manager.resource(
                    "child-new",
                    timeout=0
                )

                try:
                    new_context.__enter__()

                    active_fds = set(
                        lock_manager_module._ACTIVE_LOCK_FDS
                    )

                    if len(active_fds) != 1:
                        raise AssertionError(
                            "Unexpected active lock descriptor count"
                        )

                    new_fd = next(iter(active_fds))

                    # O teste precisa reutilizar o número antigo.
                    if new_fd != inherited_fd:
                        raise AssertionError(
                            "Descriptor number was not reused: "
                            f"old={inherited_fd}, new={new_fd}"
                        )

                    # Simula a finalização do contexto herdado.
                    inherited_context.__exit__(
                        None,
                        None,
                        None
                    )

                    # O contexto antigo não pode fechar o novo FD.
                    try:
                        os.fstat(new_fd)

                    except OSError as exc:
                        raise AssertionError(
                            "Stale inherited context closed "
                            "the new descriptor"
                        ) from exc

                    return "new-descriptor-preserved"

                finally:
                    new_context.__exit__(
                        None,
                        None,
                        None
                    )

                    child_manager.close()

            result = fork_and_collect(
                manager,
                check_child
            )

            self.assertEqual(
                result,
                "OK:new-descriptor-preserved"
            )

        finally:
            # Fecha o lock original no processo pai.
            inherited_context.__exit__(
                None,
                None,
                None
            )


if __name__ == "__main__":
    unittest.main()
