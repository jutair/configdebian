-- ConfigDebian — initial SQLite schema
-- Schema version: 1
-- Revised candidate; review before execution.
--
-- Apply only to the isolated development VPS in Frankfurt.
-- Never apply to the production VPS in Brazil.
-- Never import production PKI, certificates, keys, or database records.
--
-- Migration runner requirements:
--   1. Enable PRAGMA foreign_keys=ON before executing this file.
--   2. Do not wrap this file in an additional transaction.
--   3. Verify user_version and run integrity/foreign-key checks afterward.
--
-- WAL is configured by controlled database initialization, not here.

BEGIN IMMEDIATE;

CREATE TABLE users (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    username        TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name    TEXT,
    email           TEXT,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'blocked', 'disabled')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    blocked_at      TEXT,
    notes           TEXT
);

CREATE TABLE devices (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    user_id         TEXT NOT NULL,
    device_name     TEXT NOT NULL,
    common_name     TEXT NOT NULL UNIQUE,
    platform        TEXT,
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'blocked', 'disabled', 'retired')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    disabled_at     TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    UNIQUE (id, common_name)
);

CREATE TABLE certificate_authorities (
    id                  TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    name                TEXT NOT NULL UNIQUE,
    fingerprint_sha256  TEXT NOT NULL UNIQUE,
    certificate_path    TEXT NOT NULL,
    private_key_ref     TEXT,
    status              TEXT NOT NULL DEFAULT 'active'
                        CHECK(status IN ('active', 'disabled', 'retired')),
    created_at          TEXT NOT NULL,
    expires_at          TEXT
);

CREATE TABLE certificates (
    id                  TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    device_id           TEXT NOT NULL,
    ca_id               TEXT NOT NULL,
    serial_number       TEXT NOT NULL,
    common_name         TEXT NOT NULL,
    fingerprint_sha256  TEXT NOT NULL UNIQUE,
    certificate_path    TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN (
                            'pending', 'active', 'revocation_pending',
                            'revoked', 'expired', 'failed'
                        )),
    issued_at           TEXT,
    valid_from          TEXT,
    expires_at          TEXT,
    revoked_at          TEXT,
    revocation_reason   TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    FOREIGN KEY (device_id, common_name)
        REFERENCES devices(id, common_name) ON DELETE RESTRICT,
    FOREIGN KEY (ca_id)
        REFERENCES certificate_authorities(id) ON DELETE RESTRICT,
    UNIQUE (ca_id, serial_number),
    UNIQUE (device_id, id)
);

CREATE TABLE certificate_revocation_lists (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    ca_id           TEXT NOT NULL,
    crl_number      INTEGER CHECK(crl_number IS NULL OR crl_number >= 0),
    fingerprint     TEXT NOT NULL UNIQUE,
    crl_path        TEXT NOT NULL,
    generated_at    TEXT NOT NULL,
    expires_at      TEXT,
    status          TEXT NOT NULL
                    CHECK(status IN (
                        'generated', 'validated', 'installed',
                        'superseded', 'failed'
                    )),
    FOREIGN KEY (ca_id)
        REFERENCES certificate_authorities(id) ON DELETE RESTRICT,
    UNIQUE (ca_id, crl_number)
);

CREATE TABLE profiles (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    name            TEXT NOT NULL UNIQUE,
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'disabled')),
    policy_json     TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT
);

CREATE TABLE device_profiles (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    device_id       TEXT NOT NULL,
    profile_id      TEXT NOT NULL,
    assigned_at     TEXT NOT NULL,
    revoked_at      TEXT,
    FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE RESTRICT,
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE RESTRICT,
    CHECK(revoked_at IS NULL OR revoked_at >= assigned_at),
    UNIQUE (device_id, id)
);

CREATE TABLE ip_allocations (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    device_id       TEXT NOT NULL,
    address         TEXT NOT NULL,
    address_family  INTEGER NOT NULL CHECK(address_family IN (4, 6)),
    allocated_at    TEXT NOT NULL,
    released_at     TEXT,
    FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE RESTRICT,
    CHECK(released_at IS NULL OR released_at >= allocated_at)
);

