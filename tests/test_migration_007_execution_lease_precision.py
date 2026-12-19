"""Focused tests for migration 007 lease-expiry comparison."""

import sqlite3
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "007_execution_lease_precision.sql"


@pytest.fixture
def connection():
    db = sqlite3.connect(":memory:")
    db.execute("""
        CREATE TABLE operations (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE operation_executions (
            execution_id TEXT PRIMARY KEY,
            operation_id TEXT NOT NULL,
            executor_pid INTEGER NOT NULL,
            process_start_ticks INTEGER NOT NULL,
            boot_id TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            heartbeat_at TEXT NOT NULL,
            lease_expires_at TEXT NOT NULL,
            ended_at TEXT,
            exit_code INTEGER,
            error_message TEXT
        )
    """)
    # Install the previous trigger shape so migration 007 can replace it.
    db.executescript("""
        CREATE TRIGGER operation_executions_validate_update
        BEFORE UPDATE ON operation_executions
        BEGIN
            SELECT CASE
                WHEN OLD.status <> 'running'
                THEN RAISE(ABORT, 'terminal executions cannot be modified')
            END;
            SELECT CASE
                WHEN NEW.execution_id IS NOT OLD.execution_id
                  OR NEW.operation_id IS NOT OLD.operation_id
                  OR NEW.executor_pid IS NOT OLD.executor_pid
                  OR NEW.process_start_ticks IS NOT OLD.process_start_ticks
                  OR NEW.boot_id IS NOT OLD.boot_id
                  OR NEW.started_at IS NOT OLD.started_at
                THEN RAISE(ABORT, 'execution identity is immutable')
            END;
            SELECT CASE
                WHEN NEW.heartbeat_at < OLD.heartbeat_at
                  OR NEW.lease_expires_at < OLD.lease_expires_at
                THEN RAISE(ABORT, 'execution timestamps cannot move backwards')
            END;
            SELECT CASE
                WHEN NEW.status NOT IN ('running', 'completed', 'failed', 'interrupted')
                THEN RAISE(ABORT, 'invalid execution status')
            END;
            SELECT CASE
                WHEN NOT EXISTS (
                    SELECT 1 FROM operations
                    WHERE id = NEW.operation_id AND status = 'running'
                )
                THEN RAISE(ABORT, 'execution parent must be running')
            END;
            SELECT CASE
                WHEN OLD.lease_expires_at <= strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                 AND NEW.status <> 'interrupted'
                THEN RAISE(ABORT, 'execution lease expired; interruption required')
            END;
        END;
    """)
    db.executescript(MIGRATION.read_text(encoding="utf-8"))
    db.execute("INSERT INTO operations(id, status) VALUES ('op-1', 'running')")
    yield db
    db.close()


def insert_execution(db, lease):
    db.execute(
        """
        INSERT INTO operation_executions (
            execution_id, operation_id, executor_pid, process_start_ticks,
            boot_id, status, started_at, heartbeat_at, lease_expires_at
        ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?)
        """,
        ("exec-1", "op-1", 123, 456, "boot-id", "2026-12-13T00:00:00.000000Z",
         "2026-12-13T00:00:00.000000Z", lease),
    )


def test_migration_replaces_existing_validation_trigger(connection):
    row = connection.execute("""
        SELECT sql FROM sqlite_master
        WHERE type = 'trigger'
          AND name = 'operation_executions_validate_update'
    """).fetchone()
    assert row is not None
    assert "julianday(OLD.lease_expires_at)" in row[0]


def test_future_fractional_lease_can_be_renewed(connection):
    # A far-future lease with fractional seconds must not be treated as
    # expired merely because its text contains a decimal point before Z.
    insert_execution(connection, "2999-01-01T00:00:00.123456Z")
    connection.execute("""
        UPDATE operation_executions
        SET heartbeat_at = '2999-01-01T00:00:00.100000Z',
            lease_expires_at = '2999-01-01T00:00:30.123456Z'
        WHERE execution_id = 'exec-1'
    """)


def test_expired_lease_rejects_normal_completion(connection):
    insert_execution(connection, "2000-01-01T00:00:00.000000Z")
    with pytest.raises(sqlite3.IntegrityError, match="lease expired"):
        connection.execute("""
            UPDATE operation_executions
            SET status = 'completed',
                ended_at = '2000-01-01T00:00:01.000000Z'
            WHERE execution_id = 'exec-1'
        """)


def test_expired_lease_allows_interruption(connection):
    insert_execution(connection, "2000-01-01T00:00:00.000000Z")
    connection.execute("""
        UPDATE operation_executions
        SET status = 'interrupted',
            ended_at = '2000-01-01T00:00:01.000000Z'
        WHERE execution_id = 'exec-1'
    """)


def test_unparseable_lease_fails_closed(connection):
    insert_execution(connection, "not-a-timestamp")
    with pytest.raises(sqlite3.IntegrityError, match="lease expired"):
        connection.execute("""
            UPDATE operation_executions
            SET status = 'completed',
                ended_at = '2000-01-01T00:00:01.000000Z'
            WHERE execution_id = 'exec-1'
        """)
