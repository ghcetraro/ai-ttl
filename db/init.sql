-- Esquema PostgreSQL de ai-ttl.
-- El arranque de la API ejecuta el mismo SQL (software/backend/app/schema.sql).

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'readonly',
    auth_type TEXT NOT NULL DEFAULT 'local',
    oidc_sub TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_work_claims (
    id UUID PRIMARY KEY,
    scope_type VARCHAR(16) NOT NULL DEFAULT 'path',
    scope_key VARCHAR(512) NOT NULL,
    branch VARCHAR(64) NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    title VARCHAR(255) NULL,
    owner_id VARCHAR(128) NOT NULL,
    owner_kind VARCHAR(32) NOT NULL DEFAULT 'agent',
    owner_meta JSONB NULL,
    hub_job_id VARCHAR(64) NULL,
    tablero_issue_id INT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_claims_scope_status ON agent_work_claims (scope_key, status);
CREATE INDEX IF NOT EXISTS idx_claims_expires ON agent_work_claims (expires_at);

CREATE TABLE IF NOT EXISTS scope_policies (
    id SERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    scope_type VARCHAR(16) NOT NULL DEFAULT 'path',
    scope_key VARCHAR(512) NOT NULL,
    scope_match VARCHAR(16) NOT NULL DEFAULT 'prefix',
    policy_kind VARCHAR(16) NOT NULL DEFAULT 'requirement',
    severity VARCHAR(16) NOT NULL DEFAULT 'warn',
    body TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    valid_from TIMESTAMPTZ NULL,
    valid_until TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_policies_scope ON scope_policies (scope_key, enabled);

CREATE TABLE IF NOT EXISTS ui_prefs (
    username TEXT PRIMARY KEY,
    theme TEXT NOT NULL DEFAULT 'dark',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ui_events (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    username TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    summary TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ui_events_ts ON ui_events (ts DESC);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
