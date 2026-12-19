import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from core.database import (
    DatabaseClosedError,
    DatabaseIntegrityError,
    DatabaseManager,
    MigrationError,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = PROJECT_ROOT / "migrations"


class TestDatabaseManager(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "database" / "configvpn.db"
        self.manager = DatabaseManager(self.db_path, MIGRATIONS)

    def tearDown(self):
        try:
            self.manager.close()
        except DatabaseClosedError:
            pass
        self.temp.cleanup()

    def test_connection_uses_wal_and_foreign_keys(self):
        with self.manager.connection() as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)

    def test_database_permissions(self):
        with self.manager.connection():
            pass
        self.assertEqual(self.db_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.db_path.parent.stat().st_mode & 0o777, 0o700)

    def test_each_thread_gets_its_own_connection(self):
        main_connection = None
        thread_connection = []
        with self.manager.connection() as conn:
            main_connection = conn

        def worker():
            with self.manager.connection() as conn:
                thread_connection.append(conn)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5)

        self.assertFalse(thread.is_alive())
        self.assertEqual(len(thread_connection), 1)
        self.assertIsNot(main_connection, thread_connection[0])

    def test_nested_transaction_uses_savepoint(self):
        with self.manager.transaction() as conn:
            conn.execute("CREATE TABLE sample (value INTEGER)")
            conn.execute("INSERT INTO sample VALUES (1)")
            try:
                with self.manager.transaction() as nested:
                    nested.execute("INSERT INTO sample VALUES (2)")
                    raise RuntimeError("rollback nested")
            except RuntimeError:
                pass
            conn.execute("INSERT INTO sample VALUES (3)")

        with self.manager.connection() as conn:
            values = [row[0] for row in conn.execute("SELECT value FROM sample")]
        self.assertEqual(values, [1, 3])

    def test_outer_transaction_rolls_back(self):
        with self.assertRaises(RuntimeError):
            with self.manager.transaction() as conn:
                conn.execute("CREATE TABLE rollback_test (value INTEGER)")
                raise RuntimeError("rollback outer")

        with self.manager.connection() as conn:
            result = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='rollback_test'"
            ).fetchone()
        self.assertIsNone(result)

    def test_migrations_apply_in_order_and_are_registered(self):
        version = self.manager.migrate()
        self.assertEqual(version, 7)

        with self.manager.connection() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 7)
            rows = conn.execute(
                "SELECT version, name, length(checksum) "
                "FROM schema_migrations ORDER BY version"
            ).fetchall()

        self.assertEqual(len(rows), 7)
        self.assertEqual([row[0] for row in rows], [1, 2, 3, 4, 5, 6, 7])
        self.assertTrue(all(row[2] == 64 for row in rows))

    def test_migrate_is_idempotent(self):
        self.assertEqual(self.manager.migrate(), 7)
        self.assertEqual(self.manager.migrate(), 7)

    def test_changed_applied_migration_is_rejected(self):
        self.manager.migrate()
        migration = MIGRATIONS / "003_operation_relationships.sql"
        original = migration.read_bytes()
        try:
            migration.write_bytes(original + b"\n-- altered for test\n")
            with self.assertRaises(MigrationError):
                self.manager.migrate()
        finally:
            migration.write_bytes(original)

    def test_migration_failure_rolls_back_current_migration(self):
        # Build a private migration directory so the repository is untouched.
        migration_dir = self.root / "migrations"
        migration_dir.mkdir()
        for path in MIGRATIONS.glob("*.sql"):
            (migration_dir / path.name).write_bytes(path.read_bytes())

        broken = migration_dir / "003_operation_relationships.sql"
        broken.write_text(
            "CREATE TABLE migration_partial (id INTEGER);\n"
            "THIS IS NOT VALID SQL;\n",
            encoding="utf-8",
        )

        manager = DatabaseManager(self.root / "broken.db", migration_dir)
        try:
            with self.assertRaises(sqlite3.Error):
                manager.migrate()
            with manager.connection() as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='migration_partial'"
                ).fetchone()
                self.assertIsNone(exists)
        finally:
            manager.close()

    def test_concurrent_migration_calls_are_serialized(self):
        results = []
        errors = []

        def worker():
            try:
                results.append(self.manager.migrate())
            except Exception as exc:
                errors.append(repr(exc))

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(results, [7, 7])

    def test_integrity_check(self):
        self.manager.migrate()
        result = self.manager.check_integrity()
        self.assertEqual(result["integrity_check"], [("ok",)])
        self.assertEqual(result["foreign_key_check"], [])

    def test_backup_is_consistent_and_private(self):
        self.manager.migrate()
        backup_dir = self.root / "backups"
        backup_dir.mkdir(mode=0o700)
        backup_path = self.manager.backup_to(backup_dir / "configvpn.db")
        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.stat().st_mode & 0o777, 0o600)

        backup = sqlite3.connect(str(backup_path))
        try:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 7)
        finally:
            backup.close()

    def test_closed_manager_rejects_new_connections(self):
        self.manager.close()
        with self.assertRaises(DatabaseClosedError):
            with self.manager.connection():
                pass

    @unittest.skipUnless(hasattr(os, "fork"), "fork is not available")
    def test_child_does_not_reuse_inherited_connection(self):
        with self.manager.connection() as parent_conn:
            parent_conn.execute("CREATE TABLE fork_test (value INTEGER)")
            parent_conn_id = id(parent_conn)

        read_fd, write_fd = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(read_fd)
                with self.manager.connection() as child_conn:
                    message = f"{id(child_conn)}:{child_conn.execute('PRAGMA foreign_keys').fetchone()[0]}"
                os.write(write_fd, message.encode())
                os._exit(0)
            except BaseException:
                os._exit(1)

        os.close(write_fd)
        message = os.read(read_fd, 256).decode()
        os.close(read_fd)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        child_conn_id, foreign_keys = message.split(":")
        self.assertNotEqual(int(child_conn_id), parent_conn_id)
        self.assertEqual(foreign_keys, "1")


if __name__ == "__main__":
    unittest.main()
