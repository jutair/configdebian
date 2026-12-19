CREATE TABLE operation_executions (
    execution_id       TEXT PRIMARY KEY NOT NULL
                       CHECK(length(execution_id) = 36),

    operation_id       TEXT NOT NULL,

    executor_pid       INTEGER NOT NULL
                       CHECK(executor_pid > 0),

    process_start_ticks INTEGER NOT NULL
                        CHECK(process_start_ticks >= 0),

    boot_id            TEXT NOT NULL
                       CHECK(length(boot_id) = 36),

    status             TEXT NOT NULL
                       CHECK(status IN (
                           'running',
                           'completed',
                           'failed',
                           'interrupted'
                       )),

    started_at         TEXT NOT NULL,
    heartbeat_at       TEXT NOT NULL,
    lease_expires_at   TEXT NOT NULL,
    ended_at           TEXT,

    exit_code          INTEGER,
    error_message      TEXT,

    FOREIGN KEY (operation_id)
        REFERENCES operations(id)
        ON DELETE RESTRICT,

    CHECK(heartbeat_at >= started_at),
    CHECK(lease_expires_at > heartbeat_at),

    CHECK(
        (status = 'running' AND ended_at IS NULL)
        OR
        (status IN ('completed', 'failed', 'interrupted')
         AND ended_at IS NOT NULL
         AND ended_at >= started_at
         AND ended_at >= heartbeat_at)
    )
);

CREATE INDEX idx_operation_executions_operation
    ON operation_executions(operation_id, started_at);

CREATE INDEX idx_operation_executions_lease
    ON operation_executions(status, lease_expires_at);

CREATE UNIQUE INDEX idx_operation_executions_active
    ON operation_executions(operation_id)
    WHERE status = 'running';


CREATE TRIGGER operation_executions_validate_insert
BEFORE INSERT ON operation_executions
BEGIN
    SELECT CASE
        WHEN NEW.status <> 'running'
        THEN RAISE(ABORT, 'new executions must start as running')
    END;

    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM operations
            WHERE id = NEW.operation_id
              AND status IN (
                  'pending',
                  'running',
                  'recovery_required'
              )
        )
        THEN RAISE(
            ABORT,
            'parent operation must be pending, running or recovery_required'
        )
    END;
END;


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

    -- An expired lease cannot be renewed or normally terminated.
    -- Only interruption is allowed so recovery can take ownership.
    SELECT CASE
        WHEN OLD.status = 'running'
         AND OLD.lease_expires_at <= strftime(
             '%Y-%m-%dT%H:%M:%SZ', 'now'
         )
         AND NEW.status <> 'interrupted'
        THEN RAISE(
            ABORT,
            'execution lease expired; interruption required'
        )
    END;
END;


CREATE TRIGGER prevent_operation_executions_delete
BEFORE DELETE ON operation_executions
BEGIN
    SELECT RAISE(ABORT, 'operation executions cannot be deleted');
END;


-- A operação precisa ter uma execução ativa para entrar em running.
-- Também não pode sair de running enquanto houver execução ativa.

CREATE TRIGGER operations_validate_execution_state
BEFORE UPDATE OF status ON operations
BEGIN
    SELECT CASE
        WHEN NEW.status = 'running'
         AND NOT EXISTS (
            SELECT 1
            FROM operation_executions
            WHERE operation_id = NEW.id
              AND status = 'running'
         )
        THEN RAISE(ABORT, 'running operation requires an active execution')
    END;

    SELECT CASE
        WHEN NEW.status <> 'running'
         AND EXISTS (
            SELECT 1
            FROM operation_executions
            WHERE operation_id = NEW.id
              AND status = 'running'
         )
        THEN RAISE(ABORT, 'cannot leave running while execution is active')
    END;
END;


-- Synchronize operation state when an execution starts.
CREATE TRIGGER operation_execution_sync_insert
AFTER INSERT ON operation_executions
BEGIN
    UPDATE operations
    SET status = 'running',
        updated_at = NEW.started_at,
        error_message = NULL
    WHERE id = NEW.operation_id;
END;


-- Synchronize operation state when an execution reaches a terminal state.
CREATE TRIGGER operation_execution_sync_terminal
AFTER UPDATE OF status ON operation_executions
WHEN OLD.status = 'running'
 AND NEW.status IN ('completed', 'failed', 'interrupted')
BEGIN
    UPDATE operations
    SET status = CASE NEW.status
            WHEN 'completed' THEN 'completed'
            WHEN 'failed' THEN 'failed'
            WHEN 'interrupted' THEN 'recovery_required'
        END,
        updated_at = NEW.ended_at,
        completed_at = CASE
            WHEN NEW.status = 'completed' THEN NEW.ended_at
            ELSE NULL
        END,
        error_message = CASE
            WHEN NEW.status IN ('failed', 'interrupted')
                THEN NEW.error_message
            ELSE NULL
        END
    WHERE id = NEW.operation_id;
END;
