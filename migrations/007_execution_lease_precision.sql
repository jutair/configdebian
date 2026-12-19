-- ConfigDebian — execution lease timestamp precision
-- Schema version: 7
--
-- Replaces the lease-expiry comparison that previously compared
-- ISO-8601 text against a seconds-only timestamp. The old comparison
-- could classify a fractional-second timestamp as expired too early
-- because '.' sorts before 'Z' in a text comparison.
--
-- Existing migrations 001-006 remain unchanged.
-- Apply only through DatabaseManager.migrate() in the Frankfurt lab.

DROP TRIGGER operation_executions_validate_update;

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
        WHEN NEW.status NOT IN (
            'running', 'completed', 'failed', 'interrupted'
        )
        THEN RAISE(ABORT, 'invalid execution status')
    END;

    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM operations
            WHERE id = NEW.operation_id
              AND status = 'running'
        )
        THEN RAISE(ABORT, 'execution parent must be running')
    END;

    -- SQLite date functions parse ISO-8601 fractional seconds and avoid
    -- the incorrect lexical comparison against a seconds-only string.
    -- An unparseable lease is treated as expired (fail closed).
    SELECT CASE
        WHEN COALESCE(julianday(OLD.lease_expires_at), 0) <= julianday('now')
         AND NEW.status <> 'interrupted'
        THEN RAISE(
            ABORT,
            'execution lease expired; interruption required'
        )
    END;
END;
