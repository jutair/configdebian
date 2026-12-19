-- ConfigDebian — operation history protection
-- Schema version: 4
--
-- Operation events are append-only.
-- Operations must never be physically deleted.
--
-- Apply only to the isolated development environment.
-- Never apply to the production VPS in Brazil.
--
-- Transaction, schema_migrations registration and user_version
-- are controlled by the migration application process.

CREATE TRIGGER prevent_operation_events_update
BEFORE UPDATE ON operation_events
BEGIN
    SELECT RAISE(ABORT, 'operation_events is append-only');
END;

CREATE TRIGGER prevent_operation_events_delete
BEFORE DELETE ON operation_events
BEGIN
    SELECT RAISE(ABORT, 'operation_events is append-only');
END;

CREATE TRIGGER prevent_operations_delete
BEFORE DELETE ON operations
BEGIN
    SELECT RAISE(ABORT, 'operations cannot be deleted');
END;
