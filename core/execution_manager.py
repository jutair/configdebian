"""Execution lifecycle management for ConfigDebian."""

from __future__ import annotations

import os
import sqlite3
import uuid

from datetime import datetime, timedelta, timezone

from core.database import DatabaseManager
from core.operation_manager import OperationManager
from core.process_identity import _get_process_identity
from core.execution_context import ExecutionContext, ExecutionContextError


class ExecutionManagerError(RuntimeError):
    """Base exception for Execution Manager errors."""


class ExecutionManager:
    """Manage process executions and their leases.

    The manager does not own or close DatabaseManager or OperationManager.
    """

    DEFAULT_LEASE_SECONDS = 30

    def __init__(
        self,
        database: DatabaseManager,
        operation_manager: OperationManager,
    ) -> None:

        if not isinstance(database, DatabaseManager):
            raise TypeError("database must be a DatabaseManager")

        if not isinstance(operation_manager, OperationManager):
            raise TypeError("operation_manager must be an OperationManager")

        if operation_manager.database is not database:
            raise ValueError(
                "OperationManager must use the same DatabaseManager"
            )

        self.database = database
        self.operation_manager = operation_manager

        self._pid = os.getpid()
        self._closed = False

    # ---------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------

    def _ensure_usable(self) -> None:
        """Reject closed managers and inherited instances after fork."""

        if self._closed:
            raise ExecutionManagerError("ExecutionManager is closed")

        if os.getpid() != self._pid:
            raise ExecutionManagerError(
                "ExecutionManager cannot be reused after fork; "
                "create a new instance in the child process"
            )

    @staticmethod
    def _validate_operation_id(operation_id: str) -> str:
        """Validate and normalize a canonical UUID."""

        if not isinstance(operation_id, str):
            raise ExecutionManagerError(
                "operation_id must be a UUID string"
            )

        try:
            parsed = uuid.UUID(operation_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ExecutionManagerError(
                "operation_id must be a valid UUID"
            ) from exc

        canonical = str(parsed)

        if operation_id.lower() != canonical:
            raise ExecutionManagerError(
                "operation_id must use canonical UUID format"
            )

        return canonical

    @staticmethod
    def _timestamp(value: datetime | None = None) -> str:
        """Return an ISO-8601 UTC timestamp with microsecond precision."""

        if value is None:
            value = datetime.now(timezone.utc)

        return (
            value.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        """Parse an ISO-8601 timestamp and normalize it to UTC."""

        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).astimezone(timezone.utc)

    # ---------------------------------------------------------
    # Execution creation
    # ---------------------------------------------------------

    def start_execution(
        self,
        operation_id: str,
    ) -> ExecutionContext:
        """Create a running execution for a pending operation."""

        self._ensure_usable()

        operation_id = self._validate_operation_id(operation_id)

        try:
            process_identity = _get_process_identity()
        except Exception as exc:
            raise ExecutionManagerError(
                "Could not determine executor process identity"
            ) from exc

        execution_id = str(uuid.uuid4())

        started_datetime = datetime.now(timezone.utc)

        started_at = self._timestamp(started_datetime)
        heartbeat_at = started_at

        lease_expires_at = self._timestamp(
            started_datetime
            + timedelta(seconds=self.DEFAULT_LEASE_SECONDS)
        )

        try:
            with self.database.transaction("IMMEDIATE") as connection:

                operation = connection.execute(
                    """
                    SELECT id, status
                    FROM operations
                    WHERE id = ?
                    """,
                    (operation_id,),
                ).fetchone()

                if operation is None:
                    raise ExecutionManagerError(
                        f"Operation not found: {operation_id}"
                    )

                operation_status = operation[1]

                if operation_status != "pending":
                    raise ExecutionManagerError(
                        "Execution can only start for a pending "
                        f"operation; current status: {operation_status}"
                    )

                connection.execute(
                    """
                    INSERT INTO operation_executions (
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
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, 'running',
                        ?, ?, ?, NULL, NULL, NULL
                    )
                    """,
                    (
                        execution_id,
                        operation_id,
                        process_identity["pid"],
                        process_identity["process_start_ticks"],
                        process_identity["boot_id"],
                        started_at,
                        heartbeat_at,
                        lease_expires_at,
                    ),
                )

                self.operation_manager.append_event(
                    operation_id,
                    "execution_started",
                    status="running",
                    message="Execution started",
                    details={
                        "execution_id": execution_id,
                        "pid": process_identity["pid"],
                        "process_start_ticks": (
                            process_identity["process_start_ticks"]
                        ),
                        "boot_id": process_identity["boot_id"],
                        "lease_seconds": self.DEFAULT_LEASE_SECONDS,
                    },
                    connection=connection,
                )

        except ExecutionManagerError:
            raise

        except sqlite3.IntegrityError as exc:
            raise ExecutionManagerError(
                "Execution could not be created because a database "
                "constraint was violated"
            ) from exc

        except sqlite3.Error as exc:
            raise ExecutionManagerError(
                "Database error while creating execution"
            ) from exc

        try:
            return ExecutionContext(
                execution_id=execution_id,
                operation_id=operation_id,
                process_identity=process_identity,
                _heartbeat_callback=self._heartbeat_execution,
            )

        except Exception as exc:
            raise ExecutionManagerError(
                "Execution was created, but its context "
                "could not be initialized"
            ) from exc

    # ---------------------------------------------------------
    # Heartbeat
    # ---------------------------------------------------------

    def _heartbeat_execution(
        self,
        context: ExecutionContext,
    ) -> str:
        """Atomically renew the lease of an active execution."""

        self._ensure_usable()

        if not isinstance(context, ExecutionContext):
            raise ExecutionManagerError("Invalid execution context")

        context.validate_owner()

        now = datetime.now(timezone.utc)

        try:
            with self.database.transaction("IMMEDIATE") as connection:

                execution = connection.execute(
                    """
                    SELECT
                        execution_id,
                        operation_id,
                        executor_pid,
                        process_start_ticks,
                        boot_id,
                        status,
                        heartbeat_at,
                        lease_expires_at
                    FROM operation_executions
                    WHERE execution_id = ?
                    """,
                    (context.execution_id,),
                ).fetchone()

                if execution is None:
                    raise ExecutionManagerError("Execution not found")

                (
                    execution_id,
                    operation_id,
                    executor_pid,
                    process_start_ticks,
                    boot_id,
                    status,
                    previous_heartbeat,
                    current_lease,
                ) = execution

                if operation_id != context.operation_id:
                    raise ExecutionManagerError(
                        "Execution context operation mismatch"
                    )

                if status != "running":
                    raise ExecutionManagerError(
                        "Heartbeat is only allowed for running executions"
                    )

                owner = context.process_identity

                if (
                    executor_pid != owner["pid"]
                    or process_start_ticks != owner["process_start_ticks"]
                    or boot_id != owner["boot_id"]
                ):
                    raise ExecutionManagerError(
                        "Execution process identity mismatch"
                    )

                lease_datetime = self._parse_timestamp(current_lease)

                if now >= lease_datetime:
                    raise ExecutionManagerError(
                        "Execution lease has expired"
                    )

                previous_datetime = self._parse_timestamp(
                    previous_heartbeat
                )

                if now <= previous_datetime:
                    now = previous_datetime + timedelta(microseconds=1)

                heartbeat_at = self._timestamp(now)

                new_lease_datetime = now + timedelta(
                    seconds=self.DEFAULT_LEASE_SECONDS
                )

                lease_expires_at = self._timestamp(new_lease_datetime)

                cursor = connection.execute(
                    """
                    UPDATE operation_executions
                    SET
                        heartbeat_at = ?,
                        lease_expires_at = ?
                    WHERE
                        execution_id = ?
                        AND operation_id = ?
                        AND status = 'running'
                        AND julianday(lease_expires_at) > julianday(?)
                    """,
                    (
                        heartbeat_at,
                        lease_expires_at,
                        execution_id,
                        operation_id,
                        self._timestamp(),
                    ),
                )

                if cursor.rowcount != 1:
                    raise ExecutionManagerError(
                        "Execution could not renew its lease; "
                        "it may have expired or changed state"
                    )

                return lease_expires_at

        except ExecutionManagerError:
            raise

        except sqlite3.Error as exc:
            raise ExecutionManagerError(
                "Database error while renewing execution lease"
            ) from exc

        except (ValueError, TypeError, AttributeError) as exc:
            raise ExecutionManagerError(
                "Invalid execution timestamp in database"
            ) from exc

    # ---------------------------------------------------------
    # Lifecycle
    # ---------------------------------------------------------

    def close(self) -> None:
        """Close this manager without closing shared dependencies."""

        self._closed = True

    # ---------------------------------------------------------
    # Execution completion and failure
    # ---------------------------------------------------------

    def _finish_execution(
        self,
        context: ExecutionContext,
        *,
        status: str,
        exit_code: int,
        error_message: str | None = None,
    ) -> str:
        """
        Atomically finish a running execution.

        The execution update and operation event are committed
        together. SQLite triggers synchronize the operation state.
        """

        self._ensure_usable()

        if not isinstance(context, ExecutionContext):
            raise ExecutionManagerError(
                "Invalid execution context"
            )

        if status not in ("completed", "failed"):
            raise ExecutionManagerError(
                "Invalid terminal execution status"
            )

        try:
            context.validate_owner()
        except ExecutionContextError:
            raise

        now = datetime.now(timezone.utc)

        try:
            with self.database.transaction("IMMEDIATE") as connection:

                execution = connection.execute(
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
                        lease_expires_at
                    FROM operation_executions
                    WHERE execution_id = ?
                    """,
                    (context.execution_id,),
                ).fetchone()

                if execution is None:
                    raise ExecutionManagerError(
                        "Execution not found"
                    )

                (
                    execution_id,
                    operation_id,
                    executor_pid,
                    process_start_ticks,
                    boot_id,
                    current_status,
                    started_at,
                    heartbeat_at,
                    lease_expires_at,
                ) = execution

                if operation_id != context.operation_id:
                    raise ExecutionManagerError(
                        "Execution context operation mismatch"
                    )

                if current_status != "running":
                    raise ExecutionManagerError(
                        "Only running executions can be finished"
                    )

                owner = context.process_identity

                if (
                    executor_pid != owner["pid"]
                    or process_start_ticks != owner["process_start_ticks"]
                    or boot_id != owner["boot_id"]
                ):
                    raise ExecutionManagerError(
                        "Execution process identity mismatch"
                    )

                lease_datetime = self._parse_timestamp(
                    lease_expires_at
                )

                if now >= lease_datetime:
                    raise ExecutionManagerError(
                        "Execution lease has expired"
                    )

                started_datetime = self._parse_timestamp(
                    started_at
                )

                heartbeat_datetime = self._parse_timestamp(
                    heartbeat_at
                )

                # ended_at must never precede started_at
                # or the most recent heartbeat.
                ended_datetime = max(
                    now,
                    started_datetime,
                    heartbeat_datetime,
                )

                ended_at = self._timestamp(ended_datetime)

                cursor = connection.execute(
                    """
                    UPDATE operation_executions
                    SET
                        status = ?,
                        ended_at = ?,
                        exit_code = ?,
                        error_message = ?
                    WHERE
                        execution_id = ?
                        AND operation_id = ?
                        AND status = 'running'
                        AND julianday(lease_expires_at) > julianday(?)
                    """,
                    (
                        status,
                        ended_at,
                        exit_code,
                        error_message,
                        execution_id,
                        operation_id,
                        self._timestamp(now),
                    ),
                )

                if cursor.rowcount != 1:
                    raise ExecutionManagerError(
                        "Execution could not be finished; "
                        "its lease may have expired or its state changed"
                    )

                event_type = (
                    "execution_completed"
                    if status == "completed"
                    else "execution_failed"
                )

                event_message = (
                    "Execution completed successfully"
                    if status == "completed"
                    else error_message
                )

                self.operation_manager.append_event(
                    operation_id,
                    event_type,
                    status=status,
                    message=event_message,
                    details={
                        "execution_id": execution_id,
                        "exit_code": exit_code,
                        "error_message": error_message,
                    },
                    connection=connection,
                )

            return status

        except ExecutionManagerError:
            raise

        except sqlite3.IntegrityError as exc:
            raise ExecutionManagerError(
                "Execution could not be finished because "
                "a database constraint was violated"
            ) from exc

        except sqlite3.Error as exc:
            raise ExecutionManagerError(
                "Database error while finishing execution"
            ) from exc

        except (ValueError, TypeError, AttributeError) as exc:
            raise ExecutionManagerError(
                "Invalid execution timestamp in database"
            ) from exc

    def complete_execution(
        self,
        context: ExecutionContext,
        exit_code: int = 0,
    ) -> str:
        """
        Mark an execution as completed.

        Successful completion requires exit_code == 0.
        """

        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise ValueError(
                "exit_code must be an integer"
            )

        if exit_code != 0:
            raise ValueError(
                "A completed execution must have exit_code 0"
            )

        return self._finish_execution(
            context,
            status="completed",
            exit_code=exit_code,
        )

    def fail_execution(
        self,
        context: ExecutionContext,
        error_message: str,
        exit_code: int = 1,
    ) -> str:
        """
        Mark an execution as failed.

        A non-empty error message and a non-zero exit code
        are required.
        """

        if (
            not isinstance(error_message, str)
            or not error_message.strip()
        ):
            raise ValueError(
                "error_message must be a non-empty string"
            )

        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise ValueError(
                "exit_code must be an integer"
            )

        if exit_code == 0:
            raise ValueError(
                "A failed execution must have a non-zero exit_code"
            )

        return self._finish_execution(
            context,
            status="failed",
            exit_code=exit_code,
            error_message=error_message.strip(),
        )
