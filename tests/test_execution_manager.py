import tempfile
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

from core.database import DatabaseManager
from core.operation_manager import OperationManager
from core.process_identity import _get_process_identity
from core.execution_context import (
    ExecutionContext,
    ExecutionContextError,
)

from core.execution_manager import (
    ExecutionManager,
    ExecutionManagerError,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = PROJECT_ROOT / "migrations"


class TestExecutionManager(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

        self.db = DatabaseManager(
            self.root / "database" / "test.db",
            MIGRATIONS,
        )

        self.db.migrate()

        self.operations = OperationManager(self.db)

        self.operation = self.operations.create_operation(
            "certificate_issue",
            "device",
        )

        self.manager = ExecutionManager(
            database=self.db,
            operation_manager=self.operations,
        )

    def tearDown(self):
        if hasattr(self, "manager"):
            self.manager.close()

        self.db.close()
        self.temp.cleanup()

    # ---------------------------------------------------------
    # EM-001: Criar execução
    # ---------------------------------------------------------

    def test_em001_create_execution(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        self.assertIsInstance(context, ExecutionContext)
        self.assertTrue(context.validate_owner())
        self.assertTrue(context.execution_id)

        self.assertEqual(
            context.operation_id,
            self.operation["id"],
        )

    # ---------------------------------------------------------
    # EM-002: execution_id deve ser UUID v4
    # ---------------------------------------------------------

    def test_em002_execution_id_is_uuid_v4(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        parsed_uuid = uuid.UUID(context.execution_id)

        self.assertEqual(parsed_uuid.version, 4)

        self.assertEqual(
            str(parsed_uuid),
            context.execution_id,
        )

    # ---------------------------------------------------------
    # EM-003: Registrar identidade do processo
    # ---------------------------------------------------------

    def test_em003_process_identity_is_registered(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        current_identity = _get_process_identity()
        registered_identity = context.process_identity

        self.assertEqual(
            registered_identity["pid"],
            current_identity["pid"],
        )

        self.assertEqual(
            registered_identity["process_start_ticks"],
            current_identity["process_start_ticks"],
        )

        self.assertEqual(
            registered_identity["boot_id"],
            current_identity["boot_id"],
        )

    # ---------------------------------------------------------
    # EM-004: Impedir duas execuções simultâneas
    # ---------------------------------------------------------

    def test_em004_second_execution_for_same_operation_is_rejected(self):
        first_context = self.manager.start_execution(
            self.operation["id"]
        )

        self.assertIsInstance(first_context, ExecutionContext)

        with self.assertRaises(ExecutionManagerError):
            self.manager.start_execution(
                self.operation["id"]
            )

    # ---------------------------------------------------------
    # EM-005: Rejeitar operação inexistente
    # ---------------------------------------------------------

    def test_em005_nonexistent_operation_is_rejected(self):
        nonexistent_id = str(uuid.uuid4())

        with self.assertRaises(ExecutionManagerError):
            self.manager.start_execution(nonexistent_id)

    # ---------------------------------------------------------
    # EM-006: Somente operações pendentes podem iniciar
    # ---------------------------------------------------------

    def test_em006_operation_must_be_pending(self):
        self.manager.start_execution(
            self.operation["id"]
        )

        with self.assertRaises(ExecutionManagerError):
            self.manager.start_execution(
                self.operation["id"]
            )

    # ---------------------------------------------------------
    # EM-007: Persistir execução no banco
    # ---------------------------------------------------------

    def test_em007_execution_is_persisted_in_database(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        with self.db.connection() as connection:
            row = connection.execute(
                """
                SELECT
                    execution_id,
                    operation_id,
                    executor_pid,
                    process_start_ticks,
                    boot_id,
                    status
                FROM operation_executions
                WHERE execution_id = ?
                """,
                (context.execution_id,),
            ).fetchone()

        self.assertIsNotNone(row)

        self.assertEqual(
            row[0],
            context.execution_id,
        )

        self.assertEqual(
            row[1],
            self.operation["id"],
        )

        self.assertEqual(
            row[2],
            context.process_identity["pid"],
        )

        self.assertEqual(
            row[3],
            context.process_identity["process_start_ticks"],
        )

        self.assertEqual(
            row[4],
            context.process_identity["boot_id"],
        )

        self.assertEqual(
            row[5],
            "running",
        )

    # ---------------------------------------------------------
    # EM-008: Operação deve mudar para running
    # ---------------------------------------------------------

    def test_em008_operation_changes_to_running(self):
        self.manager.start_execution(
            self.operation["id"]
        )

        operation = self.operations.get_operation(
            self.operation["id"]
        )

        self.assertEqual(
            operation["status"],
            "running",
        )

    # ---------------------------------------------------------
    # EM-009: Registrar evento execution_started
    # ---------------------------------------------------------

    def test_em009_creation_records_operation_event(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        events = self.operations.get_events(
            self.operation["id"]
        )

        matching_events = [
            event
            for event in events
            if event["event_type"] == "execution_started"
        ]

        self.assertEqual(
            len(matching_events),
            1,
        )

        self.assertEqual(
            matching_events[0]["details"]["execution_id"],
            context.execution_id,
        )

    # ---------------------------------------------------------
    # EM-010: Falha na criação não deve deixar registros
    # ---------------------------------------------------------

    def test_em010_failed_creation_leaves_no_execution(self):
        nonexistent_id = str(uuid.uuid4())

        with self.assertRaises(ExecutionManagerError):
            self.manager.start_execution(nonexistent_id)

        with self.db.connection() as connection:
            count = connection.execute(
                """
                SELECT COUNT(*)
                FROM operation_executions
                """
            ).fetchone()[0]

        self.assertEqual(count, 0)

    # ---------------------------------------------------------
    # EM-011: Contexto deve rejeitar outro processo
    # ---------------------------------------------------------

    def test_em011_context_rejects_different_process(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        different_identity = context.process_identity
        different_identity["pid"] += 1

        with patch(
            "core.execution_context._get_process_identity",
            return_value=different_identity,
        ):
            with self.assertRaises(ExecutionContextError):
                context.validate_owner()

    # ---------------------------------------------------------
    # EM-012: Criar lease da execução
    # ---------------------------------------------------------

    def test_em012_execution_lease_is_created(self):
        context = self.manager.start_execution(
            self.operation["id"]
        )

        with self.db.connection() as connection:
            row = connection.execute(
                """
                SELECT
                    started_at,
                    heartbeat_at,
                    lease_expires_at
                FROM operation_executions
                WHERE execution_id = ?
                """,
                (context.execution_id,),
            ).fetchone()

        self.assertIsNotNone(row)

        self.assertIsNotNone(row[0])
        self.assertIsNotNone(row[1])
        self.assertIsNotNone(row[2])

        self.assertGreater(
            row[2],
            row[1],
        )


if __name__ == "__main__":
    unittest.main()
