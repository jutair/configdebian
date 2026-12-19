import errno
import fcntl
import logging
import math
import os
import re
import stat
import threading
import time
import uuid
import weakref

from contextlib import contextmanager, ExitStack
from pathlib import Path


logger = logging.getLogger(__name__)


# ============================================================
# EXCEÇÕES
# ============================================================

class LockError(Exception):
    """Erro geral do gerenciador de bloqueios."""


class LockTimeoutError(LockError, TimeoutError):
    """O bloqueio não foi adquirido dentro do tempo permitido."""


class LockSecurityError(LockError):
    """Diretório ou arquivo de bloqueio não é seguro."""


# ============================================================
# REGISTRO GLOBAL DE DESCRITORES E INSTÂNCIAS
# ============================================================

# Mapeia cada FD para um token exclusivo da abertura que o registrou.
# O token evita que um contexto antigo feche um FD reutilizado.
_ACTIVE_LOCK_FDS = {}
_ACTIVE_DIR_FDS = set()
_ACTIVE_MANAGERS = weakref.WeakSet()

# O mesmo mutex protege os registros e os callbacks at-fork.
_FD_REGISTRY_LOCK = threading.Lock()


def _before_fork():
    """
    Impede alterações nos registros durante a criação do filho.

    Também impede que fork() aconteça durante a preparação do
    diretório, quando descritores temporários ainda estão abertos.
    """
    _FD_REGISTRY_LOCK.acquire()


def _after_fork_parent():
    """Libera o mutex do registro no processo pai."""
    _FD_REGISTRY_LOCK.release()


def _after_fork_child():
    """
    Invalida no filho todas as instâncias herdadas e fecha as
    cópias dos descritores de lock e de diretório.

    Uma instância LockManager pertence exclusivamente ao processo
    que a criou. O filho deve criar uma nova instância.
    """
    global _ACTIVE_LOCK_FDS
    global _ACTIVE_DIR_FDS
    global _ACTIVE_MANAGERS
    global _FD_REGISTRY_LOCK

    # Invalida objetos herdados antes de descartar o registro.
    for manager in tuple(_ACTIVE_MANAGERS):
        manager._lock_dir_fd = None
        manager._closed = True

    # Fecha os arquivos de lock herdados.
    for fd in tuple(_ACTIVE_LOCK_FDS):
        try:
            os.close(fd)
        except OSError:
            pass

    # Fecha os diretórios persistentes herdados.
    for fd in _ACTIVE_DIR_FDS:
        try:
            os.close(fd)
        except OSError:
            pass

    _ACTIVE_LOCK_FDS = {}
    _ACTIVE_DIR_FDS = set()
    _ACTIVE_MANAGERS = weakref.WeakSet()

    # O mutex herdado pode pertencer a uma thread inexistente.
    _FD_REGISTRY_LOCK = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(
        before=_before_fork,
        after_in_parent=_after_fork_parent,
        after_in_child=_after_fork_child,
    )


# ============================================================
# LOCK MANAGER
# ============================================================

