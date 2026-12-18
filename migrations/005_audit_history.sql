-- Scan time windows in display order and look up all events for an entry.
CREATE INDEX audit_period ON audit_events (org_id, occurred_at DESC, id DESC);
CREATE INDEX audit_subject ON audit_events (org_id, entity_type, entity_id);
-- Audit entity IDs are text across all entity types. Keep the join indexable
-- without assuming that every past or future entity ID can be cast to bigint.
CREATE INDEX entry_audit_subject ON time_entries (org_id, (id::text));
