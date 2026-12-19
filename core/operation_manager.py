"""Operation lifecycle and history management for ConfigDebian.

This module owns operation records, relationships and append-only events. It
never starts subprocesses and never writes operation_executions; those duties
belong to the Execution Manager. SQLite triggers remain authoritative for
state changes caused by execution records.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Mapping

from core.database import DatabaseManager


class OperationError(RuntimeError):
    """Base exception for operation manager errors."""


class OperationNotFoundError(OperationError):
    """Raised when an operation does not exist."""


class InvalidOperationError(OperationError):
    """Raised when an operation action is invalid for its current state."""


_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_OPERATION_COLUMNS = (
    "id, operation_type, entity_type, entity_id, status, current_step, "
    "error_message, started_at, updated_at, completed_at"
)
_EVENT_COLUMNS = (
    "id, operation_id, event_type, step_name, status, message, "
    "details_json, created_at"
)


class OperationManager:
    """Manage operation metadata using DatabaseManager and optional LockManager.

    Args:
        database: ConfigDebian DatabaseManager instance.
        lock_manager: Optional LockManager. When supplied, per-operation
            mutations use its operation lock. SQLite IMMEDIATE transactions
            still provide database-level serialization.
    """

    def __init__(self, database: DatabaseManager, lock_manager=None) -> None:
        if not isinstance(database, DatabaseManager):
            raise TypeError("database must be a DatabaseManager")
        self.database = database
        self.lock_manager = lock_manager

    @staticmethod
    def _uuid(value: str, field: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a UUID string")
        try:
            parsed = uuid.UUID(value)
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValueError(f"{field} must be a valid UUID") from exc
        canonical = str(parsed)
        if value.lower() != canonical:
            raise ValueError(f"{field} must use canonical UUID format")
        return canonical

    @staticmethod
    def _name(value: str, field: str) -> str:
        if not isinstance(value, str) or not _NAME_RE.fullmatch(value):
            raise ValueError(
                f"{field} must start with a lowercase letter and contain only "
                "lowercase letters, digits, underscore, dot or hyphen (max 64)"
            )
        return value

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    @staticmethod
    def _next_timestamp(previous: str | None = None) -> str:
        now = datetime.now(timezone.utc)
        if previous:
            previous_dt = datetime.fromisoformat(previous.replace("Z", "+00:00"))
            if now <= previous_dt:
                now = previous_dt + timedelta(microseconds=1)
        return now.isoformat(timespec="microseconds").replace("+00:00", "Z")

    @staticmethod
    def _row_to_dict(cursor: sqlite3.Cursor, row: tuple | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {column[0]: value for column, value in zip(cursor.description, row)}

    @contextmanager
    def _operation_lock(self, operation_id: str) -> Iterator[None]:
        if self.lock_manager is None:
            with nullcontext():
                yield
        else:
            with self.lock_manager.operation(operation_id):
                yield

    @staticmethod
    def _insert_event(
        connection: sqlite3.Connection,
        *,
        operation_id: str,
        event_type: str,
        created_at: str,
        step_name: str | None = None,
        status: str | None = None,
        message: str | None = None,
        details: Mapping[str, Any] | list | None = None,
        event_id: str | None = None,
    ) -> str:
        event_id = event_id or str(uuid.uuid4())
        details_json = None
        if details is not None:
            try:
                details_json = json.dumps(
                    details, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
            except (TypeError, ValueError) as exc:
                raise ValueError("details must be JSON-serializable") from exc
        connection.execute(
            "INSERT INTO operation_events "
            "(id, operation_id, event_type, step_name, status, message, details_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, operation_id, event_type, step_name, status, message, details_json, created_at),
        )
        return event_id

    def create_operation(
        self,
        operation_type: str,
        entity_type: str,
        entity_id: str | None = None,
        *,
        details: Mapping[str, Any] | list | None = None,
        message: str | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a pending operation and its initial event atomically."""
        operation_type = self._name(operation_type, "operation_type")
        entity_type = self._name(entity_type, "entity_type")
        if entity_id is not None:
            entity_id = self._uuid(entity_id, "entity_id")
        operation_id = self._uuid(operation_id or str(uuid.uuid4()), "operation_id")
        timestamp = self._timestamp()

        with self._operation_lock(operation_id):
            with self.database.transaction("IMMEDIATE") as connection:
                connection.execute(
                    "INSERT INTO operations "
                    "(id, operation_type, entity_type, entity_id, status, current_step, "
                    "error_message, started_at, updated_at, completed_at) "
                    "VALUES (?, ?, ?, ?, 'pending', NULL, NULL, ?, ?, NULL)",
                    (operation_id, operation_type, entity_type, entity_id, timestamp, timestamp),
                )
                self._insert_event(
                    connection,
                    operation_id=operation_id,
                    event_type="operation_created",
                    status="pending",
                    message=message or "Operation created",
                    details=details,
                    created_at=timestamp,
                )
        return self.get_operation(operation_id)

    def get_operation(self, operation_id: str) -> dict[str, Any]:
        operation_id = self._uuid(operation_id, "operation_id")
        with self.database.connection() as connection:
            cursor = connection.execute(
                f"SELECT {_OPERATION_COLUMNS} FROM operations WHERE id = ?", (operation_id,)
            )
            result = self._row_to_dict(cursor, cursor.fetchone())
        if result is None:
            raise OperationNotFoundError(f"Operation not found: {operation_id}")
        return result

    def list_operations(
        self,
        *,
        status: str | None = None,
        operation_type: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List operations with validated filters and stable newest-first order."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if status is not None and status not in {
            "pending", "running", "completed", "failed", "recovery_required"
        }:
            raise ValueError("invalid operation status")
        if operation_type is not None:
            operation_type = self._name(operation_type, "operation_type")
        if entity_type is not None:
            entity_type = self._name(entity_type, "entity_type")
        if entity_id is not None:
            entity_id = self._uuid(entity_id, "entity_id")

        clauses: list[str] = []
        values: list[Any] = []
        for column, value in (
            ("status", status),
            ("operation_type", operation_type),
            ("entity_type", entity_type),
            ("entity_id", entity_id),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        values.extend((limit, offset))
        with self.database.connection() as connection:
            cursor = connection.execute(
                f"SELECT {_OPERATION_COLUMNS} FROM operations{where} "
                "ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
                values,
            )
            return [self._row_to_dict(cursor, row) for row in cursor.fetchall()]

    def append_event(
        self,
        operation_id: str,
        event_type: str,
        *,
        step_name: str | None = None,
        status: str | None = None,
        message: str | None = None,
        details: Mapping[str, Any] | list | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> str:
        """Append an event.

        If ``connection`` is supplied, the caller owns the transaction. This
        is the integration point for Execution Manager to atomically append an
        event alongside an execution update and its SQLite-triggered operation
        state synchronization.
        """
        operation_id = self._uuid(operation_id, "operation_id")
        event_type = self._name(event_type, "event_type")
        if step_name is not None:
            step_name = self._name(step_name, "step_name")
        if status is not None and status not in {
            "pending", "running", "completed", "failed", "recovery_required"
        }:
            raise ValueError("invalid event status")

        def write(conn: sqlite3.Connection) -> str:
            exists = conn.execute("SELECT 1 FROM operations WHERE id = ?", (operation_id,)).fetchone()
            if exists is None:
                raise OperationNotFoundError(f"Operation not found: {operation_id}")
            return self._insert_event(
                conn,
                operation_id=operation_id,
                event_type=event_type,
                step_name=step_name,
                status=status,
                message=message,
                details=details,
                created_at=self._timestamp(),
            )

        if connection is not None:
            return write(connection)
        with self._operation_lock(operation_id):
            with self.database.transaction("IMMEDIATE") as conn:
                return write(conn)

    def get_events(self, operation_id: str, *, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
        operation_id = self._uuid(operation_id, "operation_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2000:
            raise ValueError("limit must be an integer between 1 and 2000")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        with self.database.connection() as connection:
            if connection.execute("SELECT 1 FROM operations WHERE id = ?", (operation_id,)).fetchone() is None:
                raise OperationNotFoundError(f"Operation not found: {operation_id}")
            cursor = connection.execute(
                f"SELECT {_EVENT_COLUMNS} FROM operation_events "
                "WHERE operation_id = ? ORDER BY created_at, id LIMIT ? OFFSET ?",
                (operation_id, limit, offset),
            )
            events = [self._row_to_dict(cursor, row) for row in cursor.fetchall()]
        for event in events:
            raw = event.pop("details_json")
            event["details"] = json.loads(raw) if raw is not None else None
        return events

    def update_step(
        self,
        operation_id: str,
        step_name: str,
        *,
        message: str | None = None,
        details: Mapping[str, Any] | list | None = None,
    ) -> dict[str, Any]:
        """Update the current step without changing execution lifecycle state."""
        operation_id = self._uuid(operation_id, "operation_id")
        step_name = self._name(step_name, "step_name")
        with self._operation_lock(operation_id):
            with self.database.transaction("IMMEDIATE") as connection:
                cursor = connection.execute(
                    f"SELECT {_OPERATION_COLUMNS} FROM operations WHERE id = ?", (operation_id,)
                )
                operation = self._row_to_dict(cursor, cursor.fetchone())
                if operation is None:
                    raise OperationNotFoundError(f"Operation not found: {operation_id}")
                if operation["status"] in {"completed", "failed"}:
                    raise InvalidOperationError("terminal operations cannot be modified")
                timestamp = self._next_timestamp(operation["updated_at"])
                connection.execute(
                    "UPDATE operations SET current_step = ?, updated_at = ? WHERE id = ?",
                    (step_name, timestamp, operation_id),
                )
                self._insert_event(
                    connection,
                    operation_id=operation_id,
                    event_type="step_updated",
                    step_name=step_name,
                    status=operation["status"],
                    message=message,
                    details=details,
                    created_at=timestamp,
                )
        return self.get_operation(operation_id)

    def mark_failed(
        self,
        operation_id: str,
        error_message: str,
        *,
        details: Mapping[str, Any] | list | None = None,
    ) -> dict[str, Any]:
        """Fail a non-running operation. Active executions must be failed by Execution Manager."""
        if not isinstance(error_message, str) or not error_message.strip():
            raise ValueError("error_message must be a non-empty string")
        operation_id = self._uuid(operation_id, "operation_id")
        with self._operation_lock(operation_id):
            with self.database.transaction("IMMEDIATE") as connection:
                cursor = connection.execute(
                    f"SELECT {_OPERATION_COLUMNS} FROM operations WHERE id = ?", (operation_id,)
                )
                operation = self._row_to_dict(cursor, cursor.fetchone())
                if operation is None:
                    raise OperationNotFoundError(f"Operation not found: {operation_id}")
                if operation["status"] not in {"pending", "recovery_required"}:
                    raise InvalidOperationError(
                        "only pending or recovery_required operations can be failed directly"
                    )
                timestamp = self._next_timestamp(operation["updated_at"])
                connection.execute(
                    "UPDATE operations SET status = 'failed', error_message = ?, "
                    "updated_at = ? WHERE id = ?",
                    (error_message, timestamp, operation_id),
                )
                self._insert_event(
                    connection,
                    operation_id=operation_id,
                    event_type="operation_failed",
                    status="failed",
                    message=error_message,
                    details=details,
                    created_at=timestamp,
                )
        return self.get_operation(operation_id)

    def _add_relationship(
        self,
        operation_id: str,
        entity_id: str,
        *,
        table: str,
        entity_column: str,
        role: str,
        allowed_roles: set[str],
        event_type: str,
    ) -> None:
        operation_id = self._uuid(operation_id, "operation_id")
        entity_id = self._uuid(entity_id, entity_column)
        if role not in allowed_roles:
            raise ValueError(f"role must be one of: {', '.join(sorted(allowed_roles))}")
        # Table and column names are private constants selected by the wrappers below.
        with self._operation_lock(operation_id):
            with self.database.transaction("IMMEDIATE") as connection:
                row = connection.execute(
                    "SELECT status, updated_at FROM operations WHERE id = ?", (operation_id,)
                ).fetchone()
                if row is None:
                    raise OperationNotFoundError(f"Operation not found: {operation_id}")
                if row[0] != "pending":
                    raise InvalidOperationError("relationships can only be added while pending")
                timestamp = self._next_timestamp(row[1])
                connection.execute(
                    f"INSERT INTO {table} (operation_id, {entity_column}, role, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (operation_id, entity_id, role, timestamp),
                )
                self._insert_event(
                    connection,
                    operation_id=operation_id,
                    event_type=event_type,
                    status="pending",
                    message=f"Associated {entity_column}",
                    details={entity_column: entity_id, "role": role},
                    created_at=timestamp,
                )

    def add_device(self, operation_id: str, device_id: str, *, role: str) -> None:
        self._add_relationship(
            operation_id, device_id, table="operation_devices", entity_column="device_id",
            role=role, allowed_roles={"target", "owner"}, event_type="device_associated",
        )

    def add_certificate(self, operation_id: str, certificate_id: str, *, role: str) -> None:
        self._add_relationship(
            operation_id, certificate_id, table="operation_certificates", entity_column="certificate_id",
            role=role, allowed_roles={"target", "previous", "replacement"},
            event_type="certificate_associated",
        )

    def add_authority(self, operation_id: str, ca_id: str, *, role: str) -> None:
        self._add_relationship(
            operation_id, ca_id, table="operation_authorities", entity_column="ca_id",
            role=role, allowed_roles={"issuer", "target"}, event_type="authority_associated",
        )
