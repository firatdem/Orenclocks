-- Existing shifts, even open ones, have no inferred deadline.
ALTER TABLE jobs
    ADD COLUMN review_after_8h boolean NOT NULL DEFAULT false,
    ADD COLUMN auto_close_time time(0),
    ADD CONSTRAINT valid_cutoff_minute CHECK (
        auto_close_time < time '24:00' AND EXTRACT(SECOND FROM auto_close_time) = 0
    );

ALTER TABLE time_entries
    ADD COLUMN auto_close_at timestamptz,
    ADD COLUMN estimated_end boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT valid_auto_close_end CHECK (
        (auto_close_at IS NULL OR (isfinite(auto_close_at) AND auto_close_at > started_at))
        AND (NOT estimated_end OR
            (auto_close_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at = auto_close_at))
    );
CREATE INDEX due_auto_closures ON time_entries (auto_close_at)
    WHERE auto_close_at IS NOT NULL AND ended_at IS NULL AND voided_at IS NULL;

-- Only a system close or the existing operator reset may omit a signed-in actor.
ALTER TABLE audit_events DROP CONSTRAINT audit_requires_actor,
    ADD CONSTRAINT audit_requires_actor CHECK (
        actor_id IS NOT NULL OR action = 'operator.password_reset'
        OR (action = 'system.auto_close' AND entity_type = 'time_entry')
    );

-- Current decisions only. The immutable audit event keeps the reviewed snapshot.
CREATE TABLE overtime_approvals (
    org_id bigint NOT NULL,
    worker_id bigint NOT NULL,
    job_id bigint NOT NULL,
    work_day date NOT NULL,
    timezone text NOT NULL CHECK (timezone <> ''),
    entry_ids bigint[] NOT NULL CHECK (cardinality(entry_ids) > 0),
    approved_by bigint NOT NULL CHECK (approved_by <> worker_id),
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (org_id,worker_id,job_id,work_day,timezone),
    FOREIGN KEY (org_id,worker_id) REFERENCES users(org_id,id),
    FOREIGN KEY (org_id,approved_by) REFERENCES users(org_id,id),
    FOREIGN KEY (org_id,job_id) REFERENCES jobs(org_id,id)
);

-- A correction voids the old entry and inserts a replacement. Neither moving
-- the replacement to another day nor voiding it later can revive an approval.
CREATE FUNCTION reopen_overtime_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        DELETE FROM overtime_approvals a
        WHERE (a.org_id,a.worker_id,a.job_id) = (OLD.org_id,OLD.worker_id,OLD.job_id)
          AND a.work_day = (OLD.started_at AT TIME ZONE a.timezone)::date;
    END IF;
    IF TG_OP = 'INSERT' OR (TG_OP = 'UPDATE' AND
        (OLD.org_id,OLD.worker_id,OLD.job_id,OLD.started_at) IS DISTINCT FROM
        (NEW.org_id,NEW.worker_id,NEW.job_id,NEW.started_at)) THEN
        DELETE FROM overtime_approvals a
        WHERE (a.org_id,a.worker_id,a.job_id) = (NEW.org_id,NEW.worker_id,NEW.job_id)
          AND a.work_day = (NEW.started_at AT TIME ZONE a.timezone)::date;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER reopen_overtime AFTER INSERT OR UPDATE OR DELETE ON time_entries
    FOR EACH ROW EXECUTE FUNCTION reopen_overtime_review();
