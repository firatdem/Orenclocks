-- Preinstall with an operator account when the application lacks CREATE on database.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE organizations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    singleton boolean GENERATED ALWAYS AS (true) STORED UNIQUE,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    timezone text NOT NULL
);

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id bigint NOT NULL REFERENCES organizations,
    username text NOT NULL CHECK (username ~ '^[a-z0-9_.-]{3,64}$'),
    display_name text NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('worker', 'manager', 'admin')),
    active boolean NOT NULL DEFAULT true,
    UNIQUE (org_id, id),
    UNIQUE (org_id, username)
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    org_id bigint NOT NULL,
    user_id bigint NOT NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (org_id,user_id) REFERENCES users(org_id,id)
);
CREATE INDEX sessions_expiry ON sessions (expires_at);
CREATE INDEX sessions_actor ON sessions (org_id, user_id);
CREATE TABLE login_attempts (
    bucket text PRIMARY KEY,
    failures integer NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL
);

CREATE TABLE jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id bigint NOT NULL REFERENCES organizations,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    active boolean NOT NULL DEFAULT true,
    UNIQUE (org_id, id),
    UNIQUE (org_id, name)
);
CREATE TABLE phases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id bigint NOT NULL REFERENCES organizations,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    active boolean NOT NULL DEFAULT true,
    UNIQUE (org_id, id),
    UNIQUE (org_id, name)
);
CREATE TABLE job_phases (
    org_id bigint NOT NULL,
    job_id bigint NOT NULL,
    phase_id bigint NOT NULL,
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (org_id,job_id,phase_id),
    FOREIGN KEY (org_id,job_id) REFERENCES jobs(org_id,id),
    FOREIGN KEY (org_id,phase_id) REFERENCES phases(org_id,id)
);

CREATE TABLE time_entries (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id bigint NOT NULL,
    worker_id bigint NOT NULL,
    job_id bigint NOT NULL,
    phase_id bigint NOT NULL,
    started_at timestamptz NOT NULL,
    ended_at timestamptz,
    voided_at timestamptz,
    replaces_id bigint,
    CHECK (isfinite(started_at)),
    CHECK (ended_at IS NULL OR (isfinite(ended_at) AND ended_at > started_at)),
    FOREIGN KEY (org_id,worker_id) REFERENCES users(org_id,id),
    FOREIGN KEY (org_id,job_id,phase_id) REFERENCES job_phases,
    UNIQUE (org_id,worker_id,id),
    UNIQUE (org_id,replaces_id),
    FOREIGN KEY (org_id,worker_id,replaces_id) REFERENCES time_entries(org_id,worker_id,id)
);
CREATE UNIQUE INDEX one_open_shift ON time_entries(org_id,worker_id)
    WHERE ended_at IS NULL AND voided_at IS NULL;
ALTER TABLE time_entries ADD CONSTRAINT time_entries_no_overlap
    EXCLUDE USING gist (org_id WITH =, worker_id WITH =,
        tstzrange(started_at,ended_at,'[)') WITH &&)
    WHERE (voided_at IS NULL);
CREATE INDEX report_period ON time_entries(org_id,started_at) WHERE voided_at IS NULL;
CREATE INDEX worker_history ON time_entries(org_id,worker_id,started_at DESC);

CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id bigint NOT NULL,
    actor_id bigint NOT NULL,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id text NOT NULL,
    before_data jsonb,
    after_data jsonb,
    reason text,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (org_id,actor_id) REFERENCES users(org_id,id)
);
CREATE FUNCTION reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Audit events are append-only';
END;
$$;
CREATE TRIGGER audit_is_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change();

CREATE TABLE action_receipts (
    org_id bigint NOT NULL,
    actor_id bigint NOT NULL,
    action_key uuid NOT NULL,
    operation text NOT NULL,
    fingerprint text NOT NULL,
    status smallint,
    response jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '90 days',
    PRIMARY KEY (org_id,actor_id,action_key),
    FOREIGN KEY (org_id,actor_id) REFERENCES users(org_id,id),
    CHECK (status IS NULL OR status IN (200,201,409))
);
CREATE INDEX receipts_expiry ON action_receipts (expires_at) WHERE response IS NOT NULL;

-- A claim only exists during the transaction that produces its final result.
CREATE FUNCTION require_final_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT FROM action_receipts WHERE org_id=NEW.org_id AND actor_id=NEW.actor_id
          AND action_key=NEW.action_key AND status IS NULL
    ) THEN
        RAISE EXCEPTION 'Unfinished receipt';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER receipt_must_finish AFTER INSERT OR UPDATE ON action_receipts
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION require_final_receipt();
