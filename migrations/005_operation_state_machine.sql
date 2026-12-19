-- ConfigDebian — operation state machine
-- Schema version: 5
--
-- Enforces operation lifecycle transitions and timestamp consistency.
-- Application code remains responsible for atomic event recording.
--
-- Apply only to the isolated development environment.
-- Never apply to the production VPS in Brazil.

-- New operations must always start as pending.
CREATE TRIGGER operations_validate_insert
BEFORE INSERT ON operations
BEGIN
    SELECT CASE
        WHEN NEW.status <> 'pending'
        THEN RAISE(ABORT, 'new operations must start as pending')
    END;

    SELECT CASE
        WHEN NEW.updated_at < NEW.started_at
        THEN RAISE(ABORT, 'updated_at cannot precede started_at')
    END;

    SELECT CASE
        WHEN NEW.completed_at IS NOT NULL
        THEN RAISE(ABORT, 'new operations cannot have completed_at')
    END;
END;

-- Protect operation identity, timestamps and lifecycle transitions.
CREATE TRIGGER operations_validate_update
BEFORE UPDATE ON operations
BEGIN
    -- Terminal operations are immutable.
    SELECT CASE
        WHEN OLD.status IN ('completed', 'failed')
        THEN RAISE(ABORT, 'terminal operations cannot be modified')
    END;

    -- Operation identity cannot change.
    SELECT CASE
        WHEN NEW.id IS NOT OLD.id
          OR NEW.operation_type IS NOT OLD.operation_type
          OR NEW.entity_type IS NOT OLD.entity_type
          OR NEW.entity_id IS NOT OLD.entity_id
          OR NEW.started_at IS NOT OLD.started_at
        THEN RAISE(ABORT, 'operation identity is immutable')
    END;

    -- updated_at must be monotonic and cannot precede started_at.
    SELECT CASE
        WHEN NEW.updated_at < OLD.updated_at
          OR NEW.updated_at < NEW.started_at
        THEN RAISE(ABORT, 'invalid operation timestamp')
    END;

    -- Allowed state transitions.
    SELECT CASE
        WHEN OLD.status <> NEW.status
         AND NOT (
             (OLD.status = 'pending'
              AND NEW.status IN ('running', 'failed'))
          OR (OLD.status = 'running'
              AND NEW.status IN ('completed', 'failed', 'recovery_required'))
          OR (OLD.status = 'recovery_required'
              AND NEW.status IN ('running', 'completed', 'failed'))
         )
        THEN RAISE(ABORT, 'invalid operation state transition')
    END;

    -- completed_at must exist only for completed operations.
    SELECT CASE
        WHEN NEW.status = 'completed'
         AND (
             NEW.completed_at IS NULL
             OR NEW.completed_at < NEW.started_at
             OR NEW.completed_at < NEW.updated_at
         )
        THEN RAISE(ABORT, 'completed operations require a valid completed_at')
    END;

    SELECT CASE
        WHEN NEW.status <> 'completed'
         AND NEW.completed_at IS NOT NULL
        THEN RAISE(ABORT, 'non-completed operations cannot have completed_at')
    END;
END;
