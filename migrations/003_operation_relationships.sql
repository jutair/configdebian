-- ConfigDebian — operation relationships
-- Schema version: 3
--
-- Adds relational references between operations and the entities
-- involved in their execution.
--
-- Apply only to the isolated development environment in Frankfurt.
-- Never apply to the production VPS in Brazil.
--
-- Transaction, schema_migrations registration and user_version
-- are controlled by the migration application process.

CREATE TABLE operation_certificates (
    operation_id   TEXT NOT NULL,
    certificate_id TEXT NOT NULL,
    role           TEXT NOT NULL
                   CHECK(role IN (
                       'target',
                       'previous',
                       'replacement'
                   )),
    created_at     TEXT NOT NULL,

    PRIMARY KEY (operation_id, certificate_id),

    FOREIGN KEY (operation_id)
        REFERENCES operations(id) ON DELETE RESTRICT,

    FOREIGN KEY (certificate_id)
        REFERENCES certificates(id) ON DELETE RESTRICT
);

CREATE TABLE operation_devices (
    operation_id TEXT NOT NULL,
    device_id    TEXT NOT NULL,
    role         TEXT NOT NULL
                 CHECK(role IN (
                     'target',
                     'owner'
                 )),
    created_at   TEXT NOT NULL,

    PRIMARY KEY (operation_id, device_id),

    FOREIGN KEY (operation_id)
        REFERENCES operations(id) ON DELETE RESTRICT,

    FOREIGN KEY (device_id)
        REFERENCES devices(id) ON DELETE RESTRICT
);

CREATE TABLE operation_authorities (
    operation_id TEXT NOT NULL,
    ca_id        TEXT NOT NULL,
    role         TEXT NOT NULL
                 CHECK(role IN (
                     'issuer',
                     'target'
                 )),
    created_at   TEXT NOT NULL,

    PRIMARY KEY (operation_id, ca_id),

    FOREIGN KEY (operation_id)
        REFERENCES operations(id) ON DELETE RESTRICT,

    FOREIGN KEY (ca_id)
        REFERENCES certificate_authorities(id) ON DELETE RESTRICT
);

-- Reverse lookup indexes for entity history.

CREATE INDEX idx_operation_certificates_certificate
    ON operation_certificates(certificate_id);

CREATE INDEX idx_operation_devices_device
    ON operation_devices(device_id);

CREATE INDEX idx_operation_authorities_ca
    ON operation_authorities(ca_id);
