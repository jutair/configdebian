"""SQLite database infrastructure for ConfigDebian.

The manager deliberately does not apply migrations automatically. Call
DatabaseManager.migrate() explicitly after reviewing the target database.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


class DatabaseError(RuntimeError):
    """Base exception for database infrastructure errors."""


class DatabaseClosedError(DatabaseError):
    """Raised when a closed manager is used."""


class MigrationError(DatabaseError):
    """Raised when a migration cannot be safely applied or verified."""


class DatabaseIntegrityError(DatabaseError):
    """Raised when SQLite integrity checks report a problem."""


@dataclass
class _ConnectionEntry:
    connection: sqlite3.Connection
    lock: threading.RLock
    owner_thread: threading.Thread


_MIGRATION_RE = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")


class DatabaseManager:
    """Thread-aware, fork-aware SQLite connection and migration manager.

    One connection is created lazily for each Python thread. Connections are
    never intentionally reused by a child process after fork. Use
    ``transaction()`` for application transactions and ``migrate()`` to apply
    schema migrations explicitly.
    """

    def __init__(
        self,
        db_path: str | os.PathLike[str],
        migrations_dir: str | os.PathLike[str] | None = None,
        *,
        busy_timeout_ms: int = 5000,
        synchronous: str = "FULL",
    ) -> None:
        if isinstance(busy_timeout_ms, bool) or not isinstance(busy_timeout_ms, int):
            raise ValueError("busy_timeout_ms must be an integer")
        if busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms cannot be negative")

        synchronous = synchronous.upper()
        if synchronous not in {"FULL", "NORMAL", "EXTRA"}:
            raise ValueError("synchronous must be FULL, NORMAL or EXTRA")

        self.db_path = Path(db_path).expanduser().absolute()
        self.migrations_dir = (
            Path(migrations_dir).expanduser().absolute()
            if migrations_dir is not None
            else None
        )
        self.busy_timeout_ms = busy_timeout_ms
        self.synchronous = synchronous

        self._pid = os.getpid()
        self._local = threading.local()
        self._registry: dict[threading.Thread, _ConnectionEntry] = {}
        self._registry_lock = threading.RLock()
        self._migration_thread_lock = threading.RLock()
        self._closed = False

    def _ensure_process(self) -> None:
        """Discard inherited Python connection references in a forked child."""
        current_pid = os.getpid()
        if current_pid != self._pid:
            # Do not call methods on inherited sqlite3 connections. Dropping
            # the child's references prevents their reuse in this process.
            self._pid = current_pid
            self._local = threading.local()
            self._registry = {}
            self._registry_lock = threading.RLock()
            self._migration_thread_lock = threading.RLock()

    def _ensure_open(self) -> None:
        self._ensure_process()
        if self._closed:
            raise DatabaseClosedError("DatabaseManager is closed")

    def _ensure_secure_directory(self) -> None:
        parent = self.db_path.parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)

        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise DatabaseError(f"Database parent is not a real directory: {parent}")
        if info.st_uid != os.geteuid():
            raise DatabaseError(f"Database directory has unexpected owner: {parent}")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise DatabaseError(
                f"Database directory must not grant group/other permissions: {parent}"
            )

    def _prepare_database_file(self) -> None:
        self._ensure_secure_directory()
        try:
            fd = os.open(
                self.db_path,
                os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except FileExistsError:
            pass
        else:
            os.close(fd)

        info = self.db_path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise DatabaseError(f"Database path is not a regular file: {self.db_path}")
        if info.st_uid != os.geteuid():
            raise DatabaseError(f"Database file has unexpected owner: {self.db_path}")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise DatabaseError(
                f"Database file must not grant group/other permissions: {self.db_path}"
            )

    def _new_connection(self) -> sqlite3.Connection:
        self._prepare_database_file()
        connection = sqlite3.connect(
            str(self.db_path),
            timeout=self.busy_timeout_ms / 1000,
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
            connection.execute(f"PRAGMA synchronous = {self.synchronous}")
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise DatabaseError(f"Could not enable WAL mode (got {mode!r})")
            connection.execute("PRAGMA temp_store = MEMORY")
        except Exception:
            connection.close()
            raise
        return connection

    def _entry_for_current_thread(self) -> _ConnectionEntry:
        self._ensure_open()
        thread = threading.current_thread()
        entry = getattr(self._local, "entry", None)

        if entry is not None:
            if entry.owner_thread is not thread:
                raise DatabaseError("SQLite connection belongs to another thread")
            return entry

        with self._registry_lock:
            self._ensure_open()
            entry = self._registry.get(thread)
            if entry is None:
                connection = self._new_connection()
                entry = _ConnectionEntry(
                    connection=connection,
                    lock=threading.RLock(),
                    owner_thread=thread,
                )
                self._registry[thread] = entry
            self._local.entry = entry
            return entry

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield the current thread's connection while holding its usage lock."""
        entry = self._entry_for_current_thread()
        with entry.lock:
            self._ensure_open()
            yield entry.connection

    @contextmanager
    def _migration_file_lock(self):
        """Serialize migration runners across threads and processes."""
        self._ensure_open()
        import fcntl

        self._ensure_secure_directory()
        lock_path = self.db_path.parent / f".{self.db_path.name}.migrate.lock"
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise DatabaseError("Migration lock path is not a regular file")
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise DatabaseError("Migration lock file must be owned by the current user and mode 0600")
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    @contextmanager
    def transaction(self, mode: str = "IMMEDIATE") -> Iterator[sqlite3.Connection]:
        """Run a transaction; nested calls use SAVEPOINTs.

        ``mode`` is used only for the outermost transaction. Valid modes are
        DEFERRED, IMMEDIATE and EXCLUSIVE.
        """
        mode = mode.upper()
        if mode not in {"DEFERRED", "IMMEDIATE", "EXCLUSIVE"}:
            raise ValueError("transaction mode must be DEFERRED, IMMEDIATE or EXCLUSIVE")

        with self.connection() as connection:
            depth = getattr(self._local, "transaction_depth", 0)
            use_savepoint = depth > 0 or connection.in_transaction
            savepoint = f"configdebian_sp_{depth}"

            if use_savepoint:
                connection.execute(f"SAVEPOINT {savepoint}")
            else:
                connection.execute(f"BEGIN {mode}")

            self._local.transaction_depth = depth + 1
            try:
                yield connection
            except BaseException:
                if use_savepoint:
                    connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                elif connection.in_transaction:
                    connection.rollback()
                raise
            else:
                if use_savepoint:
                    connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                else:
                    try:
                        connection.commit()
                    except BaseException:
                        if connection.in_transaction:
                            connection.rollback()
                        raise
            finally:
                self._local.transaction_depth = depth

    def close(self) -> None:
        """Close all registered connections and permanently close this manager."""
        self._ensure_process()
        with self._registry_lock:
            if self._closed:
                return
            self._closed = True
            entries = list(self._registry.values())
            self._registry.clear()

        for entry in entries:
            with entry.lock:
                try:
                    if entry.connection.in_transaction:
                        entry.connection.rollback()
                finally:
                    entry.connection.close()

        if hasattr(self._local, "entry"):
            del self._local.entry

    def __enter__(self) -> "DatabaseManager":
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _migration_files(self) -> list[tuple[int, str, Path]]:
        if self.migrations_dir is None:
            raise MigrationError("migrations_dir was not configured")
        if not self.migrations_dir.is_dir():
            raise MigrationError(f"Migrations directory does not exist: {self.migrations_dir}")

        migrations: list[tuple[int, str, Path]] = []
        for path in self.migrations_dir.iterdir():
            match = _MIGRATION_RE.match(path.name)
            if match and path.is_file():
                migrations.append((int(match.group(1)), path.name, path))

        migrations.sort(key=lambda item: item[0])
        if not migrations:
            raise MigrationError("No migration files were found")

        versions = [item[0] for item in migrations]
        expected = list(range(1, versions[-1] + 1))
        if versions != expected:
            raise MigrationError(
                f"Migration sequence has gaps or duplicates: {versions!r}"
            )
        return migrations

    @staticmethod
    def _user_version(connection: sqlite3.Connection) -> int:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])

    def _verify_tracking(
        self,
        connection: sqlite3.Connection,
        migrations: list[tuple[int, str, Path]],
        current_version: int,
    ) -> None:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if current_version >= 2 and table is None:
            raise MigrationError("schema_migrations is missing")

        if current_version < 2:
            return

        rows = connection.execute(
            "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        by_version = {int(row[0]): (row[1], row[2]) for row in rows}

        for version, name, path in migrations:
            if version > current_version:
                break
            recorded = by_version.get(version)
            actual = self._sha256(path)
            if recorded is None:
                raise MigrationError(f"Migration {version:03d} is not registered")
            if recorded[0] != name:
                raise MigrationError(
                    f"Migration {version:03d} name mismatch: {recorded[0]!r} != {name!r}"
                )
            if recorded[1] != actual:
                raise MigrationError(
                    f"Migration {version:03d} checksum mismatch; refusing to continue"
                )

        extra = [version for version in by_version if version > current_version]
        if extra:
            raise MigrationError(
                f"schema_migrations contains versions newer than user_version: {extra}"
            )

    def migrate(self) -> int:
        """Apply pending migrations in order and return the resulting version.

        Migration 001 owns its BEGIN/COMMIT statements. Migration 002 creates
        schema_migrations and registers migration 001. Migrations 002 onward
        are executed inside a transaction controlled by this runner. A
        filesystem lock serializes migration runners across processes.
        """
        migrations = self._migration_files()
        with self._migration_thread_lock:
            with self._migration_file_lock():
                return self._migrate_locked(migrations)

    def _migrate_locked(
        self,
        migrations: list[tuple[int, str, Path]],
    ) -> int:
        with self.connection() as connection:
            current = self._user_version(connection)
            latest = migrations[-1][0]
            if current > latest:
                raise MigrationError(
                    f"Database version {current} is newer than available migrations {latest}"
                )

            if current == 0:
                existing = connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type IN ('table', 'index', 'view', 'trigger') "
                    "AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
                if existing:
                    raise MigrationError(
                        "Database has user tables but user_version is 0; refusing to adopt it"
                    )

            self._verify_tracking(connection, migrations, current)

            for version, name, path in migrations:
                if version <= current:
                    continue

                sql = path.read_text(encoding="utf-8")
                checksum = self._sha256(path)

                if version == 1:
                    # Migration 001 explicitly owns its transaction.
                    try:
                        connection.executescript(sql)
                    except Exception:
                        if connection.in_transaction:
                            connection.rollback()
                        raise
                    actual_version = self._user_version(connection)
                    if actual_version != 1:
                        raise MigrationError(
                            f"Migration 001 left user_version={actual_version}, expected 1"
                        )
                else:
                    if version == 2:
                        first_checksum = self._sha256(migrations[0][2])
                        if first_checksum not in sql:
                            raise MigrationError(
                                "Migration 002 does not register the current "
                                "checksum of migration 001"
                            )

                    registration = (
                        "\nINSERT INTO schema_migrations "
                        "(version, name, checksum, applied_at) VALUES "
                        f"({version}, '{name}', '{checksum}', "
                        "strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));\n"
                        f"PRAGMA user_version = {version};\n"
                    )
                    script = "BEGIN IMMEDIATE;\n" + sql + registration + "COMMIT;\n"
                    try:
                        connection.executescript(script)
                    except Exception:
                        if connection.in_transaction:
                            connection.rollback()
                        raise

                current = version
                if current >= 2:
                    self._verify_tracking(connection, migrations, current)

            self.check_integrity(connection=connection)
            return current

    def check_integrity(
        self,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, list[tuple]]:
        """Run SQLite integrity and foreign-key checks.

        Returns both result sets. Raises DatabaseIntegrityError on any issue.
        """
        if connection is None:
            with self.connection() as current:
                return self.check_integrity(connection=current)

        integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
        foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()

        integrity_ok = integrity_rows == [("ok",)]
        if not integrity_ok or foreign_key_rows:
            raise DatabaseIntegrityError(
                "SQLite integrity check failed: "
                f"integrity={integrity_rows!r}, foreign_keys={foreign_key_rows!r}"
            )
        return {
            "integrity_check": integrity_rows,
            "foreign_key_check": foreign_key_rows,
        }

    def backup_to(self, destination: str | os.PathLike[str]) -> Path:
        """Create a consistent SQLite backup using the online backup API."""
        destination = Path(destination).expanduser().absolute()
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent_info = destination.parent.lstat()
        if (
            not stat.S_ISDIR(parent_info.st_mode)
            or parent_info.st_uid != os.geteuid()
            or stat.S_IMODE(parent_info.st_mode) & 0o077
        ):
            raise DatabaseError("Backup directory must be owned by the current user and mode 0700")

        try:
            fd = os.open(
                destination,
                os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except FileExistsError as exc:
            raise DatabaseError(f"Backup destination already exists: {destination}") from exc
        os.close(fd)

        try:
            with self.connection() as source:
                target = sqlite3.connect(str(destination), isolation_level=None)
                try:
                    source.backup(target)
                    integrity = target.execute("PRAGMA integrity_check").fetchall()
                    foreign_keys = target.execute("PRAGMA foreign_key_check").fetchall()
                    if integrity != [("ok",)] or foreign_keys:
                        raise DatabaseIntegrityError(
                            f"Backup verification failed: integrity={integrity!r}, "
                            f"foreign_keys={foreign_keys!r}"
                        )
                finally:
                    target.close()
            os.chmod(destination, 0o600)
            return destination
        except Exception:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass
            raise
