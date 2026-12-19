-- ============================================================
-- ConfigDebian
-- Migration 002: Migration tracking
--
-- Requires:
--   PRAGMA user_version = 1
--
-- Transaction management is the responsibility of the
-- migration runner. This file must not BEGIN or COMMIT.
-- ============================================================

CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY
        CHECK (version > 0),

    name TEXT NOT NULL UNIQUE,

    checksum TEXT NOT NULL
        CHECK (
            length(checksum) = 64
            AND checksum NOT GLOB '*[^0-9a-f]*'
        ),

    applied_at TEXT NOT NULL
);

-- Register the initial migration already applied.
INSERT INTO schema_migrations (
    version,
    name,
    checksum,
    applied_at
) VALUES (
    1,
    '001_initial_schema.sql',
    'fb23ad2efdd300deb8569d16271450fa007e3c6dad77a37e7091cb435a1c3839',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);
