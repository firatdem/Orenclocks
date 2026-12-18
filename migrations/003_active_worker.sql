-- Only open, nonvoided time depends on the worker remaining active.
-- The ordinary worker FK still protects the identity on every historical row.
ALTER TABLE users
    ADD CONSTRAINT users_activity_key UNIQUE (org_id, id, active);

ALTER TABLE time_entries
    ADD COLUMN requires_active_worker boolean GENERATED ALWAYS AS (
        CASE WHEN ended_at IS NULL AND voided_at IS NULL THEN true END
    ) STORED;

-- MATCH SIMPLE skips this extra check once the generated value becomes NULL.
-- Validation also catches any stranded shift from an older installation.
ALTER TABLE time_entries
    ADD CONSTRAINT open_shift_active_worker
    FOREIGN KEY (org_id, worker_id, requires_active_worker)
    REFERENCES users (org_id, id, active) MATCH SIMPLE;
