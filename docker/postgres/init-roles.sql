-- =============================================================================
-- MemGuard PostgreSQL Bootstrap Roles & Extensions (LOCAL DEV ONLY)
--
-- Creates two distinct database roles:
--   1. memguard_owner: schema migrations only (Alembic)
--   2. memguard_app:   runtime API/workers (non-superuser, NOBYPASSRLS)
--
-- Outside local development, provision roles via secrets manager / IaC and
-- never use these default dev passwords.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'memguard_owner') THEN
        CREATE ROLE memguard_owner
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOBYPASSRLS
            PASSWORD 'change-me-owner';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'memguard_app') THEN
        CREATE ROLE memguard_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOBYPASSRLS
            PASSWORD 'change-me-app';
    END IF;
END
$$;

-- Tighten public schema: only memguard_owner may create objects.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT ALL ON SCHEMA public TO memguard_owner;
ALTER SCHEMA public OWNER TO memguard_owner;

-- Runtime role receives schema USAGE only; table-level DML is granted
-- explicitly by Alembic migrations (keeping audit_events append-only).
GRANT USAGE ON SCHEMA public TO memguard_app;

-- Ensure database connectivity for both roles in the active database.
DO $$
BEGIN
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO memguard_owner',
        current_database()
    );
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO memguard_app',
        current_database()
    );
END
$$;
