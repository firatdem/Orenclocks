-- A recovery run from the host has no signed-in app actor. Record the
-- affected user as the target. All ordinary changes still require an actor.
ALTER TABLE audit_events
    ALTER COLUMN actor_id DROP NOT NULL,
    ADD CONSTRAINT audit_organization_fk FOREIGN KEY (org_id) REFERENCES organizations(id),
    ADD CONSTRAINT audit_requires_actor CHECK (
        actor_id IS NOT NULL OR action = 'operator.password_reset'
    );
