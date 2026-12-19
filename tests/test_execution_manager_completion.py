import tempfile
import unittest

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from core.database import DatabaseManager
from core.operation_manager import OperationManager
from core.execution_context import ExecutionContextError
from core.execution_manager import ExecutionManager, ExecutionManagerError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = PROJECT_ROOT / "migrations"


class FrozenDateTime(datetime):
    current = datetime(2030, 1, 1, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return cls.current.replace(tzinfo=None)

        return cls.current.astimezone(tz)


class TestExecutionManagerCompletion(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

        self.db_path = (
            self.root / "database" / "configvpn.db"
        )

        self.db = DatabaseManager(
            self.db_path,
            MIGRATIONS,
        )

        self.db.migrate()

        self.operations = OperationManager(self.db)

        self.operation = self.operations.create_operation(
            operation_type="completion_test",
            entity_type="test",
            message="Completion test",
        )

        self.manager = ExecutionManager(
            self.db,
            self.operations,
        )

    def tearDown(self):
        self.manager.close()
        self.db.close()
        self.temp.cleanup()

    def start_execution(self):
        return self.manager.start_execution(
            self.operation["id"]
        )

    def get_execution(self, execution_id):
        with self.db.connection() as connection:
            return connection.execute(
                """
                SELECT
                    execution_id,
                    operation_id,
                    executor_pid,
                    process_start_ticks,
                    boot_id,
                    status,
                    started_at,
                    heartbeat_at,
                    lease_expires_at,
                    ended_at,
                    exit_code,
                    error_message
                FROM operation_executions
                WHERE execution_id = ?
                """,
                (execution_id,),
            ).fetchone()

    def get_operation(self):
        return self.operations.get_operation(
            self.operation["id"]
        )

    def get_events(self):
        return self.operations.get_events(
            self.operation["id"]
        )

    def test_ec001_complete_execution(self):
        context = self.start_execution()

        result = self.manager.complete_execution(context)

        execution = self.get_execution(context.execution_id)
        operation = self.get_operation()

        self.assertEqual(execution[5], "completed")
        self.assertEqual(execution[10], 0)
        self.assertIsNotNone(execution[9])

        self.assertEqual(operation["status"], "completed")
        self.assertEqual(result, "completed")

    def test_ec002_completion_requires_zero_exit_code(self):
        context = self.start_execution()

        with self.assertRaises(ValueError):
            self.manager.complete_execution(
                context,
                exit_code=1,
            )

        execution = self.get_execution(context.execution_id)

        self.assertEqual(execution[5], "running")

    def test_ec003_fail_execution(self):
        context = self.start_execution()

        result = self.manager.fail_execution(
            context,
            "Simulated execution failure",
        )

        execution = self.get_execution(context.execution_id)
        operation = self.get_operation()

        self.assertEqual(execution[5], "failed")
        self.assertEqual(execution[10], 1)
        self.assertEqual(
            execution[11],
            "Simulated execution failure",
        )

        self.assertEqual(operation["status"], "failed")
        self.assertEqual(result, "failed")

    def test_ec004_empty_error_message_is_rejected(self):
        context = self.start_execution()

        with self.assertRaises(ValueError):
            self.manager.fail_execution(
                context,
                "   ",
            )

        execution = self.get_execution(context.execution_id)

        self.assertEqual(execution[5], "running")

    def test_ec005_different_process_cannot_complete(self):
        context = self.start_execution()

        different_identity = context.process_identity
        different_identity["pid"] += 100

        with patch(
            "core.execution_context._get_process_identity",
            return_value=different_identity,
        ):
            with self.assertRaises(ExecutionContextError):
                self.manager.complete_execution(context)

        execution = self.get_execution(context.execution_id)

        self.assertEqual(execution[5], "running")
        self.assertIsNone(execution[9])

    def test_ec006_expired_lease_cannot_complete(self):
        with patch(
            "core.execution_manager.datetime",
            FrozenDateTime,
        ):
            FrozenDateTime.current = datetime(
                2030, 1, 1, tzinfo=timezone.utc
            )

            context = self.start_execution()

            FrozenDateTime.current += timedelta(seconds=31)

            with self.assertRaises(ExecutionManagerError):
                self.manager.complete_execution(context)

        execution = self.get_execution(context.execution_id)

        self.assertEqual(execution[5], "running")
        self.assertIsNone(execution[9])

    def test_ec007_completed_execution_cannot_be_completed_again(self):
        context = self.start_execution()

        self.manager.complete_execution(context)

        with self.assertRaises(ExecutionManagerError):
            self.manager.complete_execution(context)

    def test_ec008_failed_execution_cannot_be_completed(self):
        context = self.start_execution()

        self.manager.fail_execution(
            context,
            "First failure",
        )

        with self.assertRaises(ExecutionManagerError):
            self.manager.complete_execution(context)

    def test_ec009_completion_event_is_recorded(self):
        context = self.start_execution()

        self.manager.complete_execution(context)

        events = self.get_events()

        completion_events = [
            event
            for event in events
            if event["event_type"] == "execution_completed"
        ]

        self.assertEqual(len(completion_events), 1)
        self.assertEqual(
            completion_events[0]["status"],
            "completed",
        )

        self.assertEqual(
            completion_events[0]["details"]["execution_id"],
            context.execution_id,
        )

    def test_ec010_event_failure_rolls_back_completion(self):
        context = self.start_execution()

        with patch.object(
            self.operations,
            "append_event",
            side_effect=RuntimeError("Simulated event failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.manager.complete_execution(context)

        execution = self.get_execution(context.execution_id)
        operation = self.get_operation()

        self.assertEqual(execution[5], "running")
        self.assertIsNone(execution[9])
        self.assertEqual(operation["status"], "running")

    def test_ec011_process_identity_is_preserved(self):
        context = self.start_execution()

        before = self.get_execution(context.execution_id)

        self.manager.complete_execution(context)

        after = self.get_execution(context.execution_id)

        self.assertEqual(after[0], before[0])
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[4], before[4])
        self.assertEqual(after[6], before[6])

    def test_ec012_ended_at_is_not_before_heartbeat(self):
        with patch(
            "core.execution_manager.datetime",
            FrozenDateTime,
        ):
            FrozenDateTime.current = datetime(
                2030, 1, 1, tzinfo=timezone.utc
            )

            context = self.start_execution()

            FrozenDateTime.current += timedelta(seconds=10)

            context.heartbeat()

            FrozenDateTime.current += timedelta(seconds=5)

            self.manager.complete_execution(context)

        execution = self.get_execution(context.execution_id)

        ended_at = datetime.fromisoformat(
            execution[9].replace("Z", "+00:00")
        )

        heartbeat_at = datetime.fromisoformat(
            execution[7].replace("Z", "+00:00")
        )

        self.assertGreaterEqual(
            ended_at,
            heartbeat_at,
        )


if __name__ == "__main__":
    unittest.main()
