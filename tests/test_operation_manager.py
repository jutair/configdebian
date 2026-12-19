import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
import unittest
import uuid
from pathlib import Path

from core.database import DatabaseManager
from core.operation_manager import (
    InvalidOperationError,
    OperationManager,
    OperationNotFoundError,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"


class TestOperationManager(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = DatabaseManager(self.root / "database" / "test.db", MIGRATIONS)
        self.db.migrate()
        self.manager = OperationManager(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def create(self, **kwargs):
        return self.manager.create_operation("certificate_issue", "device", **kwargs)

    def test_create_operation_and_initial_event_are_atomic(self):
        operation = self.create(details={"source": "test"})
        self.assertEqual(operation["status"], "pending")
        events = self.manager.get_events(operation["id"])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "operation_created")
        self.assertEqual(events[0]["details"], {"source": "test"})

    def test_create_rejects_invalid_names_and_uuid(self):
        with self.assertRaises(ValueError):
            self.manager.create_operation("Bad Type", "device")
        with self.assertRaises(ValueError):
            self.manager.create_operation("valid", "device", entity_id="not-a-uuid")

    def test_duplicate_operation_id_rolls_back_event(self):
        operation_id = str(uuid.uuid4())
        self.create(operation_id=operation_id)
        with self.assertRaises(sqlite3.IntegrityError):
            self.create(operation_id=operation_id)
        self.assertEqual(len(self.manager.get_events(operation_id)), 1)

    def test_get_missing_operation_raises(self):
        with self.assertRaises(OperationNotFoundError):
            self.manager.get_operation(str(uuid.uuid4()))

    def test_list_filters_and_pagination(self):
        first = self.create()
        second = self.manager.create_operation("device_block", "device")
        results = self.manager.list_operations(operation_type="device_block")
        self.assertEqual([item["id"] for item in results], [second["id"]])
        self.assertEqual(len(self.manager.list_operations(status="pending", limit=1)), 1)
        self.assertEqual(len(self.manager.list_operations(offset=1)), 1)

    def test_update_step_changes_operation_and_appends_event(self):
        operation = self.create()
        updated = self.manager.update_step(operation["id"], "issue_certificate")
        self.assertEqual(updated["current_step"], "issue_certificate")
        events = self.manager.get_events(operation["id"])
        self.assertEqual(events[-1]["event_type"], "step_updated")

    def test_update_step_is_rejected_for_terminal_operation(self):
        operation = self.create()
        self.manager.mark_failed(operation["id"], "planned failure")
        with self.assertRaises(InvalidOperationError):
            self.manager.update_step(operation["id"], "later_step")

    def test_mark_failed_pending_operation(self):
        operation = self.create()
        failed = self.manager.mark_failed(operation["id"], "validation failed")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error_message"], "validation failed")
        self.assertEqual(self.manager.get_events(operation["id"])[-1]["status"], "failed")

    def test_terminal_operation_is_immutable(self):
        operation = self.create()
        self.manager.mark_failed(operation["id"], "failure")
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as conn:
                conn.execute("UPDATE operations SET current_step = 'x' WHERE id = ?", (operation["id"],))

    def test_events_are_append_only(self):
        operation = self.create()
        event = self.manager.get_events(operation["id"])[0]
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as conn:
                conn.execute("UPDATE operation_events SET message = 'tampered' WHERE id = ?", (event["id"],))
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM operation_events WHERE id = ?", (event["id"],))

    def test_operation_cannot_be_deleted(self):
        operation = self.create()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM operations WHERE id = ?", (operation["id"],))

    def test_append_event_can_join_callers_transaction(self):
        operation = self.create()
        with self.db.transaction() as conn:
            event_id = self.manager.append_event(
                operation["id"], "execution_notice", status="pending",
                details={"n": 1}, connection=conn,
            )
            self.assertIsNotNone(conn.execute("SELECT 1 FROM operation_events WHERE id = ?", (event_id,)).fetchone())
        self.assertEqual(self.manager.get_events(operation["id"])[-1]["details"], {"n": 1})

    def test_append_event_rolls_back_with_callers_transaction(self):
        operation = self.create()
        before = len(self.manager.get_events(operation["id"]))
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as conn:
                self.manager.append_event(operation["id"], "temporary", connection=conn)
                raise RuntimeError("rollback")
        self.assertEqual(len(self.manager.get_events(operation["id"])), before)

    def test_mark_failed_rejects_running_execution(self):
        operation = self.create()
        # Insert an execution; migration trigger moves the operation to running.
        now = operation["started_at"]
        lease = (datetime.fromisoformat(now.replace("Z", "+00:00")) + timedelta(minutes=1))            .isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO operation_executions "
                "(execution_id, operation_id, executor_pid, process_start_ticks, boot_id, status, "
                "started_at, heartbeat_at, lease_expires_at) "
                "VALUES (?, ?, 123, 1, ?, 'running', ?, ?, ?)",
                (str(uuid.uuid4()), operation["id"], str(uuid.uuid4()), now, now, lease),
            )
        self.assertEqual(self.manager.get_operation(operation["id"])["status"], "running")
        with self.assertRaises(InvalidOperationError):
            self.manager.mark_failed(operation["id"], "cannot bypass execution manager")

    def test_relationship_requires_pending_operation_and_valid_role(self):
        operation = self.create()
        with self.assertRaises(ValueError):
            self.manager.add_device(operation["id"], str(uuid.uuid4()), role="invalid")
        self.manager.mark_failed(operation["id"], "done")
        with self.assertRaises(InvalidOperationError):
            self.manager.add_device(operation["id"], str(uuid.uuid4()), role="target")

    def test_relationship_fk_failure_rolls_back_event(self):
        operation = self.create()
        with self.assertRaises(sqlite3.IntegrityError):
            self.manager.add_device(operation["id"], str(uuid.uuid4()), role="target")
        self.assertEqual(len(self.manager.get_events(operation["id"])), 1)

    def test_add_device_certificate_and_authority_relationships(self):
        operation = self.create()
        user_id = str(uuid.uuid4())
        device_id = str(uuid.uuid4())
        ca_id = str(uuid.uuid4())
        certificate_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO users (id, username, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (user_id, "test-user", now, now),
            )
            conn.execute(
                "INSERT INTO devices (id, user_id, device_name, common_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (device_id, user_id, "Test device", "dev-test-device", now, now),
            )
            conn.execute(
                "INSERT INTO certificate_authorities "
                "(id, name, fingerprint_sha256, certificate_path, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (ca_id, "test-ca", "a" * 64, "/tmp/test-ca.crt", now),
            )
            conn.execute(
                "INSERT INTO certificates "
                "(id, device_id, ca_id, serial_number, common_name, fingerprint_sha256, "
                "certificate_path, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (certificate_id, device_id, ca_id, "01", "dev-test-device", "b" * 64,
                 "/tmp/test-client.crt", now, now),
            )

        self.manager.add_device(operation["id"], device_id, role="target")
        self.manager.add_certificate(operation["id"], certificate_id, role="target")
        self.manager.add_authority(operation["id"], ca_id, role="issuer")
        with self.db.connection() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM operation_devices WHERE operation_id = ?", (operation["id"],)
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM operation_certificates WHERE operation_id = ?", (operation["id"],)
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM operation_authorities WHERE operation_id = ?", (operation["id"],)
            ).fetchone()[0], 1)
        self.assertEqual(len(self.manager.get_events(operation["id"])), 4)

    def test_invalid_pagination_is_rejected(self):
        with self.assertRaises(ValueError):
            self.manager.list_operations(limit=0)
        with self.assertRaises(ValueError):
            self.manager.get_events(str(uuid.uuid4()), offset=-1)


if __name__ == "__main__":
    unittest.main()