class LockManager:
    """
    Gerencia locks exclusivos locais utilizando flock(2).

    Cada instância pertence ao processo que a criou. Depois de
    fork(), as instâncias herdadas são invalidadas no filho.
    O filho deve criar uma nova instância de LockManager.

    O diretório é validado e mantido aberto por um descritor.
    Os arquivos de lock são abertos relativamente a esse
    descritor (dir_fd), reduzindo o risco de TOCTOU.

    Timeout:
    - None: espera indefinidamente.
    - 0: faz uma tentativa imediata, sem espera.
    - > 0: limite para a espera pelo flock, contado com
      time.monotonic() a partir do início da aquisição.
    O tempo de validação/abertura do arquivo não é incluído
    no limite de espera pelo flock.

    O LockManager deve ser fechado explicitamente com close()
    ou utilizado como context manager. Não se deve remover
    arquivos de lock enquanto a aplicação estiver em uso.
    """

    RESOURCE_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")

    MAX_TIMEOUT = 86400.0
    MAX_RETRY_INTERVAL = 10.0

    def __init__(
        self,
        lock_dir="/run/lock/configdebian",
        retry_interval=0.05,
    ):
        self.lock_dir = Path(lock_dir)
        self.retry_interval = self._validate_number(
            retry_interval,
            "retry_interval",
            allow_zero=False,
            max_value=self.MAX_RETRY_INTERVAL,
        )

        self._lock_dir_fd = None
        self._closed = False
        self._owner_pid = os.getpid()

        self._prepare_directory()

    # ========================================================
    # CICLO DE VIDA
    # ========================================================

    def close(self):
        """
        Fecha o descritor persistente do diretório.

        É idempotente. Locks já abertos continuam válidos até
        que seus context managers terminem; novas aquisições
        são rejeitadas depois de close().

        Uma instância herdada por fork() não fecha descritores
        no filho: o callback at-fork já os fechou e invalidou.
        """
        with _FD_REGISTRY_LOCK:
            if self._owner_pid != os.getpid():
                self._closed = True
                self._lock_dir_fd = None
                _ACTIVE_MANAGERS.discard(self)
                return

            if self._closed:
                return

            self._closed = True
            fd = self._lock_dir_fd
            self._lock_dir_fd = None

            if fd is not None:
                _ACTIVE_DIR_FDS.discard(fd)
                try:
                    os.close(fd)
                except OSError:
                    # Não repetir close(): o número do FD pode
                    # ter sido reutilizado pelo sistema.
                    logger.warning(
                        "Could not close lock directory descriptor %s",
                        fd,
                        exc_info=True,
                    )

            _ACTIVE_MANAGERS.discard(self)

    def __enter__(self):
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False

    def _ensure_open(self):
        if self._owner_pid != os.getpid():
            raise LockError(
                "LockManager cannot be reused after fork(); "
                "create a new instance in the child process"
            )

        if self._closed or self._lock_dir_fd is None:
            raise LockError("LockManager is closed")

    # ========================================================
    # PREPARAÇÃO E VALIDAÇÃO DO DIRETÓRIO
    # ========================================================

    def _prepare_directory(self):
        """
        Cria/abre o diretório sem seguir links simbólicos.

        Cada componente é aberto relativamente ao descritor
        do componente anterior. O descritor final permanece
        aberto durante a vida do LockManager.

        O mutex global é mantido durante toda a preparação para
        impedir que fork() herde descritores temporários.
        """
        if not hasattr(os, "O_NOFOLLOW"):
            raise LockSecurityError(
                "O_NOFOLLOW is not supported on this system"
            )

        if not hasattr(os, "O_DIRECTORY"):
            raise LockSecurityError(
                "O_DIRECTORY is not supported on this system"
            )

        path = Path(os.path.abspath(self.lock_dir))

        if path == Path("/"):
            raise LockSecurityError(
                "Root directory cannot be used as lock directory"
            )

        directory_flags = (
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW
            | os.O_CLOEXEC
        )

        current_fd = None
        final_fd = None

        with _FD_REGISTRY_LOCK:
            try:
                current_fd = os.open("/", directory_flags)

                for component in path.parts[1:-1]:
                    next_fd = os.open(
                        component,
                        directory_flags,
                        dir_fd=current_fd,
                    )
                    os.close(current_fd)
                    current_fd = next_fd

                final_component = path.parts[-1]

                try:
                    os.mkdir(
                        final_component,
                        mode=0o700,
                        dir_fd=current_fd,
                    )
                except FileExistsError:
                    pass

                final_fd = os.open(
                    final_component,
                    directory_flags,
                    dir_fd=current_fd,
                )

                info = os.fstat(final_fd)

                if not stat.S_ISDIR(info.st_mode):
                    raise LockSecurityError(
                        "Lock path is not a real directory"
                    )

                if info.st_uid != os.geteuid():
                    raise LockSecurityError(
                        "Lock directory has an unexpected owner"
                    )

                if stat.S_IMODE(info.st_mode) != 0o700:
                    raise LockSecurityError(
                        "Lock directory permissions must be exactly 0700"
                    )

                self.lock_dir = path
                self._lock_dir_fd = final_fd
                _ACTIVE_DIR_FDS.add(final_fd)
                _ACTIVE_MANAGERS.add(self)
                final_fd = None

            except LockSecurityError:
                raise
            except OSError as exc:
                raise LockSecurityError(
                    f"Cannot securely prepare lock directory: {exc}"
                ) from exc
            finally:
                if final_fd is not None:
                    try:
                        os.close(final_fd)
                    except OSError:
                        logger.warning(
                            "Could not close temporary directory descriptor",
                            exc_info=True,
                        )

                if current_fd is not None:
                    try:
                        os.close(current_fd)
                    except OSError:
                        logger.warning(
                            "Could not close intermediate directory descriptor",
                            exc_info=True,
                        )

    # ========================================================
    # VALIDAÇÃO NUMÉRICA
    # ========================================================

    @staticmethod
    def _validate_number(
        value,
        name,
        allow_zero=True,
        max_value=None,
    ):
        """Valida valores numéricos finitos e seus limites."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number")

        try:
            number = float(value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(
                f"{name} must be a finite number"
            ) from exc

        if not math.isfinite(number):
            raise ValueError(f"{name} must be a finite number")

        if number < 0 or (not allow_zero and number == 0):
            if allow_zero:
                raise ValueError(f"{name} cannot be negative")
            raise ValueError(f"{name} must be positive")

        if max_value is not None and number > max_value:
            raise ValueError(
                f"{name} cannot exceed {max_value} seconds"
            )

        return number

    @classmethod
    def _validate_timeout(cls, timeout):
        """None = espera indefinida; zero = tentativa imediata."""
        if timeout is None:
            return None

        return cls._validate_number(
            timeout,
            "timeout",
            allow_zero=True,
            max_value=cls.MAX_TIMEOUT,
        )

    # ========================================================
    # VALIDAÇÃO DE IDENTIFICADORES
    # ========================================================

    @staticmethod
    def _validate_operation_id(operation_id):
        try:
            parsed = uuid.UUID(str(operation_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid operation UUID") from exc

        if parsed.version != 4:
            raise ValueError("Operation ID must be UUID v4")

        return str(parsed)

    def _validate_resource(self, resource):
        if not isinstance(resource, str):
            raise ValueError("Resource name must be a string")

        if not self.RESOURCE_PATTERN.fullmatch(resource):
            raise ValueError("Invalid resource name")

        return resource

    @staticmethod
    def _validate_filename(filename):
        """Impede que o nome escape do diretório validado."""
        if (
            not isinstance(filename, str)
            or not filename
            or filename in {".", ".."}
            or "/" in filename
            or "\x00" in filename
        ):
            raise ValueError("Invalid lock filename")

        return filename

    # ========================================================
    # ABERTURA DO ARQUIVO DE LOCK
    # ========================================================

    def _open_lock_file(self, filename):
        """
        Abre o arquivo relativamente ao diretório validado.

        Requisitos:
        - Arquivo regular.
        - Proprietário igual ao usuário efetivo.
        - Permissões exatamente 0600.
        - Exatamente um hard link.
        - Nenhum link simbólico.
        """
        filename = self._validate_filename(filename)

        flags = (
            os.O_CREAT
            | os.O_RDWR
            | os.O_CLOEXEC
            | os.O_NOFOLLOW
        )

        with _FD_REGISTRY_LOCK:
            self._ensure_open()

            try:
                fd = os.open(
                    filename,
                    flags,
                    0o600,
                    dir_fd=self._lock_dir_fd,
                )
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise LockSecurityError(
                        "Symbolic links are not allowed"
                    ) from exc

                raise LockError(
                    f"Cannot open lock file: {exc}"
                ) from exc

            try:
                info = os.fstat(fd)

                if not stat.S_ISREG(info.st_mode):
                    raise LockSecurityError(
                        "Lock file is not a regular file"
                    )

                if info.st_uid != os.geteuid():
                    raise LockSecurityError(
                        "Lock file has an unexpected owner"
                    )

                if stat.S_IMODE(info.st_mode) != 0o600:
                    raise LockSecurityError(
                        "Lock file permissions must be exactly 0600"
                    )

                if info.st_nlink != 1:
                    raise LockSecurityError(
                        "Lock file must have exactly one hard link"
                    )

                fd_token = object()
                _ACTIVE_LOCK_FDS[fd] = fd_token
                return fd, fd_token

            except BaseException:
                try:
                    os.close(fd)
                except OSError:
                    logger.warning(
                        "Could not close invalid lock descriptor %s",
                        fd,
                        exc_info=True,
                    )
                raise

    # ========================================================
    # FECHAMENTO DO DESCRITOR DE LOCK
    # ========================================================

    @staticmethod
    def _close_lock_file(fd, fd_token):
        """
        Fecha o descritor somente se o token ainda corresponder
        à abertura que originalmente o registrou.

        Isso impede que um contexto antigo feche um descritor
        reutilizado por outra aquisição.
        """
        with _FD_REGISTRY_LOCK:
            registered_token = _ACTIVE_LOCK_FDS.get(fd)

            if registered_token is not fd_token:
                return

            del _ACTIVE_LOCK_FDS[fd]

            try:
                os.close(fd)
            except OSError:
                logger.warning(
                    "Could not close lock descriptor %s",
                    fd,
                    exc_info=True,
                )

    # ========================================================
    # AQUISIÇÃO INDIVIDUAL
    # ========================================================

    @contextmanager
    def _acquire(self, filename, timeout=10.0):
        """Adquire um lock exclusivo utilizando flock."""
        timeout = self._validate_timeout(timeout)
        owner_pid = os.getpid()
        fd, fd_token = self._open_lock_file(filename)

        try:
            deadline = (
                None
                if timeout is None
                else time.monotonic() + timeout
            )

            while True:
                if owner_pid != os.getpid():
                    raise LockError(
                        "Lock acquisition cannot continue after fork()"
                    )

                try:
                    fcntl.flock(
                        fd,
                        fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )
                    break

                except InterruptedError:
                    continue

                except BlockingIOError:
                    if deadline is not None:
                        remaining = deadline - time.monotonic()

                        if remaining <= 0:
                            raise LockTimeoutError(
                                f"Timeout acquiring {filename}"
                            )

                        time.sleep(
                            min(self.retry_interval, remaining)
                        )
                    else:
                        time.sleep(self.retry_interval)

            if owner_pid != os.getpid():
                raise LockError(
                    "Lock acquisition cannot continue after fork()"
                )

            yield

        finally:
            self._close_lock_file(fd, fd_token)

    # ========================================================
    # AQUISIÇÃO DE OPERAÇÃO E RECURSOS
    # ========================================================

    @contextmanager
    def acquire(
        self,
        operation_id,
        resources=(),
        timeout=10.0,
    ):
        """
        Adquire bloqueio da operação e dos recursos.

        Ordem:
        1. Bloqueio da operação.
        2. Bloqueios de recursos em ordem alfabética.

        O timeout é compartilhado por todas as aquisições.
        """
        operation_id = self._validate_operation_id(operation_id)
        timeout = self._validate_timeout(timeout)

        if isinstance(resources, str):
            raise ValueError(
                "resources must be an iterable of names"
            )

        try:
            resource_names = list(resources)
        except TypeError as exc:
            raise ValueError(
                "resources must be iterable"
            ) from exc

        resource_names = [
            self._validate_resource(name)
            for name in resource_names
        ]

        if len(resource_names) != len(set(resource_names)):
            raise ValueError(
                "duplicate resource names are not allowed"
            )

        resource_names.sort()

        deadline = (
            None
            if timeout is None
            else time.monotonic() + timeout
        )

        def remaining_time():
            if deadline is None:
                return None
            return max(0.0, deadline - time.monotonic())

        with ExitStack() as stack:
            stack.enter_context(
                self.operation(
                    operation_id,
                    timeout=remaining_time(),
                )
            )

            for resource in resource_names:
                stack.enter_context(
                    self.resource(
                        resource,
                        timeout=remaining_time(),
                    )
                )

            yield

    # ========================================================
    # LOCK DE OPERAÇÃO
    # ========================================================

    def operation(self, operation_id, timeout=10.0):
        operation_id = self._validate_operation_id(operation_id)
        return self._acquire(
            f"operation-{operation_id}.lock",
            timeout,
        )

    # ========================================================
    # LOCK DE RECURSO
    # ========================================================

    def resource(self, resource, timeout=10.0):
        resource = self._validate_resource(resource)
        return self._acquire(
            f"resource-{resource}.lock",
            timeout,
        )
