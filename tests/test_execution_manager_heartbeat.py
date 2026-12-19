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


class TestExecutionManagerHeartbeat(unittest.TestCase):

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
            operation_type="heartbeat_test",
            entity_type="test",
            message="Heartbeat test",
        )

        self.manager = ExecutionManager(
            self.db,
            self.operations,
        )

    def tearDown(self):
        self.manager.close()
        self.db.close()
        self.temp.cleanup()

    def get_execution(self, execution_id):

        with self.db.connection() as connection:
            return connection.execute(
                """
                SELECT
                    execution_id,
                    operation_id,
                    status,
                    started_at,
                    heartbeat_at,
                    lease_expires_at,
                    ended_at
                FROM operation_executions
                WHERE execution_id = ?
                """,
                (execution_id,),
            ).fetchone()

    def test_hb001_heartbeat_renews_lease(self):

        with patch(
            "core.execution_manager.datetime",
            FrozenDateTime,
        ):
            FrozenDateTime.current = datetime(
                2030, 1, 1, tzinfo=timezone.utc
            )

            context = self.manager.start_execution(
                self.operation["id"]
            )

            before = self.get_execution(
                context.execution_id
            )

            FrozenDateTime.current += timedelta(seconds=10)

            new_lease = context.heartbeat()

            after = self.get_execution(
                context.execution_id
            )

        self.assertGreater(
            after[4],
            before[4],
        )

        self.assertGreater(
            after[5],
            before[5],
        )

        self.assertEqual(
            new_lease,
            after[5],
        )

        self.assertEqual(
            after[2],
            "running",
        )

    def test_hb002_heartbeat_preserves_process_identity(self):

        context = self.manager.start_execution(
            self.operation["id"]
        )

        before = self.get_execution(
            context.execution_id
        )

        context.heartbeat()

        after = self.get_execution(
            context.execution_id
        )

        self.assertEqual(after[0], before[0])
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertEqual(after[3], before[3])

    def test_hb003_different_process_cannot_send_heartbeat(self):

        context = self.manager.start_execution(
            self.operation["id"]
        )

        before = self.get_execution(
            context.execution_id
        )

        different_identity = context.process_identity
        different_identity["pid"] += 100

        with patch(
            "core.execution_context._get_process_identity",
            return_value=different_identity,
        ):
            with self.assertRaises(ExecutionContextError):
                context.heartbeat()

        after = self.get_execution(
            context.execution_id
        )

        self.assertEqual(after[4], before[4])
        self.assertEqual(after[5], before[5])

    def test_hb004_expired_lease_cannot_be_renewed(self):

        with patch(
            "core.execution_manager.datetime",
            FrozenDateTime,
        ):
            FrozenDateTime.current = datetime(
                2030, 1, 1, tzinfo=timezone.utc
            )

            context = self.manager.start_execution(
                self.operation["id"]
            )

            before = self.get_execution(
                context.execution_id
            )

            # Advance beyond the initial 30-second lease.
            FrozenDateTime.current += timedelta(seconds=31)

            with self.assertRaises(ExecutionManagerError):
                context.heartbeat()

            after = self.get_execution(
                context.execution_id
            )

        self.assertEqual(after[4], before[4])
        self.assertEqual(after[5], before[5])
        self.assertEqual(after[2], "running")

    def test_hb006_lease_must_remain_after_heartbeat(self):

        with patch(
            "core.execution_manager.datetime",
            FrozenDateTime,
        ):
            FrozenDateTime.current = datetime(
                2030, 1, 1, tzinfo=timezone.utc
            )

            context = self.manager.start_execution(
                self.operation["id"]
            )

            context.heartbeat()

            row = self.get_execution(
                context.execution_id
            )

        heartbeat_at = datetime.fromisoformat(
            row[4].replace("Z", "+00:00")
        )

        lease_expires_at = datetime.fromisoformat(
            row[5].replace("Z", "+00:00")
        )

        self.assertGreater(
            lease_expires_at,
            heartbeat_at,
        )

    def test_hb007_terminal_execution_cannot_be_renewed(self):

        context = self.manager.start_execution(
            self.operation["id"]
        )

        with self.db.transaction("IMMEDIATE") as connection:

            ended_at = (
                datetime.now(timezone.utc)
                + timedelta(seconds=1)
            ).isoformat(
                timespec="microseconds"
            ).replace(
                "+00:00", "Z"
            )

            connection.execute(
                """
                UPDATE operation_executions
                SET
                    status = 'completed',
                    ended_at = ?,
                    exit_code = 0
                WHERE execution_id = ?
                """,
                (
                    ended_at,
                    context.execution_id,
                ),
            )

        with self.assertRaises(ExecutionManagerError):
            context.heartbeat()

        after = self.get_execution(
            context.execution_id
        )

        self.assertEqual(
            after[2],
            "completed",
        )


if __name__ == "__main__":
    unittest.main()