CREATE TABLE connections (
    id                  TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    device_id           TEXT NOT NULL,
    certificate_id      TEXT,
    device_profile_id   TEXT,
    server_instance     TEXT NOT NULL,
    virtual_ip          TEXT,
    remote_ip           TEXT,
    transport           TEXT NOT NULL
                        CHECK(transport IN ('udp', 'tcp', 'wss')),
    connection_path     TEXT NOT NULL DEFAULT 'direct'
                        CHECK(connection_path IN ('direct', 'relay')),
    connected_at        TEXT NOT NULL,
    disconnected_at     TEXT,
    status              TEXT NOT NULL
                        CHECK(status IN (
                            'connected', 'disconnected', 'interrupted', 'failed'
                        )),
    disconnect_reason   TEXT,
    FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE RESTRICT,
    FOREIGN KEY (device_id, certificate_id)
        REFERENCES certificates(device_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (device_id, device_profile_id)
        REFERENCES device_profiles(device_id, id) ON DELETE RESTRICT,
    CHECK(disconnected_at IS NULL OR disconnected_at >= connected_at),
    CHECK (
        (status = 'connected' AND disconnected_at IS NULL)
        OR
        (status IN ('disconnected', 'interrupted', 'failed')
            AND disconnected_at IS NOT NULL)
    ),
    UNIQUE (device_id, id)
);

CREATE TABLE traffic_samples (
    id                      TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    sample_key              TEXT NOT NULL UNIQUE,
    source                  TEXT NOT NULL CHECK(source IN ('openvpn', 'interface')),
    device_id               TEXT,
    connection_id           TEXT,
    server_instance         TEXT,
    interface_name          TEXT,
    counter_epoch           TEXT NOT NULL,
    bytes_rx_total          INTEGER NOT NULL CHECK(bytes_rx_total >= 0),
    bytes_tx_total          INTEGER NOT NULL CHECK(bytes_tx_total >= 0),
    sampled_at              TEXT NOT NULL,
    FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE RESTRICT,
    FOREIGN KEY (device_id, connection_id)
        REFERENCES connections(device_id, id) ON DELETE RESTRICT,
    CHECK (
        (source = 'openvpn'
            AND device_id IS NOT NULL
            AND connection_id IS NOT NULL
            AND server_instance IS NOT NULL
            AND interface_name IS NULL)
        OR
        (source = 'interface'
            AND device_id IS NULL
            AND connection_id IS NULL
            AND server_instance IS NULL
            AND interface_name IS NOT NULL)
    )
);

CREATE TABLE operations (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    operation_type  TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    entity_id       TEXT,
    status          TEXT NOT NULL
                    CHECK(status IN (
                        'pending', 'running', 'completed',
                        'failed', 'recovery_required'
                    )),
    current_step    TEXT,
    error_message   TEXT,
    started_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    completed_at    TEXT,
    CHECK(completed_at IS NULL OR completed_at >= started_at)
);

CREATE TABLE operation_events (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    operation_id    TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    step_name       TEXT,
    status          TEXT,
    message         TEXT,
    details_json    TEXT,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (operation_id) REFERENCES operations(id) ON DELETE RESTRICT
);

CREATE TABLE audit_log (
    id              TEXT PRIMARY KEY NOT NULL CHECK(length(id) = 36),
    actor_type      TEXT NOT NULL
                    CHECK(actor_type IN ('user', 'admin', 'system')),
    actor_user_id   TEXT,
    actor_name      TEXT,
    action          TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    entity_id       TEXT,
    outcome         TEXT NOT NULL DEFAULT 'success'
                    CHECK(outcome IN ('success', 'failure', 'partial')),
    details_json    TEXT,
    source_ip       TEXT,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE settings (
    key             TEXT PRIMARY KEY NOT NULL,
    value           TEXT NOT NULL,
    description     TEXT,
    updated_at      TEXT NOT NULL
);

-- Lookup indexes.
CREATE INDEX idx_devices_user_id ON devices(user_id);
CREATE INDEX idx_devices_status ON devices(status);
CREATE INDEX idx_certificates_device_status ON certificates(device_id, status);
CREATE INDEX idx_certificates_ca_id ON certificates(ca_id);
CREATE INDEX idx_certificates_status ON certificates(status);
CREATE INDEX idx_crls_ca_generated ON certificate_revocation_lists(ca_id, generated_at);
CREATE INDEX idx_device_profiles_profile ON device_profiles(profile_id);
CREATE INDEX idx_ip_allocations_device ON ip_allocations(device_id);
CREATE INDEX idx_connections_device_connected ON connections(device_id, connected_at);
CREATE INDEX idx_connections_status ON connections(status);
CREATE INDEX idx_connections_certificate ON connections(certificate_id);
CREATE INDEX idx_traffic_device_sampled ON traffic_samples(device_id, sampled_at);
CREATE INDEX idx_traffic_connection_sampled ON traffic_samples(connection_id, sampled_at);
CREATE INDEX idx_traffic_interface_sampled ON traffic_samples(interface_name, sampled_at);
CREATE INDEX idx_traffic_epoch ON traffic_samples(source, counter_epoch, sampled_at);
CREATE INDEX idx_operations_status_updated ON operations(status, updated_at);
CREATE INDEX idx_operations_entity ON operations(entity_type, entity_id);
CREATE INDEX idx_operation_events_operation_created
    ON operation_events(operation_id, created_at);
CREATE INDEX idx_audit_created_at ON audit_log(created_at);
CREATE INDEX idx_audit_entity ON audit_log(entity_type, entity_id);
CREATE INDEX idx_audit_actor ON audit_log(actor_type, actor_user_id);

-- Only one current installed CRL per CA.
CREATE UNIQUE INDEX idx_crl_one_installed_per_ca
    ON certificate_revocation_lists(ca_id)
    WHERE status = 'installed';

-- Only one active profile assignment per device.
CREATE UNIQUE INDEX idx_device_profiles_one_active
    ON device_profiles(device_id)
    WHERE revoked_at IS NULL;

-- An IP can have only one active allocation at a time.
CREATE UNIQUE INDEX idx_ip_allocations_active_address
    ON ip_allocations(address)
    WHERE released_at IS NULL;

-- Append-only audit history.
CREATE TRIGGER trg_audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER trg_audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

PRAGMA user_version = 1;

COMMIT;
